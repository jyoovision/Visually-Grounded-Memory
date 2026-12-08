"""단계 사이의 데이터 계약.

Capture, Represent, Transfer, Verify는 서로의 내부를 import하지 않고
여기 정의된 모델만 주고받는다. 파일 경로는 모두 데이터 폴더 기준 상대 경로다.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel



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
    name: str  # 안경 화면에 띄울 짧은 이름 (예: "가운데 회전 스위치")
    description: str  # 장면의 비슷한 것과 헷갈리지 않게 적은 설명


class Scene(BaseModel):
    """클립 하나의 프레임에서 찾은 물체 목록. grounded 기억의 object_id가 이 목록을 가리킨다."""

    clip_id: str
    objects: list[SceneObject]


class Reference(BaseModel):
    """단계가 무언가를 가리킨 한 번. 조작할 대상이 먼저 오고, 결과를 확인할 곳이 뒤에 올 수 있다.

    said는 전사에서 오고, 나머지 칸은 프레임을 보고 채운다.
    """

    said: str | None  # 화자가 대상을 가리킨 말 그대로. 가리킨 말이 없으면 None
    object_id: str | None = None  # Scene.objects의 어느 물체인지. 찾지 못하면 None
    frame: str | None = None  # 근거 프레임
    time: float | None = None  # 근거 프레임의 시각
    box: Box | None = None  # 근거 프레임에서 물체의 위치. 받지 못하면 None


class Step(BaseModel):
    """절차의 한 단계, 또는 순서와 상관없는 주의사항 하나."""

    id: str  # 두 조건에서 같다
    order: int | None  # 단계 번호 (1부터). 주의사항은 None
    instruction: str  # 대상에 무엇을 하는지. 대상을 가리킨 말은 넣지 않는다
    reason: str | None  # 화자가 말한 이유
    result: str | None  # 화자가 말한, 하고 나면 보이는 결과
    utterance: Utterance
    references: list[Reference]


class ClipMemory(BaseModel):
    """Represent의 출력: 클립 하나의 절차 기억 (memories/<clip_id>/memory.json).

    단계마다 화자가 가리킨 말과, 프레임에서 찾은 물체·근거 프레임·위치가 함께 있다.
    안경에 보여 줄 안내 카드는 이 기억에서 규칙으로 만든다 (presentation.py).
    """

    clip_id: str
    task: str  # 무슨 작업의 절차인지 짧게
    goal: str | None  # 작업 전체의 목적. 말하지 않았으면 None
    context: str  # 어떤 상황의 대화인지
    steps: list[Step]  # 순서대로
    cautions: list[Step]  # 순서와 상관없는 주의사항

    def items(self) -> list[Step]:
        """단계와 주의사항을 함께. 대상 찾기와 저장에서 이 순서를 쓴다."""
        return [*self.steps, *self.cautions]


# 안경에 보여 주는 안내 카드 (memories/<clip_id>/conditions/guide.json). 규칙으로 만든다 (LLM 없음).
# guide: 물체 이름을 밝힌 글 + 박스를 그린 근거 이미지. 실험의 두 조건(이미지 동시 / 필요할 때)은 이 카드를
#        언제 보여 주느냐만 다르다 (안경 앱이 정한다). 데모는 이 카드 위에 AI가 쓴 안내 문장(say)을 얹는다.
Presentation = Literal["guide"]
PRESENTATIONS: tuple[Presentation, ...] = ("guide",)


class StepView(BaseModel):
    """한 단계를 화면에 보여 줄 카드. 보여 주는 방식에 따라 문장과 이미지가 달라진다."""

    id: str
    order: int | None  # 주의사항은 None
    lines: list[str]  # 첫 줄이 단계의 지시, 다음 줄부터 이유와 결과
    # 단계가 가리킨 대상마다의 근거 이미지 (references와 같은 순서). 근거 프레임이 없는 대상은 None.
    images: list[str | None]
    say: str | None = None  # 데모에서만: 이 단계를 안내하는 자연스러운 한두 문장

    @property
    def image(self) -> str | None:
        """대표 이미지: 근거 프레임이 있는 첫 대상의 것."""
        return next((i for i in self.images if i), None)


class PresentedProcedure(BaseModel):
    """한 방식으로 보여 주는 절차 전체 (memories/<clip_id>/conditions/<방식>.json).

    안경의 실험 화면이 보여 주는 정보가 모두 이 파일에서 나온다.
    """

    clip_id: str
    presentation: Presentation
    title: str | None  # 작업 이름
    steps: list[StepView]  # 단계 다음 주의사항


class HudResponse(BaseModel):
    """Transfer의 출력: 안경 화면에 띄울 응답.

    procedure: 단계별 안내 (steps에 모든 단계와 주의사항 카드)
    answer: 질문에 대한 응답.
        실험: 질문이 가리킨 단계의 카드(lines)와 그 대상의 이미지(image). AI는 고르기만 한다
        데모: AI가 그라운딩 기억을 보고 쓴 답(lines)과 근거 이미지
    next: (데모) 다음 단계로 넘어가자는 말
    none: 관련된 기억이 없음
    steps는 procedure가 아니어도 함께 온다. 응답에서 단계별 안내로 넘어갈 수 있게 하려는 것이다.
    """

    kind: Literal["procedure", "answer", "next", "none"]
    presentation: Presentation | Literal["demo"]
    clip_id: str | None
    title: str | None
    lines: list[str]  # procedure: 작업 이름(데모는 안내 첫마디), answer: 응답, none: 찾지 못했다는 말
    image: str | None = None  # answer의 이미지
    step_id: str | None = None  # answer의 단계
    steps: list[StepView]
