"""Represent 단계 정리: 숙련자의 설명 전사를 순서 있는 단계와 주의사항으로 구조화한다. 영상은 보지 않는다.

작업 이름, 지시, 이유, 결과 같은 값은 모두 모델 응답에서 온다. 특정 시나리오의 값을 코드에 두지 않는다.
발화 원문과 대상을 가리킨 말은 모델이 다시 적은 글이 아니라 전사에서 그대로 가져온다.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from vgm.providers.llm import MultimodalLLM
from vgm.schemas import Transcript, Utterance


class SpokenReference(BaseModel):
    """단계가 가리킨 것 하나에 대해 전사에서 알 수 있는 것."""

    said: str | None  # 대상을 가리킨 말. 없으면 None
    # 프레임을 뽑을 구간. 가리킨 말의 마지막 단어, 곧 대상을 부른 말을 하던 구간이다.
    # 앞쪽 단어는 쓰지 않는다. 지시어를 말할 때는 손이 아직 대상에 닿지 않았거나,
    # "그 옆에 있는 것"처럼 기준이 되는 다른 물체를 짚고 있을 수 있다.
    # 가리킨 말이 없으면 발화 구간 전체다.
    start: float
    end: float


class SpokenStep(BaseModel):
    """전사만으로 정리한 단계 또는 주의사항 하나."""

    caution: bool  # 순서와 상관없는 주의사항이면 True
    instruction: str
    reason: str | None
    result: str | None
    utterance: Utterance
    references: list[SpokenReference]  # 하나 이상


class SpokenProcedure(BaseModel):
    task: str
    goal: str | None
    context: str
    items: list[SpokenStep]  # 말한 순서대로. 단계와 주의사항이 섞여 있다


class _WordRange(BaseModel):
    first_word: int = Field(description="첫 단어 번호")
    last_word: int = Field(description="마지막 단어 번호")


class _ItemAnswer(BaseModel):
    kind: Literal["step", "caution"] = Field(
        description="step: 순서대로 해야 하는 작업 단계. caution: 순서와 상관없이 지켜야 하는 주의사항"
    )
    segments: list[int] = Field(description="이 단계가 담긴 발화 번호들")
    references: list[_WordRange] = Field(
        description="대상을 가리킨 말의 단어 번호 범위. 조작할 대상을 먼저, 결과를 확인할 곳을 그다음에. "
        "가리킨 말이 없으면 빈 배열"
    )
    instruction: str = Field(
        description="대상에 무엇을 하는지 짧게. 조건이나 값(몇 번, 어디까지)도 함께 적고, 대상을 가리킨 말은 넣지 않습니다"
    )
    reason: str | None = Field(description="화자가 말한 이유. 말하지 않았으면 null")
    result: str | None = Field(
        description="화자가 말한, 하고 나면 나타나는 결과. 말하지 않았으면 null"
    )


class _ProcedureAnswer(BaseModel):
    task: str = Field(description="무슨 작업의 절차인지 짧은 이름")
    goal: str | None = Field(description="작업 전체의 목적. 말하지 않았으면 null")
    context: str = Field(description="어떤 상황의 대화인지 한 문장")
    items: list[_ItemAnswer] = Field(
        description="말한 순서대로의 단계와 주의사항. 없으면 빈 배열"
    )


_SYSTEM = """\
숙련자가 장비 사용법이나 작업 절차를 설명한 전사를, 나중에 혼자서도 따라 할 수 있는 단계로 정리합니다.
전사에 있는 내용만 근거로 삼고, 전사에 없는 내용은 추측해서 채우지 않습니다."""

_USER = """\
숙련자의 설명 전사를 작업 단계와 주의사항으로 정리해 주세요.
전사는 발화마다 [발화 번호] 시작-끝(초): 발화 형식으로 적고, 그 아래 줄에 단어마다 번호를 붙여 다시 적은 것입니다.

예시 전사
[0] 0.0-0.8: 먼저 이거.
    단어: 0:먼저 1:이거.
[1] 1.0-2.2: 이 뚜껑을 열어.
    단어: 2:이 3:뚜껑을 4:열어.
[2] 2.5-4.0: 그러면 안에 빨간 불이 보여.
    단어: 5:그러면 6:안에 7:빨간 8:불이 9:보여.
[3] 4.5-7.0: 불 보이면 저기 오른쪽에 있는 것 중에 위에 거.
    단어: 10:불 11:보이면 12:저기 13:오른쪽에 14:있는 15:것 16:중에 17:위에 18:거.
[4] 7.3-8.0: 이거를 눌러.
    단어: 19:이거를 20:눌러.
[5] 8.5-11.0: 이게 예열 버튼이라서 이거 안 누르면 물이 안 데워져.
    단어: 21:이게 22:예열 23:버튼이라서 24:이거 25:안 26:누르면 27:물이 28:안 29:데워져.
[6] 11.5-13.0: 아 그리고 저기 뒤에 있는 손잡이.
    단어: 30:아 31:그리고 32:저기 33:뒤에 34:있는 35:손잡이.
