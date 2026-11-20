"""여러 테스트 파일이 함께 쓰는 fixture: 빈 데이터 폴더 설정과 3초짜리 테스트 영상."""

from __future__ import annotations

from pathlib import Path

import pytest

from vgm.config import Settings
from vgm.ffmpeg import run_tool

@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        data_dir=tmp_path / "data",
        llm_api_key=None,
        llm_base_url=None,
        llm_model=None,
        asr_model="fake",
        asr_language=None,
    )


@pytest.fixture
def video(tmp_path: Path) -> Path:
    """소리가 있는 3초짜리 테스트 영상."""
    path = tmp_path / "sample clip.mp4"
    run_tool(
        "ffmpeg",
        [
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc=duration=3:size=320x240:rate=10",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=3",
            "-pix_fmt",
            "yuv420p",
            "-shortest",
            str(path),
        ],
    )
    return path
