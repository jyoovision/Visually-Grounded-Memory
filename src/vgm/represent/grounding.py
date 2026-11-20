"""Represent 대상 찾기: 요청이 가리킨 대상을 프레임에서 찾는다.

손짓이 보이면 손짓을 따르고, 없으면 화자가 한 말의 묘사와 대화 맥락으로 찾는다.
물체의 설명 같은 값은 모두 모델 응답에서 온다. 특정 시나리오의 값을 코드에 두지 않는다.
"""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel, Field

from vgm.config import Settings
from vgm.providers.llm import MultimodalLLM
from vgm.schemas import Frame, SceneObject, Transcript


class Query(BaseModel):
    """프레임에서 찾을 대상 하나."""

    said: str | None  # 화자가 대상을 가리킨 말. 없으면 None
    utterance: str  # 그 말이 나온 발화
    instruction: str  # 그 대상에 하라고 한 것
    frames: list[Frame]  # 그 말을 하던 구간에서 뽑은 프레임


class Found(BaseModel):
    """찾은 결과. 물체를 찾는 것과 근거 프레임을 고르는 것은 별개의 값이다."""

    object_id: str | None = None
    frame: Frame | None = None
    observation: str = ""  # 모델이 프레임에서 본 것. 결과가 틀렸을 때 원인을 보는 데 쓴다


class Grounding(BaseModel):
    objects: list[SceneObject]
    found: list[Found]  # 찾을 대상과 같은 순서, 같은 개수


class _ObjectAnswer(BaseModel):
    id: str = Field(
        description="물체를 구별하는 짧은 이름. 같은 물체에는 같은 id를, 다른 물체에는 다른 id를 씁니다"
    )
    name: str = Field(
        description="작은 화면에 띄울 짧은 이름. 장면에서 이것만으로 구별되게 위치나 색을 넣습니다 "
        "(예: 가운데 회전 스위치, 파란 버튼)"
    )
    description: str = Field(
        description="이것만 읽어도 장면의 비슷한 다른 것과 헷갈리지 않게, "
        "위치, 라벨, 글자, 색, 모양처럼 보이는 특징으로 적습니다"
    )


class _FoundAnswer(BaseModel):
    number: int = Field(description="대상 번호")
    observation: str = Field(
        description="이 대상의 프레임에서 본 것. 손짓이 있으면 그것이 닿거나 향한 곳과, "
        "그 주변에 보이는 글자, 라벨, 위치"
    )
    object: _ObjectAnswer | None = Field(
        description="찾은 대상. 하나로 좁혀지지 않으면 null"
    )
    evidence_frame: int | None = Field(
        description="이 대상의 프레임 중 대상이 가장 잘 보이는 프레임 번호. "
        "손짓이 있으면 손짓과 대상이 함께 보이는 프레임. 근거로 쓸 프레임이 없으면 null"
    )


class _GroundingAnswer(BaseModel):
    targets: list[_FoundAnswer] = Field(
        description="찾을 대상마다 하나씩, 빠짐없이 번호 순서대로"
    )


_SYSTEM = """\
대화 중 화자가 말로 가리킨 대상을, 그 말을 하던 순간에 찍힌 프레임에서 찾습니다.
프레임에 보이는 것만 근거로 삼습니다."""

_USER = """\
어떤 대화인지: {context}

대화 전사 (시작-끝 초):
{transcript}

이 대화에서 화자가 가리킨 대상 {count}개를 프레임에서 찾아 주세요.

{targets}
이 글 뒤에 대상마다 화자가 그 대상을 말하던 순간의 프레임이 이어집니다. 프레임 앞에는 어느 대상의 프레임인지와 프레임 번호, 시각이 적혀 있습니다.
대상마다 그 대상의 프레임을 보고 찾습니다. 화자의 손은 대상마다 다른 곳으로 옮겨갑니다.

대상을 정하는 규칙
1. 프레임에 손짓(손끝, 들고 있는 도구)이 보이면 그것이 가리킨 것이 대상입니다. 말의 뜻을 풀이해서 손짓이 가리키지 않은 것으로 바꾸지 않습니다.
2. 손짓이 없으면 화자가 한 말의 묘사와 대화의 맥락에 맞는 것을 찾습니다.
3. 하나로 좁혀지지 않으면 object를 비웁니다."""

_TARGET = """\
대상 {number}
- 화자가 가리킨 말: {said}
- 그 말이 나온 발화: "{utterance}"
- 하라고 한 것: {instruction}
"""


def ground_references(
    context: str,
    transcript: Transcript,
    queries: list[Query],
    llm: MultimodalLLM,
    settings: Settings,
) -> Grounding:
    """한 클립에서 찾을 대상들을 함께 보고, 대상마다 물체와 근거 프레임을 정한다.

    한 번에 보여 주는 것은 서로 다른 물체를 구별해 연결하고,
    다른 대상에 기댄 말("그 옆에 있는 것")을 풀기 위해서다.
    모델에게 보여 주는 대상 번호와 프레임 번호는 1부터 센다.
    """
    found = [Found() for _ in queries]

    images: list[tuple[str, Path]] = []
    shown: dict[int, Frame] = {}  # 프레임 번호 -> 프레임
    own: dict[int, set[int]] = {}  # 대상 번호 -> 그 대상의 프레임 번호들
    for number, query in enumerate(queries, 1):
        own[number] = set()
        for frame in query.frames:
            shot = len(shown) + 1
            shown[shot] = frame
            own[number].add(shot)
            label = f"대상 {number}의 프레임 {shot} ({frame.time:.2f}초)"
            images.append((label, settings.resolve(frame.path)))
    if not images:
        return Grounding(objects=[], found=found)

    answer = llm.generate(
        _SYSTEM,
        _USER.format(
            context=context,
            transcript="\n".join(
                f"[{s.start:.1f}-{s.end:.1f}] {s.text}" for s in transcript.segments
            ),
            count=len(queries),
            targets="\n".join(
                _TARGET.format(
                    number=number,
                    said=f'"{query.said}"' if query.said else "(없음)",
                    utterance=query.utterance,
                    instruction=query.instruction,
                )
                for number, query in enumerate(queries, 1)
            ),
        ),
        _GroundingAnswer,
        images=images,
    )

    # 없는 대상 번호로 온 답은 버린다. 같은 번호가 두 번 오면 뒤의 것을 쓴다.
    answers = {item.number: item for item in answer.targets if item.number in own}
    objects: dict[str, SceneObject] = {}  # 모델이 붙인 id -> 물체
    for number, item in sorted(answers.items()):
        object_id = None
        if item.object:
            # 모델이 붙인 id는 같은 물체를 묶는 데만 쓰고, 저장할 id는 처음 나온 순서대로 매긴다.
            # 같은 물체의 설명은 처음 것을 쓴다.
            known = objects.setdefault(
                item.object.id,
                SceneObject(
                    id=f"obj{len(objects) + 1}",
                    name=item.object.name,
                    description=item.object.description,
                ),
            )
            object_id = known.id
        # 근거 프레임은 그 대상의 프레임 중에서 고른 것만 받는다.
        allowed = item.evidence_frame in own[number]
        found[number - 1] = Found(
            object_id=object_id,
            frame=shown[item.evidence_frame] if allowed else None,
            observation=item.observation,
        )

    return Grounding(objects=list(objects.values()), found=found)
