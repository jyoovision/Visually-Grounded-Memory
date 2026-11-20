"""음성 인식(ASR). 다른 모델로 바꾸려면 Transcriber를 구현하고 get_transcriber를 고친다."""

from __future__ import annotations

from pathlib import Path
from typing import Protocol

from vgm.config import Settings
from vgm.schemas import Segment, Transcript, Word


class Transcriber(Protocol):
    name: str  # 전사 캐시가 어떤 모델의 결과인지 구분하는 데 쓴다

    def transcribe(self, audio_path: Path) -> Transcript: ...


class FasterWhisperTranscriber:
    """로컬 faster-whisper. 처음 실행할 때 모델을 내려받는다."""

    def __init__(self, model: str, language: str | None) -> None:
        self.name = f"faster-whisper:{model}:{language or 'auto'}"
        self._model_name = model
        self._language = language

    def transcribe(self, audio_path: Path) -> Transcript:
        from faster_whisper import WhisperModel  # 무거운 import는 필요할 때만

        model = WhisperModel(self._model_name, device="auto", compute_type="int8")
        # vad_filter: 무음 구간에서 Whisper가 없는 말을 지어내는 것을 줄인다.
        # word_timestamps: 지시어를 말한 순간을 알 수 있게 단어마다 시각을 받는다.
        segments, info = model.transcribe(
            str(audio_path),
            language=self._language,
            vad_filter=True,
            word_timestamps=True,
        )
        return Transcript(
            asr_model=self.name,
            language=info.language,
            segments=[
                Segment(
                    index=i,
                    start=s.start,
                    end=s.end,
                    text=s.text.strip(),
                    words=[
                        Word(start=w.start, end=w.end, text=w.word.strip())
                        for w in s.words or []
                    ],
                )
                for i, s in enumerate(segments)
            ],
        )


def get_transcriber(settings: Settings) -> Transcriber:
    return FasterWhisperTranscriber(settings.asr_model, settings.asr_language)
