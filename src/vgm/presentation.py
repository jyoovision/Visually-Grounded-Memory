"""기억을 RQ1의 세 조건으로 보여 주는 규칙. Represent가 조건 파일을 쓸 때와 Transfer가 답할 때 함께 쓴다.

- text_only: 숙련자가 대상을 가리킨 말과 지시. 영상에서 찾은 물체, 이미지는 쓰지 않는다
- image_only: 단계 번호와 박스 없는 근거 이미지. 문장은 쓰지 않는다
- grounded: 찾은 물체의 짧은 이름과 지시, 박스를 그린 근거 이미지

규칙으로만 만들고 LLM을 쓰지 않는다. 그래서 같은 단계는 언제 보여 줘도 같은 모양이고,
조건끼리의 차이는 기억에서 고른 정보의 차이뿐이다.
"""

from __future__ import annotations

from vgm.config import Settings
from vgm.memory_store import boxed_frame, objects_by_id
from vgm.schemas import (
    PRESENTATIONS,
    ClipMemory,
    Presentation,
    PresentedProcedure,
    Scene,
    SceneObject,
    Step,
    StepView,
)


def present(
    memory: ClipMemory, scene: Scene | None, presentation: Presentation, settings: Settings
) -> PresentedProcedure:
    """절차 전체를 한 조건으로 보여 줄 내용."""
    objects = objects_by_id(scene)
    return PresentedProcedure(
        clip_id=memory.clip_id,
        presentation=presentation,
        title=None if presentation == "image_only" else (memory.task or None),
        steps=[render_step(step, presentation, objects, settings) for step in memory.items()],
    )


def present_all(
    memory: ClipMemory, scene: Scene | None, settings: Settings
) -> dict[Presentation, PresentedProcedure]:
    return {p: present(memory, scene, p, settings) for p in PRESENTATIONS}


def render_step(
    step: Step,
    presentation: Presentation,
    objects: dict[str, SceneObject],
    settings: Settings,
) -> StepView:
    """단계 하나를 보여 주는 방식에 맞춰 화면 내용으로 만든다."""
    label = f"{step.order}." if step.order is not None else "주의:"
    shown = next((r for r in step.references if r.frame), None)
    if presentation == "image_only":
        title = f"{step.order}단계" if step.order is not None else "주의"
        return StepView(
            id=step.id, order=step.order, lines=[title],
            image=shown.frame if shown else None,
        )

    first = step.references[0] if step.references else None
    if presentation == "grounded" and first and first.object_id in objects:
        target = objects[first.object_id].name + ":"
    else:
        # 텍스트만 조건은 화자가 한 말만 쓴다. 문장 사이에 끼지 않게 끝의 문장부호를 뗀다.
        target = first.said.rstrip(".,!?~ ") if first and first.said else ""
    lines = [" ".join(part for part in (label, target, step.instruction) if part)]
    if step.reason:
        lines.append(f"이유: {step.reason}")
    if step.result:
        lines.append(f"결과: {step.result}")

    image = None
    if presentation == "grounded" and shown:
        image = shown.frame
        # 물체의 위치를 받아 둔 것이면, 사각형을 그려 둔 이미지를 보여 준다.
        if shown.box and settings.resolve(boxed_frame(shown.frame)).is_file():
            image = boxed_frame(shown.frame)
    return StepView(id=step.id, order=step.order, lines=lines, image=image)
