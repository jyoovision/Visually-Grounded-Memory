"""Represent: 클립 하나를 두 조건의 기억으로 바꿔 저장한다."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any, Callable

from vgm.config import Settings, get_settings
from vgm.memory_store import boxed_frame, grounded_folder, save_memory, save_scene
from vgm.providers.asr import Transcriber, get_transcriber
from vgm.providers.llm import MultimodalLLM, get_llm
from vgm.represent.boxes import Target, draw_box, locate_objects
from vgm.represent.frames import extract_frames, frames_per_reference, pointing_times
from vgm.represent.grounding import Query, ground_references
from vgm.represent.requests import SpokenRequest, extract_requests
from vgm.represent.transcribe import transcribe_clip
from vgm.schemas import (
    Clip,
    ClipMemory,
    Condition,
    Reference,
    Request,
    Scene,
    Transcript,
)

# 단계가 끝날 때마다 (단계 이름, 그 단계의 결과)로 불린다. 서버가 진행 상황을 실시간으로 보여 주는 데 쓴다.
# 단계: transcribed, requests, frames, grounded, located. 모델을 부르지 않은 단계도 빠짐없이 알린다.
# requests, grounded, located에는 그 시점의 grounded 기억 전체("grounded")가 함께 온다.
# requests 뒤의 단계에는 "skipped"가 온다: 그 단계의 모델을 부르지 않았으면 그 까닭, 불렀으면 None.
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
) -> tuple[dict[Condition, ClipMemory], list[str]]:
    """클립에서 두 조건의 기억을 함께 만들어 저장하고, (기억, 대상 찾기에서 모델이 본 것)을 돌려준다.

    - audio_only: 전사만으로 정리한 요청들 (Verify의 비교 기준)
    - grounded: 같은 요청들에, 요청이 가리킨 물체와 근거 프레임, 그 프레임에서 물체의 위치를 연결한 것

    두 조건이 같은 전사와 같은 요청 목록에서 출발하므로, 차이는 시각적 연결뿐이다.
    모델이 본 것은 찾을 대상 순서대로이고, 저장하지 않는다. 결과가 틀렸을 때 원인을 보는 데 쓴다.
    물체의 위치를 받지 못한 것은 그 까닭이 여기에 덧붙는다.

    llm은 요청 정리와 대상 찾기에, box_llm은 물체의 위치를 찾는 데 쓴다.
    progress를 주면 단계가 끝날 때마다 그 결과를 알린다 (Progress 참고).
    """
    report = progress or _silent
    settings = settings or get_settings()
    transcriber = transcriber or get_transcriber(settings)
    llm = llm or get_llm(settings)

    transcript = transcribe_clip(clip, transcriber, settings)
    report("transcribed", {"transcript": transcript.model_dump()})
    context, spoken = extract_requests(transcript, llm)

    audio_only = ClipMemory(
        clip_id=clip.id,
        condition="audio_only",
        context=context,
        requests=[
            Request(
                id=f"{clip.id}-r{number}",
                action=request.action,
                goal=request.goal,
                utterance=request.utterance,
                references=[Reference(said=r.said) for r in request.references],
            )
            for number, request in enumerate(spoken)
        ],
    )
    # 1단계 스냅샷: grounded 기억의 뼈대. 요청과 가리킨 말만 있고, 물체·프레임·위치는 아직 비어 있다.
    report(
        "requests",
        {
            "memory": audio_only.model_dump(),
            "grounded": audio_only.model_copy(update={"condition": "grounded"}).model_dump(),
            # 발화가 없으면 extract_requests는 모델을 부르지 않는다.
            "skipped": None
            if transcript.segments
            else "발화가 없어 요청 정리 모델을 부르지 않았습니다.",
        },
    )

    # 물체 목록과 근거 프레임은 임시 폴더에 만들고, 모두 성공한 뒤에 이전 폴더와 바꾼다.
    # 중간에 LLM 호출이 실패해도 이전 기억과 그 기억이 가리키는 프레임이 그대로 남는다.
    # 기억에 적는 경로는 바꾼 뒤의 폴더(folder) 기준이다.
    folder = grounded_folder(clip.id, settings)
    staging = folder.with_name(folder.name + ".partial")
    shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir(parents=True)
    try:
        grounded, observations = _ground(
            clip, transcript, context, spoken, audio_only,
            llm, box_llm, settings, folder, staging, report,
        )
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise

    # 이전 실행의 물체 목록과 근거 프레임이 남아 섞이지 않게 폴더째 바꾼다.
    shutil.rmtree(folder, ignore_errors=True)
    staging.rename(folder)
    save_memory(audio_only, settings)
    save_memory(grounded, settings)
    return {"grounded": grounded, "audio_only": audio_only}, observations


def _ground(
    clip: Clip,
    transcript: Transcript,
    context: str,
    spoken: list[SpokenRequest],
    audio_only: ClipMemory,
    llm: MultimodalLLM,
    box_llm: MultimodalLLM | None,
    settings: Settings,
    folder: Path,
    staging: Path,
    report: Progress,
) -> tuple[ClipMemory, list[str]]:
    """audio_only 기억의 요청들에 물체, 근거 프레임, 위치를 연결한다.

    파일은 staging에 쓰고, 기억에는 folder 기준 경로를 적는다.
    """

    def staged(frame: str) -> Path:
        """기억에 적힌 경로의 파일이 지금 있는 곳 (임시 폴더 안)."""
        return staging / Path(frame).name

    grounded = audio_only.model_copy(update={"condition": "grounded"})
    observations: list[str] = []
    if not spoken:
        # 찾을 대상이 없으므로 뒤의 단계는 모두 건너뛴다. 건너뛰었다는 것도 알린다.
        reason = "요청이 없어 이 단계를 건너뛰었습니다."
        snapshot = grounded.model_dump()
        report("frames", {"queries": [], "skipped": reason})
        report(
            "grounded",
            {"objects": [], "found": [], "grounded": snapshot, "skipped": reason},
        )
        report(
            "located",
            {"boxes": [], "observations": [], "grounded": snapshot, "skipped": reason},
        )
    else:
        # 요청이 가리킨 것마다, 화자가 그 대상을 부르던 구간의 프레임을 뽑는다.
        count = frames_per_reference(sum(len(r.references) for r in spoken))
        queries = [
            Query(
                said=reference.said,
                utterance=request.utterance.text,
                action=request.action,
                frames=extract_frames(
                    clip,
                    pointing_times(
                        reference.start, reference.end, clip.duration, count
                    ),
                    settings,
                ),
            )
            for request in spoken
            for reference in request.references
        ]
        report(
            "frames",
            {"queries": [query.model_dump() for query in queries], "skipped": None},
        )

        grounding = ground_references(context, transcript, queries, llm, settings)
        save_scene(
            Scene(clip_id=clip.id, objects=grounding.objects), settings, folder=staging
        )
        observations = [found.observation for found in grounding.found]

        # 찾은 결과는 찾을 대상과 같은 순서이므로, 요청의 가리킨 것 순서대로 하나씩 꺼낸다.
        results = iter(grounding.found)
        linked: list[Reference] = []  # 모든 요청의 가리킨 것. observations와 같은 순서
        requests = []
        for number, request in enumerate(audio_only.requests):
            references = []
            for position, reference in enumerate(request.references):
                found = next(results)
                path, time = None, None
                if found.frame:
                    # 근거 프레임은 기억 폴더로 복사해, 클립 폴더의 프레임을 지워도 기억이 온전하게 한다.
                    name = f"r{number}-{position}.jpg"
                    shutil.copyfile(settings.resolve(found.frame.path), staging / name)
                    path, time = settings.relative(folder / name), found.frame.time
                references.append(
                    Reference(
                        said=reference.said,
                        object_id=found.object_id,
                        frame=path,
                        time=time,
                    )
                )
            linked.extend(references)
            requests.append(request.model_copy(update={"references": references}))
        grounded = grounded.model_copy(update={"requests": requests})
        # 2단계 스냅샷: 가리킨 것마다 물체와 근거 프레임이 채워졌고, 위치(box)는 아직 비어 있다.
        report(
            "grounded",
            {
                "objects": [obj.model_dump() for obj in grounding.objects],
                "found": [found.model_dump() for found in grounding.found],
                "grounded": grounded.model_dump(),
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
                "grounded": grounded.model_dump(),
                "skipped": None
                if places
                else "물체와 근거 프레임이 모두 정해진 대상이 없어 위치 찾기 모델을 부르지 않았습니다.",
            },
        )

    return grounded, observations
