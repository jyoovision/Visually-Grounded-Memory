"""Capture -> Represent -> Transfer -> Verify를 가짜 ASR·LLM으로 한 바퀴 돌린다.

영상 처리(ffmpeg)는 실제로 실행하고, 모델 응답만 미리 정해 둔 값으로 대신한다.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from vgm.capture import load_clip, register_clip
from vgm.config import Settings
from vgm.ffmpeg import run_tool
from vgm.memory_store import grounded_folder, load_memories, load_scene
from vgm.represent import build_memories
from vgm.represent.boxes import Target, locate_objects
from vgm.represent.frames import frames_per_reference, pointing_times
from vgm.represent.grounding import Found, Query, ground_references
from vgm.represent.requests import extract_requests
from vgm.schemas import Box, Frame, Reference, Segment, Transcript, Word
from vgm.transfer import answer_question
from vgm.transfer.answer import NOT_FOUND
from vgm.verify import evaluate, format_report

needs_ffmpeg = pytest.mark.skipif(
    shutil.which("ffmpeg") is None, reason="ffmpeg가 필요합니다 (conda activate vgm)"
)


# 한 발화 안에 요청이 둘 있고, 첫 요청은 가리킨 것이 둘(옮길 것, 옮길 곳)인 전사.
TRANSCRIPT = Transcript(
    asr_model="fake-asr",
    language="ko",
    segments=[
        Segment(
            index=0,
            start=0.2,
            end=2.9,
            text="이거 저기로 옮기고 저건 닦아 주세요.",
            words=[
                Word(start=0.2, end=0.4, text="이거"),
                Word(start=0.6, end=1.0, text="저기로"),
                Word(start=1.0, end=1.4, text="옮기고"),
                Word(start=2.3, end=2.5, text="저건"),
                Word(start=2.5, end=2.7, text="닦아"),
                Word(start=2.7, end=2.9, text="주세요."),
            ],
        )
    ],
)


class FakeTranscriber:
    name = TRANSCRIPT.asr_model

    def transcribe(self, audio_path: Path) -> Transcript:
        assert audio_path.exists()
        return TRANSCRIPT


class FakeLLM:
    """정해 둔 응답을 호출 순서대로 돌려주고, 받은 입력을 기록한다.

    실제 제공자처럼 응답을 스키마로 검증해서 돌려준다.
    """

    def __init__(self, answers: list[dict]) -> None:
        self.answers = list(answers)
        self.calls: list[tuple[str, str, list]] = []

    def generate(self, system: str, user: str, schema, images=()):
        self.calls.append((system, user, list(images)))
        return schema.model_validate(self.answers.pop(0))


class FakeBoxLLM:
    """물체의 설명마다 정해 둔 사각형을 돌려준다.

    위치 찾기는 호출을 동시에 보내므로, 호출 순서가 아니라 프롬프트에 든 설명으로 답을 고른다.
    값이 오류이면 그 호출은 실패한다.
    """

    def __init__(self, boxes: dict[str, dict | None | Exception]) -> None:
        self.boxes = boxes
        self.calls: list[tuple[str, str, list]] = []

    def generate(self, system: str, user: str, schema, images=()):
        self.calls.append((system, user, list(images)))
        (box,) = [
            box
            for description, box in self.boxes.items()
            if f"물체: {description}\n" in user
        ]
        if isinstance(box, Exception):
            raise box
        return schema.model_validate({"box": box})


def span(first: int, last: int) -> dict:
    return {"first_word": first, "last_word": last}


EXTRACTED = {
    "context": "책상 정리",
    "requests": [
        {
            "segments": [0],
            "references": [span(0, 0), span(1, 1)],
            "action": "옮긴다",
            "goal": None,
        },
        {
            "segments": [0],
            "references": [span(3, 3)],
            "action": "닦는다",
            "goal": None,
        },
    ],
}
# 찾을 대상은 "이거", "저기로", "저건" 순서로 셋이고, 대상마다 프레임이 3장이다 (1~3, 4~6, 7~9).
GROUNDED = {
    "targets": [
        {
            "number": 1,
            "observation": "손끝이 왼쪽 컵에 닿아 있다.",
            "object": {"id": "cup", "description": "왼쪽 컵"},
            "evidence_frame": 2,
        },
        {
            "number": 2,
            "observation": "손이 선반 쪽으로 옮겨갔다.",
            "object": {"id": "shelf", "description": "오른쪽 선반"},
            "evidence_frame": 4,
        },
        {
            "number": 3,
            "observation": "손끝이 파란 접시에 닿아 있다.",
            "object": {"id": "plate", "description": "파란 접시"},
            "evidence_frame": 9,
        },
    ],
}
# 좌표는 0~1000이다. 선반은 모델이 사진에서 찾지 못한 경우다.
BOXES = {
    "왼쪽 컵": {"left": 100, "top": 200, "right": 300, "bottom": 600},
    "오른쪽 선반": None,
    "파란 접시": {"left": 500, "top": 250, "right": 1000, "bottom": 750},
}


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        data_dir=tmp_path / "data",
        llm_api_key=None,
        llm_base_url=None,
        llm_model=None,
        asr_model="fake",
        asr_language=None,
    )


@pytest.fixture
def video(tmp_path: Path) -> Path:
    """소리가 있는 3초짜리 테스트 영상."""
    path = tmp_path / "sample clip.mp4"
    run_tool(
        "ffmpeg",
        [
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc=duration=3:size=320x240:rate=10",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=3",
            "-pix_fmt",
            "yuv420p",
            "-shortest",
            str(path),
        ],
    )
    return path


def test_pointing_times_divide_the_span_evenly():
    assert pointing_times(start=2.0, end=2.4, duration=10.0) == [2.1, 2.2, 2.3]
    assert pointing_times(start=2.0, end=2.4, duration=10.0, count=1) == [2.2]


def test_pointing_times_stay_inside_clip():
    assert pointing_times(start=0.0, end=0.04, duration=3.0) == [0.01, 0.02, 0.03]
    # 클립 끝에서는 겹치는 시각이 합쳐져 3장보다 적어진다.
    assert pointing_times(start=2.9, end=3.0, duration=3.0) == [2.9]


def test_many_references_get_one_frame_each():
    assert frames_per_reference(1) == frames_per_reference(10) == 3
    assert frames_per_reference(11) == 1


def test_extract_requests_takes_utterance_and_references_from_transcript():
    llm = FakeLLM([EXTRACTED])
    context, (move, wipe) = extract_requests(TRANSCRIPT, llm)

    assert context == "책상 정리"
    assert "3:저건" in llm.calls[0][1]  # 단어 번호가 프롬프트에 들어간다
    # 발화 원문과 대상을 가리킨 말은 모델이 적은 글이 아니라 전사에서 온다.
    assert move.utterance.text == "이거 저기로 옮기고 저건 닦아 주세요."
    assert (move.utterance.start, move.utterance.end) == (0.2, 2.9)
    # 가리킨 것이 둘인 요청은 둘을 순서대로 갖고, 각각 그 말을 하던 구간을 갖는다.
    assert [(r.said, r.start, r.end) for r in move.references] == [
        ("이거", 0.2, 0.4),
        ("저기로", 0.6, 1.0),
    ]
    assert [(r.said, r.start, r.end) for r in wipe.references] == [("저건", 2.3, 2.5)]


def test_extract_requests_samples_where_the_target_is_named():
    answer = {
        "context": "책상 정리",
        "requests": [
            {
                "segments": [0],
                "references": [span(0, 1)],
                "action": "옮긴다",
                "goal": "자리가 좁아서",
            }
        ],
    }
    _, (move,) = extract_requests(TRANSCRIPT, FakeLLM([answer]))

    # 가리킨 말이 여러 단어면 말은 전부 적고, 프레임을 뽑을 구간은 마지막 단어의 구간이다.
    (reference,) = move.references
    assert (reference.said, reference.start, reference.end) == ("이거 저기로", 0.6, 1.0)
    assert move.goal == "자리가 좁아서"


def test_extract_requests_drops_what_is_not_in_the_transcript():
    answer = {
        "context": "책상 정리",
        "requests": [
            # 없는 발화 번호와 없는 단어 번호
            {
                "segments": [7],
                "references": [span(4, 9)],
                "action": "버린다",
                "goal": None,
            },
            # 가리킨 말이 없는 요청
            {"segments": [0], "references": [], "action": "정리한다", "goal": None},
        ],
    }
    _, (toss, tidy) = extract_requests(TRANSCRIPT, FakeLLM([answer]))

    # 둘 다 가리킨 말 없이 발화 구간 전체에서 프레임을 뽑게 된다.
    for request in (toss, tidy):
        assert request.utterance.text == "이거 저기로 옮기고 저건 닦아 주세요."
        (reference,) = request.references
        assert reference.said is None
        assert (reference.start, reference.end) == (0.2, 2.9)


def test_extract_requests_drops_reference_that_belongs_to_another_request():
    answer = {
        "context": "책상 정리",
        "requests": [
            # 둘째 범위(3)는 다음 요청의 대상을 가리킨 말이다.
            {
                "segments": [0],
                "references": [span(0, 0), span(3, 3)],
                "action": "옮긴다",
                "goal": None,
            },
            {
                "segments": [0],
                "references": [span(3, 3)],
                "action": "닦는다",
                "goal": None,
            },
        ],
    }
    _, (move, wipe) = extract_requests(TRANSCRIPT, FakeLLM([answer]))

    assert [r.said for r in move.references] == ["이거"]
    assert [r.said for r in wipe.references] == ["저건"]


def test_extract_requests_without_speech_does_not_call_llm():
    silent = Transcript(asr_model="fake-asr", language=None, segments=[])
    assert extract_requests(silent, FakeLLM([])) == ("", [])


def queries_with_two_frames_each(saids: list[str | None]) -> list[Query]:
    """대상마다 프레임이 2장인 찾을 대상들. 프레임 번호는 1~2, 3~4, ... 로 이어진다."""
    frames = iter(
        Frame(path=f"clips/x/frames/{i}.jpg", time=i * 0.5)
        for i in range(2 * len(saids))
    )
    return [
        Query(
            said=said,
            utterance="이거 저기로 옮기고 저건 닦아 주세요.",
            action="옮긴다",
            frames=[next(frames), next(frames)],
        )
        for said in saids
    ]


def test_ground_references_accepts_only_the_targets_own_frames(settings):
    queries = queries_with_two_frames_each(["이거", "저건"])
    llm = FakeLLM(
        [
            {
                "targets": [
                    {
                        "number": 1,
                        "observation": "손끝이 컵에 닿아 있다.",
                        "object": {"id": "cup", "description": "왼쪽 컵"},
                        "evidence_frame": 4,
                    },
                    {
                        "number": 2,
                        "observation": "손이 안 보인다.",
                        "object": None,
                        "evidence_frame": 3,
                    },
                    {
                        "number": 5,
                        "observation": "?",
                        "object": {"id": "x", "description": "?"},
                        "evidence_frame": 1,
                    },
                ],
            }
        ]
    )
    grounding = ground_references("책상 정리", TRANSCRIPT, queries, llm, settings)

    # 프레임마다 어느 대상의 것인지가 붙고, 대상 번호와 프레임 번호는 1부터 이어진다.
    labels = [label for label, _ in llm.calls[0][2]]
    assert labels == [
        "대상 1의 프레임 1 (0.00초)",
        "대상 1의 프레임 2 (0.50초)",
        "대상 2의 프레임 3 (1.00초)",
        "대상 2의 프레임 4 (1.50초)",
    ]
    assert grounding.found == [
        # 4번은 다른 대상의 프레임이라 근거 프레임으로 받지 않는다.
        Found(object_id="obj1", frame=None, observation="손끝이 컵에 닿아 있다."),
        # 물체는 못 찾아도 근거 프레임은 남는다.
        Found(
            object_id=None, frame=queries[1].frames[0], observation="손이 안 보인다."
        ),
    ]
    # 없는 대상 번호(5)에 딸려 온 물체는 버린다.
    assert [obj.id for obj in grounding.objects] == ["obj1"]


def test_ground_references_links_same_object_and_renumbers_ids(settings):
    queries = queries_with_two_frames_each(["이거", "저건", "아까 그거"])
    llm = FakeLLM(
        [
            {
                "targets": [
                    {
                        "number": 1,
                        "observation": "손끝이 컵에 닿아 있다.",
                        "object": {"id": "cup", "description": "왼쪽 컵"},
                        "evidence_frame": 1,
                    },
                    {
                        "number": 2,
                        "observation": "손끝이 접시에 닿아 있다.",
                        "object": {"id": "plate", "description": "파란 접시"},
                        "evidence_frame": 3,
                    },
                    {
                        "number": 3,
                        "observation": "다시 컵을 가리킨다.",
                        "object": {"id": "cup", "description": "손잡이 달린 컵"},
                        "evidence_frame": 6,
                    },
                ],
            }
        ]
    )
    grounding = ground_references("책상 정리", TRANSCRIPT, queries, llm, settings)

    # 저장할 id는 모델이 붙인 이름이 아니라 처음 나온 순서이고, 같은 물체는 처음 설명 하나로 남는다.
    assert [(obj.id, obj.description) for obj in grounding.objects] == [
        ("obj1", "왼쪽 컵"),
        ("obj2", "파란 접시"),
    ]
    assert [found.object_id for found in grounding.found] == ["obj1", "obj2", "obj1"]


def test_ground_references_gives_context_for_targets_without_gesture(settings):
    queries = queries_with_two_frames_each([None])
    llm = FakeLLM([{"targets": []}])
    grounding = ground_references("책상 정리", TRANSCRIPT, queries, llm, settings)

    # 손짓이 없어도 찾을 수 있게, 대화의 맥락과 전사 전체, 요청 내용이 프롬프트에 들어간다.
    prompt = llm.calls[0][1]
    assert "어떤 대화인지: 책상 정리" in prompt
    assert "[0.2-2.9] 이거 저기로 옮기고 저건 닦아 주세요." in prompt
    assert "대상 1개를" in prompt
    assert "- 화자가 가리킨 말: (없음)" in prompt and "- 요청 내용: 옮긴다" in prompt
    assert (
        "손짓이 없으면 화자가 한 말의 묘사와 대화의 맥락에 맞는 것을 찾습니다."
        in prompt
    )
    # 모델이 답하지 않은 대상은 찾지 못한 것으로 남는다.
    assert grounding.found == [Found()] and grounding.objects == []


def test_ground_references_without_frames_does_not_call_llm(settings):
    query = Query(
        said="이거", utterance="이거 치워 주세요.", action="치운다", frames=[]
    )
    grounding = ground_references("정리", TRANSCRIPT, [query], FakeLLM([]), settings)
    assert grounding.found == [Found()]


def test_locate_objects_asks_one_object_per_call_and_keeps_order(settings):
    targets = [
        Target(description="파란 접시", said="저건", frame="frames/c.jpg"),
        Target(description="왼쪽 컵", said=None, frame="frames/a.jpg"),
    ]
    llm = FakeBoxLLM(BOXES)
    plate, cup = locate_objects(targets, llm, settings)

    # 결과는 물어본 순서대로이고, 좌표는 이미지 크기에 대한 비율이다.
    assert plate.box == Box(left=0.5, top=0.25, right=1.0, bottom=0.75)
    assert cup.box == Box(left=0.1, top=0.2, right=0.3, bottom=0.6)
    # 호출 하나에 물체 하나와 그 근거 프레임 한 장만 들어간다.
    assert len(llm.calls) == 2
    (_, user, images) = next(call for call in llm.calls if "물체: 파란 접시" in call[1])
    assert '화자가 이 물체를 가리킨 말: "저건"' in user
    assert images == [("사진", settings.resolve("frames/c.jpg"))]
    (_, user, _) = next(call for call in llm.calls if "물체: 왼쪽 컵" in call[1])
    assert "화자가 이 물체를 가리킨 말: (없음)" in user


def test_locate_objects_reports_what_it_could_not_locate(settings):
    boxes = {
        "보이지 않는 것": None,
        "사진 밖": {"left": 900, "top": 0, "right": 1200, "bottom": 100},
        "뒤집힌 것": {"left": 500, "top": 0, "right": 400, "bottom": 100},
        "호출 실패": RuntimeError("LLM 호출에 실패했습니다: timeout"),
        "왼쪽 컵": BOXES["왼쪽 컵"],
    }
    targets = [
        Target(description=description, said=None, frame="frames/a.jpg")
        for description in boxes
    ]
    hidden, outside, flipped, failed, cup = locate_objects(
        targets, FakeBoxLLM(boxes), settings
    )

    # 받지 못한 것은 사각형 없이 까닭만 남고, 다른 물체의 결과에는 영향을 주지 않는다.
    assert hidden.box is None and "찾지 못했습니다" in hidden.problem
    assert outside.box is None and "(900, 0)-(1200, 100)" in outside.problem
    assert flipped.box is None and "넓이가 없습니다" in flipped.problem
    assert failed.box is None and "timeout" in failed.problem
    assert cup.box == Box(left=0.1, top=0.2, right=0.3, bottom=0.6) and not cup.problem


def test_locate_objects_without_targets_does_not_call_llm(settings):
    assert locate_objects([], FakeBoxLLM({}), settings) == []


@needs_ffmpeg
def test_capture_refuses_clip_without_consent(video, settings):
    with pytest.raises(PermissionError):
        register_clip(video, consent=False, settings=settings)
    assert not settings.clips_dir.exists()


@needs_ffmpeg
def test_capture_represent_transfer(video, settings):
    clip = register_clip(video, consent=True, settings=settings)
    assert clip.has_audio and clip.duration == pytest.approx(3.0, abs=0.2)
    assert load_clip(clip.id, settings) == clip

    llm = FakeLLM([EXTRACTED, GROUNDED])
    box_llm = FakeBoxLLM(BOXES)
    memories, observations = build_memories(
        clip,
        transcriber=FakeTranscriber(),
        llm=llm,
        box_llm=box_llm,
        settings=settings,
    )
    spoken, seen = memories["audio_only"], memories["grounded"]

    # 두 조건은 같은 요청들이고, 다른 것은 요청이 가리킨 것에 연결된 물체와 근거 프레임뿐이다.
    assert (spoken.condition, seen.condition) == ("audio_only", "grounded")
    assert spoken.context == seen.context == "책상 정리"
    assert [r.id for r in spoken.requests] == [r.id for r in seen.requests]
    assert [r.id for r in seen.requests] == [f"{clip.id}-r0", f"{clip.id}-r1"]
    assert [r.action for r in seen.requests] == ["옮긴다", "닦는다"]
    assert [r.utterance for r in spoken.requests] == [
        r.utterance for r in seen.requests
    ]

    # 전사만 본 조건은 화자가 한 말만 갖는다.
    spoken_move, spoken_wipe = spoken.requests
    assert spoken_move.references == [Reference(said="이거"), Reference(said="저기로")]
    assert spoken_wipe.references == [Reference(said="저건")]

    # 프레임을 본 조건은 가리킨 것마다 물체와 근거 프레임, 그 프레임에서 물체의 위치를 갖는다.
    # 선반은 위치를 받지 못했으므로 box만 비어 있다.
    folder = "memories/grounded/" + clip.id
    move, wipe = seen.requests
    assert move.references == [
        Reference(
            said="이거",
            object_id="obj1",
            frame=f"{folder}/r0-0.jpg",
            time=0.3,
            box=Box(left=0.1, top=0.2, right=0.3, bottom=0.6),
        ),
        Reference(
            said="저기로", object_id="obj2", frame=f"{folder}/r0-1.jpg", time=0.7
        ),
    ]
    assert wipe.references == [
        Reference(
            said="저건",
            object_id="obj3",
            frame=f"{folder}/r1-0.jpg",
            time=2.45,
            box=Box(left=0.5, top=0.25, right=1.0, bottom=0.75),
        )
    ]
    for reference in move.references + wipe.references:
        assert settings.resolve(reference.frame).is_file()

    # 위치는 물체마다 한 번씩, 기억 폴더로 옮길 근거 프레임 한 장으로 묻는다.
    asked = sorted(images for _, _, images in box_llm.calls)
    assert [[(label, path.name) for label, path in images] for images in asked] == [
        [("사진", f"{name}.jpg")] for name in ("r0-0", "r0-1", "r1-0")
    ]
    # 임시 폴더는 남지 않는다.
    assert not grounded_folder(clip.id, settings).with_name(
        clip.id + ".partial"
    ).exists()
    # 위치를 받은 것만 사각형을 그린 이미지가 근거 프레임 옆에 생긴다.
    pictures = sorted(
        path.name for path in grounded_folder(clip.id, settings).glob("*.jpg")
    )
    assert pictures == [
        "r0-0.box.jpg",
        "r0-0.jpg",
        "r0-1.jpg",
        "r1-0.box.jpg",
        "r1-0.jpg",
    ]

    # 요청이 둘이어도 대상 찾기는 한 번이고, 가리킨 것마다 그 말을 하던 구간의 프레임 3장이 붙는다.
    assert len(llm.calls) == 2
    labels = [label for label, _ in llm.calls[1][2]]
    assert labels == [
        "대상 1의 프레임 1 (0.25초)",
        "대상 1의 프레임 2 (0.30초)",
        "대상 1의 프레임 3 (0.35초)",
        "대상 2의 프레임 4 (0.70초)",
        "대상 2의 프레임 5 (0.80초)",
        "대상 2의 프레임 6 (0.90초)",
        "대상 3의 프레임 7 (2.35초)",
        "대상 3의 프레임 8 (2.40초)",
        "대상 3의 프레임 9 (2.45초)",
    ]
    # 모델이 본 것은 저장하지 않고 찾을 대상 순서대로 돌려준다. 위치를 받지 못한 까닭도 여기에 붙는다.
    assert observations == [
        "손끝이 왼쪽 컵에 닿아 있다.",
        "손이 선반 쪽으로 옮겨갔다. [위치를 받지 못함: 모델이 사진에서 물체를 찾지 못했습니다]",
        "손끝이 파란 접시에 닿아 있다.",
    ]

    # 물체 목록은 클립 단위로 scene.json에, 기억은 조건별 파일에 따로 저장된다.
    scene = load_scene(clip.id, settings)
    assert [(obj.id, obj.description) for obj in scene.objects] == [
        ("obj1", "왼쪽 컵"),
        ("obj2", "오른쪽 선반"),
        ("obj3", "파란 접시"),
    ]
    assert (settings.memories_dir / "audio_only" / f"{clip.id}.json").is_file()
    assert (settings.memories_dir / "grounded" / f"{clip.id}.json").is_file()
    assert (grounded_folder(clip.id, settings) / "scene.json").is_file()
    assert load_memories("grounded", settings) == [seen]
    assert load_memories("audio_only", settings, clip.id) == [spoken]

    # Transfer: 물체의 설명이 프롬프트에 들어가고, 고른 요청의 근거 프레임이 응답에 실린다.
    # 물체의 위치를 받아 둔 것이면 사각형을 그린 이미지가 실린다.
    llm = FakeLLM([{"request_id": move.id, "lines": ["왼쪽 컵을 오른쪽 선반으로"]}])
    response = answer_question("뭘 옮기라고 했지?", llm=llm, settings=settings)
    assert response.lines == ["왼쪽 컵을 오른쪽 선반으로"]
    assert response.request_id == move.id
    assert response.evidence_frame == f"{folder}/r0-0.box.jpg"
    assert '"object": "왼쪽 컵"' in llm.calls[0][1]

    # 사각형을 그린 이미지가 없으면 원래의 근거 프레임을 싣는다.
    settings.resolve(f"{folder}/r0-0.box.jpg").unlink()
    llm = FakeLLM([{"request_id": move.id, "lines": ["왼쪽 컵을 오른쪽 선반으로"]}])
    response = answer_question("뭘 옮기라고 했지?", llm=llm, settings=settings)
    assert response.evidence_frame == f"{folder}/r0-0.jpg"

    # 전사만 본 조건의 프롬프트에는 물체가 없고, 응답에 근거 프레임도 없다.
    llm = FakeLLM([{"request_id": move.id, "lines": ["'이거'를 '저기로'"]}])
    response = answer_question("?", "audio_only", llm=llm, settings=settings)
    assert '"said": "이거"' in llm.calls[0][1] and "왼쪽 컵" not in llm.calls[0][1]
    assert response.request_id == move.id and response.evidence_frame is None

    # 관련된 요청이 없다고 하거나 없는 id를 주면 '찾지 못함'으로 답한다.
    for answer in (
        {"request_id": None, "lines": []},
        {"request_id": "x", "lines": ["?"]},
    ):
        response = answer_question("?", llm=FakeLLM([answer]), settings=settings)
        assert response.lines == [NOT_FOUND] and response.request_id is None

    # 다시 만들면 이전 실행의 근거 프레임이 남지 않는다.
    build_memories(
        clip,
        transcriber=FakeTranscriber(),
        llm=FakeLLM([EXTRACTED, {"targets": []}]),
        settings=settings,
    )
    left = sorted(path.name for path in grounded_folder(clip.id, settings).iterdir())
    assert left == ["scene.json"]
    (again,) = load_memories("grounded", settings, clip.id)
    assert again.requests[0].references == spoken_move.references


class FailingLLM(FakeLLM):
    """정해 둔 응답을 다 쓰고 나면 실제 제공자처럼 RuntimeError를 낸다."""

    def generate(self, system: str, user: str, schema, images=()):
        if not self.answers:
            raise RuntimeError("LLM 호출에 실패했습니다: timeout")
        return super().generate(system, user, schema, images)


@needs_ffmpeg
@pytest.mark.parametrize(
    "llm_answers",
    [
        [EXTRACTED],  # 대상 찾기 호출이 실패
        # 대상 찾기는 됐지만 위치 찾기 모델을 만들 수 없음 (테스트 설정에는 API 키가 없다)
        [EXTRACTED, GROUNDED],
    ],
)
def test_represent_failure_keeps_previous_memories(video, settings, llm_answers):
    clip = register_clip(video, consent=True, settings=settings)
    build_memories(
        clip,
        transcriber=FakeTranscriber(),
        llm=FakeLLM([EXTRACTED, GROUNDED]),
        box_llm=FakeBoxLLM(BOXES),
        settings=settings,
    )
    folder = grounded_folder(clip.id, settings)
    before = sorted(path.name for path in folder.iterdir())
    (memory,) = load_memories("grounded", settings, clip.id)

    with pytest.raises(RuntimeError):
        build_memories(
            clip,
            transcriber=FakeTranscriber(),
            llm=FailingLLM(llm_answers),
            settings=settings,
        )

    # 이전 기억과 그 기억이 가리키는 파일이 그대로이고, 임시 폴더는 남지 않는다.
    assert sorted(path.name for path in folder.iterdir()) == before
    assert load_memories("grounded", settings, clip.id) == [memory]
    for request in memory.requests:
        for reference in request.references:
            assert settings.resolve(reference.frame).is_file()
    assert not folder.with_name(clip.id + ".partial").exists()


@needs_ffmpeg
def test_represent_without_requests_saves_empty_memories(video, settings):
    clip = register_clip(video, consent=True, settings=settings)
    llm = FakeLLM([{"context": "잡담", "requests": []}])
    memories, observations = build_memories(
        clip, transcriber=FakeTranscriber(), llm=llm, settings=settings
    )

    # 요청이 없으면 대상 찾기를 부르지 않고, 물체 목록도 만들지 않는다.
    assert len(llm.calls) == 1 and observations == []
    assert memories["grounded"].requests == memories["audio_only"].requests == []
    assert load_scene(clip.id, settings) is None
    response = answer_question("?", llm=FakeLLM([]), settings=settings)
    assert response.lines == [NOT_FOUND]


class SilentTranscriber:
    """발화가 하나도 없는 전사를 돌려준다 (조용한 녹화)."""

    name = "fake-silent"

    def transcribe(self, audio_path: Path) -> Transcript:
        return Transcript(asr_model=self.name, language=None, segments=[])


@needs_ffmpeg
@pytest.mark.parametrize(
    "transcriber, answers, requests_skipped",
    [
        # 말은 있지만 요청이 없다: 요청 정리 모델은 부르고, 뒤의 단계는 건너뛴다.
        (FakeTranscriber(), [{"context": "잡담", "requests": []}], None),
        # 말이 없다: 요청 정리 모델도 부르지 않는다.
        (SilentTranscriber(), [], "발화가 없어 요청 정리 모델을 부르지 않았습니다."),
    ],
)
def test_skipped_steps_are_reported_with_reason(
    video, settings, transcriber, answers, requests_skipped
):
    clip = register_clip(video, consent=True, settings=settings)
    steps: list[tuple[str, dict]] = []
    llm = FakeLLM(answers)
    build_memories(
        clip,
        transcriber=transcriber,
        llm=llm,
        settings=settings,
        progress=lambda step, data: steps.append((step, data)),
    )

    # 모델을 부르지 않은 단계도 빠짐없이 알리고, 건너뛴 까닭을 붙인다.
    assert [step for step, _ in steps] == [
        "transcribed",
        "requests",
        "frames",
        "grounded",
        "located",
    ]
    data = dict(steps)
    assert len(llm.calls) == len(answers)
    assert data["requests"]["skipped"] == requests_skipped
    for step in ("frames", "grounded", "located"):
        assert data[step]["skipped"] == "요청이 없어 이 단계를 건너뛰었습니다."
    # 건너뛴 단계에도 그 시점의 기억이 온다 (요청이 없는 기억 그대로).
    assert data["located"]["grounded"]["requests"] == []
    assert data["located"]["grounded"] == data["grounded"]["grounded"]


@needs_ffmpeg
def test_steps_that_call_models_report_no_skip(video, settings):
    clip = register_clip(video, consent=True, settings=settings)
    steps: dict[str, dict] = {}
    build_memories(
        clip,
        transcriber=FakeTranscriber(),
        llm=FakeLLM([EXTRACTED, GROUNDED]),
        box_llm=FakeBoxLLM(BOXES),
        settings=settings,
        progress=lambda step, data: steps.__setitem__(step, data),
    )
    for step in ("requests", "frames", "grounded", "located"):
        assert steps[step]["skipped"] is None, step


def test_transfer_without_memories_does_not_call_llm(settings):
    response = answer_question("?", llm=FakeLLM([]), settings=settings)
    assert response.lines == [NOT_FOUND]


@pytest.fixture
def cases(video, settings, tmp_path) -> Path:
    """기억이 만들어진 클립 하나와, 그 클립에 대한 평가 사례 1건."""
    clip = register_clip(video, consent=True, settings=settings)
    build_memories(
        clip,
        transcriber=FakeTranscriber(),
        llm=FakeLLM([EXTRACTED, GROUNDED]),
        box_llm=FakeBoxLLM(BOXES),
        settings=settings,
    )
    path = tmp_path / "cases.json"
    path.write_text(
        json.dumps(
            [
                {
                    "id": "case-1",
                    "clip_id": clip.id,
                    "question": "뭘 옮기라고 했지?",
                    "expected_referent": "왼쪽 컵",
                    "expected_action": "오른쪽 선반으로 옮기기",
                }
            ]
        ),
        encoding="utf-8",
    )
    return path


def answers(cases: Path) -> list[dict]:
    """두 조건의 질문에 대한 Transfer 응답 (grounded, audio_only 순)."""
    clip_id = json.loads(cases.read_text(encoding="utf-8"))[0]["clip_id"]
    return [
        {"request_id": f"{clip_id}-r0", "lines": ["왼쪽 컵 옮기기"]},
        {"request_id": f"{clip_id}-r0", "lines": ["'이거' 옮기기"]},
    ]


@needs_ffmpeg
def test_verify_collects_answers_then_scores_human_verdicts(cases, settings):
    report_path = cases.parent / "report.json"

    # 첫 실행: 답만 모으고 채점은 하지 않는다. LLM 호출은 답 2개가 전부다.
    llm = FakeLLM(answers(cases))
    report = evaluate(cases, llm=llm, settings=settings)
    assert len(llm.calls) == 2
    assert report.accuracy == {}
    assert "사람 채점: 아직 없음" in format_report(report)

    # 사람이 report.json에 채점을 적는다.
    sheet = json.loads(report_path.read_text(encoding="utf-8"))
    results = sheet["cases"][0]["results"]
    assert results["grounded"]["answer"] == ["왼쪽 컵 옮기기"]
    assert results["grounded"]["llm"] is None
    results["grounded"]["human"] = {"referent_correct": True, "action_correct": True}
    results["audio_only"]["human"] = {"referent_correct": False, "action_correct": True}
    report_path.write_text(json.dumps(sheet), encoding="utf-8")

    # 다시 실행: LLM을 부르지 않고(응답이 없는 FakeLLM), 적힌 채점으로 집계한다.
    report = evaluate(cases, llm=FakeLLM([]), settings=settings)
    human = report.accuracy["human"]
    assert human["grounded"].judged == 1 and human["grounded"].both == 1.0
    assert human["audio_only"].referent == 0.0
    assert human["audio_only"].action == 1.0
    assert human["audio_only"].both == 0.0
    assert "llm" not in report.accuracy


@needs_ffmpeg
def test_verify_llm_judge_is_optional_and_kept_apart_from_human(cases, settings):
    grounded_answer, audio_answer = answers(cases)
    llm = FakeLLM(
        [
            grounded_answer,
            {"referent_correct": True, "action_correct": True},
            audio_answer,
            {"referent_correct": False, "action_correct": True},
        ]
    )

    report = evaluate(cases, llm_judge=True, llm=llm, settings=settings)

    assert "'이거' 옮기기" in llm.calls[3][1]  # 채점 프롬프트에 그 조건의 답이 들어간다
    assert report.accuracy["llm"]["grounded"].both == 1.0
    assert report.accuracy["llm"]["audio_only"].both == 0.0
    assert "human" not in report.accuracy  # LLM 채점이 사람 채점으로 집계되지 않는다

    # 이미 채점된 답은 다시 채점하지 않는다.
    again = evaluate(cases, llm_judge=True, llm=FakeLLM([]), settings=settings)
    assert again.accuracy == report.accuracy
