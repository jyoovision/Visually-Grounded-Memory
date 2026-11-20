"""과제 정의 읽기. 과제는 data/study/tasks/<id>.json 하나씩이다.

과제 정의에는 장면의 물건들(objects), 상황 카드(place, story, mission, ask), 질문(questions),
연결된 숙련자 시연 클립(clip_id)이 들어 있다. 연습 과제(P)가 맨 앞에 오고, 나머지는 id 순서다.

질문은 정답이 하나씩이다.
- pick: 보기 물건(choices) 중 하나를 고른다. answer는 고를 물건의 id ("jar2")
- set: 조작부(object)를 눌러 값을 맞춘다. answer는 그 값 ("중")
answer는 장비 화면에 보내지 않는다 (for_device).

참가자가 제출한 기록은 data/study/records/<참가자>/<과제>-<시각>.json에 하나씩 저장한다.
기록에는 질문마다 제출한 답과 클릭 순서가 있고, 시간은 없다. 채점은 나중에 answer와 비교해 따로 한다.
"""

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from vgm.config import Settings

REQUIRED = ("id", "rq", "theme", "place", "story", "mission", "ask", "objects", "questions")


def tasks_folder(settings: Settings) -> Path:
    return settings.data_dir / "study" / "tasks"


def load_tasks(settings: Settings) -> list[dict[str, Any]]:
    tasks = []
    for path in sorted(tasks_folder(settings).glob("*.json")):
        task = json.loads(path.read_text(encoding="utf-8"))
        missing = [key for key in REQUIRED if key not in task]
        if missing:
            raise ValueError(f"과제 정의에 {', '.join(missing)}이(가) 없습니다: {path}")
        tasks.append(task)
    return sorted(tasks, key=lambda t: (t["rq"] != "practice", t["id"]))


def missing_answers(task: dict[str, Any], answers: list[dict[str, Any]]) -> list[str]:
    """답하지 않은(또는 값이 빈) 질문의 id 목록. 비어 있으면 모두 답한 것이다."""
    given = {a.get("question"): a.get("value") for a in answers}
    return [q["id"] for q in task["questions"] if given.get(q["id"]) in (None, "")]


def records_folder(settings: Settings) -> Path:
    return settings.data_dir / "study" / "records"


def save_record(record: dict[str, Any], settings: Settings) -> Path:
    """제출된 기록 하나를 저장한다. 같은 과제를 다시 하면 새 파일로 남는다 (덮어쓰지 않는다)."""
    participant = _safe(record["participant"])
    task = _safe(record["task"])
    if not participant or not task:
        raise ValueError("참가자와 과제가 있어야 합니다.")
    folder = records_folder(settings) / participant
    folder.mkdir(parents=True, exist_ok=True)
    saved_at = datetime.now()
    path = folder / f"{task}-{saved_at:%Y%m%d-%H%M%S-%f}.json"
    data = {**record, "participant": record["participant"].strip(), "saved_at": saved_at.isoformat(timespec="seconds")}
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def _safe(name: str) -> str:
    """파일 이름으로 쓸 수 있게: 글자, 숫자, -, _ 만 남긴다 (한글 이름도 된다)."""
    return re.sub(r"[^\w-]", "", str(name).strip())[:40]


def for_device(task: dict[str, Any]) -> dict[str, Any]:
    """장비 화면에 보낼 과제: 질문의 정답(answer)을 뺀다."""
    questions = [{k: v for k, v in q.items() if k != "answer"} for q in task["questions"]]
    return {**task, "questions": questions}
