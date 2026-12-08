"""Represent 위치 찾기: 찾은 물체가 근거 프레임의 어디에 있는지 사각형으로 받는다.

대상 찾기는 프레임 여러 장을 함께 보고 어떤 물체인지를 정한다. 위치는 그 뒤에
근거 프레임 한 장만 보여 주고 따로 묻는다. 물체마다 호출이 한 번이고, 서로 기대지 않으므로 동시에 보낸다.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from pydantic import BaseModel, Field

from vgm.config import Settings
from vgm.ffmpeg import run_tool
from vgm.providers.llm import MultimodalLLM
from vgm.schemas import Box

MAX_PARALLEL = 8  # 동시에 보내는 호출 수의 상한
SCALE = 1000  # 모델에게는 좌표를 0~1000으로 묻는다


class Target(BaseModel):
    """위치를 찾을 물체 하나."""

    description: str  # 대상 찾기에서 적은 물체의 설명
    said: str | None  # 화자가 그 물체를 가리킨 말. 없으면 None
    frame: str  # 근거 프레임


class Located(BaseModel):
    """위치를 찾은 결과. 찾지 못했으면 box가 없고 problem에 까닭이 적힌다."""

    box: Box | None = None
    problem: str = ""


class _BoxAnswer(BaseModel):
    left: int = Field(description="사각형 왼쪽 변의 가로 좌표")
    top: int = Field(description="사각형 위쪽 변의 세로 좌표")
    right: int = Field(description="사각형 오른쪽 변의 가로 좌표")
    bottom: int = Field(description="사각형 아래쪽 변의 세로 좌표")


class _LocateAnswer(BaseModel):
    box: _BoxAnswer | None = Field(
        description="물체를 감싸는 사각형. 물체가 사진에 보이지 않거나 하나로 정할 수 없으면 null"
    )


_SYSTEM = """\
사진에서 설명에 맞는 물체 하나를 찾아 그 위치를 사각형으로 알려 줍니다.
사진에 보이는 것만 근거로 삼습니다."""

_USER = """\
사진에서 아래 물체를 찾아, 그 물체만 빈틈없이 감싸는 사각형을 알려 주세요.

물체: {description}
화자가 이 물체를 가리킨 말: {said}

좌표는 사진의 왼쪽 위 끝을 (0, 0), 오른쪽 아래 끝을 ({scale}, {scale})으로 본 값입니다. 가로는 오른쪽으로, 세로는 아래로 갈수록 커집니다.
사진에 손이 보여도 손이 아니라 물체를 감쌉니다."""


def locate_objects(
    targets: list[Target], llm: MultimodalLLM, settings: Settings
) -> list[Located]:
    """물체마다 근거 프레임에서의 위치를 찾는다. 결과는 targets와 같은 순서, 같은 개수다.

    호출 하나가 실패해도 나머지 결과는 돌려준다. 위치는 덧붙이는 정보라,
    하나를 받지 못했다고 클립의 기억 전체를 버리지 않기 위해서다.
    """
    if not targets:
        return []

    def locate(target: Target) -> Located:
        try:
            answer = llm.generate(
                _SYSTEM,
                _USER.format(
                    description=target.description,
                    said=f'"{target.said}"' if target.said else "(없음)",
                    scale=SCALE,
                ),
                _LocateAnswer,
                images=[("사진", settings.resolve(target.frame))],
            )
        except RuntimeError as error:
            return Located(problem=str(error))
        box = answer.box
        if box is None:
            return Located(problem="모델이 사진에서 물체를 찾지 못했습니다")
        # 사진을 벗어나거나 넓이가 없는 사각형은 버린다.
        if not (
            0 <= box.left < box.right <= SCALE and 0 <= box.top < box.bottom <= SCALE
        ):
            return Located(
                problem="모델이 준 사각형이 사진을 벗어나거나 넓이가 없습니다: "
                f"({box.left}, {box.top})-({box.right}, {box.bottom})"
            )
        return Located(
            box=Box(
                left=box.left / SCALE,
                top=box.top / SCALE,
                right=box.right / SCALE,
                bottom=box.bottom / SCALE,
            )
        )

    with ThreadPoolExecutor(max_workers=min(MAX_PARALLEL, len(targets))) as pool:
        return list(pool.map(locate, targets))


# 상자 색. 안경 화면은 초록 단색이라 초록 상자는 장면 속 밝은 곳에 묻힌다.
# 빨강은 안경이 내지 못하는 색이라 상자가 어둡게(빈 선으로) 빠져 보여서 오히려 눈에 띈다.
BOX_COLOR = "red"
BOX_THICKNESS = 18  # 픽셀 (1280×720 기준). 안경에서 줄여 보여도 보이게 굵게


def draw_box(source: Path, box: Box, target: Path) -> None:
    """source 이미지에 사각형을 그려 target에 저장한다."""
    target.parent.mkdir(parents=True, exist_ok=True)
    # drawbox는 선을 사각형 안쪽으로 그려서, 굵은 선이 대상을 가리지 않게 선 굵기만큼 바깥으로 넓힌다
    t = BOX_THICKNESS
    shape = (
        f"x=iw*{box.left}-{t}:y=ih*{box.top}-{t}"
        f":w=iw*{box.right - box.left}+{2 * t}:h=ih*{box.bottom - box.top}+{2 * t}"
    )
    run_tool(
        "ffmpeg",
        [
            "-y",
            "-loglevel",
            "error",
            "-i",
            str(source),
            "-vf",
            f"drawbox={shape}:color={BOX_COLOR}:t={t}",
            "-q:v",
            "3",
            str(target),
        ],
    )
