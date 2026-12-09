"""환경 설정. 프로젝트 루트의 .env와 환경변수에서 읽는다."""

from __future__ import annotations

import os
import threading
from dataclasses import dataclass
from pathlib import Path

from dotenv import dotenv_values

PROJECT_ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    llm_api_key: str | None
    llm_base_url: str | None
    llm_model: str | None
    asr_model: str
    asr_language: str | None
    box_model: str | None = None  # 물체의 위치를 찾는 호출에만 쓰는 모델. 없으면 llm_model을 쓴다
    question_asr_model: str = "gpt-4o-transcribe"  # 음성 질문 받아 적기 API 모델. "local"이면 로컬 Whisper
    asr_device: str = "auto"  # 로컬 Whisper를 돌릴 곳: auto(GPU가 있으면 GPU, 안 되면 CPU) · cpu · cuda
    # 안경에서 올라온 세로 영상(광각)을 가로 4:3으로 잘라 기억을 만든다. 원본은 data/videos/ 에 그대로 둔다
    capture_crop_y: float = 0.5   # 자를 위치: 0 = 맨 위, 0.5 = 가운데, 1 = 맨 아래
    capture_zoom: float = 1.0     # 1 = 폭 전체, 1.5 = 가운데 2/3만 (더 크게)

    @property
    def clips_dir(self) -> Path:
        return self.data_dir / "clips"

    @property
    def memories_dir(self) -> Path:
        return self.data_dir / "memories"

    @property
    def videos_dir(self) -> Path:
        """녹화본을 모아 두는 곳: expert/(숙련자 시연, 기억 재료) · study/(참가자에게 보여 줄 영상) · demo/(데모 촬영본)"""
        return self.data_dir / "videos"

    def resolve(self, relative_path: str) -> Path:
        """스키마에 저장된 상대 경로를 실제 경로로 바꾼다."""
        return self.data_dir / relative_path

    def relative(self, path: Path) -> str:
        return path.relative_to(self.data_dir).as_posix()


def _choice(value: str | None, allowed: tuple[str, ...], name: str) -> str:
    """비어 있으면 첫 번째 값. 허용되지 않은 값이면 바로 알린다."""
    value = (value or allowed[0]).strip().lower()
    if value not in allowed:
        raise ValueError(f"{name}={value!r}: {' · '.join(allowed)} 중 하나여야 합니다.")
    return value


def get_settings() -> Settings:
    # .env를 환경변수로 올리지 않고 값만 읽는다. 환경변수로 올리면 비워 둔
    # OPENAI_BASE_URL이 빈 문자열로 남고, OpenAI 클라이언트가 그것을 주소로 쓴다.
    env = {**dotenv_values(PROJECT_ROOT / ".env"), **os.environ}
    return Settings(
        data_dir=Path(env.get("VGM_DATA_DIR") or PROJECT_ROOT / "data").resolve(),
        llm_api_key=env.get("OPENAI_API_KEY") or None,
        llm_base_url=env.get("OPENAI_BASE_URL") or None,
        llm_model=env.get("VGM_LLM_MODEL") or None,
        asr_model=env.get("VGM_ASR_MODEL") or "small",
        asr_language=env.get("VGM_ASR_LANGUAGE") or None,
        box_model=env.get("VGM_BOX_MODEL") or None,
        question_asr_model=env.get("VGM_QUESTION_ASR_MODEL") or "gpt-4o-transcribe",
        asr_device=_choice(env.get("VGM_ASR_DEVICE"), ("auto", "cpu", "cuda"), "VGM_ASR_DEVICE"),
        capture_crop_y=float(env.get("VGM_CAPTURE_CROP_Y") or 0.5),
        capture_zoom=float(env.get("VGM_CAPTURE_ZOOM") or 1.0),
    )


def write_text_atomic(path: Path, text: str) -> None:
    """파일을 한 번에 바꾼다: 임시 파일에 다 쓴 뒤 이름을 바꾼다.

    서버는 기억을 만드는 동안에도 같은 파일(transcript.json, memory.json 등)을 읽는다.
    그 자리에 바로 쓰면 비운 직후의 빈 파일이나 반쯤 쓴 파일을 읽을 수 있다.
    """
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)
