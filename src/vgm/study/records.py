"""사람 실험 기록 저장. 모의 CNC 실험 화면(/study)이 세션 하나가 끝날 때마다 보낸다.

data/study/records/<참가자>/cnc-<문제>-<시각>.json. 같은 세션을 다시 하면 새 파일로 남는다 (덮어쓰지 않는다).
참가자 기록은 개인 정보라 저장소에 올리지 않는다 (.gitignore).
"""

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from vgm.config import Settings, write_text_atomic

TASKS = ("check", "tool", "dry")  # cnc.html의 실험 문제 1·2·3
CONDITIONS = ("A", "B", "C")  # A 영상만 · B 안경, 이미지 동시 · C 안경, 이미지 필요할 때


def records_folder(settings: Settings) -> Path:
    return settings.data_dir / "study" / "records"


def save_record(record: dict[str, Any], settings: Settings) -> Path:
    """세션 기록 하나를 저장한다."""
    participant = _safe(record.get("participant", ""))
    task = str(record.get("task") or "")
    if not participant:
        raise ValueError("참가자가 있어야 합니다.")
    if task not in TASKS:
        raise ValueError(f"없는 실험 문제입니다: {task}")
    folder = records_folder(settings) / participant
    folder.mkdir(parents=True, exist_ok=True)
    saved_at = datetime.now()
    path = folder / f"cnc-{task}-{saved_at:%Y%m%d-%H%M%S-%f}.json"
    data = {**record, "participant": str(record["participant"]).strip(), "saved_at": saved_at.isoformat(timespec="seconds")}
    write_text_atomic(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    return path


def load_records(settings: Settings) -> list[dict[str, Any]]:
    """저장된 모든 세션 기록. 같은 참가자·세션을 여러 번 했으면 마지막 것만 쓴다."""
    latest: dict[tuple[str, Any], dict[str, Any]] = {}
    for path in sorted(records_folder(settings).glob("*/cnc-*.json")):
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        key = (record.get("participant"), record.get("session"))
        if key not in latest or record.get("saved_at", "") >= latest[key].get("saved_at", ""):
            latest[key] = record
    return list(latest.values())


def _safe(name: str) -> str:
    """파일 이름으로 쓸 수 있게: 글자, 숫자, -, _ 만 남긴다 (한글 이름도 된다)."""
    return re.sub(r"[^\w-]", "", str(name).strip())[:40]
