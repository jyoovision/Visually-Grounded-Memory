"""Transfer: 질문에 맞는 절차나 단계를 기억에서 찾아 안경 화면용 응답으로 만든다.

저장된 기억만 검색한다. 원본 영상을 다시 분석하지 않는다.
LLM은 질문이 어느 절차(전체) 또는 어느 단계를 묻는지만 고른다. 화면에 띄울 내용은
Represent가 써 둔 조건 파일(memories/<clip_id>/conditions/<presentation>.json)에서 꺼낸다.
그래서 안경 화면에 보이는 것과 RQ1에서 VLM에게 주는 것이 같다.
"""

from __future__ import annotations

import json
from typing import Literal

from pydantic import BaseModel, Field

from vgm.config import Settings, get_settings
from vgm.memory_store import load_condition, load_memories, load_scene, objects_by_id
from vgm.presentation import present
from vgm.providers.llm import MultimodalLLM, get_llm
from vgm.schemas import HudResponse, Presentation, PresentedProcedure, SceneObject, Step

NOT_FOUND = "관련된 기억을 찾지 못했습니다."


class _Route(BaseModel):
    kind: Literal["procedure", "step", "none"] = Field(
        description="procedure: 작업을 어떻게 하는지 전체 절차를 묻는 질문. "
        "step: 특정 단계, 대상, 값, 주의사항을 묻는 질문. none: 관련된 기억이 없음"
    )
    clip_id: str | None = Field(description="고른 절차의 clip_id. none이면 null")
    step_id: str | None = Field(description="kind가 step일 때 고른 단계나 주의사항의 id. 아니면 null")


_SYSTEM = """\
스마트 안경 사용자가 예전에 숙련자에게 배운 작업 절차에 대해 묻습니다.
아래에 주어진 기억 중에서 질문에 답이 되는 것을 고릅니다. 기억에 없는 것은 고르지 않습니다."""

_USER = """\
기억에 저장된 절차들:
{procedures}

steps는 순서대로 하는 단계이고, cautions는 늘 지켜야 하는 주의사항입니다.
targets의 said는 숙련자가 대상을 가리킨 말 그대로이고, object는 그때의 영상에서 찾은 대상입니다.

질문: {question}

질문이 작업 전체를 어떻게 하는지 묻는 것이면 그 절차를(procedure), 특정 단계나 대상, 값, 주의사항을 묻는 것이면 그 단계 하나를(step) 고르세요."""


def answer_question(
    question: str,
    presentation: Presentation = "grounded",
    *,
    clip_id: str | None = None,
    llm: MultimodalLLM | None = None,
    settings: Settings | None = None,
) -> HudResponse:
    """질문에 답이 되는 절차나 단계를 찾아, 보여 주는 방식에 맞는 화면 내용을 돌려준다.

    clip_id를 주면 그 클립의 기억 안에서만 찾는다. 고르는 데는 물체까지 담긴 기억 원본을 쓰고,
    화면 내용은 presentation 조건의 파일에서 꺼낸다.
    """
    settings = settings or get_settings()
    not_found = HudResponse(
        kind="none", presentation=presentation, clip_id=None, title=None,
        lines=[NOT_FOUND], steps=[],
    )
    memories = {m.clip_id: m for m in load_memories(settings, clip_id) if m.items()}
    if not memories:
        return not_found

    listing = []
    for memory in memories.values():
        objects = objects_by_id(load_scene(memory.clip_id, settings))
        listing.append(
            {
                "clip_id": memory.clip_id,
                "task": memory.task,
                "goal": memory.goal,
                "context": memory.context,
                "steps": [_brief(step, objects) for step in memory.steps],
                "cautions": [_brief(step, objects) for step in memory.cautions],
            }
        )

    llm = llm or get_llm(settings)
    route = llm.generate(
        _SYSTEM,
        _USER.format(
            procedures=json.dumps(listing, ensure_ascii=False, indent=2),
            question=question,
        ),
        _Route,
    )

    if route.kind == "step":
        owner = next(
            (m for m in memories.values() if any(s.id == route.step_id for s in m.items())),
            None,
        )
        if owner is None:
            return not_found
        shown = _presented(owner.clip_id, presentation, settings)
        view = next((s for s in shown.steps if s.id == route.step_id), None)
        if view is None:
            return not_found
        return HudResponse(
            kind="step", presentation=presentation, clip_id=owner.clip_id,
            title=shown.title, lines=view.lines, steps=[view],
        )
    if route.kind == "procedure" and route.clip_id in memories:
        shown = _presented(route.clip_id, presentation, settings)
        return HudResponse(
            kind="procedure", presentation=presentation, clip_id=route.clip_id,
            title=shown.title, lines=[shown.title] if shown.title else [], steps=shown.steps,
        )
    return not_found


def _presented(clip_id: str, presentation: Presentation, settings: Settings) -> PresentedProcedure:
    """조건 파일을 읽는다. 조건 파일이 없는 기억이면 같은 규칙으로 그 자리에서 만든다."""
    saved = load_condition(clip_id, presentation, settings)
    if saved:
        return saved
    memory = load_memories(settings, clip_id)[0]
    return present(memory, load_scene(clip_id, settings), presentation, settings)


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
                "said": r.said,
                "object": (
                    f"{objects[r.object_id].name} ({objects[r.object_id].description})"
                    if r.object_id in objects
                    else None
                ),
            }
            for r in step.references
        ],
    }
