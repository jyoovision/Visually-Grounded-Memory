"""사람 실험: 조건 배정(라틴 방격), 채점, 결과 표."""

from __future__ import annotations

import json

from vgm.cli import main
from vgm.study.score import assign, build_report, format_report, load_assignments
from vgm.study.tasks import save_record


def _task(task_id: str, rq: str) -> dict:
    questions = [{"id": "q1", "type": "pick", "choices": ["a", "b", "c"], "answer": "b"}]
    if rq != "practice":
        questions.append({"id": "q2", "type": "set", "object": "knob", "answer": "중"})
    return {"id": task_id, "rq": rq, "theme": "kitchen", "place": f"{task_id}가게 · 둘째 날", "story": "?",
            "mission": "?", "ask": "?", "objects": [], "questions": questions}


def _write_tasks(settings) -> None:
    folder = settings.data_dir / "study" / "tasks"
    folder.mkdir(parents=True)
    for task_id, rq in (("P", "practice"), ("A", "RQ1"), ("B", "RQ1"), ("C", "RQ1"), ("D", "RQ2"), ("E", "RQ2")):
        (folder / f"{task_id}.json").write_text(json.dumps(_task(task_id, rq)), encoding="utf-8")


def _submit(settings, participant: str, task: str, pick: str, value: str | None) -> None:
    answers = [{"question": "q1", "type": "pick", "value": pick, "answer_text": pick}]
    if value is not None:
        answers.append({"question": "q2", "type": "set", "value": value, "answer_text": value})
    save_record({"participant": participant, "task": task, "answers": answers}, settings)


def test_conditions_rotate_so_every_task_meets_every_condition(settings):
    _write_tasks(settings)
    plans = [assign(name, settings) for name in ("P01", "P02", "P03")]
    assert plans[0] == {"A": "text_only", "B": "image_only", "C": "grounded", "D": "simultaneous", "E": "progressive"}
    # 세 명이면 RQ1 과제마다 세 조건이 한 번씩, 두 명마다 RQ2 과제마다 두 조건이 한 번씩
    for task in "ABC":
        assert sorted(p[task] for p in plans) == ["grounded", "image_only", "text_only"]
    assert {plans[0]["D"], plans[1]["D"]} == {"simultaneous", "progressive"}
    # 다시 배정해도 바뀌지 않는다
    assert assign("P02", settings) == plans[1] and list(load_assignments(settings)) == ["P01", "P02", "P03"]


def test_report_scores_latest_submission_per_question(settings):
    _write_tasks(settings)
    assign("P01", settings)  # A 텍스트만, B 이미지만, C 그라운딩, D 동시, E 점진
    _submit(settings, "P01", "P", "a", None)          # 연습은 표에 넣지 않는다
    _submit(settings, "P01", "A", "a", "중")          # 텍스트만: 어느 것 ✗, 얼마나 ✓
    _submit(settings, "P01", "B", "b", "강")          # 처음 제출은 버리고
    _submit(settings, "P01", "B", "b", "약")          # 마지막 제출: 어느 것 ✓, 얼마나 ✗
    _submit(settings, "P01", "C", "b", "중")          # 그라운딩: 둘 다 ✓
    _submit(settings, "P01", "D", "b", "중")
    _submit(settings, "P02", "A", "b", "중")          # 배정 안 된 참가자는 따로 알린다

    report = build_report(settings)
    rq1 = {row["condition"]: row for row in report["tables"]["RQ1"]}
    assert (rq1["text_only"]["pick"], rq1["text_only"]["set"], rq1["text_only"]["success"]) == (0, 1, 0)
    assert (rq1["image_only"]["pick"], rq1["image_only"]["set"]) == (1, 0)
    assert (rq1["grounded"]["n"], rq1["grounded"]["success"]) == (1, 1)
    rq2 = {row["condition"]: row for row in report["tables"]["RQ2"]}
    assert rq2["simultaneous"]["success"] == 1 and rq2["progressive"]["n"] == 0
    assert report["unassigned"] == [{"participant": "P02", "task": "A"}]

    text = format_report(report)
    assert "| 텍스트만 (버전 1) | 1 | 0/1 (0%) | 1/1 (100%) | 0/1 (0%) |" in text
    assert "| 점진 (버전 5) | 0 | - | - | - |" in text
    assert "P02/A" in text


def test_study_commands(settings, monkeypatch, capsys):
    _write_tasks(settings)
    monkeypatch.setattr("vgm.cli.get_settings", lambda: settings)
    assert main(["study", "assign", "P01"]) == 0
    assert "과제 1  A가게" in capsys.readouterr().out
    assert main(["study", "report"]) == 0
    assert "## RQ1" in capsys.readouterr().out
    assert (settings.data_dir / "study" / "report.md").exists()
