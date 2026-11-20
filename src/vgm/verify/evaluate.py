"""Verify: 같은 질문을 두 조건의 기억에 던져 복원 정확도를 비교한다.

ground truth는 원본 영상을 보고 시스템과 독립적으로 정해 cases.json에 적는다.
채점도 기본은 사람이 한다. evaluate는 두 조건의 답을 report.json에 모아 두고,
사람이 그 파일의 human 항목에 true/false를 적은 뒤 다시 실행하면 정확도를 집계한다.
LLM 채점은 llm_judge=True일 때만 하고, 사람 채점과 섞이지 않게 llm 항목에 따로 적는다.
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import BaseModel, TypeAdapter

from vgm.config import Settings, get_settings
from vgm.providers.llm import MultimodalLLM, get_llm
from vgm.schemas import CONDITIONS, Condition
from vgm.transfer import answer_question

Judge = Literal["human", "llm"]


class EvalCase(BaseModel):
    id: str
    clip_id: str
    question: str
    expected_referent: str  # ground truth: 가리킨 대상
    expected_action: str  # ground truth: 지시 내용


class Verdict(BaseModel):
    """채점 결과. None은 아직 채점하지 않았다는 뜻이다."""

    referent_correct: bool | None = None
    action_correct: bool | None = None

    @property
    def done(self) -> bool:
        return self.referent_correct is not None and self.action_correct is not None


class ConditionResult(BaseModel):
    answer: list[str]
    human: Verdict = Verdict()  # 사람이 report.json에 직접 적는다
    llm: Verdict | None = None  # LLM 채점을 켰을 때만 채워진다


class CaseResult(BaseModel):
    case_id: str
    question: str
    results: dict[Condition, ConditionResult]


class Accuracy(BaseModel):
    judged: int  # 채점이 끝난 사례 수. 비율은 이 사례들만으로 계산한다
    referent: float
    action: float
    both: float


class EvalReport(BaseModel):
    cases: list[CaseResult]
    # 채점자별, 조건별 정확도. 채점된 사례가 하나도 없으면 항목이 없다.
    accuracy: dict[Judge, dict[Condition, Accuracy]]


class _JudgeAnswer(BaseModel):
    referent_correct: bool
    action_correct: bool


_SYSTEM = """\
과거 대화의 요청에 대한 질문의 답을 정답과 비교해 채점합니다.
답에 적힌 내용만 보고 판단합니다."""

_USER = """\
질문: {question}

정답
- 대상: {expected_referent}
- 지시 내용: {expected_action}

채점할 답:
{answer}

채점 기준
- referent_correct: 답이 정답과 같은 대상을 다른 후보와 구별되게 지목하면 true. 어느 것인지 알 수 없는 지시어만 있거나, 대상을 모른다고 했거나, 다른 대상을 지목하면 false.
- action_correct: 답의 지시 내용이 정답과 같은 뜻이면 true. 대상이 맞는지는 여기서 따지지 않습니다."""


def evaluate(
    cases_path: str | Path,
    *,
    llm_judge: bool = False,
    llm: MultimodalLLM | None = None,
    settings: Settings | None = None,
) -> EvalReport:
    """두 조건의 답을 cases 파일 옆 report.json에 모으고, 적혀 있는 채점으로 정확도를 낸다.

    report.json에 이미 있는 답과 채점은 그대로 두고, 없는 것만 새로 만든다.
    그래서 다시 실행해도 사람이 적은 채점이 지워지지 않고 LLM을 또 부르지도 않는다.
    기억을 다시 만들었다면 report.json을 지우고 실행해야 답이 새로 만들어진다.
    """
    settings = settings or get_settings()
    cases_path = Path(cases_path)
    report_path = cases_path.parent / "report.json"
    cases = TypeAdapter(list[EvalCase]).validate_json(cases_path.read_bytes())
    if not cases:
        raise ValueError(f"평가 사례가 없습니다: {cases_path}")

    previous: dict[str, CaseResult] = {}
    if report_path.exists():
        saved = EvalReport.model_validate_json(report_path.read_bytes())
        previous = {result.case_id: result for result in saved.cases}

    results = []
    for case in cases:
        old = previous.get(case.id)
        # 질문이 바뀐 사례는 예전 답과 채점을 쓰지 않는다.
        kept = old.results if old and old.question == case.question else {}
        per_condition: dict[Condition, ConditionResult] = {}
        for condition in CONDITIONS:
            result = kept.get(condition)
            if result is None:
                response = answer_question(
                    case.question,
                    condition,
                    clip_id=case.clip_id,
                    llm=llm,
                    settings=settings,
                )
                result = ConditionResult(answer=response.lines)
            if llm_judge and result.llm is None:
                llm = llm or get_llm(settings)
                result.llm = _judge(case, result.answer, llm)
            per_condition[condition] = result
        results.append(
            CaseResult(case_id=case.id, question=case.question, results=per_condition)
        )

    accuracy: dict[Judge, dict[Condition, Accuracy]] = {}
    for judge in ("human", "llm"):
        table = _accuracy(results, judge)
        if table:
            accuracy[judge] = table
    report = EvalReport(cases=results, accuracy=accuracy)
    report_path.write_text(report.model_dump_json(indent=2), encoding="utf-8")
    return report


def _judge(case: EvalCase, answer: list[str], llm: MultimodalLLM) -> Verdict:
    """LLM 채점. 어느 조건의 답인지는 알려 주지 않는다."""
    verdict = llm.generate(
        _SYSTEM,
        _USER.format(
            question=case.question,
            expected_referent=case.expected_referent,
            expected_action=case.expected_action,
            answer="\n".join(answer),
        ),
        _JudgeAnswer,
    )
    return Verdict(
        referent_correct=verdict.referent_correct,
        action_correct=verdict.action_correct,
    )


def _accuracy(results: list[CaseResult], judge: Judge) -> dict[Condition, Accuracy]:
    table: dict[Condition, Accuracy] = {}
    for condition in CONDITIONS:
        verdicts = [getattr(result.results[condition], judge) for result in results]
        done = [verdict for verdict in verdicts if verdict and verdict.done]
        if done:
            table[condition] = Accuracy(
                judged=len(done),
                referent=sum(v.referent_correct for v in done) / len(done),
                action=sum(v.action_correct for v in done) / len(done),
                both=sum(v.referent_correct and v.action_correct for v in done)
                / len(done),
            )
    return table


def format_report(report: EvalReport) -> str:
    """채점자별, 조건별 복원 정확도 요약."""
    lines = [f"사례 {len(report.cases)}건"]
    for judge, title in (("human", "사람 채점"), ("llm", "LLM 채점")):
        table = report.accuracy.get(judge)
        if table is None:
            if judge == "human":
                lines.append(
                    "사람 채점: 아직 없음. report.json의 human 항목에 "
                    "true/false를 적고 다시 실행하세요."
                )
            continue
        lines.append(title)
        for condition, accuracy in table.items():
            lines.append(
                f"  {condition:<12}{accuracy.judged}건   대상 {accuracy.referent:>4.0%}   "
                f"지시 내용 {accuracy.action:>4.0%}   둘 다 {accuracy.both:>4.0%}"
            )
    return "\n".join(lines)
