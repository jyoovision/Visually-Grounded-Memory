"""올라온 영상 다루기 (ffmpeg): 보관, 세로 영상 판별과 4:3 자르기, 브라우저 녹화를 mp4로."""

from __future__ import annotations

import json
import shutil
import time
from pathlib import Path

from vgm.ffmpeg import run_tool


def keep_video(source: Path, folder: Path) -> Path:
    """영상을 folder에 보관한다. 같은 이름이 있으면 시각을 붙인다."""
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / source.name
    if target.exists():
        target = folder / f"{source.stem}-{time.strftime('%Y%m%d-%H%M%S')}{source.suffix}"
    shutil.copyfile(source, target)
    return target


def is_portrait(video: Path) -> bool:
    """세로 영상인가 (회전 정보를 반영한 크기로 본다)."""
    out = run_tool("ffprobe", ["-v", "error", "-select_streams", "v:0", "-show_entries",
                               "stream=width,height:stream_side_data=rotation", "-of", "json", str(video)])
    stream = (json.loads(out).get("streams") or [{}])[0]
    w, h = stream.get("width", 0), stream.get("height", 0)
    rotation = next((abs(int(d.get("rotation", 0))) for d in stream.get("side_data_list", []) if "rotation" in d), 0)
    if rotation in (90, 270):
        w, h = h, w
    return h > w


def crop_portrait(source: Path, target: Path, crop_y: float, zoom: float) -> None:
    """세로 영상에서 가로 4:3 부분을 잘라낸다. 폭은 전체의 1/zoom, 세로 위치는 crop_y (0 위 ~ 1 아래)."""
    zoom = max(1.0, zoom)
    crop_y = min(1.0, max(0.0, crop_y))
    w = f"trunc(iw/{zoom}/2)*2"
    h = f"trunc(iw/{zoom}*3/4/2)*2"
    run_tool("ffmpeg", ["-y", "-loglevel", "error", "-i", str(source),
                        "-vf", f"crop={w}:{h}:(iw-{w})/2:(ih-{h})*{crop_y}",
                        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
                        "-c:a", "aac", "-movflags", "+faststart", str(target)])


def to_mp4(source: Path, target: Path) -> None:
    """브라우저가 녹화한 영상을 H.264/AAC mp4로 바꾼다. 길이 정보가 채워지고 프레임을 정확히 꺼낼 수 있다."""
    run_tool(
        "ffmpeg",
        [
            "-y", "-loglevel", "error",
            "-i", str(source),
            "-map", "0:v:0", "-map", "0:a:0?",
            "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2",
            "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p",
            "-c:a", "aac",
            "-movflags", "+faststart",
            str(target),
        ],
    )


def to_web_mp4(source: Path, target: Path) -> None:
    """아이폰 HEVC 영상을 브라우저가 재생할 수 있는 1080p H.264 mp4로 바꾼다."""
    run_tool("ffmpeg", ["-y", "-loglevel", "error", "-i", str(source), "-vf", "scale=-2:1080",
                        "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p",
                        "-c:a", "aac", "-movflags", "+faststart", str(target)])


def to_wav(source: Path, target: Path) -> None:
    """녹음한 질문을 받아 적기용 16kHz 모노 wav로."""
    run_tool("ffmpeg", ["-y", "-loglevel", "error", "-i", str(source), "-ac", "1", "-ar", "16000", str(target)])
