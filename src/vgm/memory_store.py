"""기억 저장소. Represent가 쓰고 Transfer가 읽는다.

조건별, 클립별로 JSON 파일 하나: memories/<condition>/<clip_id>.json
grounded 조건의 물체 목록(scene.json)과 근거 프레임은 memories/grounded/<clip_id>/ 폴더에 둔다.
근거 프레임마다 물체의 위치를 사각형으로 그린 이미지(.box.jpg)가 옆에 함께 있을 수 있다.
"""

from __future__ import annotations

from pathlib import Path

from vgm.config import Settings
from vgm.schemas import ClipMemory, Condition, Scene


def grounded_folder(clip_id: str, settings: Settings) -> Path:
    """클립 하나의 물체 목록(scene.json)과 근거 프레임이 들어가는 폴더."""
    return settings.memories_dir / "grounded" / clip_id


def boxed_frame(frame: str) -> str:
    """근거 프레임에 물체의 사각형을 그려 둔 이미지의 경로. 근거 프레임 옆에 둔다."""
    return frame.removesuffix(".jpg") + ".box.jpg"


def save_scene(scene: Scene, settings: Settings, folder: Path | None = None) -> None:
    """folder를 주면 그곳에 쓴다. Represent가 임시 폴더에 만들 때 쓴다."""
    folder = folder or grounded_folder(scene.clip_id, settings)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "scene.json").write_text(
        scene.model_dump_json(indent=2), encoding="utf-8"
    )


def load_scene(clip_id: str, settings: Settings) -> Scene | None:
    """클립의 물체 목록. 프레임을 본 적이 없는 클립이면 None."""
    path = grounded_folder(clip_id, settings) / "scene.json"
    if not path.exists():
        return None
    return Scene.model_validate_json(path.read_text(encoding="utf-8"))


def save_memory(memory: ClipMemory, settings: Settings) -> None:
    path = settings.memories_dir / memory.condition / f"{memory.clip_id}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(memory.model_dump_json(indent=2), encoding="utf-8")


def load_memories(
    condition: Condition,
    settings: Settings,
    clip_id: str | None = None,
) -> list[ClipMemory]:
    """해당 조건의 기억을 모두 읽는다. clip_id를 주면 그 클립의 기억만 읽는다."""
    folder = settings.memories_dir / condition
    if clip_id is not None:
        paths = [folder / f"{clip_id}.json"]
    else:
        paths = sorted(folder.glob("*.json"))
    return [
        ClipMemory.model_validate_json(path.read_text(encoding="utf-8"))
        for path in paths
        if path.exists()
    ]
