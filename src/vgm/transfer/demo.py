"""Transfer (데모): 실험과 따로, 자연스럽게 안내하고 답하는 비서.

- 단계별 안내: 카드의 사실(물체 이름, 동작, 값, 박스 이미지)은 기억에서 그대로 가져오고,
  그 위에 AI가 쓴 자연스러운 안내 한두 문장(say)을 붙인다. 안내 문장은 클립마다 한 번 만들어
  memories/<clip_id>/demo.json에 저장해 두고 다시 쓴다 (기다림이 없고, 같은 단계는 늘 같은 말).
  fresh=True면 새로 만든다.
- 질문 답변: AI가 그라운딩 기억(구조화된 기억과 박스 이미지)을 보고 답을 쓰고 근거 이미지를 고른다.
- "다음", "했어": 다음 단계로 넘어간다 (화면이 처리).
"""

from __future__ import annotations

import hashlib
import json

from pydantic import BaseModel, Field

from vgm.config import Settings, get_settings, write_text_atomic
from vgm.memory_store import load_memories, load_scene, memory_folder, objects_by_id
from vgm.presentation import present, shown_frame
from vgm.providers.llm import LabeledImage, MultimodalLLM, get_llm
from vgm.schemas import ClipMemory, HudResponse, PresentedProcedure, Scene
from vgm.transfer.answer import NOT_FOUND, recorded_at, route_question

DEMO_FILE = "demo.json"
STUDY_PREFIX = "study_"  # 사람 실험용 기억 (data/videos/study/study_<문제>.mov). 데모에서는 쓰지 않는다
ARCHIVED = "archived"  # memories/<clip_id>/archived 가 있으면 보관: 지우지 않고 남겨 두되 데모 답에는 쓰지 않는다
NOTHING_RECORDED = ["아직 찍은 장면이 없습니다.", "먼저 '장면 기록하기'로 시연을 찍어 주세요."]


def demo_memories(settings: Settings) -> dict[str, ClipMemory]:
    """데모가 참고하는 기억: 실험용(study_)과 보관한 기억(archived)을 뺀 모든 기억, 최근 것부터.

    같은 작업(task 이름이 같은 것)을 여러 번 기록했으면 가장 최근 것만 남긴다 (다시 찍은 시연이 앞의 것을 대신한다).
    어느 기억으로 답할지는 질문을 보고 route_question이 고른다.
    """
    newest: dict[str, tuple[str, ClipMemory]] = {}
    for memory in load_memories(settings):
        if memory.clip_id.startswith(STUDY_PREFIX) or not memory.items():
            continue
        if (memory_folder(memory.clip_id, settings) / ARCHIVED).exists():
            continue
        when = recorded_at(memory.clip_id, settings)
        task = " ".join(memory.task.split()).lower()
        if task not in newest or when > newest[task][0]:
            newest[task] = (when, memory)
    ordered = sorted(newest.values(), key=lambda pair: pair[0], reverse=True)
    return {memory.clip_id: memory for _, memory in ordered}


class _Line(BaseModel):
    id: str = Field(description="단계의 id")
    say: str = Field(description="이 단계를 안내하는 자연스러운 한두 문장")


class _Narration(BaseModel):
    intro: str = Field(description="절차를 시작하며 건네는 한 문장")
    steps: list[_Line] = Field(description="단계와 주의사항마다 하나씩, 주어진 순서대로")


# 숙련자의 전문 용어와 업계 속어를 초보자가 알아듣게, 처음 나올 때 괄호로 바로 푼다 (방식 1).
# 뜻 풀이는 모델이 아는 일반 지식으로 쓰되, 이 기계에서만 맞는 사실은 기억에 있는 것만 쓴다.
_PLAIN_WORDS = """- 초보자가 모를 만한 전문 용어, 약어, 업계 속어(예: 싱블, 래피드, 오버라이드, 원점 복귀)는
  처음 나올 때 바로 뒤 괄호에 쉬운 말로 뜻을 붙입니다. 예: "싱블(한 줄씩 멈추며 실행)을 켜세요"
- 괄호 풀이는 열 자 안팎으로 짧게, 한 문장에 하나, 답 전체에서 두 개까지만 붙입니다.
- 화면이나 버튼에 적힌 글자(예: SINGLE BLK)는 바꾸지 않고 그대로 씁니다. 풀이는 그 뒤 괄호에 둡니다.
- 풀이는 그 말의 일반적인 뜻만 씁니다. 이 기계에서 어떻게 해야 하는지는 기억에 있는 것만 씁니다."""


_NARRATION_SYSTEM = """\
스마트 안경을 쓴 초보자에게, 숙련자가 예전에 알려 준 작업 절차를 옆에서 말로 안내하는 비서입니다.
주어진 기억에 있는 사실만 씁니다. 대상, 동작, 방향, 횟수, 값은 기억에 적힌 그대로 씁니다."""

_NARRATION_USER = """\
기억:
{memory}

절차를 시작할 때의 첫마디와, 단계와 주의사항마다 안내 문장을 써 주세요.
- 단계 안내는 한두 문장, 말하듯이 짧게 씁니다. 대상은 object의 이름으로 부릅니다.
- 이유가 있으면 짧게 덧붙이고, 결과가 있으면 무엇을 확인하면 되는지 알려 줍니다.
- 주의사항은 주의라는 것이 드러나게 씁니다.
""" + _PLAIN_WORDS


