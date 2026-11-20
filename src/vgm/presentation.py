"""기억을 실험 조건(보여 주는 방식)마다 사람에게 보여 줄 내용으로 바꾼다. LLM을 쓰지 않는다.

- text_only: 단계별 텍스트만. 숙련자가 한 말에서 온 것 ("여기 이거 불이 들어오면 B쪽으로 돌린다")
- image_only: 단계별 근거 이미지만 (박스 없음). 글은 없다
- grounded: text_only와 같은 글 + 박스를 그린 근거 이미지 (RQ1 C)
- grounded_text: 물체 이름을 밝힌 글 + 박스를 그린 근거 이미지 (RQ2)

규칙으로만 만들어서, 같은 단계는 언제 보여 줘도 같은 모양이고 조건끼리의 차이는 기억에서 고른 정보의 차이뿐이다.
viewer_input()은 사람이 보는 내용을 그대로 모델 입력으로 바꾼다. RQ1에서 VLM이 사람 대신 이것을 보고 문제를 푼다.
"""

from __future__ import annotations

from vgm.config import Settings
from vgm.memory_store import boxed_frame, objects_by_id
from vgm.providers.llm import LabeledImage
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
    """절차 전체를 한 방식으로 보여 줄 내용."""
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
    """단계 하나를 보여 주는 방식에 맞춰 카드로 만든다."""
    if presentation == "text_only":
        images = [None for _ in step.references]
    elif presentation == "image_only":
        images = [r.frame for r in step.references]
    else:
        images = [shown_frame(r, settings) for r in step.references]
    if presentation == "image_only":
        return StepView(id=step.id, order=step.order, lines=[], images=images)

    label = f"{step.order}." if step.order is not None else "주의:"
    first = step.references[0] if step.references else None
    if presentation == "grounded_text" and first and first.object_id in objects:
        target = objects[first.object_id].name + ":"
    else:
        # 숙련자가 한 말 그대로. 문장 사이에 끼지 않게 끝의 문장부호를 뗀다.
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


def viewer_input(
    presented: PresentedProcedure, settings: Settings, show: list[str] | None = None
) -> tuple[str, list[LabeledImage]]:
    """사람이 보는 내용을 그대로 모델에게 줄 (글, 이미지)로 바꾼다. show를 주면 그 단계들(예: ["s1", "c1"])만.

    - text_only: 글만
    - image_only: 이미지만. 라벨도 붙이지 않는다 (글이 빈 문자열)
    - grounded, grounded_text: 단계마다 그 단계의 글을 첫 이미지의 라벨로 붙여, 화면에서처럼 글과 이미지가 짝을 이루게 한다
    """
    steps = [s for s in presented.steps if show is None or s.id.rsplit("-", 1)[-1] in show]
    if presented.presentation == "image_only":
        return "", [("", settings.resolve(i)) for s in steps for i in s.images if i]

    text = [f"작업: {presented.title}"] if presented.title else []
    images: list[LabeledImage] = []
    for step in steps:
        pictures = [i for i in step.images if i]
        if not pictures:
            text.extend(step.lines)
            continue
        for k, picture in enumerate(pictures):
            images.append(("\n".join(step.lines) if k == 0 else "", settings.resolve(picture)))
    return "\n".join(text), images
