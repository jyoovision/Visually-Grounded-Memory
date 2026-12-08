"""기억을 안경에 보여 줄 안내 카드로 바꾼다. LLM을 쓰지 않는다.

guide: 단계마다 물체 이름을 밝힌 글 ("오른쪽 A·0·B 회전 스위치: B쪽으로 돌린다") + 박스를 그린 근거 이미지.
규칙으로만 만들어서, 같은 단계는 언제 보여 줘도 같은 모양이다. 실험의 두 조건(이미지 동시 / 필요할 때)은
이 카드를 언제 보여 주느냐만 다르고(안경 앱), 데모는 이 카드 위에 AI가 쓴 안내 문장을 얹는다(transfer/demo.py).
"""

from __future__ import annotations

from vgm.config import Settings
from vgm.memory_store import boxed_frame, objects_by_id
from vgm.schemas import (
    PRESENTATIONS,
    ClipMemory,
    Presentation,
    PresentedProcedure,
    Reference,
    Scene,
    SceneObject,
    Step,
    StepView,
)


def present(
    memory: ClipMemory, scene: Scene | None, presentation: Presentation, settings: Settings
) -> PresentedProcedure:
    """절차 전체를 안내 카드로."""
    objects = objects_by_id(scene)
    return PresentedProcedure(
        clip_id=memory.clip_id,
        presentation=presentation,
        title=memory.task or None,
        steps=[render_step(step, objects, settings) for step in memory.items()],
    )


def present_all(
    memory: ClipMemory, scene: Scene | None, settings: Settings
) -> dict[Presentation, PresentedProcedure]:
    return {p: present(memory, scene, p, settings) for p in PRESENTATIONS}


def render_step(step: Step, objects: dict[str, SceneObject], settings: Settings) -> StepView:
    """단계 하나를 카드로: "번호. 대상 이름: 지시", 이유, 결과 + 대상마다의 근거 이미지."""
    images = [shown_frame(r, settings) for r in step.references]
    label = f"{step.order}." if step.order is not None else "주의:"
    first = step.references[0] if step.references else None
    if first and first.object_id in objects:
        target = objects[first.object_id].name + ":"
    else:
        # 물체를 찾지 못했으면 숙련자가 한 말 그대로. 문장 사이에 끼지 않게 끝의 문장부호를 뗀다.
        target = first.said.rstrip(".,!?~ ") if first and first.said else ""
    lines = [" ".join(part for part in (label, target, step.instruction) if part)]
    if step.reason:
        lines.append(f"이유: {step.reason}")
    if step.result:
        lines.append(f"결과: {step.result}")
    return StepView(id=step.id, order=step.order, lines=lines, images=images)


def shown_frame(reference: Reference, settings: Settings) -> str | None:
    """박스를 받아 그려 둔 이미지가 있으면 그것을, 없으면 원래의 근거 프레임."""
    if not reference.frame:
        return None
    if reference.box and settings.resolve(boxed_frame(reference.frame)).is_file():
        return boxed_frame(reference.frame)
    return reference.frame
