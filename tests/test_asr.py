"""로컬 Whisper 받아 적기: GPU 라이브러리가 없으면 CPU로 넘어간다."""

import sys
import types

import pytest

from vgm.providers.asr import FasterWhisperTranscriber


class _Word:
    def __init__(self, start, end, word):
        self.start, self.end, self.word = start, end, word


class _Segment:
    start, end, text = 0.0, 1.0, " 이거 눌러"
    words = [_Word(0.0, 0.4, " 이거"), _Word(0.5, 1.0, " 눌러")]


def _fake_whisper(monkeypatch, fail_on_gpu: str):
    """faster_whisper.WhisperModel 대신: GPU(auto, cuda)에서는 처음 받아 적을 때 fail_on_gpu 오류를 낸다."""
    made = []

    class WhisperModel:
        def __init__(self, name, device, compute_type):
            made.append(device)
            self.device = device

        def transcribe(self, path, **kwargs):
            if self.device != "cpu":
                def failing():
                    raise RuntimeError(fail_on_gpu)
                    yield  # noqa: unreachable - 실제처럼 결과를 꺼낼 때 실패하는 생성기
                return failing(), types.SimpleNamespace(language="ko")
            return iter([_Segment()]), types.SimpleNamespace(language="ko")

    monkeypatch.setitem(sys.modules, "faster_whisper", types.SimpleNamespace(WhisperModel=WhisperModel))
    return made


def test_auto_falls_back_to_cpu_when_cuda_libraries_are_missing(monkeypatch, tmp_path):
    made = _fake_whisper(monkeypatch, "Library libcublas.so.12 is not found or cannot be loaded")
    transcript = FasterWhisperTranscriber("small", "ko", "auto").transcribe(tmp_path / "a.wav")
    assert made == ["auto", "cpu"]
    assert [w.text for w in transcript.segments[0].words] == ["이거", "눌러"]


def test_explicit_cuda_and_other_errors_are_not_hidden(monkeypatch, tmp_path):
    _fake_whisper(monkeypatch, "Library libcublas.so.12 is not found or cannot be loaded")
    with pytest.raises(RuntimeError, match="libcublas"):
        FasterWhisperTranscriber("small", "ko", "cuda").transcribe(tmp_path / "a.wav")
    _fake_whisper(monkeypatch, "audio file is broken")
    with pytest.raises(RuntimeError, match="broken"):
        FasterWhisperTranscriber("small", "ko", "auto").transcribe(tmp_path / "a.wav")
