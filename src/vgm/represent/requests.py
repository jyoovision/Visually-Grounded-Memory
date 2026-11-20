"""Represent 요청 정리: 전사에서 요청을 찾아 구조화한다. 영상은 보지 않는다.

행동, 목적 같은 값은 모두 모델 응답에서 온다. 특정 시나리오의 값을 코드에 두지 않는다.
발화 원문과 대상을 가리킨 말은 모델이 다시 적은 글이 아니라 전사에서 그대로 가져온다.
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from vgm.providers.llm import MultimodalLLM
from vgm.schemas import Transcript, Utterance


class SpokenReference(BaseModel):
    """요청이 가리킨 것 하나에 대해 전사에서 알 수 있는 것."""

    said: str | None  # 대상을 가리킨 말. 없으면 None
    # 프레임을 뽑을 구간. 가리킨 말의 마지막 단어, 곧 대상을 부른 말을 하던 구간이다.
    # 앞쪽 단어는 쓰지 않는다. 지시어를 말할 때는 손이 아직 대상에 닿지 않았거나,
    # "그 옆에 있는 것"처럼 기준이 되는 다른 물체를 짚고 있을 수 있다.
    # 가리킨 말이 없으면 발화 구간 전체다.
    start: float
    end: float


class SpokenRequest(BaseModel):
    """전사만으로 정리한 요청 하나."""

    action: str
    goal: str | None
    utterance: Utterance
    references: list[SpokenReference]  # 하나 이상


class _WordRange(BaseModel):
    first_word: int = Field(description="첫 단어 번호")
    last_word: int = Field(description="마지막 단어 번호")


class _RequestAnswer(BaseModel):
    segments: list[int] = Field(description="요청이 담긴 발화 번호들")
    references: list[_WordRange] = Field(
        description="요청의 대상을 가리킨 말의 단어 번호 범위. 가리킨 말이 없으면 빈 배열"
    )
    action: str = Field(
        description="그 대상에 무엇을 하라고 했는지. 조건이나 이어지는 동작도 함께 적고, "
        "대상을 가리킨 말은 넣지 않습니다"
    )
    goal: str | None = Field(
        description="화자가 말한 이유나 목적. 말하지 않았으면 null"
    )


class _RequestsAnswer(BaseModel):
    context: str = Field(description="어떤 상황의 대화인지 한 문장")
    requests: list[_RequestAnswer] = Field(description="찾은 요청들. 없으면 빈 배열")


_SYSTEM = """\
대면 대화의 전사에서 요청을 찾아 정리합니다.
전사에 있는 내용만 근거로 삼고, 전사에 없는 내용은 추측해서 채우지 않습니다."""

_USER = """\
대화 전사에서 누군가 무엇을 하라고 요청했거나 어떻게 하기로 정한 내용을 모두 찾아 주세요.
전사는 발화마다 [발화 번호] 시작-끝(초): 발화 형식으로 적고, 그 아래 줄에 단어마다 번호를 붙여 다시 적은 것입니다.

예시 전사
[0] 0.0-5.5: 이 컵은 치우고 저기 있는 접시는 꼭 물로 닦아서 말려 주세요.
    단어: 0:이 1:컵은 2:치우고 3:저기 4:있는 5:접시는 6:꼭 7:물로 8:닦아서 9:말려 10:주세요.
[1] 6.0-9.0: 그리고 이 상자는 저 선반 위로 옮겨 주세요. 자리가 좁아서요.
    단어: 11:그리고 12:이 13:상자는 14:저 15:선반 16:위로 17:옮겨 18:주세요. 19:자리가 20:좁아서요.

예시 답의 requests
[
  {{"segments": [0], "references": [{{"first_word": 0, "last_word": 1}}], "action": "치운다", "goal": null}},
  {{"segments": [0], "references": [{{"first_word": 3, "last_word": 5}}], "action": "물로 닦아서 말린다", "goal": null}},
  {{"segments": [1], "references": [{{"first_word": 12, "last_word": 13}}, {{"first_word": 14, "last_word": 16}}], "action": "옮긴다", "goal": "자리가 좁아서"}}
]

