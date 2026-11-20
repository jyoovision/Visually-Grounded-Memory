"""ffmpeg / ffprobe 실행. conda 환경에 포함되어 있다 (environment.yml)."""

from __future__ import annotations

import shutil
import subprocess


def run_tool(tool: str, args: list[str]) -> str:
    """ffmpeg 또는 ffprobe를 실행하고 표준 출력을 돌려준다."""
    executable = shutil.which(tool)
    if executable is None:
        raise RuntimeError(
            f"{tool}를 찾을 수 없습니다. conda 환경이 활성화되어 있는지 확인하세요: "
            "conda activate vgm"
        )
    result = subprocess.run(
        [executable, *args], capture_output=True, text=True, encoding="utf-8"
    )
    if result.returncode != 0:
        raise RuntimeError(f"{tool} 실행 실패:\n{result.stderr.strip()}")
    return result.stdout
