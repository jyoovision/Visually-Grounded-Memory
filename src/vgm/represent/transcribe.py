"""Represent 1단계: 클립의 음성을 발화와 시점으로 바꾼다."""

from __future__ import annotations

from pathlib import Path

from vgm.config import Settings, write_text_atomic
from vgm.ffmpeg import run_tool
from vgm.providers.asr import Transcriber
from vgm.schemas import Clip, Transcript


def transcribe_clip(
    clip: Clip, transcriber: Transcriber, settings: Settings
) -> Transcript:
    """전사 결과를 클립 폴더에 저장해 두고, 같은 ASR 모델이면 ASR을 다시 돌리지 않는다."""
    if not clip.has_audio:
        raise ValueError(f"음성 트랙이 없는 클립입니다: {clip.id}")

    cache = settings.clips_dir / clip.id / "transcript.json"
    if cache.exists():
        cached = Transcript.model_validate_json(cache.read_text(encoding="utf-8"))
        if cached.asr_model == transcriber.name:
            return cached

    transcript = transcriber.transcribe(_extract_audio(clip, settings))
    write_text_atomic(cache, transcript.model_dump_json(indent=2))
    return transcript


def _extract_audio(clip: Clip, settings: Settings) -> Path:
    """ASR 입력용 16kHz 모노 WAV."""
    audio = settings.clips_dir / clip.id / "audio.wav"
    run_tool(
        "ffmpeg",
        [
            "-y", "-loglevel", "error",
            "-i", str(settings.resolve(clip.video_path)),
            # 첫 번째 음성 트랙만 쓴다. iPhone 영상에는 ffmpeg가 풀지 못하는
            # 공간 음향 트랙이 함께 들어 있고, 지정하지 않으면 그쪽이 선택된다.
            "-map", "0:a:0",
            "-ac", "1", "-ar", "16000",
            str(audio),
        ],
    )
    return audio