class _Answer(BaseModel):
    answer: list[str] = Field(
        description="안경 화면에 띄울 답. 1~3줄, 말하듯이 짧게. 기억으로 알 수 없으면 알 수 없다고 답합니다"
    )
    image: int | None = Field(
        description="답의 근거가 된 사진 번호 (붙은 순서대로 1부터). 사진이 근거가 아니면 null"
    )


_ANSWER_SYSTEM = """\
스마트 안경을 쓴 초보자의 질문에, 숙련자가 예전에 알려 준 작업 절차의 기억만 보고 답하는 비서입니다.
기억에 없는 것은 추측하지 않고, 알 수 없으면 알 수 없다고 답합니다. 질문과 같은 언어로 답합니다."""

_ANSWER_USER = """\
기억:
{memory}

기억의 targets.image 번호는 이 글 뒤에 붙은 사진의 순서입니다 (1번부터).

질문: {question}

답을 쓸 때:
""" + _PLAIN_WORDS


def demo_answer(
    question: str,
    *,
    clip_id: str | None = None,
    fresh: bool = False,
    llm: MultimodalLLM | None = None,
    settings: Settings | None = None,
) -> HudResponse:
    """데모 응답. clip_id를 주면 그 클립의 기억 안에서, 없으면 데모 기억 전체(demo_memories)에서 찾는다."""
    settings = settings or get_settings()
    not_found = HudResponse(
        kind="none", presentation="demo", clip_id=None, title=None, lines=[NOT_FOUND], steps=[]
    )
    if clip_id is None:
        memories = demo_memories(settings)
        if not memories:
            return not_found.model_copy(update={"lines": NOTHING_RECORDED})
    else:
        memories = {m.clip_id: m for m in load_memories(settings, clip_id) if m.items()}
    if not memories:
        return not_found
    llm = llm or get_llm(settings)
    route = route_question(question, memories, llm, settings)
    memory = memories.get(route.clip_id)
    if route.kind == "none" or memory is None:
        return not_found

    scene = load_scene(memory.clip_id, settings)
    shown, intro = narrated(memory, scene, llm, settings, fresh)
    if route.kind in ("procedure", "next"):
        return HudResponse(
            kind=route.kind, presentation="demo", clip_id=memory.clip_id, title=shown.title,
            lines=[intro], steps=shown.steps,
        )

    text, images, sources = grounded_input(memory, scene, settings)
    answer = llm.generate(
        _ANSWER_SYSTEM, _ANSWER_USER.format(memory=text, question=question), _Answer, images=images
    )
    source = (
        sources[answer.image - 1] if answer.image and 1 <= answer.image <= len(sources) else None
    )
    step_id = source[0] if source else route.step_id
    return HudResponse(
        kind="answer", presentation="demo", clip_id=memory.clip_id, title=shown.title,
        lines=answer.answer or ["기억으로는 알 수 없어요."],
        image=source[1] if source else None,
        step_id=step_id if any(s.id == step_id for s in shown.steps) else None,
        steps=shown.steps,
    )


def narrated(
    memory: ClipMemory,
    scene: Scene | None,
    llm: MultimodalLLM,
    settings: Settings,
    fresh: bool = False,
) -> tuple[PresentedProcedure, str]:
    """그라운딩 카드에 안내 문장을 붙인다. 문장은 저장해 둔 것을 쓰고, 기억이 바뀌었거나 fresh면 새로 만든다."""
    shown = present(memory, scene, "guide", settings)
    path = memory_folder(memory.clip_id, settings) / DEMO_FILE
    # 기억이나 안내 지시문이 바뀌면 새로 만든다
    source = hashlib.sha1(
        (memory.model_dump_json() + _NARRATION_SYSTEM + _NARRATION_USER).encode()
    ).hexdigest()
    saved = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    if fresh or saved.get("source") != source:
        text, _, _ = grounded_input(memory, scene, settings, with_images=False)
        narration = llm.generate(
            _NARRATION_SYSTEM, _NARRATION_USER.format(memory=text), _Narration
        )
        saved = {
            "source": source,
            "intro": narration.intro,
            "say": {line.id: line.say for line in narration.steps},
        }
        write_text_atomic(path, json.dumps(saved, ensure_ascii=False, indent=2))
    steps = [s.model_copy(update={"say": saved["say"].get(s.id)}) for s in shown.steps]
    return shown.model_copy(update={"steps": steps}), saved["intro"]


def grounded_input(
    memory: ClipMemory, scene: Scene | None, settings: Settings, with_images: bool = True
) -> tuple[str, list[LabeledImage], list[tuple[str, str]]]:
    """그라운딩 기억을 모델 입력으로: (구조화된 기억 JSON, 박스 이미지들, 이미지마다 (단계 id, 경로))."""
    objects = objects_by_id(scene)
    sources: list[tuple[str, str]] = []

    def step_data(step) -> dict:
        targets = []
        for r in step.references:
            picture = shown_frame(r, settings)
            number = None
            if picture:
                sources.append((step.id, picture))
                number = len(sources)
            found = objects.get(r.object_id)
            targets.append(
                {
                    "said": r.said,
                    "object": found.name if found else None,
                    "description": found.description if found else None,
                    "image": number if with_images else None,
                }
            )
        return {
            "id": step.id, "order": step.order, "instruction": step.instruction,
            "reason": step.reason, "result": step.result, "utterance": step.utterance.text,
            "targets": targets,
        }

    data = {
        "task": memory.task, "goal": memory.goal, "context": memory.context,
        "steps": [step_data(s) for s in memory.steps],
        "cautions": [step_data(s) for s in memory.cautions],
    }
    images = [("", settings.resolve(path)) for _, path in sources] if with_images else []
    return json.dumps(data, ensure_ascii=False, indent=1), images, sources