[7] 13.2-15.0: 그건 뜨거우니까 맨손으로 잡으면 안 돼.
    단어: 36:그건 37:뜨거우니까 38:맨손으로 39:잡으면 40:안 41:돼.

예시 답의 items
[
  {{"kind": "step", "segments": [0, 1, 2], "references": [{{"first_word": 2, "last_word": 3}}, {{"first_word": 6, "last_word": 8}}], "instruction": "연다", "reason": null, "result": "안에 빨간 불이 보인다"}},
  {{"kind": "step", "segments": [3, 4, 5], "references": [{{"first_word": 12, "last_word": 18}}], "instruction": "빨간 불이 보이면 누른다", "reason": "예열 버튼이라 누르지 않으면 물이 데워지지 않는다", "result": null}},
  {{"kind": "caution", "segments": [6, 7], "references": [{{"first_word": 32, "last_word": 35}}], "instruction": "맨손으로 잡지 않는다", "reason": "뜨거워서", "result": null}}
]

예시에서 볼 점
- 단계 하나는 대상 하나에 하는 조작 하나입니다. 조작하는 대상이 바뀌면 반드시 새 단계입니다 (뚜껑을 연 단계와 위의 것을 누르는 단계는 따로).
- 숙련자는 한 단계를 여러 발화에 나눠 말하므로, 아래 것들은 따로 단계로 나누지 않고 그 단계에 합칩니다.
  - 같은 대상을 다시 부른 말: "먼저 이거." 뒤의 "이 뚜껑을", "위에 거." 뒤의 "이거를"
  - 하고 나면 나타나는 결과: "그러면 안에 빨간 불이 보여" → 그 단계의 result
  - 다음 단계를 시작할 조건: "불 보이면" → 다음 단계 instruction의 앞에 ("빨간 불이 보이면 누른다")
  - 대상이 무엇인지, 왜 하는지에 대한 설명: "이게 예열 버튼이라서 …" → 그 단계의 reason
- references는 화자가 대상을 가리킨 말입니다. 같은 대상은 한 번만, 그 대상을 가장 구체적으로 부른 말 하나를 적습니다 ("이거." 대신 "이 뚜껑을", "이거를" 대신 "저기 오른쪽에 있는 것 중에 위에 거.").
- references의 범위는 지시어나 위치에서 시작해 대상을 부른 말에서 끝납니다. 대상을 부른 말 뒤의 동작, 값, 서술("열어", "3까지 올려")과 앞의 접속사는 넣지 않습니다 (2~3 "이 뚜껑을"이지 2~4 "이 뚜껑을 열어."가 아닙니다).
- 조작할 대상을 먼저 적고, 화자가 결과를 확인할 곳을 따로 가리켰으면 그다음에 적습니다 ("안에 빨간 불이").
- 순서대로 하는 일이 아니라 늘 지켜야 하는 경고나 금지는 caution입니다. 대상을 소개한 발화와 금지한 발화를 하나로 합칩니다 (손잡이).
- reason은 화자가 말한 이유만 적습니다. "~하면" 같은 조건이나 "그다음에" 같은 연결어는 reason이 아닙니다.
- instruction은 화면에 띄울 짧은 지시이므로, 전사의 오타가 보이면 뜻에 맞게 고쳐 씁니다. references는 고치지 않습니다.

화자가 대상을 가리킨 말을 하던 순간의 영상에서 대상을 찾으므로, references의 범위를 정확히 잡습니다.

정리할 전사
{segments}"""


def extract_steps(transcript: Transcript, llm: MultimodalLLM) -> SpokenProcedure:
    """전사에서 작업 이름, 목적, 맥락과 단계·주의사항을 꺼낸다. 발화가 없으면 LLM을 부르지 않는다."""
    if not transcript.segments:
        return SpokenProcedure(task="", goal=None, context="", items=[])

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
        _SYSTEM, _USER.format(segments="\n".join(lines)), _ProcedureAnswer
    )

    # 항목마다 첫 범위가 그 항목의 조작 대상이다. 그 끝 단어들을 모아 둔다.
    main = {item.references[0].last_word for item in answer.items if item.references}
    items: list[SpokenStep] = []
    for item in answer.items:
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
            # 둘째 이후 범위가 다른 항목의 조작 대상을 가리킨 말이면 덧붙은 것이므로 버린다.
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
            # 가리킨 말이 없는 항목도 대상을 찾아 본다. 프레임은 발화 구간 전체에서 뽑는다.
            references = [
                SpokenReference(said=None, start=utterance.start, end=utterance.end)
            ]
        items.append(
            SpokenStep(
                caution=item.kind == "caution",
                instruction=item.instruction,
                reason=item.reason,
                result=item.result,
                utterance=utterance,
                references=references,
            )
        )
    return SpokenProcedure(
        task=answer.task, goal=answer.goal, context=answer.context, items=items
    )
