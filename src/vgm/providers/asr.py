"""음성 인식(ASR). 다른 모델로 바꾸려면 Transcriber를 구현하고 get_transcriber를 고친다.

두 가지로 나눠 쓴다.
  - 장면 기록하기(get_transcriber): 로컬 faster-whisper. 지시어("여기", "이거")를 말한 순간을
    알아야 해서 단어마다 시각을 받는다. 뒤에서 처리하니 몇 초 더 걸려도 괜찮다.
  - 음성 질문(get_question_transcriber): OpenAI 받아 적기 API. 단어 시각이 필요 없고 빨라야 한다
    (2초 질문 기준 로컬 medium 약 6~8초, API 약 1초). API가 실패하면 로컬로 받아 적는다.
"""

from __future__ import annotations

from pathlib import Path
from typing import Protocol
import logging

from vgm.config import Settings
from vgm.schemas import Segment, Transcript, Word

log = logging.getLogger(__name__)


class Transcriber(Protocol):
    name: str  # 전사 캐시가 어떤 모델의 결과인지 구분하는 데 쓴다

    def transcribe(self, audio_path: Path) -> Transcript: ...


def _gpu_libraries_missing(error: Exception) -> bool:
    """NVIDIA GPU는 있는데 CUDA 라이브러리(cuBLAS, cuDNN)가 없어서 난 오류인가."""
    text = str(error)
    return any(name in text for name in ("libcublas", "libcudnn", "cublas", "cudnn", "CUDA"))


class FasterWhisperTranscriber:
    """로컬 faster-whisper. 처음 실행할 때 모델을 내려받는다.

    device: auto(GPU가 있으면 GPU) · cpu · cuda. auto로 GPU를 골랐는데 CUDA 12 라이브러리가 없으면
    (NVIDIA GPU가 있는 컴퓨터에 conda 환경만 만든 경우) 경고를 남기고 CPU로 다시 받아 적는다.
    """

    def __init__(self, model: str, language: str | None, device: str = "auto") -> None:
        self.name = f"faster-whisper:{model}:{language or 'auto'}"
        self._model_name = model
        self._language = language
        self._device = device
        self._model = None  # 처음 받아 적을 때 한 번만 불러 둔다 (부를 때마다 수 초~수십 초 걸린다)

    def transcribe(self, audio_path: Path) -> Transcript:
        try:
            return self._transcribe(audio_path)
        except RuntimeError as error:
            # GPU 라이브러리는 모델을 만들 때가 아니라 처음 계산할 때 불러서, 받아 적기 전체를 감싼다
            if self._device != "auto" or not _gpu_libraries_missing(error):
                raise
            log.warning("GPU로 받아 적지 못해 CPU로 받아 적습니다 (VGM_ASR_DEVICE=cpu 로 고정할 수 있습니다): %s", error)
            self._device, self._model = "cpu", None
            return self._transcribe(audio_path)

    def _transcribe(self, audio_path: Path) -> Transcript:
        if self._model is None:
            from faster_whisper import WhisperModel  # 무거운 import는 필요할 때만

            self._model = WhisperModel(self._model_name, device=self._device, compute_type="int8")
        model = self._model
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
    return FasterWhisperTranscriber(settings.asr_model, settings.asr_language, settings.asr_device)


class ApiTranscriber:
    """OpenAI 받아 적기 API (gpt-4o-transcribe 등). 단어 시각 없이 글만 받는다."""

    def __init__(self, api_key: str | None, base_url: str | None, model: str, language: str | None) -> None:
        from vgm.providers.llm import openai_client

        self.name = f"api:{model}:{language or 'auto'}"
        self._client = openai_client(api_key, base_url)
        self._model = model
        self._language = language

    def transcribe(self, audio_path: Path) -> Transcript:
        with audio_path.open("rb") as file:
            result = self._client.audio.transcriptions.create(
                model=self._model, file=file, **({"language": self._language} if self._language else {})
            )
        text = result.text.strip()
        segments = [Segment(index=0, start=0.0, end=0.0, text=text, words=[])] if text else []
        return Transcript(asr_model=self.name, language=self._language or "", segments=segments)


class FallbackTranscriber:
    """먼저 것으로 받아 적고, 실패하면(인터넷 끊김 등) 다음 것으로 받아 적는다."""

    def __init__(self, first: Transcriber, backup: Transcriber) -> None:
        self.name = first.name
        self._first = first
        self._backup = backup

    def transcribe(self, audio_path: Path) -> Transcript:
        try:
            return self._first.transcribe(audio_path)
        except Exception as error:  # noqa: BLE001 - API 오류 종류가 많다. 어떤 것이든 로컬로 넘어간다
            log.warning("받아 적기 API 실패, 로컬로 받아 적습니다: %s", error)
            return self._backup.transcribe(audio_path)


def get_question_transcriber(settings: Settings) -> Transcriber:
    """음성 질문용. VGM_QUESTION_ASR_MODEL=local 이거나 API 키가 없으면 로컬만 쓴다."""
    local = get_transcriber(settings)
    model = settings.question_asr_model
    if model == "local" or not settings.llm_api_key:
        return local
    return FallbackTranscriber(
        ApiTranscriber(settings.llm_api_key, settings.llm_base_url, model, settings.asr_language), local
    )
