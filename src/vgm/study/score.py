"""사람 실험의 조건 배정, 채점, 결과 표.

배정: 참가자마다 과제와 안경 조건의 짝을 돌려 정한다 (라틴 방격).
- RQ1 과제(A, B, C)에는 텍스트만 / 이미지만 / 그라운딩을 하나씩
- RQ2 과제(D, E)에는 동시 / 점진을 하나씩
- k번째로 배정된 참가자는 i번째 과제에 (i + k)번째 조건을 받는다. 그래서 참가자가 조건 수만큼 모이면
  모든 과제가 모든 조건으로 한 번씩 풀린다 (RQ1은 3명, RQ2는 2명마다).
배정은 data/study/assignments.json에 참가자 이름별로 남는다 (참가자 이름이 들어 있어 저장소에 올리지 않음).

채점: 참가자가 과제마다 제출한 기록(records/)의 답을 과제 정의의 정답(answer)과 맞춘다.
- Q1 (pick, 어느 것): 고른 물건이 정답인가
- Q2 (set, 얼마나): 맞춘 값이 정답인가
- 성공: 그 과제의 질문을 모두 맞혔는가
같은 과제를 여러 번 제출했으면 마지막 제출을 쓴다. 연습 과제는 표에 넣지 않는다.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from vgm.config import Settings
from vgm.study.tasks import load_tasks, records_folder

# 연구 질문마다 조건 (식별자, 표에 쓰는 이름). 순서가 배정 순서다.
CONDITIONS: dict[str, list[tuple[str, str]]] = {
    "RQ1": [("text_only", "텍스트만 (버전 1)"), ("image_only", "이미지만 (버전 2)"), ("grounded", "그라운딩 (버전 3)")],
    "RQ2": [("simultaneous", "동시 (버전 4)"), ("progressive", "점진 (버전 5)")],
}
CONDITION_NAMES = {key: name for conditions in CONDITIONS.values() for key, name in conditions}
QUESTION_NAMES = {"pick": "Q1 어느 것", "set": "Q2 얼마나"}


def assignments_path(settings: Settings) -> Path:
    return settings.data_dir / "study" / "assignments.json"


def load_assignments(settings: Settings) -> dict[str, dict[str, str]]:
    """{참가자: {과제 id: 조건}}. 배정한 순서대로."""
    path = assignments_path(settings)
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def assign(participant: str, settings: Settings) -> dict[str, str]:
    """참가자에게 과제별 조건을 정한다. 이미 배정된 참가자면 그대로 돌려준다."""
    participant = participant.strip()
    if not participant:
        raise ValueError("참가자 이름이 비어 있습니다.")
    assignments = load_assignments(settings)
    if participant in assignments:
        return assignments[participant]
    k = len(assignments)  # 이 참가자가 몇 번째인가 (0부터)
    plan: dict[str, str] = {}
    tasks = load_tasks(settings)
    for rq, conditions in CONDITIONS.items():
        for i, task in enumerate(t for t in tasks if t["rq"] == rq):
            plan[task["id"]] = conditions[(i + k) % len(conditions)][0]
    assignments[participant] = plan
    path = assignments_path(settings)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(assignments, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return plan


def latest_records(settings: Settings) -> dict[tuple[str, str], dict[str, Any]]:
    """{(참가자, 과제 id): 마지막으로 제출한 기록}. 파일 이름이 <과제>-<시각>이라 이름 순서가 시간 순서다."""
    latest: dict[tuple[str, str], dict[str, Any]] = {}
    folder = records_folder(settings)
    for path in sorted(folder.glob("*/*.json")) if folder.exists() else []:
        record = json.loads(path.read_text(encoding="utf-8"))
        latest[(record["participant"], record["task"])] = {**record, "file": path.name}
    return latest


def score_record(task: dict[str, Any], record: dict[str, Any]) -> dict[str, Any]:
    """질문마다 맞았는지. 제출하지 않은 질문은 틀린 것으로 본다."""
    given = {a["question"]: a for a in record.get("answers", [])}
    result: dict[str, Any] = {}
    for q in task["questions"]:
        answer = given.get(q["id"])
        result[q["type"]] = {
            "correct": answer is not None and answer["value"] == q["answer"],
            "given": answer["answer_text"] if answer else None,
        }
    result["success"] = all(v["correct"] for v in result.values())
    return result


def build_report(settings: Settings) -> dict[str, Any]:
    """채점한 줄과, 연구 질문별 조건마다 정답 수를 모은 표."""
    tasks = {t["id"]: t for t in load_tasks(settings)}
    assignments = load_assignments(settings)
    rows, unassigned = [], []
    for (participant, task_id), record in sorted(latest_records(settings).items()):
        task = tasks.get(task_id)
        if task is None or task["rq"] not in CONDITIONS:
            continue  # 연습이나 지워진 과제
        condition = assignments.get(participant, {}).get(task_id)
        if condition is None:
            unassigned.append({"participant": participant, "task": task_id})
            continue
        rows.append({
            "participant": participant, "task": task_id, "place": task["place"], "rq": task["rq"],
            "condition": condition, **score_record(task, record),
        })
    tables = {}
    for rq, conditions in CONDITIONS.items():
        table = []
        for key, name in conditions:
            mine = [r for r in rows if r["rq"] == rq and r["condition"] == key]
            table.append({
                "condition": key, "name": name, "n": len(mine),
                "pick": sum(r["pick"]["correct"] for r in mine),
                "set": sum(r["set"]["correct"] for r in mine),
                "success": sum(r["success"] for r in mine),
            })
        tables[rq] = table
    return {"tables": tables, "rows": rows, "unassigned": unassigned, "participants": list(assignments)}


def format_report(report: dict[str, Any]) -> str:
    """결과 표 두 개(RQ1, RQ2)와 참가자별 채점을 마크다운 표로."""

    def rate(k: int, n: int) -> str:
        return f"{k}/{n} ({k / n:.0%})" if n else "-"

    out = []
    for rq, title in (("RQ1", "RQ1: 어떤 형태의 기억이 정확한 재현을 돕는가"), ("RQ2", "RQ2: 이미지를 언제 보여 줄 것인가")):
        out += [f"## {title}", "", "| 조건 | 과제 수 | Q1 어느 것 | Q2 얼마나 | 둘 다 맞음 |", "| --- | --- | --- | --- | --- |"]
        for row in report["tables"][rq]:
            n = row["n"]
            out.append(f"| {row['name']} | {n} | {rate(row['pick'], n)} | {rate(row['set'], n)} | {rate(row['success'], n)} |")
        out.append("")
    out += ["## 참가자별", "", "| 참가자 | 과제 | 조건 | Q1 어느 것 | Q2 얼마나 | 성공 |", "| --- | --- | --- | --- | --- | --- |"]
    mark = lambda v: ("✓ " if v["correct"] else "✗ ") + (v["given"] or "(제출 안 함)")
    for r in report["rows"]:
        out.append(f"| {r['participant']} | {r['task']} {r['place'].split(' · ')[0]} | {CONDITION_NAMES[r['condition']]} | {mark(r['pick'])} | {mark(r['set'])} | {'✓' if r['success'] else '✗'} |")
    if not report["rows"]:
        out.append("| (아직 제출한 기록이 없습니다) | | | | | |")
    if report["unassigned"]:
        missing = ", ".join(f"{u['participant']}/{u['task']}" for u in report["unassigned"])
        out += ["", f"조건이 배정되지 않아 빠진 기록: {missing}. `vgm study assign <참가자>`로 배정한 뒤 다시 실행하세요."]
    return "\n".join(out) + "\n"


def format_assignment(participant: str, plan: dict[str, str], settings: Settings) -> str:
    """실험자가 볼 배정표: 과제 순서대로 안경에 띄울 조건."""
    tasks = {t["id"]: t for t in load_tasks(settings)}
    lines = [f"{participant}: 과제마다 안경에 띄울 조건"]
    number = 0
    for task_id, task in tasks.items():
        if task["rq"] == "practice":
            lines.append(f"  연습    {task['place'].split(' · ')[0]:<8} 그라운딩 (버전 3, 집계 안 함)")
            continue
        number += 1
        condition = plan.get(task_id)
        lines.append(f"  과제 {number}  {task['place'].split(' · ')[0]:<8} {CONDITION_NAMES.get(condition, '(배정 없음)')}  [{task['rq']}]")
    return "\n".join(lines)
