"""Capture -> Represent -> Transfer -> Verify를 가짜 ASR·LLM으로 한 바퀴 돌린다.

영상 처리(ffmpeg)는 실제로 실행하고, 모델 응답만 미리 정해 둔 값으로 대신한다 (fakes.py).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from fakes import (
    BOXES,
    EXTRACTED,
    GROUNDED,
    TRANSCRIPT,
    FailingLLM,
    FakeBoxLLM,
    FakeLLM,
    FakeTranscriber,
    SilentTranscriber,
    item,
    needs_ffmpeg,
    span,
)
from vgm.capture import load_clip, register_clip
from vgm.memory_store import load_condition, load_memories, load_scene, memory_folder
from vgm.represent import build_memories
from vgm.represent.boxes import Target, locate_objects
from vgm.represent.frames import frames_per_reference, pointing_times
from vgm.represent.grounding import Found, Query, ground_references
from vgm.represent.steps import extract_steps
from vgm.schemas import Box, Frame, Reference, Transcript
from vgm.transfer import answer_question, demo_answer
from vgm.transfer.answer import NOT_FOUND
from vgm.verify import format_human, format_rq1, run_rq1, summarize
from vgm.verify.human import QuizAnswer, Session, quiz_for, save_session


def test_pointing_times_divide_the_span_evenly():
    assert pointing_times(start=2.0, end=2.4, duration=10.0) == [2.1, 2.2, 2.3]
    assert pointing_times(start=2.0, end=2.4, duration=10.0, count=1) == [2.2]


def test_pointing_times_stay_inside_clip():
    assert pointing_times(start=0.0, end=0.04, duration=3.0) == [0.01, 0.02, 0.03]
    # 클립 끝에서는 겹치는 시각이 합쳐져 3장보다 적어진다.
    assert pointing_times(start=2.9, end=3.0, duration=3.0) == [2.9]


def test_many_references_get_fewer_frames_each():
    assert frames_per_reference(1) == frames_per_reference(10) == 3
    assert frames_per_reference(11) == frames_per_reference(15) == 2
    assert frames_per_reference(16) == 1


def test_extract_steps_takes_utterance_and_references_from_transcript():
    llm = FakeLLM([EXTRACTED])
    procedure = extract_steps(TRANSCRIPT, llm)
    caution, move = procedure.items

    assert (procedure.task, procedure.goal) == ("책상 정리", "책상을 비운다")
    assert "3:저건" in llm.calls[0][1]  # 단어 번호가 프롬프트에 들어간다
    # 말한 순서 그대로이고, 주의사항인지가 표시된다.
    assert (caution.caution, move.caution) == (True, False)
    assert (caution.reason, move.result) == ("코팅이 벗겨져서", "자리가 빈다")
    # 발화 원문과 대상을 가리킨 말은 모델이 적은 글이 아니라 전사에서 온다.
    assert move.utterance.text == "이거 저기로 옮기고 저건 닦아 주세요."
    assert (move.utterance.start, move.utterance.end) == (0.2, 2.9)
    # 가리킨 것이 둘인 단계는 둘을 순서대로 갖고, 각각 그 말을 하던 구간을 갖는다.
    assert [(r.said, r.start, r.end) for r in move.references] == [
        ("이거", 0.2, 0.4),
        ("저기로", 0.6, 1.0),
    ]
    assert [(r.said, r.start, r.end) for r in caution.references] == [("저건", 2.3, 2.5)]


def test_extract_steps_samples_where_the_target_is_named():
    answer = {**EXTRACTED, "items": [item("step", [span(0, 1)], "옮긴다")]}
    (move,) = extract_steps(TRANSCRIPT, FakeLLM([answer])).items

    # 가리킨 말이 여러 단어면 말은 전부 적고, 프레임을 뽑을 구간은 마지막 단어의 구간이다.
    (reference,) = move.references
    assert (reference.said, reference.start, reference.end) == ("이거 저기로", 0.6, 1.0)


def test_extract_steps_drops_what_is_not_in_the_transcript():
    answer = {
        **EXTRACTED,
        "items": [
            # 없는 발화 번호와 없는 단어 번호
            item("step", [span(4, 9)], "버린다", segments=(7,)),
            # 가리킨 말이 없는 단계
            item("step", [], "정리한다"),
        ],
    }
    toss, tidy = extract_steps(TRANSCRIPT, FakeLLM([answer])).items

    # 둘 다 가리킨 말 없이 발화 구간 전체에서 프레임을 뽑게 된다.
    for step in (toss, tidy):
        assert step.utterance.text == "이거 저기로 옮기고 저건 닦아 주세요."
        (reference,) = step.references
        assert reference.said is None
        assert (reference.start, reference.end) == (0.2, 2.9)


def test_extract_steps_drops_reference_that_belongs_to_another_step():
    answer = {
        **EXTRACTED,
        "items": [
            # 둘째 범위(3)는 다음 항목의 대상을 가리킨 말이다.
            item("step", [span(0, 0), span(3, 3)], "옮긴다"),
            item("step", [span(3, 3)], "닦는다"),
        ],
    }
    move, wipe = extract_steps(TRANSCRIPT, FakeLLM([answer])).items

    assert [r.said for r in move.references] == ["이거"]
    assert [r.said for r in wipe.references] == ["저건"]


def test_extract_steps_without_speech_does_not_call_llm():
    silent = Transcript(asr_model="fake-asr", language=None, segments=[])
    procedure = extract_steps(silent, FakeLLM([]))
    assert procedure.items == [] and procedure.task == ""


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
            instruction="옮긴다",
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
                        "object": {"id": "cup", "name": "컵", "description": "왼쪽 컵"},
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
                        "object": {"id": "x", "name": "?", "description": "?"},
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
                        "object": {"id": "cup", "name": "컵", "description": "왼쪽 컵"},
                        "evidence_frame": 1,
                    },
                    {
                        "number": 2,
                        "observation": "손끝이 접시에 닿아 있다.",
                        "object": {"id": "plate", "name": "접시", "description": "파란 접시"},
                        "evidence_frame": 3,
                    },
                    {
                        "number": 3,
                        "observation": "다시 컵을 가리킨다.",
                        "object": {"id": "cup", "name": "컵", "description": "손잡이 달린 컵"},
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
    assert "- 화자가 가리킨 말: (없음)" in prompt and "- 하라고 한 것: 옮긴다" in prompt
    assert (
        "손짓이 없으면 화자가 한 말의 묘사와 대화의 맥락에 맞는 것을 찾습니다."
        in prompt
    )
    # 모델이 답하지 않은 대상은 찾지 못한 것으로 남는다.
    assert grounding.found == [Found()] and grounding.objects == []


def test_ground_references_without_frames_does_not_call_llm(settings):
    query = Query(
        said="이거", utterance="이거 치워 주세요.", instruction="치운다", frames=[]
    )
    grounding = ground_references("정리", TRANSCRIPT, [query], FakeLLM([]), settings)
    assert grounding.found == [Found()]


def test_locate_objects_asks_one_object_per_call_and_keeps_order(settings):
    targets = [
        Target(description="가운데 놓인 파란 접시", said="저건", frame="frames/c.jpg"),
        Target(description="책상 왼쪽 끝의 흰 컵", said=None, frame="frames/a.jpg"),
    ]
    llm = FakeBoxLLM(BOXES)
    plate, cup = locate_objects(targets, llm, settings)

    # 결과는 물어본 순서대로이고, 좌표는 이미지 크기에 대한 비율이다.
    assert plate.box == Box(left=0.5, top=0.25, right=1.0, bottom=0.75)
    assert cup.box == Box(left=0.1, top=0.2, right=0.3, bottom=0.6)
    # 호출 하나에 물체 하나와 그 근거 프레임 한 장만 들어간다.
    assert len(llm.calls) == 2
    (_, user, images) = next(call for call in llm.calls if "물체: 가운데 놓인 파란 접시" in call[1])
    assert '화자가 이 물체를 가리킨 말: "저건"' in user
    assert images == [("사진", settings.resolve("frames/c.jpg"))]
    (_, user, _) = next(call for call in llm.calls if "물체: 책상 왼쪽 끝의 흰 컵" in call[1])
    assert "화자가 이 물체를 가리킨 말: (없음)" in user


def test_locate_objects_reports_what_it_could_not_locate(settings):
    boxes = {
        "보이지 않는 것": None,
        "사진 밖": {"left": 900, "top": 0, "right": 1200, "bottom": 100},
        "뒤집힌 것": {"left": 500, "top": 0, "right": 400, "bottom": 100},
        "호출 실패": RuntimeError("LLM 호출에 실패했습니다: timeout"),
        "왼쪽 컵": BOXES["책상 왼쪽 끝의 흰 컵"],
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


def build(clip, settings, llm_answers=None, box_llm=None, **extra):
    return build_memories(
        clip,
        transcriber=extra.pop("transcriber", FakeTranscriber()),
        llm=FakeLLM(llm_answers if llm_answers is not None else [EXTRACTED, GROUNDED]),
        box_llm=box_llm or FakeBoxLLM(BOXES),
        settings=settings,
        **extra,
    )


@needs_ffmpeg
def test_capture_represent(video, settings):
    clip = register_clip(video, consent=True, settings=settings)
    assert clip.has_audio and clip.duration == pytest.approx(3.0, abs=0.2)
    assert load_clip(clip.id, settings) == clip
    # 영상은 복사하지 않고 하드 링크로 두어, 같은 영상이 두 벌 생기지 않는다. 다시 등록해도 그대로다.
    assert settings.resolve(clip.video_path).samefile(video)
    assert register_clip(video, consent=True, settings=settings) == clip.model_copy(
        update={"created_at": load_clip(clip.id, settings).created_at}
    )

    llm = FakeLLM([EXTRACTED, GROUNDED])
    box_llm = FakeBoxLLM(BOXES)
    seen, observations = build_memories(
        clip, transcriber=FakeTranscriber(), llm=llm, box_llm=box_llm, settings=settings
    )

    assert (seen.task, seen.goal) == ("책상 정리", "책상을 비운다")
    # 단계는 번호가 붙고, 주의사항은 번호 없이 따로 있다. 말한 순서와 상관없이 단계가 먼저다.
    assert [(s.id, s.order, s.instruction) for s in seen.steps] == [(f"{clip.id}-s1", 1, "옮긴다")]
    assert [(s.id, s.order, s.instruction) for s in seen.cautions] == [(f"{clip.id}-c1", None, "닦지 않는다")]
    (move,) = seen.steps
    (caution,) = seen.cautions
    assert (move.result, caution.reason) == ("자리가 빈다", "코팅이 벗겨져서")

    # 가리킨 것마다 화자가 한 말과, 물체·근거 프레임·그 프레임에서 물체의 위치를 갖는다.
    # 선반은 위치를 받지 못했으므로 box만 비어 있다.
    folder = f"memories/{clip.id}/frames"
    assert move.references == [
        Reference(said="이거", object_id="obj1", frame=f"{folder}/s1-0.jpg", time=0.3,
                  box=Box(left=0.1, top=0.2, right=0.3, bottom=0.6)),
        Reference(said="저기로", object_id="obj2", frame=f"{folder}/s1-1.jpg", time=0.7),
    ]
    assert caution.references == [
        Reference(said="저건", object_id="obj3", frame=f"{folder}/c1-0.jpg", time=2.45,
                  box=Box(left=0.5, top=0.25, right=1.0, bottom=0.75)),
    ]
    for reference in move.references + caution.references:
        assert settings.resolve(reference.frame).is_file()

    # 대상 찾기는 한 번이고, 기억 순서대로 가리킨 것마다 그 말을 하던 구간의 프레임 3장이 붙는다.
    assert len(llm.calls) == 2
    labels = [label for label, _ in llm.calls[1][2]]
    assert labels == [
        "대상 1의 프레임 1 (0.25초)", "대상 1의 프레임 2 (0.30초)", "대상 1의 프레임 3 (0.35초)",
        "대상 2의 프레임 4 (0.70초)", "대상 2의 프레임 5 (0.80초)", "대상 2의 프레임 6 (0.90초)",
        "대상 3의 프레임 7 (2.35초)", "대상 3의 프레임 8 (2.40초)", "대상 3의 프레임 9 (2.45초)",
    ]
    # 위치는 물체마다 한 번씩, 근거 프레임 한 장으로 묻는다.
    asked = sorted(path.name for _, _, images in box_llm.calls for _, path in images)
    assert asked == ["c1-0.jpg", "s1-0.jpg", "s1-1.jpg"]
    assert not memory_folder(clip.id, settings).with_name(clip.id + ".partial").exists()
    pictures = sorted(path.name for path in (memory_folder(clip.id, settings) / "frames").glob("*.jpg"))
    assert pictures == ["c1-0.box.jpg", "c1-0.jpg", "s1-0.box.jpg", "s1-0.jpg", "s1-1.jpg"]
    assert observations == [
        "손끝이 왼쪽 컵에 닿아 있다.",
        "손이 선반 쪽으로 옮겨갔다. [위치를 받지 못함: 모델이 사진에서 물체를 찾지 못했습니다]",
        "손끝이 파란 접시에 닿아 있다.",
    ]

    # 물체 목록은 짧은 이름과 설명을 갖고 클립 단위로 저장된다.
    scene = load_scene(clip.id, settings)
    assert [(o.id, o.name) for o in scene.objects] == [
        ("obj1", "왼쪽 컵"), ("obj2", "오른쪽 선반"), ("obj3", "파란 접시"),
    ]
    assert load_memories(settings) == [seen]
    assert load_memories(settings, clip.id) == [seen]
    # 클립 폴더 하나에 기억, 물체 목록, 근거 프레임, RQ1 조건 파일 세 개가 모두 있다.
    contents = sorted(
        path.relative_to(memory_folder(clip.id, settings)).as_posix()
        for path in memory_folder(clip.id, settings).rglob("*.json")
    )
    assert contents == [
        "conditions/grounded.json", "conditions/grounded_text.json", "conditions/image_only.json",
        "conditions/text_only.json", "memory.json", "scene.json",
    ]
    # 조건 파일은 그 조건에서 사람에게 보여 줄 단계 카드다. 이미지는 가리킨 대상마다 있다 (references와 같은 순서).
    cards = {p: load_condition(clip.id, p, settings) for p in ("text_only", "image_only", "grounded", "grounded_text")}
    names = lambda images: [i.rsplit("/", 1)[-1] if i else None for i in images]  # noqa: E731
    # 텍스트만: 숙련자가 한 말과 지시. 이미지 없음
    assert [(v.lines, v.images) for v in cards["text_only"].steps] == [
        (["1. 이거 옮긴다", "결과: 자리가 빈다"], [None, None]),
        (["주의: 저건 닦지 않는다", "이유: 코팅이 벗겨져서"], [None]),
    ]
    # 이미지만: 글 없이 박스 없는 이미지. 작업 이름도 없다
    assert cards["image_only"].title is None
    assert [(v.lines, names(v.images)) for v in cards["image_only"].steps] == [
        ([], ["s1-0.jpg", "s1-1.jpg"]), ([], ["c1-0.jpg"]),
    ]
    # 그라운딩 (RQ1 C): 텍스트만과 같은 글 + 박스 이미지 (박스가 없는 선반은 원래 프레임)
    assert [v.lines for v in cards["grounded"].steps] == [v.lines for v in cards["text_only"].steps]
    assert [names(v.images) for v in cards["grounded"].steps] == [["s1-0.box.jpg", "s1-1.jpg"], ["c1-0.box.jpg"]]
    # 그라운딩 텍스트 (RQ2): 물체 이름을 밝힌 글 + 박스 이미지
    assert [v.lines[0] for v in cards["grounded_text"].steps] == ["1. 왼쪽 컵: 옮긴다", "주의: 파란 접시: 닦지 않는다"]
    assert [v.images for v in cards["grounded_text"].steps] == [v.images for v in cards["grounded"].steps]

    # 다시 만들면 이전 실행의 근거 프레임과, 이번에 쓰지 않는 후보 프레임이 남지 않는다.
    stale = settings.clips_dir / clip.id / "frames" / "t9999999.jpg"
    stale.write_bytes(b"old")
    build(clip, settings, [EXTRACTED, {"targets": []}])
    assert not stale.exists()
    assert len(list((settings.clips_dir / clip.id / "frames").glob("*.jpg"))) == 9
    assert list((memory_folder(clip.id, settings) / "frames").iterdir()) == []
    assert load_scene(clip.id, settings).objects == []


@pytest.fixture
def clip_id(video, settings) -> str:
    """기억이 만들어진 클립 하나."""
    clip = register_clip(video, consent=True, settings=settings)
    build(clip, settings)
    return clip.id


def route(kind, clip_id=None, step=None, target=None):
    return {
        "kind": kind, "clip_id": clip_id,
        "step_id": f"{clip_id}-{step}" if step else None, "target": target,
    }


@needs_ffmpeg
def test_transfer_procedure_shows_the_condition_cards(clip_id, settings):
    for presentation in ("text_only", "image_only", "grounded", "grounded_text"):
        llm = FakeLLM([route("procedure", clip_id)])
        response = answer_question("어떻게 하라고 했지?", presentation, llm=llm, settings=settings)
        # 고르는 데는 언제나 물체를 아는 기억을 쓰고, 대상마다 번호를 붙여 보여 준다.
        assert '"number": 2' in llm.calls[0][1] and "왼쪽 컵 (책상 왼쪽 끝의 흰 컵)" in llm.calls[0][1]
        # 화면 내용은 그 조건의 파일 그대로다. AI 호출은 고르기 한 번뿐이다.
        assert len(llm.calls) == 1
        assert response.kind == "procedure"
        assert response.steps == load_condition(clip_id, presentation, settings).steps

    # 조건 파일이 없는 기억이면 같은 규칙으로 그 자리에서 만든다. 박스 이미지가 없으면 원래의 근거 프레임을 보여 준다.
    folder = f"memories/{clip_id}/frames"
    (memory_folder(clip_id, settings) / "conditions" / "grounded.json").unlink()
    settings.resolve(f"{folder}/s1-0.box.jpg").unlink()
    again = answer_question("?", llm=FakeLLM([route("procedure", clip_id)]), settings=settings)
    assert again.steps[0].image == f"{folder}/s1-0.jpg"


@needs_ffmpeg
def test_transfer_question_shows_the_picked_target_only(clip_id, settings):
    """실험의 질문 응답: AI는 단계와 대상을 고르기만 하고, 그 조건의 카드와 그 대상의 이미지를 보여 준다."""
    folder = f"memories/{clip_id}/frames"

    def ask(presentation, step="s1", target=2):
        llm = FakeLLM([route("question", clip_id, step, target)])
        response = answer_question("어디로 옮기라고 했지?", presentation, llm=llm, settings=settings)
        assert len(llm.calls) == 1  # 답을 쓰는 호출은 없다
        return response

    # "저기로"(대상 2)를 물으면, 단계 카드는 같고 이미지는 대상 2의 것이다.
    text = ask("text_only")
    assert (text.kind, text.lines, text.image, text.step_id) == (
        "answer", ["1. 이거 옮긴다", "결과: 자리가 빈다"], None, f"{clip_id}-s1",
    )
    image = ask("image_only")
    assert (image.lines, image.image) == ([], f"{folder}/s1-1.jpg")
    grounded = ask("grounded")
    assert (grounded.lines, grounded.image) == (text.lines, f"{folder}/s1-1.jpg")  # 선반은 박스가 없다
    named = ask("grounded_text", "c1", 1)
    assert (named.lines[0], named.image) == ("주의: 파란 접시: 닦지 않는다", f"{folder}/c1-0.box.jpg")
    # 대상을 모르면 단계의 대표 이미지를 보여 준다.
    assert ask("grounded", "s1", None).image == f"{folder}/s1-0.box.jpg"
    assert ask("grounded", "s1", 9).image == f"{folder}/s1-0.box.jpg"


@needs_ffmpeg
def test_transfer_not_found(clip_id, settings):
    # 관련된 기억이 없다고 하거나, 없는 클립이나 단계를 고르면 '찾지 못함'으로 답한다.
    for answer in (route("none"), route("question", "x"), route("procedure", "x"), route("question", clip_id, "s9")):
        response = answer_question("?", llm=FakeLLM([answer]), settings=settings)
        assert response.kind == "none" and response.lines == [NOT_FOUND] and response.steps == []


NARRATION = {
    "intro": "책상 정리는 한 단계예요.",
    "steps": [{"id": "s1", "say": "왼쪽 컵을 선반으로 옮겨 주세요."}, {"id": "c1", "say": "파란 접시는 닦지 마세요."}],
}


def narration(clip_id):
    return {**NARRATION, "steps": [{"id": f"{clip_id}-{x['id']}", "say": x["say"]} for x in NARRATION["steps"]]}


@needs_ffmpeg
def test_demo_narrates_steps_once_and_answers_from_grounded_memory(clip_id, settings):
    # 단계별 안내: 그라운딩 텍스트 카드에 AI의 안내 문장을 붙인다. 문장은 처음 한 번만 만든다.
    llm = FakeLLM([route("procedure", clip_id), narration(clip_id)])
    response = demo_answer("어떻게 해?", llm=llm, settings=settings)
    assert (response.kind, response.presentation, response.lines) == ("procedure", "demo", ["책상 정리는 한 단계예요."])
    assert [(s.say, s.lines[0]) for s in response.steps] == [
        ("왼쪽 컵을 선반으로 옮겨 주세요.", "1. 왼쪽 컵: 옮긴다"),
        ("파란 접시는 닦지 마세요.", "주의: 파란 접시: 닦지 않는다"),
    ]
    assert (memory_folder(clip_id, settings) / "demo.json").is_file()
    again = demo_answer("어떻게 해?", llm=FakeLLM([route("procedure", clip_id)]), settings=settings)
    assert again.steps[0].say == "왼쪽 컵을 선반으로 옮겨 주세요."
    # fresh면 새로 만든다.
    fresh = {**narration(clip_id), "intro": "새 첫마디"}
    assert demo_answer("어떻게 해?", fresh=True, llm=FakeLLM([route("procedure", clip_id), fresh]), settings=settings).lines == ["새 첫마디"]

    # 질문: AI가 그라운딩 기억(물체 이름, 박스 이미지)을 보고 답을 쓰고 근거 사진을 고른다.
    llm = FakeLLM([route("question", clip_id, "c1"), {"answer": ["파란 접시예요."], "image": 3}])
    response = demo_answer("뭘 닦지 말라고 했지?", llm=llm, settings=settings)
    _, user, images = llm.calls[1]
    assert '"object": "파란 접시"' in user
    assert [(label, path.name) for label, path in images] == [("", "s1-0.box.jpg"), ("", "s1-1.jpg"), ("", "c1-0.box.jpg")]
    assert (response.kind, response.lines, response.image, response.step_id) == (
        "answer", ["파란 접시예요."], f"memories/{clip_id}/frames/c1-0.box.jpg", f"{clip_id}-c1",
    )

    # "다음", "했어"는 넘어가자는 말이다 (화면이 다음 단계를 띄운다).
    assert demo_answer("했어", llm=FakeLLM([route("next", clip_id)]), settings=settings).kind == "next"


def test_transfer_without_memories_does_not_call_llm(settings):
    response = answer_question("?", llm=FakeLLM([]), settings=settings)
    assert response.lines == [NOT_FOUND]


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
    build(clip, settings)
    folder = memory_folder(clip.id, settings)
    before = sorted(path.relative_to(folder).as_posix() for path in folder.rglob("*"))
    (memory,) = load_memories(settings, clip.id)

    with pytest.raises(RuntimeError):
        build_memories(
            clip, transcriber=FakeTranscriber(), llm=FailingLLM(llm_answers), settings=settings
        )

    # 이전 기억과 그 기억이 가리키는 파일이 그대로이고, 임시 폴더는 남지 않는다.
    assert sorted(path.relative_to(folder).as_posix() for path in folder.rglob("*")) == before
    assert load_memories(settings, clip.id) == [memory]
    for step in memory.items():
        for reference in step.references:
            assert settings.resolve(reference.frame).is_file()
    assert not folder.with_name(clip.id + ".partial").exists()


@needs_ffmpeg
def test_represent_without_steps_saves_empty_memories(video, settings):
    clip = register_clip(video, consent=True, settings=settings)
    llm = FakeLLM([{**EXTRACTED, "items": []}])
    memory, observations = build_memories(
        clip, transcriber=FakeTranscriber(), llm=llm, settings=settings
    )

    # 단계가 없으면 대상 찾기를 부르지 않고, 물체 목록은 비어 있다.
    assert len(llm.calls) == 1 and observations == []
    assert memory.items() == []
    assert load_scene(clip.id, settings).objects == []
    response = answer_question("?", llm=FakeLLM([]), settings=settings)
    assert response.lines == [NOT_FOUND]


@needs_ffmpeg
@pytest.mark.parametrize(
    "transcriber, answers, steps_skipped",
    [
        # 말은 있지만 단계가 없다: 단계 정리 모델은 부르고, 뒤의 과정은 건너뛴다.
        (FakeTranscriber(), [{**EXTRACTED, "items": []}], None),
        # 말이 없다: 단계 정리 모델도 부르지 않는다.
        (SilentTranscriber(), [], "발화가 없어 단계 정리 모델을 부르지 않았습니다."),
    ],
)
def test_skipped_steps_are_reported_with_reason(video, settings, transcriber, answers, steps_skipped):
    clip = register_clip(video, consent=True, settings=settings)
    reported: list[tuple[str, dict]] = []
    llm = FakeLLM(answers)
    build_memories(
        clip, transcriber=transcriber, llm=llm, settings=settings,
        progress=lambda step, data: reported.append((step, data)),
    )

    # 모델을 부르지 않은 과정도 빠짐없이 알리고, 건너뛴 까닭을 붙인다.
    assert [step for step, _ in reported] == ["transcribed", "steps", "frames", "grounded", "located"]
    data = dict(reported)
    assert len(llm.calls) == len(answers)
    assert data["steps"]["skipped"] == steps_skipped
    for step in ("frames", "grounded", "located"):
        assert data[step]["skipped"] == "단계가 없어 이 과정을 건너뛰었습니다."
    assert data["located"]["memory"]["steps"] == []
    assert data["located"]["memory"] == data["grounded"]["memory"]


@needs_ffmpeg
def test_steps_that_call_models_report_no_skip(video, settings):
    clip = register_clip(video, consent=True, settings=settings)
    reported: dict[str, dict] = {}
    build(clip, settings, progress=lambda step, data: reported.__setitem__(step, data))
    for step in ("steps", "frames", "grounded", "located"):
        assert reported[step]["skipped"] is None, step


@pytest.fixture
def rq1_cases(clip_id, tmp_path) -> Path:
    """클립별 문제 파일이 든 폴더 (eval/rq1/<clip_id>.json)."""
    folder = tmp_path / "eval" / "rq1"
    folder.mkdir(parents=True)
    questions = [
        {"id": "q-move", "question": "옮겨야 하는 것은?", "options": ["왼쪽 컵", "파란 접시"], "answer": 1},
        {
            "id": "q-caution", "question": "닦으면 안 되는 것은?", "options": ["왼쪽 컵", "파란 접시"],
            "answer": 2, "show": ["c1"],
        },
    ]
    (folder / f"{clip_id}.json").write_text(
        json.dumps({"clip_id": clip_id, "questions": questions}, ensure_ascii=False), encoding="utf-8"
    )
    return folder


@needs_ffmpeg
def test_rq1_gives_only_what_each_presentation_shows(rq1_cases, settings, clip_id):
    # 문제 2개 x 조건 3개. 텍스트만 조건은 틀리고, 나머지는 맞힌다고 하자.
    choices = [2, 1, 1, 2, 2, 2]  # q-move(text, image, grounded), q-caution(text, image, grounded)
    llm = FakeLLM([{"reason": "…", "choice": c} for c in choices])
    report = run_rq1(rq1_cases, llm=llm, model="fake", settings=settings)

    # 문제 앞의 정보는 그 조건에서 사람이 보는 단계 카드와 이미지뿐이다.
    text_call, image_call, grounded_call = llm.calls[:3]
    given = lambda call: call[1].split("문제:")[0]  # noqa: E731
    assert "다음 정보가 주어졌습니다." in text_call[1] and "1. 이거 옮긴다" in given(text_call)
    assert "왼쪽 컵" not in given(text_call) and text_call[2] == []
    # 이미지만: 글로 된 정보 없이 라벨 없는 이미지뿐
    assert "옮긴다" not in given(image_call) and "이거" not in given(image_call)
    assert [(label, path.name) for label, path in image_call[2]] == [("", "s1-0.jpg"), ("", "s1-1.jpg"), ("", "c1-0.jpg")]
    # 그라운딩(3a): 텍스트만과 같은 글이 단계의 첫 이미지에 짝지어 붙는다. 물체 이름은 없다
    assert "왼쪽 컵" not in given(grounded_call) and "왼쪽 컵" not in "".join(label for label, _ in grounded_call[2])
    assert [(label.split("\n")[0], path.name) for label, path in grounded_call[2]] == [
        ("1. 이거 옮긴다", "s1-0.box.jpg"), ("", "s1-1.jpg"), ("주의: 저건 닦지 않는다", "c1-0.box.jpg"),
    ]
    # show로 고른 단계만 보여 준다.
    assert [path.name for _, path in llm.calls[4][2]] == ["c1-0.jpg"]
    assert [path.name for _, path in llm.calls[5][2]] == ["c1-0.box.jpg"]

    assert report.table["text_only"].correct == 1 and report.table["text_only"].trials == 2
    assert report.table["grounded"].accuracy == 1.0
    assert (rq1_cases.parent / "rq1_report.json").is_file()
    assert "표 1" in format_rq1(report)


@needs_ffmpeg
def test_human_sessions_are_scored_per_version(rq1_cases, settings, clip_id):
    # 참가자에게는 정답 없이 문제만 보낸다.
    quiz = quiz_for(clip_id, rq1_cases)
    assert [q["id"] for q in quiz] == ["q-move", "q-caution"] and "answer" not in quiz[0]

    def session(version, choices, preference, seconds):
        return Session(
            participant="P 01", version=version, clip_id=clip_id, seconds=seconds,
            answers=[QuizAnswer(case_id=q, choice=c) for q, c in zip(("q-move", "q-caution"), choices)],
            preference=preference,
        )

    # RQ1 (버전 1~3)과 RQ2 (버전 4, 5) 모두 같은 방식으로 저장된다. 같은 초에 저장해도 덮어쓰지 않는다.
    paths = [
        save_session(session(1, [2, 2], 2, 20.0), settings),
        save_session(session(3, [1, 2], 5, 25.0), settings),
        save_session(session(4, [1, 2], 4, 30.0), settings),
        save_session(session(5, [1, 1], 2, 50.0), settings),
        save_session(session(5, [1, None], None, 40.0), settings),
    ]
    assert len(set(paths)) == 5 and paths[0].name.endswith("P_01-v1.json")

    table = summarize(rq1_cases, settings)
    assert (table[1].correct, table[1].answered) == (1, 2)
    assert (table[3].correct, table[3].answered) == (2, 2) and table[3].preference == 5
    assert table[2].sessions == 0 and table[2].accuracy is None
    assert (table[5].correct, table[5].answered, table[5].seconds) == (2, 3, 45.0)
    rq1, rq2 = format_human(table, "RQ1"), format_human(table, "RQ2")
    assert "텍스트만" in rq1 and "동시 제공" not in rq1
    assert "점진 제공" in rq2 and "텍스트만" not in rq2
