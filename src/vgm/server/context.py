"""서버의 라우트 파일들이 함께 쓰는 것: 설정, 모델, 이벤트, 기억 만들기 작업 상태, 열린 실험 세션."""

from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Sequence

from pydantic import BaseModel

from vgm.config import Settings
from vgm.memory_store import load_condition, load_memory
from vgm.providers.asr import Transcriber
from vgm.providers.llm import LabeledImage, MultimodalLLM, get_llm
from vgm.schemas import PRESENTATIONS
from vgm.server.events import Events


class RecordingLLM:
    """LLM 호출을 그대로 넘기고, 보낸 것과 받은 답을 record로 알린다.

    개발자 페이지에서 단계마다 모델이 실제로 무엇을 답했는지 보기 위한 것이다.
    호출이 실패해도 기록하고, 오류는 그대로 다시 낸다.
    """

    def __init__(
        self,
        inner: MultimodalLLM,
        model: str,
        settings: Settings,
        record: Callable[[dict[str, Any]], None],
    ) -> None:
        self._inner = inner
        self._model = model
        self._settings = settings
        self._record = record

    def generate(
        self,
        system: str,
        user: str,
        schema: type[BaseModel],
        images: Sequence[LabeledImage] = (),
    ):
        call = {
            "schema": schema.__name__,
            "model": self._model,
            "system": system,
            "user": user,
            "images": [
                {"label": label, "path": self._relative(path)} for label, path in images
            ],
        }
        started = time.time()
        try:
            answer = self._inner.generate(system, user, schema, images)
        except Exception as error:
            self._record({**call, "error": str(error), "seconds": time.time() - started})
            raise
        self._record(
            {**call, "answer": answer.model_dump(), "seconds": time.time() - started}
        )
        return answer

    def _relative(self, path: Path) -> str:
        try:
            return self._settings.relative(Path(path))
        except ValueError:
            return str(path)


@dataclass
class Context:
    settings: Settings
    transcriber: Transcriber | None = None  # 기억 만들기용. 없으면 설정대로
    llm: MultimodalLLM | None = None  # 없으면 설정의 모델로 연결한다 (테스트에서는 가짜를 준다)
    box_llm: MultimodalLLM | None = None
    events: Events = field(default_factory=Events)
    # 클립 id -> {"state": queued|representing|done|failed, "step": 마지막 단계, "error": 오류}
    jobs: dict[str, dict[str, Any]] = field(default_factory=dict)
    jobs_lock: threading.Lock = field(default_factory=threading.Lock)
    # Represent는 한 번에 하나씩 돌린다. Whisper와 LLM 호출이 무겁고, 같은 클립 폴더를 함께 쓰지 않게 하려는 것이다.
    worker: ThreadPoolExecutor = field(
        default_factory=lambda: ThreadPoolExecutor(max_workers=1, thread_name_prefix="represent")
    )
    # 지금 진행 중인 실험 세션 (study.py). 안경 질문(clip_id 없이 오는 실험 B·C)은 그 기억 안에서만 답한다.
    active: dict[str, Any] = field(default_factory=dict)
    # MOCK 모드: API 키가 없어 예제 기록(examples/demo_mdi/mock.json)으로 답한다 (vgm/example.py)
    mock: bool = False

    def set_job(self, clip_id: str, **values: Any) -> None:
        with self.jobs_lock:
            self.jobs.setdefault(clip_id, {"state": None, "step": None, "error": None})
            self.jobs[clip_id].update(values)

    def busy(self, clip_id: str) -> bool:
        with self.jobs_lock:
            return (self.jobs.get(clip_id) or {}).get("state") in ("queued", "representing")

    def clip_state(self, clip_id: str) -> dict[str, Any]:
        with self.jobs_lock:
            job = dict(self.jobs.get(clip_id) or {})
        if not job.get("state"):
            # 이 서버가 돌리지 않은 클립: 저장된 기억이 있으면 끝난 것으로 본다.
            saved = load_memory(clip_id, self.settings)
            job = {"state": "done" if saved else "registered", "step": None, "error": None}
        return job

    def conditions(self, clip_id: str) -> dict[str, Any]:
        """클립의 안내 카드 (memories/<clip_id>/conditions/)."""
        found = {p: load_condition(clip_id, p, self.settings) for p in PRESENTATIONS}
        return {p: c.model_dump() if c else None for p, c in found.items()}

    def recording(
        self, inner: MultimodalLLM | None, model: str | None, clip_id: str | None, sink: list | None = None
    ) -> RecordingLLM:
        """모델 응답을 이벤트로 남기는 LLM. 주어진 것이 없으면 설정의 모델로 연결한다."""

        def record(call: dict[str, Any]) -> None:
            self.events.publish("model", clip_id, call)
            if sink is not None:
                sink.append(call)

        return RecordingLLM(
            inner or get_llm(self.settings, model),
            (model or self.settings.llm_model or "?") if inner is None else type(inner).__name__,
            self.settings,
            record,
        )
