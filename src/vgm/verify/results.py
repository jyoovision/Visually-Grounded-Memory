"""Verify: 사람 실험(모의 CNC) 결과 요약. 데모 화면의 Verify 칸과 `vgm results`가 쓴다.

RQ1 (전이): 영상만(A) vs 안경 안내(B·C) — 완료율, 걸린 시간, 오류
RQ2 (제시 시점): 이미지 동시(B) vs 필요할 때(C) — 같은 지표
시간은 끝내지 못한 세션을 제한 시간(3분)으로 센다. 6명이라 통계 검정이 아니라 기술 통계다.
"""

from __future__ import annotations

from statistics import mean
from typing import Any

from vgm.config import Settings
from vgm.study.records import CONDITIONS, TASKS, load_records

LABELS = {"A": "영상만", "B": "안경 · 이미지 동시", "C": "안경 · 이미지 필요할 때"}
TASK_TITLES = {"check": "시작 전 점검", "tool": "공구 교체 준비", "dry": "시험 운전 준비"}


def _summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    if not rows:
        return {"n": 0, "completed": None, "time": None, "errors": None}
    return {
        "n": len(rows),
        "completed": round(sum(1 for r in rows if r.get("completed")) / len(rows), 3),
        "time": round(mean(r.get("duration_s") if r.get("completed") else r.get("limit_s", 180) for r in rows), 1),
        "errors": round(mean(r.get("errors", 0) for r in rows), 2),
    }


def study_results(settings: Settings) -> dict[str, Any]:
    # 시험용 참가자(TEST…)는 빼고 센다
    records = [r for r in load_records(settings) if r.get("task") in TASKS and r.get("condition") in CONDITIONS
               and not str(r.get("participant", "")).upper().startswith("TEST")]
    by = lambda **kw: [r for r in records if all(r.get(k) == v for k, v in kw.items())]  # noqa: E731
    return {
        "participants": sorted({r["participant"] for r in records}),
        "sessions": len(records),
        "conditions": {c: {"label": LABELS[c], **_summary(by(condition=c))} for c in CONDITIONS},
        "rq1": {"video": _summary(by(condition="A")),
                "glasses": _summary([r for r in records if r["condition"] in ("B", "C")])},
        "rq2": {"together": _summary(by(condition="B")), "on_demand": _summary(by(condition="C"))},
        "tasks": {t: {"title": TASK_TITLES[t], **{c: _summary(by(task=t, condition=c)) for c in CONDITIONS}} for t in TASKS},
        "latest": [  # 최근 세션 6개 (새것 먼저)
            {k: r.get(k) for k in ("participant", "session", "task", "condition", "completed", "duration_s", "errors", "saved_at")}
            for r in sorted(records, key=lambda r: r.get("saved_at", ""), reverse=True)[:6]
        ],
    }


def format_results(results: dict[str, Any]) -> str:
    def cell(s: dict[str, Any]) -> str:
        if not s["n"]:
            return "기록 없음"
        return f"n={s['n']} · 완료 {s['completed'] * 100:.0f}% · {s['time']}초 · 오류 {s['errors']}"
    lines = [f"참가자 {len(results['participants'])}명, 세션 {results['sessions']}개", ""]
    lines += [f"{c} {v['label']:<14} {cell(v)}" for c, v in results["conditions"].items()]
    lines += ["", f"RQ1 영상만      {cell(results['rq1']['video'])}", f"RQ1 안경        {cell(results['rq1']['glasses'])}",
              f"RQ2 이미지 동시 {cell(results['rq2']['together'])}", f"RQ2 필요할 때   {cell(results['rq2']['on_demand'])}"]
    return "\n".join(lines)
