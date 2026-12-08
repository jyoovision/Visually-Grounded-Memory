"""Transfer (실험): 질문을 받아 단계별 안내를 보여 주거나, 질문이 가리킨 단계와 대상을 보여 준다.

실험에서 AI는 고르기만 한다. 사람에게 보이는 내용은 그 조건의 파일(conditions/<방식>.json)에 있는 것 그대로다.
- "어떻게 하면 돼?" → 단계별 안내 (단계 카드 전체)
- "불은 어디 있는 불이야?" → 그 단계의 카드와, 질문이 가리킨 대상(램프)의 이미지
그래서 조건끼리의 차이는 보여 주는 정보의 차이뿐이다. 자연스러운 답을 AI가 쓰는 것은 데모(demo.py)에서만 한다.

고르기는 어느 절차, 어느 단계, 어느 대상인지만 정하고 화면 내용에는 들어가지 않는다.
그래서 조건과 상관없이 물체까지 담긴 기억 원본으로 고른다.
"""

from __future__ import annotations

import json
from typing import Literal

from pydantic import BaseModel, Field

from vgm.capture import load_clip
from vgm.config import Settings, get_settings
from vgm.memory_store import load_condition, load_memories, load_scene, objects_by_id
from vgm.presentation import present
from vgm.providers.llm import MultimodalLLM, get_llm
from vgm.schemas import ClipMemory, HudResponse, Presentation, PresentedProcedure, SceneObject, Step

NOT_FOUND = "관련된 기억을 찾지 못했습니다."


class Route(BaseModel):
    kind: Literal["procedure", "question", "next", "none"] = Field(
        description="procedure: 작업을 어떻게 하는지, 절차나 순서 전체를 묻는 질문. "
        "question: 특정 단계, 대상, 값, 이유, 결과, 주의사항처럼 무언가를 콕 집어 묻는 질문. "
        "next: 다음 단계로 넘어가자는 말 ('다음', '했어', '그다음은?'). "
        "none: 관련된 기억이 없음"
    )
    clip_id: str | None = Field(description="질문이 가리키는 절차의 clip_id. 알 수 없으면 null")
    step_id: str | None = Field(
        description="question일 때 질문이 가리키는 단계나 주의사항의 id. 아니면 null"
    )
    target: int | None = Field(
        description="question일 때 그 단계의 targets 중 질문이 가리키는 것의 번호 (1부터). 모르면 null"
    )


_SYSTEM = """\
스마트 안경 사용자가 예전에 숙련자에게 배운 작업 절차에 대해 묻습니다.
아래에 주어진 기억 중에서 질문이 어느 절차, 어느 단계, 어느 대상에 대한 것인지와 질문의 종류를 고릅니다.
비슷한 작업의 절차가 여러 개이고 질문으로 가릴 수 없으면, recorded(기록한 시각)가 가장 늦은 것을 고릅니다."""

_USER = """\
기억에 저장된 절차들:
{procedures}

targets는 그 단계에서 숙련자가 가리킨 것들이고, number가 대상 번호입니다.
said는 숙련자가 한 말 그대로이고, object는 그때의 영상에서 찾은 대상입니다.

질문: {question}"""


def route_question(
    question: str,
    memories: dict[str, ClipMemory],
    llm: MultimodalLLM,
    settings: Settings,
) -> Route:
    """질문이 무엇을 묻는지 고른다 (LLM 1회). 실험과 데모가 함께 쓴다."""
    listing = []
    for memory in memories.values():
        objects = objects_by_id(load_scene(memory.clip_id, settings))
        listing.append(
            {
                "clip_id": memory.clip_id,
                "recorded": recorded_at(memory.clip_id, settings),
                "task": memory.task,
                "goal": memory.goal,
                "context": memory.context,
                "steps": [_brief(step, objects) for step in memory.steps],
                "cautions": [_brief(step, objects) for step in memory.cautions],
            }
        )
    return llm.generate(
        _SYSTEM,
        _USER.format(
            procedures=json.dumps(listing, ensure_ascii=False, indent=2), question=question
        ),
        Route,
    )


def recorded_at(clip_id: str, settings: Settings) -> str:
    """클립을 등록한 시각 (ISO 문자열, 비교할 수 있다). 클립 정보가 없으면 빈 문자열."""
    try:
        return load_clip(clip_id, settings).created_at
    except (FileNotFoundError, ValueError):
        return ""


def answer_question(
    question: str,
    presentation: Presentation = "guide",
    *,
    clip_id: str | None = None,
    llm: MultimodalLLM | None = None,
    settings: Settings | None = None,
) -> HudResponse:
    """실험 화면의 응답. clip_id를 주면 그 클립의 기억 안에서만 찾는다."""
    settings = settings or get_settings()
    not_found = HudResponse(
        kind="none", presentation=presentation, clip_id=None, title=None,
        lines=[NOT_FOUND], steps=[],
    )
    memories = {m.clip_id: m for m in load_memories(settings, clip_id) if m.items()}
    if not memories:
        return not_found
    route = route_question(question, memories, llm or get_llm(settings), settings)
    memory = memories.get(route.clip_id)
    if route.kind == "none" or memory is None:
        return not_found

    shown = presented(memory, presentation, settings)
    if route.kind in ("procedure", "next"):
        return HudResponse(
            kind=route.kind, presentation=presentation, clip_id=memory.clip_id,
            title=shown.title, lines=[shown.title] if shown.title else [], steps=shown.steps,
        )
    view = next((s for s in shown.steps if s.id == route.step_id), None)
    if view is None:
        return not_found
    # 질문이 가리킨 대상의 이미지. 대상을 모르거나 그 대상의 이미지가 없으면 단계의 대표 이미지.
    picked = (
        view.images[route.target - 1]
        if route.target and 1 <= route.target <= len(view.images)
        else None
    )
    return HudResponse(
        kind="answer", presentation=presentation, clip_id=memory.clip_id, title=shown.title,
        lines=view.lines, image=picked or view.image, step_id=view.id, steps=shown.steps,
    )


def presented(memory: ClipMemory, presentation: Presentation, settings: Settings) -> PresentedProcedure:
    """그 조건의 파일. 없으면 같은 규칙으로 그 자리에서 만든다."""
    return load_condition(memory.clip_id, presentation, settings) or present(
        memory, load_scene(memory.clip_id, settings), presentation, settings
    )


def _brief(step: Step, objects: dict[str, SceneObject]) -> dict:
    return {
        "id": step.id,
        "order": step.order,
        "instruction": step.instruction,
        "reason": step.reason,
        "result": step.result,
        "utterance": step.utterance.text,
        "targets": [
            {
                "number": number,
                "said": r.said,
                "object": (
                    f"{objects[r.object_id].name} ({objects[r.object_id].description})"
                    if r.object_id in objects
                    else None
                ),
            }
            for number, r in enumerate(step.references, 1)
        ],
    }