예시에서 볼 점
- 요청은 대상마다 하나입니다. 대상이 다르면 한 발화 안에 있어도 나누고 (컵, 접시), 같은 대상에 대한 조건이나 이어지는 동작은 나누지 않습니다 (닦아서 말린다).
- references는 화자가 대상을 가리킨 말입니다. 대상을 꾸미는 지시어나 위치에서 시작해 대상을 부른 말에서 끝납니다 (3~5 "저기 있는 접시는"). 접속사와, 대상을 부른 말 뒤의 서술은 넣지 않습니다 ("그리고", "꼭", "물로").
- references는 대개 하나입니다. 옮길 것과 옮길 곳처럼 한 가지 일에 가리킨 것이 둘일 때만 둘입니다 (상자, 선반 위). 다른 요청의 대상을 가리킨 말은 넣지 않습니다.
- goal은 화자가 이유를 말했을 때만 적습니다 ("자리가 좁아서요").

화자가 대상을 가리킨 말을 하던 순간의 영상에서 대상을 찾으므로, references의 범위를 정확히 잡습니다.

정리할 전사
{segments}"""


def extract_requests(
    transcript: Transcript, llm: MultimodalLLM
) -> tuple[str, list[SpokenRequest]]:
    """전사에서 대화의 맥락 한 문장과 요청들을 꺼낸다. 발화가 없으면 LLM을 부르지 않는다."""
    if not transcript.segments:
        return "", []
    segments = {s.index: s for s in transcript.segments}
    words = [word for s in transcript.segments for word in s.words]

    lines = []
    number = 0
    for s in transcript.segments:
        lines.append(f"[{s.index}] {s.start:.1f}-{s.end:.1f}: {s.text}")
        if s.words:
            numbered = " ".join(f"{number + i}:{w.text}" for i, w in enumerate(s.words))
            lines.append(f"    단어: {numbered}")
            number += len(s.words)
    answer = llm.generate(
        _SYSTEM, _USER.format(segments="\n".join(lines)), _RequestsAnswer
    )

    # 요청마다 첫 범위가 그 요청의 대상이다. 그 끝 단어들을 모아 둔다.
    main = {item.references[0].last_word for item in answer.requests if item.references}

    requests: list[SpokenRequest] = []
    for item in answer.requests:
        # 모델이 없는 발화 번호를 주면 버리고, 남는 것이 없으면 전사 전체를 쓴다.
        spoken = [
            segments[i] for i in sorted(set(item.segments)) if i in segments
        ] or transcript.segments
        utterance = Utterance(
            text=" ".join(s.text for s in spoken),
            start=spoken[0].start,
            end=spoken[-1].end,
        )

        references: list[SpokenReference] = []
        for position, span in enumerate(item.references):
            # 둘째 이후 범위가 다른 요청의 대상을 가리킨 말이면 덧붙은 것이므로 버린다.
            extra = position > 0 and span.last_word in main
            # 범위를 벗어난 단어 번호도 버린다.
            if not extra and 0 <= span.first_word <= span.last_word < len(words):
                chosen = words[span.first_word : span.last_word + 1]
                references.append(
                    SpokenReference(
                        said=" ".join(word.text for word in chosen),
                        start=chosen[-1].start,
                        end=chosen[-1].end,
                    )
                )

        if not references:
            # 가리킨 말이 없는 요청도 대상을 찾아 본다. 프레임은 발화 구간 전체에서 뽑는다.
            references = [
                SpokenReference(said=None, start=utterance.start, end=utterance.end)
            ]

        requests.append(
            SpokenRequest(
                action=item.action,
                goal=item.goal,
                utterance=utterance,
                references=references,
            )
        )

    return answer.context, requests
