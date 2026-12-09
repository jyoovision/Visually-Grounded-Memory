"""Capture: 녹화된 영상을 클립으로 등록한다. 분석은 하지 않는다.

지금은 영상 파일 경로를 받는다. 기기를 연동하면 안경이 보낸 영상이 이 함수로 들어온다.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path

from vgm.config import Settings, get_settings, write_text_atomic
from vgm.ffmpeg import run_tool
from vgm.schemas import Clip


def register_clip(
    video_path: str | Path, consent: bool, settings: Settings | None = None
) -> Clip:
    """영상을 데이터 폴더에 넣고 길이·음성 유무·동의 여부를 기록한다.

    촬영된 사람의 동의가 없으면 등록하지 않는다. 같은 영상을 다시 등록하면 같은 id가 나온다.
    """
    if not consent:
        raise PermissionError(
            "촬영된 사람의 동의가 확인되지 않은 영상은 등록하지 않습니다."
        )
    settings = settings or get_settings()
    source = Path(video_path)
    if not source.is_file():
        raise FileNotFoundError(f"영상 파일이 없습니다: {source}")

    duration, has_audio = _probe(source)
    name = re.sub(r"[^\w-]+", "_", source.stem)
    digest = hashlib.sha1(source.read_bytes()).hexdigest()[:8]
    clip_id = f"{name}-{digest}"

    folder = settings.clips_dir / clip_id
    folder.mkdir(parents=True, exist_ok=True)
    stored = folder / f"source{source.suffix.lower()}"
    _place(source, stored)

    clip = Clip(
        id=clip_id,
        video_path=settings.relative(stored),
        duration=duration,
        has_audio=has_audio,
        consent=consent,
        created_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
    )
    write_text_atomic(folder / "clip.json", clip.model_dump_json(indent=2))
    return clip


def load_clip(clip_id: str, settings: Settings | None = None) -> Clip:
    settings = settings or get_settings()
    path = settings.clips_dir / clip_id / "clip.json"
    if not path.exists():
        raise FileNotFoundError(
            f"등록되지 않은 클립입니다: {clip_id} (먼저 vgm capture로 등록하세요)"
        )
    return Clip.model_validate_json(path.read_text(encoding="utf-8"))


def _place(source: Path, stored: Path) -> None:
    """영상을 클립 폴더에 둔다. 같은 디스크면 하드 링크로 두어 영상이 두 벌 생기지 않게 하고,
    링크를 만들 수 없으면(다른 디스크 등) 복사한다. 원본을 지우거나 옮겨도 클립의 영상은 남는다.
    """
    if stored.exists():
        if stored.samefile(source):
            return
        stored.unlink()
    try:
        os.link(source, stored)
    except OSError:
        shutil.copyfile(source, stored)


def _probe(video_path: Path) -> tuple[float, bool]:
    """영상 길이(초)와 음성 트랙 유무."""
    output = run_tool(
        "ffprobe",
        [
            "-v", "error",
            "-show_entries", "format=duration:stream=codec_type",
            "-of", "json",
            str(video_path),
        ],
    )
    info = json.loads(output)
    stream_types = {stream.get("codec_type") for stream in info.get("streams", [])}
    if "video" not in stream_types:
        raise ValueError(f"영상 트랙이 없는 파일입니다: {video_path}")
    try:
        duration = float(info["format"]["duration"])
    except (KeyError, ValueError) as error:
        # 브라우저가 녹화한 webm처럼 길이가 비어 있는 파일. mp4로 바꾸면 채워진다.
        raise ValueError(f"영상 길이를 읽을 수 없는 파일입니다: {video_path}") from error
    return duration, "audio" in stream_types
