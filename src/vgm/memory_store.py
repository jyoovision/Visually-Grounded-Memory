"""기억 저장소. Represent가 쓰고 Transfer와 Verify가 읽는다.

클립마다 폴더 하나: memories/<clip_id>/
- memory.json           기억 원본 (ClipMemory)
- scene.json            프레임에서 찾은 물체 목록
- frames/               근거 프레임 (s1-0.jpg)과 물체에 사각형을 그린 것 (s1-0.box.jpg)
- conditions/           실험 조건(보여 주는 방식)마다 사람에게 보여 줄 내용
                        (text_only.json, image_only.json, grounded.json, grounded_text.json)
- demo.json             데모에서 쓰는 자연스러운 안내 문장 (처음 쓸 때 만들어 둔다)

클립 폴더를 옮기거나 지우면 그 클립의 기억이 통째로 옮겨지거나 지워진다.
memories/ 바로 아래에서 memory.json이 있는 폴더만 기억으로 읽으므로, _backup/ 같은 폴더는 읽지 않는다.
"""

from __future__ import annotations

import sys
from pathlib import Path

from pydantic import BaseModel, ValidationError

from vgm.config import Settings
from vgm.schemas import ClipMemory, Presentation, PresentedProcedure, Scene, SceneObject

MEMORY = "memory.json"
SCENE = "scene.json"
FRAMES = "frames"
CONDITIONS = "conditions"


def memory_folder(clip_id: str, settings: Settings) -> Path:
    """클립 하나의 기억이 들어가는 폴더."""
    return settings.memories_dir / clip_id


def boxed_frame(frame: str) -> str:
    """근거 프레임에 물체의 사각형을 그려 둔 이미지의 경로. 근거 프레임 옆에 둔다."""
    return frame.removesuffix(".jpg") + ".box.jpg"


def save_memory(
    memory: ClipMemory, scene: Scene, settings: Settings, folder: Path | None = None
) -> None:
    """기억과 물체 목록을 쓴다. folder를 주면 그곳에 쓴다 (Represent가 임시 폴더에 만들 때)."""
    folder = folder or memory_folder(memory.clip_id, settings)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / MEMORY).write_text(memory.model_dump_json(indent=2), encoding="utf-8")
    (folder / SCENE).write_text(scene.model_dump_json(indent=2), encoding="utf-8")


def load_memory(clip_id: str, settings: Settings) -> ClipMemory | None:
    return _read(memory_folder(clip_id, settings) / MEMORY, ClipMemory)


def load_memories(settings: Settings, clip_id: str | None = None) -> list[ClipMemory]:
    """저장된 기억을 모두 읽는다. clip_id를 주면 그 클립의 기억만 읽는다."""
    if clip_id is not None:
        found = load_memory(clip_id, settings)
        return [found] if found else []
    paths = sorted(settings.memories_dir.glob(f"*/{MEMORY}"))
    return [m for m in (_read(path, ClipMemory) for path in paths) if m]


def load_scene(clip_id: str, settings: Settings) -> Scene | None:
    """클립의 물체 목록. 기억이 없으면 None."""
    return _read(memory_folder(clip_id, settings) / SCENE, Scene)


def objects_by_id(scene: Scene | None) -> dict[str, SceneObject]:
    """물체 목록을 id로 찾을 수 있게 한다. 물체 목록이 없으면 빈 dict."""
    return {obj.id: obj for obj in scene.objects} if scene else {}


def save_condition(presented: PresentedProcedure, settings: Settings) -> None:
    folder = memory_folder(presented.clip_id, settings) / CONDITIONS
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{presented.presentation}.json").write_text(
        presented.model_dump_json(indent=2), encoding="utf-8"
    )


def load_condition(
    clip_id: str, presentation: Presentation, settings: Settings
) -> PresentedProcedure | None:
    path = memory_folder(clip_id, settings) / CONDITIONS / f"{presentation}.json"
    return _read(path, PresentedProcedure)


def _read(path: Path, model: type[BaseModel]):
    if not path.exists():
        return None
    try:
        return model.model_validate_json(path.read_text(encoding="utf-8"))
    except ValidationError:
        # 형식이 바뀌기 전에 만든 파일. vgm represent로 다시 만들면 읽힌다.
        print(f"형식이 맞지 않아 건너뜀: {path}", file=sys.stderr)
        return None
