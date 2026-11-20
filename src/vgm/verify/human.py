"""Verify 사람 응답: 참가자가 사용자 페이지에서 남긴 기록을 저장하고 표로 모은다.

참가자는 실험 버전 하나로 절차를 따라간 뒤, 같은 페이지에서 그 클립의 객관식 문제
(data/eval/rq1/<clip_id>.json, 정답은 보여 주지 않음)를 풀고 선호도를 적는다.
기록은 data/eval/sessions/에 세션마다 파일 하나로 저장된다.

- RQ1 (정보 제공 형태): 버전 1 텍스트만, 2 이미지만, 3 그라운딩. VLM 표 1과 같은 문제로 사람 정답률을 낸다
- RQ2 (정보 제공 방식): 버전 4 동시, 5 점진 (표 2)
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from vgm.config import Settings, get_settings
from vgm.verify.rq1 import load_cases

Version = Literal[1, 2, 3, 4, 5]
# 버전 -> (어느 연구 질문, 조건 이름)
VERSIONS: dict[int, tuple[str, str]] = {
    1: ("RQ1", "텍스트만"),
    2: ("RQ1", "이미지만"),
    3: ("RQ1", "텍스트+그라운딩 이미지"),
    4: ("RQ2", "동시 제공"),
    5: ("RQ2", "점진 제공"),
}


class StepEvent(BaseModel):
    step_id: str
    event: Literal["shown", "image", "done"]  # 단계를 봄, 이미지를 열어 봄(점진), 완료 체크
    time: float  # 세션 시작부터 지난 초


class QuizAnswer(BaseModel):
    case_id: str
    choice: int | None  # 고른 보기 번호. 고르지 않았으면 None


class Session(BaseModel):
    participant: str
    version: Version
    clip_id: str
    seconds: float  # 절차를 시작해 마지막 단계를 마칠 때까지 (또는 기록을 낼 때까지)
    log: list[StepEvent] = []
    answers: list[QuizAnswer] = []
    preference: int | None = Field(default=None, ge=1, le=5)  # 1(별로) ~ 5(아주 좋음)
    comment: str = ""
    saved_at: str = ""


class Row(BaseModel):
    sessions: int
    answered: int
    correct: int
    accuracy: float | None
    preference: float | None
    seconds: float | None
    image_views: float | None  # 세션당 이미지를 열어 본 횟수 (점진 방식에서만 의미가 있다)


def sessions_folder(settings: Settings) -> Path:
    return settings.data_dir / "eval" / "sessions"


def quiz_for(clip_id: str, cases_dir: Path) -> list[dict]:
    """참가자에게 보여 줄 그 클립의 문제. 정답은 빼고 보낸다."""
    return [
        {"id": c.id, "question": c.question, "options": c.options}
        for c in load_cases(cases_dir)
        if c.clip_id == clip_id
    ]


def save_session(session: Session, settings: Settings) -> Path:
    folder = sessions_folder(settings)
    folder.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc)
    session = session.model_copy(update={"saved_at": now.isoformat(timespec="seconds")})
    safe = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in session.participant) or "p"
    path = folder / f"{now:%Y%m%d-%H%M%S-%f}-{safe}-v{session.version}.json"
    path.write_text(session.model_dump_json(indent=2), encoding="utf-8")
    return path


def summarize(cases_dir: str | Path, settings: Settings | None = None) -> dict[int, Row]:
    """저장된 세션을 버전별로 모은다. 정답은 RQ1 문제 파일에서 가져온다."""
    settings = settings or get_settings()
    answers = {c.id: c.answer for c in load_cases(cases_dir)}
    sessions = [
        Session.model_validate_json(p.read_text(encoding="utf-8"))
        for p in sorted(sessions_folder(settings).glob("*.json"))
    ]
    table: dict[int, Row] = {}
    for version in VERSIONS:
        group = [s for s in sessions if s.version == version]
        graded = [
            a.choice == answers[a.case_id]
            for s in group
            for a in s.answers
            if a.case_id in answers and a.choice is not None
        ]
        prefs = [s.preference for s in group if s.preference is not None]
        table[version] = Row(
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


def format_human(table: dict[int, Row], rq: str) -> str:
    """rq("RQ1" 또는 "RQ2")에 속한 버전만 표로."""
    def show(value: float | None, pattern: str) -> str:
        return "-" if value is None else format(value, pattern)

    title = "표 1-사람. RQ1 정보 제공 형태별 결과 (사람)" if rq == "RQ1" else "표 2. RQ2 정보 제공 방식별 결과 (사람)"
    lines = [title, "  조건                     세션  정답률        선호도(1-5)  평균 시간  이미지 열람"]
    for version, row in table.items():
        group, name = VERSIONS[version]
        if group != rq:
            continue
        lines.append(
            f"  {version} {name:<20}{row.sessions:>5}  "
            f"{row.correct:>3}/{row.answered:<3} {show(row.accuracy, '>5.0%')}  "
            f"{show(row.preference, '>8.2f')}     {show(row.seconds, '>6.1f')}초   {show(row.image_views, '>5.1f')}"
        )
    return "\n".join(lines)
