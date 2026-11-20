"""Transfer: 질문에 맞는 요청을 기억에서 찾아 안경 화면용 응답으로 만든다.

저장된 기억만 검색한다. 원본 영상을 다시 분석하지 않는다.
기기를 연동하면 이 함수가 돌려주는 HudResponse가 안경으로 전송된다.
"""

from __future__ import annotations

import json

from pydantic import BaseModel, Field

from vgm.config import Settings, get_settings
from vgm.memory_store import boxed_frame, load_memories, load_scene
from vgm.providers.llm import MultimodalLLM, get_llm
from vgm.schemas import Condition, HudResponse

NOT_FOUND = "관련된 기억을 찾지 못했습니다."


class _Answer(BaseModel):
    request_id: str | None = Field(
        description="고른 요청의 id. 질문과 관련된 요청이 없으면 null"
    )
    lines: list[str] = Field(
        description="화면에 띄울 짧은 문장들. request_id가 null이면 빈 배열"
    )


_SYSTEM = """\
스마트 안경 화면에 과거 대화에서 나온 요청을 짧게 보여 줍니다.
아래에 주어진 기억만 근거로 답하고, 기억에 없는 내용은 추측해서 더하지 않습니다."""

_USER = """\
기억에 저장된 요청 목록:
{requests}

references는 그 요청이 가리킨 대상입니다. said는 화자가 대상을 가리킨 말 그대로이고, object는 그때의 영상에서 찾은 대상입니다.

질문: {question}

질문에 답이 되는 요청 하나를 고르고, 안경 화면에 띄울 문장을 만들어 주세요.

문장을 만드는 규칙
- 4줄 이하로, 한 줄은 짧게 씁니다. 질문과 같은 언어로 씁니다.
- 어떤 대상에 무엇을 하라고 했는지를 먼저 쓰고, goal이 있으면 이유로 덧붙입니다.
- object가 있으면 대상을 object의 내용으로 밝힙니다.
- object가 없으면 대상을 추측하지 않고 said를 그대로 인용합니다. 그 자리에 없던 사람이 그 말만으로 어느 것인지 알 수 없으면, 어느 것인지는 기록에 없다고 밝힙니다."""


def answer_question(
    question: str,
    condition: Condition = "grounded",
    *,
    clip_id: str | None = None,
    llm: MultimodalLLM | None = None,
    settings: Settings | None = None,
) -> HudResponse:
    """질문에 답이 되는 요청을 찾는다. 없으면 '찾지 못함' 응답을 돌려준다.

    clip_id를 주면 그 클립의 기억 안에서만 찾는다.
    """
    settings = settings or get_settings()
    memories = load_memories(condition, settings, clip_id)
    requests = {r.id: r for memory in memories for r in memory.requests}
    not_found = HudResponse(lines=[NOT_FOUND], request_id=None, evidence_frame=None)
    if not requests:
        return not_found

    listing = []
    for memory in memories:
        # 물체 목록은 grounded 조건에서만 읽는다. audio_only 기억에는 가리키는 물체가 없다.
        scene = load_scene(memory.clip_id, settings) if condition == "grounded" else None
        objects = {obj.id: obj.description for obj in scene.objects} if scene else {}
        for request in memory.requests:
            listing.append(
                {
                    "id": request.id,
                    "context": memory.context,
                    "action": request.action,
                    "goal": request.goal,
                    "utterance": request.utterance.text,
                    "references": [
                        {"said": r.said, "object": objects.get(r.object_id)}
                        for r in request.references
                    ],
                }
            )

    llm = llm or get_llm(settings)
    answer = llm.generate(
        _SYSTEM,
        _USER.format(
            requests=json.dumps(listing, ensure_ascii=False, indent=2),
            question=question,
        ),
        _Answer,
    )

    request = requests.get(answer.request_id)
    if request is None or not answer.lines:
        return not_found
    # 요청이 가리킨 것 중 근거 프레임이 있는 첫 번째를 보여 준다.
    shown = next((r for r in request.references if r.frame), None)
    frame = shown.frame if shown else None
    # 물체의 위치를 받아 둔 것이면, 사각형을 그려 둔 이미지를 보여 준다.
    if shown and shown.box and settings.resolve(boxed_frame(shown.frame)).is_file():
        frame = boxed_frame(shown.frame)
    return HudResponse(lines=answer.lines, request_id=request.id, evidence_frame=frame)
