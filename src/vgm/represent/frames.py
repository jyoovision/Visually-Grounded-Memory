"""Represent 프레임 추출: 화자가 대상을 말하던 구간에서 프레임을 고르게 뽑는다.

화자는 대상을 가리키거나 바라보면서 그것을 부르므로, 대상을 부른 말을 하던 구간을 본다.
단어 시각에 오차가 있고 한 장이 흐리게 찍힐 수 있어, 구간 안에서 여러 장을 뽑는다.
"""

from __future__ import annotations

from vgm.config import Settings
from vgm.ffmpeg import run_tool
from vgm.schemas import Clip, Frame

MAX_TOTAL_FRAMES = 30  # 한 클립에서 찾을 대상들이 나눠 쓰는 상한 (VLM 호출 한 번에 들어가는 장수)
MAX_WIDTH = 1280


def frames_per_reference(reference_count: int) -> int:
    """찾을 대상 하나에 3장을 쓰되, 그러면 상한을 넘으면 2장, 그래도 넘으면 1장을 쓴다."""
    for count in (3, 2):
        if count * reference_count <= MAX_TOTAL_FRAMES:
            return count
    return 1


def pointing_times(
    start: float, end: float, duration: float, count: int = 3
) -> list[float]:
    """구간 [start, end]를 고르게 나눈 지점 count개. 3이면 1/4, 2/4, 3/4 지점, 1이면 가운데.

    영상 범위를 벗어난 시각은 범위 안으로 당긴다. 그래서 겹친 시각이나,
    구간이 아주 짧아 같은 값이 된 시각은 하나로 합쳐져 count보다 적을 수 있다.
    """
    # 영상의 마지막 순간에는 프레임이 없을 수 있어 조금 앞에서 끊는다.
    last = max(0.0, duration - 0.1)
    points = (start + (end - start) * k / (count + 1) for k in range(1, count + 1))
    return sorted({round(min(last, max(0.0, point)), 2) for point in points})


def extract_frames(clip: Clip, times: list[float], settings: Settings) -> list[Frame]:
    """주어진 시각의 프레임을 이미지로 저장한다. 이미 뽑아 둔 프레임은 다시 뽑지 않는다."""
    folder = settings.clips_dir / clip.id / "frames"
    folder.mkdir(parents=True, exist_ok=True)
    video = settings.resolve(clip.video_path)

    frames: list[Frame] = []
    for time in times:
        path = folder / f"t{int(round(time * 1000)):07d}.jpg"
        if not path.exists():
            run_tool(
                "ffmpeg",
                [
                    "-y",
                    "-loglevel",
                    "error",
                    "-ss",
                    f"{time:.2f}",
                    "-i",
                    str(video),
                    "-frames:v",
                    "1",
                    "-vf",
                    f"scale='min({MAX_WIDTH},iw)':-2",
                    "-q:v",
                    "3",
                    str(path),
                ],
            )
        if path.exists():  # 해당 시각에 프레임이 없으면 ffmpeg가 파일을 만들지 않는다
            frames.append(Frame(path=settings.relative(path), time=time))
    return frames
