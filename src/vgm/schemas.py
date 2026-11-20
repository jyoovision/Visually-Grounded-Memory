"""단계 사이의 데이터 계약.

Capture, Represent, Transfer, Verify는 서로의 내부를 import하지 않고
여기 정의된 모델만 주고받는다. 파일 경로는 모두 데이터 폴더 기준 상대 경로다.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

# audio_only: 전사만으로 만든 기억. grounded: 거기에 프레임에서 찾은 물체와 근거 프레임을 연결한 기억.
Condition = Literal["grounded", "audio_only"]
CONDITIONS: tuple[Condition, ...] = ("grounded", "audio_only")


class Clip(BaseModel):
    """Capture의 출력: 등록된 영상 클립."""

    id: str
    video_path: str
    duration: float
    has_audio: bool
    consent: bool
    created_at: str


class Word(BaseModel):
    start: float
    end: float
    text: str


class Segment(BaseModel):
    index: int
    start: float
    end: float
    text: str
    words: list[Word] = []  # 단어 단위 시각. ASR이 주지 않으면 비어 있다


class Transcript(BaseModel):
    asr_model: str
    language: str | None
    segments: list[Segment]


class Frame(BaseModel):
    path: str
    time: float


class Box(BaseModel):
    """이미지 안의 사각형. 값은 이미지의 너비와 높이에 대한 비율(0~1)이라 이미지 크기와 상관없다."""

    left: float
    top: float
    right: float
    bottom: float


class Utterance(BaseModel):
    """요청이 담긴 발화의 전사 원문과 그 발화의 시각."""

    text: str
    start: float
    end: float


class SceneObject(BaseModel):
    """프레임에서 찾은 물체 하나. 같은 물체를 여러 번 가리켜도 한 번만 적는다."""

    id: str  # 클립 안에서만 고유하다
    description: str


class Scene(BaseModel):
    """클립 하나의 프레임에서 찾은 물체 목록. grounded 기억의 object_id가 이 목록을 가리킨다."""

    clip_id: str
    objects: list[SceneObject]


class Reference(BaseModel):
    """요청이 무언가를 가리킨 한 번.

    said는 전사에서 오고, 나머지 칸은 프레임을 보고 채운다.
    그래서 audio_only 기억에서는 나머지 칸이 항상 None이다.
    """

    said: str | None  # 화자가 대상을 가리킨 말 그대로. 가리킨 말이 없으면 None
    object_id: str | None = None  # Scene.objects의 어느 물체인지. 찾지 못하면 None
    frame: str | None = None  # 근거 프레임
    time: float | None = None  # 근거 프레임의 시각
    box: Box | None = None  # 근거 프레임에서 물체의 위치. 받지 못하면 None


class Request(BaseModel):
    """무엇을 하라고 했는가."""

    id: str  # 두 조건에서 같다
    action: str
    goal: str | None
    utterance: Utterance
    references: list[Reference]


class ClipMemory(BaseModel):
    """Represent의 출력: 한 조건에서 본 클립 하나의 요청들."""

    clip_id: str
    condition: Condition
    context: str  # 어떤 상황의 대화인지
    requests: list[Request]


class HudResponse(BaseModel):
    """Transfer의 출력: 안경 화면에 띄울 응답."""

    lines: list[str]
    request_id: str | None  # 답의 근거가 된 요청. 관련된 요청이 없으면 None
    evidence_frame: str | None
