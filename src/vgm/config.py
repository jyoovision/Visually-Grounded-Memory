"""환경 설정. 프로젝트 루트의 .env와 환경변수에서 읽는다."""

from __future__ import annotations

import os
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

    @property
    def clips_dir(self) -> Path:
        return self.data_dir / "clips"

    @property
    def memories_dir(self) -> Path:
        return self.data_dir / "memories"

    def resolve(self, relative_path: str) -> Path:
        """스키마에 저장된 상대 경로를 실제 경로로 바꾼다."""
        return self.data_dir / relative_path

    def relative(self, path: Path) -> str:
        return path.relative_to(self.data_dir).as_posix()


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
    )
