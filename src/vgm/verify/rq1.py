"""Verify RQ1: 어떤 형태로 정보를 주어야 작업 수행에 더 도움이 되는가.

클립마다 사람이 만든 객관식 문제(data/eval/rq1/<clip_id>.json)를, 기억을 모르는 VLM에게 풀게 한다.
VLM은 문제 앞에 "다음 정보가 주어졌습니다"로, 그 조건의 파일(memories/<clip_id>/conditions/)에 담긴
내용, 곧 안경 화면이 그 조건에서 보여 주는 것만 받는다.
조건(text_only / image_only / grounded)마다 정답률을 내면 표 1이 된다.

문제와 정답은 영상을 보고 사람이 정한다. 시스템이 만든 기억에서 문제를 만들면,
기억이 틀렸을 때 문제도 같이 틀려 비교가 되지 않는다.
"""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel, Field

from vgm.config import Settings, get_settings
from vgm.memory_store import load_condition, load_memory, load_scene
from vgm.presentation import present as present_memory
from vgm.providers.llm import LabeledImage, MultimodalLLM, get_llm
from vgm.schemas import PRESENTATIONS, Presentation


class Rq1Question(BaseModel):
    id: str
    question: str
    options: list[str]  # 보기. 2개 이상
    answer: int  # 정답 보기 번호 (1부터)
    # 문제 앞에 보여 줄 단계와 주의사항 (예: ["s1", "s2", "c1"]). 비우면 클립의 전부
    show: list[str] | None = None


class Rq1File(BaseModel):
    """클립 하나의 문제 파일 (data/eval/rq1/<clip_id>.json)."""

    clip_id: str
    questions: list[Rq1Question]


class Rq1Case(Rq1Question):
    clip_id: str


def load_cases(cases_dir: str | Path) -> list[Rq1Case]:
    """폴더 안의 클립별 문제 파일을 모두 읽는다."""
    cases = []
    for path in sorted(Path(cases_dir).glob("*.json")):
        file = Rq1File.model_validate_json(path.read_bytes())
        cases.extend(Rq1Case(clip_id=file.clip_id, **q.model_dump()) for q in file.questions)
    return cases


class Rq1Trial(BaseModel):
    presentation: Presentation
    repeat: int
    choice: int | None  # VLM이 고른 보기 번호. 범위를 벗어난 답이면 None
    correct: bool
    reason: str


class Rq1CaseResult(BaseModel):
    case_id: str
    clip_id: str
    question: str
    trials: list[Rq1Trial]


class Rq1Score(BaseModel):
    trials: int
    correct: int
    accuracy: float


class Rq1Report(BaseModel):
    model: str
    cases: list[Rq1CaseResult]
    table: dict[Presentation, Rq1Score]  # 표 1


class _Choice(BaseModel):
    reason: str = Field(description="주어진 정보에서 무엇을 보고 골랐는지 한두 문장")
    choice: int = Field(description="고른 보기 번호")


_SYSTEM = """\
당신은 작업 현장에 처음 온 사람입니다. 숙련자가 남긴 안내 정보만 보고 문제를 풉니다.
주어진 정보만 근거로 삼습니다. 정보로 알 수 없으면 가장 그럴듯한 보기를 고릅니다."""

_USER = """\
다음 정보가 주어졌습니다.
{given}

문제: {question}
보기
{options}

보기 번호 하나를 고르세요."""


def present(
    case: Rq1Case, presentation: Presentation, settings: Settings
) -> tuple[str, list[LabeledImage]]:
    """문제 앞에 줄 정보: 그 조건의 파일에 담긴, 안경 화면이 보여 주는 문장과 이미지."""
    shown = load_condition(case.clip_id, presentation, settings)
    if shown is None:
        memory = load_memory(case.clip_id, settings)
        if memory is None:
            raise FileNotFoundError(f"{case.clip_id}의 기억이 없습니다. 먼저 vgm represent를 실행하세요.")
        shown = present_memory(memory, load_scene(case.clip_id, settings), presentation, settings)
    views = [
        view for view in shown.steps
        if case.show is None or view.id.rsplit("-", 1)[-1] in case.show
    ]

    lines = [f"작업: {shown.title}"] if shown.title else []
    images: list[LabeledImage] = []
    for view in views:
        lines.extend(view.lines)
        if view.image:
            label = f"[{view.lines[0]} 이미지]"
            images.append((label, settings.resolve(view.image)))
            lines.append(f"{label} (아래에 첨부)")
    return "\n".join(lines), images


def run_rq1(
    cases_dir: str | Path,
    *,
    repeats: int = 1,
    llm: MultimodalLLM | None = None,
    model: str | None = None,
    settings: Settings | None = None,
) -> Rq1Report:
    """모든 문제를 세 조건으로 repeats번씩 풀게 하고, 결과를 문제 폴더 옆 rq1_report.json에 쓴다."""
    settings = settings or get_settings()
    cases_dir = Path(cases_dir)
    cases = load_cases(cases_dir)
    if not cases:
        raise ValueError(f"RQ1 문제가 없습니다: {cases_dir}/<clip_id>.json")
    llm = llm or get_llm(settings, model)
    model_name = model or settings.llm_model or type(llm).__name__

    results = []
    for case in cases:
        options = "\n".join(f"{i}. {text}" for i, text in enumerate(case.options, 1))
        trials = []
        for presentation in PRESENTATIONS:
            given, images = present(case, presentation, settings)
            for repeat in range(1, repeats + 1):
                answer = llm.generate(
                    _SYSTEM,
                    _USER.format(given=given, question=case.question, options=options),
                    _Choice,
                    images=images,
                )
                choice = answer.choice if 1 <= answer.choice <= len(case.options) else None
                trials.append(
                    Rq1Trial(
                        presentation=presentation,
                        repeat=repeat,
                        choice=choice,
                        correct=choice == case.answer,
                        reason=answer.reason,
                    )
                )
        results.append(
            Rq1CaseResult(
                case_id=case.id, clip_id=case.clip_id, question=case.question, trials=trials
            )
        )

    table = {}
    for presentation in PRESENTATIONS:
        done = [t for r in results for t in r.trials if t.presentation == presentation]
        correct = sum(t.correct for t in done)
        table[presentation] = Rq1Score(
            trials=len(done), correct=correct, accuracy=correct / len(done) if done else 0.0
        )
    report = Rq1Report(model=model_name, cases=results, table=table)
    (cases_dir.parent / "rq1_report.json").write_text(
        report.model_dump_json(indent=2), encoding="utf-8"
    )
    return report


NAMES = {"text_only": "텍스트만", "image_only": "이미지만", "grounded": "텍스트+그라운딩 이미지"}


def format_rq1(report: Rq1Report) -> str:
    lines = [f"표 1. RQ1 정보 제공 형태별 정답률 (풀이 모델: {report.model}, 문제 {len(report.cases)}개)"]
    for presentation, score in report.table.items():
        lines.append(
            f"  {NAMES[presentation]:<16}{score.correct:>3}/{score.trials:<3} {score.accuracy:>5.0%}"
        )
    return "\n".join(lines)
