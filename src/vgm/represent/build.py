"""Represent: 클립 하나를 절차 기억으로 바꿔 저장한다 (memories/<clip_id>/)."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any, Callable

from vgm.config import Settings, get_settings
from vgm.memory_store import (
    FRAMES,
    boxed_frame,
    memory_folder,
    save_condition,
    save_memory,
)
from vgm.presentation import present_all
from vgm.providers.asr import Transcriber, get_transcriber
from vgm.providers.llm import MultimodalLLM, get_llm
from vgm.represent.boxes import Target, draw_box, locate_objects
from vgm.represent.frames import extract_frames, frames_per_reference, pointing_times
from vgm.represent.grounding import Query, ground_references
from vgm.represent.steps import SpokenProcedure, extract_steps
from vgm.represent.transcribe import transcribe_clip
from vgm.schemas import (
    Clip,
    ClipMemory,
    Reference,
    Scene,
    Step,
    Transcript,
)

# 단계가 끝날 때마다 (단계 이름, 그 단계의 결과)로 불린다. 서버가 진행 상황을 실시간으로 보여 주는 데 쓴다.
# 단계: transcribed, steps, frames, grounded, located. 모델을 부르지 않은 단계도 빠짐없이 알린다.
# steps, grounded, located에는 그 시점의 기억 전체("memory")가 함께 온다.
# steps 뒤의 단계에는 "skipped"가 온다: 그 단계의 모델을 부르지 않았으면 그 까닭, 불렀으면 None.
Progress = Callable[[str, dict[str, Any]], None]


def _silent(step: str, data: dict[str, Any]) -> None:
    pass


def build_memories(
    clip: Clip,
    *,
    transcriber: Transcriber | None = None,
    llm: MultimodalLLM | None = None,
    box_llm: MultimodalLLM | None = None,
    settings: Settings | None = None,
    progress: Progress | None = None,
) -> tuple[ClipMemory, list[str]]:
    """클립에서 절차 기억을 만들어 저장하고, (기억, 대상 찾기에서 모델이 본 것)을 돌려준다.

    전사로 단계를 정리한 뒤, 단계가 가리킨 것마다 물체와 근거 프레임, 그 프레임에서 물체의 위치를 연결한다.
    저장한 뒤 RQ1의 세 조건(text_only, image_only, grounded)으로 보여 줄 내용도 conditions/에 쓴다.
    모델이 본 것은 찾을 대상 순서대로이고, 저장하지 않는다. 결과가 틀렸을 때 원인을 보는 데 쓴다.
    물체의 위치를 받지 못한 것은 그 까닭이 여기에 덧붙는다.

    llm은 단계 정리와 대상 찾기에, box_llm은 물체의 위치를 찾는 데 쓴다.
    progress를 주면 단계가 끝날 때마다 그 결과를 알린다 (Progress 참고).
    """
    report = progress or _silent
    settings = settings or get_settings()
    transcriber = transcriber or get_transcriber(settings)
    llm = llm or get_llm(settings)

    transcript = transcribe_clip(clip, transcriber, settings)
    report("transcribed", {"transcript": transcript.model_dump()})
    spoken = extract_steps(transcript, llm)
    skeleton = _skeleton(clip, spoken)

    # 1단계 스냅샷: 기억의 뼈대. 단계와 가리킨 말만 있고, 물체·프레임·위치는 아직 비어 있다.
    report(
        "steps",
        {
            "memory": skeleton.model_dump(),
            # 발화가 없으면 extract_steps는 모델을 부르지 않는다.
            "skipped": None
            if transcript.segments
            else "발화가 없어 단계 정리 모델을 부르지 않았습니다.",
        },
    )

    # 물체 목록과 근거 프레임은 임시 폴더에 만들고, 모두 성공한 뒤에 이전 폴더와 바꾼다.
    # 중간에 LLM 호출이 실패해도 이전 기억과 그 기억이 가리키는 프레임이 그대로 남는다.
    # 기억에 적는 경로는 바꾼 뒤의 폴더(folder) 기준이다.
    folder = memory_folder(clip.id, settings)
    staging = folder.with_name(folder.name + ".partial")
    shutil.rmtree(staging, ignore_errors=True)
    (staging / FRAMES).mkdir(parents=True)
    try:
        memory, scene, observations = _ground(
            clip, transcript, spoken, skeleton,
            llm, box_llm, settings, folder, staging, report,
        )
        save_memory(memory, scene, settings, folder=staging)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise

    # 이전 실행의 물체 목록과 근거 프레임이 남아 섞이지 않게 폴더째 바꾼다.
    shutil.rmtree(folder, ignore_errors=True)
    staging.rename(folder)
    # 조건별로 보여 줄 내용은 바꾼 뒤의 폴더에서 만든다 (박스 이미지가 있는지 보고 고른다).
    for presented in present_all(memory, scene, settings).values():
        save_condition(presented, settings)
    return memory, observations


def _skeleton(clip: Clip, spoken: SpokenProcedure) -> ClipMemory:
    """전사만으로 정리한 기억의 뼈대. 단계는 말한 순서대로 번호를 매기고, 주의사항은 번호 없이 따로 둔다."""
    steps: list[Step] = []
    cautions: list[Step] = []
    for item in spoken.items:
        bucket = cautions if item.caution else steps
        prefix = "c" if item.caution else "s"
        number = len(bucket) + 1
        bucket.append(
            Step(
                id=f"{clip.id}-{prefix}{number}",
                order=None if item.caution else number,
                instruction=item.instruction,
                reason=item.reason,
                result=item.result,
                utterance=item.utterance,
                references=[Reference(said=r.said) for r in item.references],
            )
        )
    return ClipMemory(
        clip_id=clip.id,
        task=spoken.task,
        goal=spoken.goal,
        context=spoken.context,
        steps=steps,
        cautions=cautions,
    )


def _spoken_in_memory_order(spoken: SpokenProcedure):
    """기억의 items() 순서(단계 다음 주의사항)로 전사에서 정리한 항목을 늘어놓는다."""
    return [i for i in spoken.items if not i.caution] + [i for i in spoken.items if i.caution]


def _ground(
    clip: Clip,
    transcript: Transcript,
    spoken: SpokenProcedure,
    skeleton: ClipMemory,
    llm: MultimodalLLM,
    box_llm: MultimodalLLM | None,
    settings: Settings,
    folder: Path,
    staging: Path,
    report: Progress,
) -> tuple[ClipMemory, Scene, list[str]]:
    """뼈대 기억의 단계들에 물체, 근거 프레임, 위치를 연결한다.

    파일은 staging에 쓰고, 기억에는 folder 기준 경로를 적는다.
    """

    def staged(frame: str) -> Path:
        """기억에 적힌 경로의 파일이 지금 있는 곳 (임시 폴더 안)."""
        return staging / FRAMES / Path(frame).name

    memory = skeleton.model_copy()
    no_objects = Scene(clip_id=clip.id, objects=[])
    observations: list[str] = []
    items = _spoken_in_memory_order(spoken)
    if not items:
        # 찾을 대상이 없으므로 뒤의 단계는 모두 건너뛴다. 건너뛰었다는 것도 알린다.
        reason = "단계가 없어 이 과정을 건너뛰었습니다."
        snapshot = memory.model_dump()
        report("frames", {"queries": [], "skipped": reason})
        report(
            "grounded",
            {"objects": [], "found": [], "memory": snapshot, "skipped": reason},
        )
        report(
            "located",
            {"boxes": [], "observations": [], "memory": snapshot, "skipped": reason},
        )
        return memory, no_objects, observations

    # 단계가 가리킨 것마다, 화자가 그 대상을 부르던 구간의 프레임을 뽑는다.
    # 이전 실행의 후보 프레임은 지운다. 쓰지 않는 시각의 프레임이 쌓이지 않게 하려는 것이다
    # (기억이 쓰는 근거 프레임은 기억 폴더에 따로 복사해 두었으므로 지워도 된다).
    shutil.rmtree(settings.clips_dir / clip.id / "frames", ignore_errors=True)
    count = frames_per_reference(sum(len(i.references) for i in items))
    queries = [
        Query(
            said=reference.said,
            utterance=item.utterance.text,
            instruction=item.instruction,
            frames=extract_frames(
                clip,
                pointing_times(reference.start, reference.end, clip.duration, count),
                settings,
            ),
        )
        for item in items
        for reference in item.references
    ]
    report(
        "frames",
        {"queries": [query.model_dump() for query in queries], "skipped": None},
    )

    context = spoken.context or spoken.task
    grounding = ground_references(context, transcript, queries, llm, settings)
    scene = Scene(clip_id=clip.id, objects=grounding.objects)
    observations = [found.observation for found in grounding.found]

    # 찾은 결과는 찾을 대상과 같은 순서이므로, 단계의 가리킨 것 순서대로 하나씩 꺼낸다.
    results = iter(grounding.found)
    linked: list[Reference] = []  # 모든 단계의 가리킨 것. observations와 같은 순서

    def link(step: Step) -> Step:
        references = []
        short = step.id.rsplit("-", 1)[-1]  # s1, c1
        for position, reference in enumerate(step.references):
            found = next(results)
            path, time = None, None
            if found.frame:
                # 근거 프레임은 기억 폴더로 복사해, 클립 폴더의 프레임을 지워도 기억이 온전하게 한다.
                name = f"{short}-{position}.jpg"
                shutil.copyfile(settings.resolve(found.frame.path), staging / FRAMES / name)
                path, time = settings.relative(folder / FRAMES / name), found.frame.time
            references.append(
                Reference(
                    said=reference.said, object_id=found.object_id, frame=path, time=time
                )
            )
        linked.extend(references)
        return step.model_copy(update={"references": references})

    steps = [link(step) for step in skeleton.steps]
    cautions = [link(step) for step in skeleton.cautions]
    memory = memory.model_copy(update={"steps": steps, "cautions": cautions})
    # 2단계 스냅샷: 가리킨 것마다 물체와 근거 프레임이 채워졌고, 위치(box)는 아직 비어 있다.
    report(
        "grounded",
        {
            "objects": [obj.model_dump() for obj in grounding.objects],
            "found": [found.model_dump() for found in grounding.found],
            "memory": memory.model_dump(),
            # 뽑힌 프레임이 하나도 없으면 ground_references는 모델을 부르지 않는다.
            "skipped": None
            if any(query.frames for query in queries)
            else "뽑힌 프레임이 없어 대상 찾기 모델을 부르지 않았습니다.",
        },
    )

    # 물체와 근거 프레임이 모두 정해진 것만, 그 프레임에서 물체의 위치를 찾는다.
    # linked의 항목은 grounded 기억에 들어간 바로 그 객체라, 여기서 채우면 기억에 반영된다.
    descriptions = {obj.id: obj.description for obj in grounding.objects}
    places = [i for i, r in enumerate(linked) if r.object_id and r.frame]
    if places:
        targets = [
            Target(
                description=descriptions[linked[i].object_id],
                said=linked[i].said,
                frame=settings.relative(staged(linked[i].frame)),
            )
            for i in places
        ]
        box_llm = box_llm or get_llm(settings, settings.box_model)
        for i, located in zip(places, locate_objects(targets, box_llm, settings)):
            reference = linked[i]
            if located.box:
                reference.box = located.box
                draw_box(
                    staged(reference.frame),
                    located.box,
                    staged(boxed_frame(reference.frame)),
                )
            else:
                observations[i] += f" [위치를 받지 못함: {located.problem}]"
    # 찾을 대상 순서대로의 위치. 위치를 묻지 않았거나 받지 못한 것은 None이다.
    report(
        "located",
        {
            "boxes": [r.box.model_dump() if r.box else None for r in linked],
            "observations": observations,
            # 3단계 스냅샷: 위치까지 채워진, 저장될 grounded 기억
            "memory": memory.model_dump(),
            "skipped": None
            if places
            else "물체와 근거 프레임이 모두 정해진 대상이 없어 위치 찾기 모델을 부르지 않았습니다.",
        },
    )
    return memory, scene, observations
