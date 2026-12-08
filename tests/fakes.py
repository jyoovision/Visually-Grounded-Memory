"""테스트에서 쓰는 가짜 ASR·LLM과 미리 정해 둔 모델 응답.

영상 처리(ffmpeg)는 실제로 실행하고, 모델 응답만 이 값들로 대신한다.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from vgm.schemas import Segment, Transcript, Word

needs_ffmpeg = pytest.mark.skipif(
    shutil.which("ffmpeg") is None, reason="ffmpeg가 필요합니다 (conda activate vgm)"
)


# 한 발화 안에 단계 하나(가리킨 것이 둘: 옮길 것, 옮길 곳)와 주의사항 하나가 있는 전사.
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


def item(kind, references, instruction, reason=None, result=None, segments=(0,)):
    return {
        "kind": kind,
        "segments": list(segments),
        "references": references,
        "instruction": instruction,
        "reason": reason,
        "result": result,
    }


# 주의사항을 먼저 말했지만, 기억에는 단계가 먼저 오고 주의사항이 뒤에 온다.
EXTRACTED = {
    "task": "책상 정리",
    "goal": "책상을 비운다",
    "context": "책상 정리를 알려 주는 대화",
    "items": [
        item("caution", [span(3, 3)], "닦지 않는다", reason="코팅이 벗겨져서"),
        item("step", [span(0, 0), span(1, 1)], "옮긴다", result="자리가 빈다"),
    ],
}
# 찾을 대상은 기억 순서대로 "이거", "저기로"(단계 1), "저건"(주의 1) 셋이고, 대상마다 프레임이 3장이다.
GROUNDED = {
    "targets": [
        {
            "number": 1,
            "observation": "손끝이 왼쪽 컵에 닿아 있다.",
            "object": {"id": "cup", "name": "왼쪽 컵", "description": "책상 왼쪽 끝의 흰 컵"},
            "evidence_frame": 2,
        },
        {
            "number": 2,
            "observation": "손이 선반 쪽으로 옮겨갔다.",
            "object": {"id": "shelf", "name": "오른쪽 선반", "description": "책상 오른쪽의 나무 선반"},
            "evidence_frame": 4,
        },
        {
            "number": 3,
            "observation": "손끝이 파란 접시에 닿아 있다.",
            "object": {"id": "plate", "name": "파란 접시", "description": "가운데 놓인 파란 접시"},
            "evidence_frame": 9,
        },
    ],
}
# 좌표는 0~1000이다. 선반은 모델이 사진에서 찾지 못한 경우다.
BOXES = {
    "책상 왼쪽 끝의 흰 컵": {"left": 100, "top": 200, "right": 300, "bottom": 600},
    "책상 오른쪽의 나무 선반": None,
    "가운데 놓인 파란 접시": {"left": 500, "top": 250, "right": 1000, "bottom": 750},
}


class FailingLLM(FakeLLM):
    """정해 둔 응답을 다 쓰고 나면 실제 제공자처럼 RuntimeError를 낸다."""

    def generate(self, system: str, user: str, schema, images=()):
        if not self.answers:
            raise RuntimeError("LLM 호출에 실패했습니다: timeout")
        return super().generate(system, user, schema, images)


class SilentTranscriber:
    """발화가 하나도 없는 전사를 돌려준다 (조용한 녹화)."""

    name = "fake-silent"

    def transcribe(self, audio_path: Path) -> Transcript:
        return Transcript(asr_model=self.name, language=None, segments=[])
