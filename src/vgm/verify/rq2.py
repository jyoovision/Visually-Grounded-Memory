"""Verify RQ2: 정보를 어떤 방식으로 주어야 작업 수행에 더 도움이 되는가.

참가자가 사용자 페이지의 버전 4(동시: 문장과 이미지를 함께) 또는 버전 5(점진: 문장 먼저, 이미지는 요청할 때)로
절차를 따라간 뒤, 같은 페이지에서 그 클립의 RQ1 객관식 문제를 풀고 선호도를 적는다.
페이지가 그 기록을 서버로 보내면 data/eval/rq2/에 세션마다 파일 하나로 저장된다.
버전마다 정답률과 선호도, 걸린 시간을 모으면 표 2가 된다.
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from vgm.config import Settings, get_settings
from vgm.verify.rq1 import load_cases

Delivery = Literal["simultaneous", "progressive"]
DELIVERIES: tuple[Delivery, ...] = ("simultaneous", "progressive")


class StepEvent(BaseModel):
    step_id: str
    event: Literal["shown", "image", "done"]  # 단계를 봄, 이미지를 열어 봄(점진), 완료 체크
    time: float  # 세션 시작부터 지난 초


class QuizAnswer(BaseModel):
    case_id: str
    choice: int | None  # 고른 보기 번호. 고르지 않았으면 None


class Rq2Session(BaseModel):
    participant: str
    delivery: Delivery
    clip_id: str
    seconds: float  # 절차를 시작해 마지막 단계를 마칠 때까지 (또는 기록을 낼 때까지)
    log: list[StepEvent] = []
    answers: list[QuizAnswer] = []
    preference: int | None = Field(default=None, ge=1, le=5)  # 1(별로) ~ 5(아주 좋음)
    comment: str = ""
    saved_at: str = ""


class Rq2Row(BaseModel):
    sessions: int
    answered: int
    correct: int
    accuracy: float | None
    preference: float | None
    seconds: float | None
    image_views: float | None  # 세션당 이미지를 열어 본 횟수 (점진 방식에서만 의미가 있다)


def rq2_folder(settings: Settings) -> Path:
    return settings.data_dir / "eval" / "rq2"


def quiz_for(clip_id: str, cases_dir: Path) -> list[dict]:
    """참가자에게 보여 줄 그 클립의 문제. 정답은 빼고 보낸다."""
    cases = load_cases(cases_dir)
    return [
        {"id": c.id, "question": c.question, "options": c.options}
        for c in cases
        if c.clip_id == clip_id
    ]


def save_session(session: Rq2Session, settings: Settings) -> Path:
    folder = rq2_folder(settings)
    folder.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc)
    session = session.model_copy(update={"saved_at": now.isoformat(timespec="seconds")})
    safe = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in session.participant) or "p"
    path = folder / f"{now:%Y%m%d-%H%M%S-%f}-{safe}-{session.delivery}.json"
    path.write_text(session.model_dump_json(indent=2), encoding="utf-8")
    return path


def summarize_rq2(
    cases_dir: str | Path, settings: Settings | None = None
) -> dict[Delivery, Rq2Row]:
    """저장된 세션을 모아 버전별로 집계한다 (표 2). 정답은 RQ1 문제 파일에서 가져온다."""
    settings = settings or get_settings()
    answers = {c.id: c.answer for c in load_cases(cases_dir)}
    sessions = [
        Rq2Session.model_validate_json(p.read_text(encoding="utf-8"))
        for p in sorted(rq2_folder(settings).glob("*.json"))
    ]
    table: dict[Delivery, Rq2Row] = {}
    for delivery in DELIVERIES:
        group = [s for s in sessions if s.delivery == delivery]
        graded = [
            a.choice == answers[a.case_id]
            for s in group
            for a in s.answers
            if a.case_id in answers and a.choice is not None
        ]
        prefs = [s.preference for s in group if s.preference is not None]
        table[delivery] = Rq2Row(
            sessions=len(group),
            answered=len(graded),
            correct=sum(graded),
            accuracy=sum(graded) / len(graded) if graded else None,
            preference=sum(prefs) / len(prefs) if prefs else None,
            seconds=sum(s.seconds for s in group) / len(group) if group else None,
            image_views=sum(sum(e.event == "image" for e in s.log) for s in group) / len(group)
            if group
            else None,
        )
    return table


NAMES = {"simultaneous": "동시 제공", "progressive": "점진 제공"}


def format_rq2(table: dict[Delivery, Rq2Row]) -> str:
    def show(value: float | None, pattern: str) -> str:
        return "-" if value is None else format(value, pattern)

    lines = ["표 2. RQ2 정보 제공 방식별 결과 (사람)"]
    lines.append("  방식        세션  정답률        선호도(1-5)  평균 시간  이미지 열람")
    for delivery, row in table.items():
        lines.append(
            f"  {NAMES[delivery]:<9}{row.sessions:>5}  "
            f"{row.correct:>3}/{row.answered:<3} {show(row.accuracy, '>5.0%')}  "
            f"{show(row.preference, '>8.2f')}     {show(row.seconds, '>6.1f')}초   {show(row.image_views, '>5.1f')}"
        )
    return "\n".join(lines)
