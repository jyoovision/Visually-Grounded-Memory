"""HTTP 서버: 안경(지금은 사용자 페이지와 client/)이 영상과 질문을 보내는 입구.

- GET  /           사용자 페이지: 웹캠으로 녹화해 보내고, 질문하면 HUD 모양으로 응답을 본다 (app.html)
- GET  /device     모의 장비 (사람 실험용 초안, ?task=A&debug=1)
- GET  /dev        개발자 페이지: 기억이 단계별로 채워지는 과정과 모델 응답을 본다 (dev.html)
- POST /api/clips  영상 업로드 -> register_clip, 이어서 build_memories를 백그라운드로 실행
- POST /api/ask    질문 -> 실험: answer_question (AI는 고르기만), 데모(presentation="demo"): demo_answer
- POST /api/ask/voice  음성 질문 -> Whisper -> /api/ask와 같음
- GET  /demo       데모 페이지: 실험과 따로, AI가 자연스럽게 안내하고 답한다 (app.html의 데모 모드)
- GET  /api/events 진행 상황, 모델 응답, 질문·응답을 실시간으로 흘려보낸다 (Server-Sent Events)

단계의 진입 함수만 부른다. 모델 응답은 LLM을 감싸서(RecordingLLM) 기록하므로 단계 코드는 모른다.
한 클립을 처리한 기록은 data/clips/<clip_id>/trace.json에 남겨, 서버를 다시 켜도 개발자 페이지에서 볼 수 있다.

실행: vgm serve [--host 0.0.0.0] [--port 8000]
"""

from __future__ import annotations

import asyncio
import json
import re
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Callable, Literal, Sequence

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from vgm.capture import load_clip, register_clip
from vgm.config import Settings, get_settings
from vgm.ffmpeg import run_tool
from vgm.memory_store import load_condition, load_memory, load_scene
from vgm.providers.asr import Transcriber, get_transcriber
from vgm.providers.llm import LabeledImage, MultimodalLLM, get_llm
from vgm.represent import build_memories
from vgm.schemas import PRESENTATIONS, Clip, Presentation, Transcript
from vgm.study.tasks import for_device, load_tasks, missing_answers, save_record
from vgm.transfer import answer_question, demo_answer

PAGES = Path(__file__).parent
MAX_EVENTS = 5000  # 메모리에 남겨 두는 이벤트 수
# 그대로 등록하는 영상 형식. 나머지(브라우저가 녹화한 webm 등)는 mp4로 바꿔서 등록한다.
# 브라우저의 webm은 영상 길이가 비어 있는 경우가 많고, 원하는 시각의 프레임을 꺼내기도 어렵다.
KEEP_FORMATS = {".mp4", ".mov", ".m4v"}


class Events:
    """서버에서 일어난 일을 번호 순서대로 모아 둔다. 여러 스레드에서 쓰고 읽는다."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._items: list[dict[str, Any]] = []
        self._next = 1

    def publish(self, kind: str, clip_id: str | None, data: dict[str, Any]) -> int:
        with self._lock:
            event = {
                "id": self._next,
                "time": time.time(),
                "type": kind,
                "clip_id": clip_id,
                "data": data,
            }
            self._next += 1
            self._items.append(event)
            del self._items[:-MAX_EVENTS]
            return event["id"]

    def after(self, event_id: int) -> list[dict[str, Any]]:
        with self._lock:
            return [event for event in self._items if event["id"] > event_id]

    @property
    def last(self) -> int:
        with self._lock:
            return self._next - 1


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


class AskBody(BaseModel):
    question: str
    presentation: Presentation | Literal["demo"] = "grounded"  # demo면 데모 응답
    clip_id: str | None = None
    fresh: bool = False  # 데모: 저장해 둔 안내 문장 대신 새로 만든다


class StudyRecord(BaseModel):
    """장비 화면에서 제출한 기록. 질문마다 고른 답과 클릭 순서가 있고, 시간은 없다."""

    participant: str
    task: str
    answers: list[dict[str, Any]]  # 질문마다 제출한 답
    actions: list[dict[str, Any]] = []  # 클릭 순서 (참고용)
    final_state: dict[str, Any] = {}


def create_app(
    settings: Settings | None = None,
    *,
    transcriber: Transcriber | None = None,
    llm: MultimodalLLM | None = None,
    box_llm: MultimodalLLM | None = None,
) -> FastAPI:
    """서버를 만든다. 모델을 주지 않으면 .env의 설정으로 연결한다 (테스트에서는 가짜를 준다)."""
    settings = settings or get_settings()
    events = Events()
    # 클립 id -> {"state": queued|representing|done|failed, "step": 마지막 단계, "error": 오류}
    jobs: dict[str, dict[str, Any]] = {}
    jobs_lock = threading.Lock()
    # Represent는 한 번에 하나씩 돌린다. Whisper와 LLM 호출이 무겁고, 같은 클립 폴더를 함께 쓰지 않게 하려는 것이다.
    worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="represent")

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        yield
        worker.shutdown(wait=False, cancel_futures=True)

    app = FastAPI(title="Visually Grounded Memory", lifespan=lifespan)
    app.state.events = events
    app.state.jobs = jobs

    def set_job(clip_id: str, **values: Any) -> None:
        with jobs_lock:
            jobs.setdefault(clip_id, {"state": None, "step": None, "error": None})
            jobs[clip_id].update(values)

    def recording(
        inner: MultimodalLLM | None, model: str | None, clip_id: str | None, sink: list | None = None
    ) -> RecordingLLM:
        """모델 응답을 이벤트로 남기는 LLM. 주어진 것이 없으면 설정의 모델로 연결한다."""

        def record(call: dict[str, Any]) -> None:
            events.publish("model", clip_id, call)
            if sink is not None:
                sink.append(call)

        return RecordingLLM(
            inner or get_llm(settings, model),
            (model or settings.llm_model or "?") if inner is None else type(inner).__name__,
            settings,
            record,
        )

    def represent(clip: Clip, since: int) -> None:
        set_job(clip.id, state="representing", step=None, error=None)
        events.publish("started", clip.id, {})

        def progress(step: str, data: dict[str, Any]) -> None:
            set_job(clip.id, step=step)
            events.publish("step", clip.id, {"step": step, **data})

        try:
            memory, observations = build_memories(
                clip,
                transcriber=transcriber,
                llm=recording(llm, settings.llm_model, clip.id),
                box_llm=recording(box_llm, settings.box_model or settings.llm_model, clip.id),
                settings=settings,
                progress=progress,
            )
        except Exception as error:  # 서버는 계속 돌고, 실패를 화면과 클라이언트에 알린다
            set_job(clip.id, state="failed", error=str(error))
            events.publish("failed", clip.id, {"error": str(error)})
        else:
            set_job(clip.id, state="done")
            scene = load_scene(clip.id, settings)
            events.publish(
                "saved",
                clip.id,
                {
                    "memory": memory.model_dump(),
                    "scene": scene.model_dump() if scene else None,
                    "conditions": conditions(clip.id),
                    "observations": observations,
                },
            )
        # 이번 처리의 기록(등록부터 저장 또는 실패까지)을 클립 폴더에 남긴다.
        trace = [event for event in events.after(since) if event["clip_id"] == clip.id]
        (settings.clips_dir / clip.id / "trace.json").write_text(
            json.dumps(trace, ensure_ascii=False, indent=1), encoding="utf-8"
        )

    def clip_state(clip_id: str) -> dict[str, Any]:
        with jobs_lock:
            job = dict(jobs.get(clip_id) or {})
        if not job.get("state"):
            # 이 서버가 돌리지 않은 클립: 저장된 기억이 있으면 끝난 것으로 본다.
            saved = load_memory(clip_id, settings)
            job = {"state": "done" if saved else "registered", "step": None, "error": None}
        return job

    def conditions(clip_id: str) -> dict[str, Any]:
        """클립의 RQ1 조건별 화면 내용 (memories/<clip_id>/conditions/)."""
        found = {p: load_condition(clip_id, p, settings) for p in PRESENTATIONS}
        return {p: c.model_dump() if c else None for p, c in found.items()}

    def page(name: str) -> FileResponse:
        return FileResponse(
            PAGES / name, media_type="text/html", headers={"Cache-Control": "no-store"}
        )

    @app.get("/")
    def user_page() -> FileResponse:
        return page("app.html")

    @app.get("/demo")
    def demo_page() -> FileResponse:
        return page("app.html")  # 같은 페이지를 데모 모드로 띄운다 (주소로 구분)

    # 모의 장비가 쓰는 Three.js (0.160.0). 저장소에 넣어 두어 인터넷이 없어도 돌아간다
    app.mount("/vendor/three", StaticFiles(directory=PAGES / "study" / "vendor" / "three"), name="three")

    @app.get("/device")
    def device_page() -> FileResponse:
        return FileResponse(
            PAGES / "study" / "device.html", media_type="text/html",
            headers={"Cache-Control": "no-store"},
        )

    @app.get("/api/study/tasks")
    def study_tasks() -> list[dict[str, Any]]:
        """과제 정의 목록. 정답 절차(procedure)는 장비 화면에 보내지 않는다."""
        try:
            return [for_device(t) for t in load_tasks(settings)]
        except ValueError as error:
            raise HTTPException(500, str(error)) from error

    @app.post("/api/study/records")
    def study_record(record: StudyRecord) -> dict[str, str]:
        """장비 화면에서 제출한 기록을 저장한다. 과제의 질문에 모두 답했을 때만 받는다."""
        try:
            task = next((t for t in load_tasks(settings) if t["id"] == record.task), None)
            if task is None:
                raise ValueError(f"없는 과제입니다: {record.task}")
            missing = missing_answers(task, record.answers)
            if missing:
                raise ValueError(f"답하지 않은 질문이 있습니다: {', '.join(missing)}")
            path = save_record(record.model_dump(), settings)
        except ValueError as error:
            raise HTTPException(400, str(error)) from error
        return {"file": str(path.relative_to(settings.data_dir))}

    @app.get("/dev")
    def developer_page() -> FileResponse:
        return page("dev.html")

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        return {
            "ok": True,
            "llm_model": settings.llm_model,
            "box_model": settings.box_model or settings.llm_model,
            "asr_model": settings.asr_model,
        }

    @app.post("/api/clips", status_code=202)
    def upload_clip(
        video: UploadFile = File(...), consent: bool = Form(False)
    ) -> dict[str, Any]:
        """영상을 받아 클립으로 등록하고, 기억 만들기를 줄 세운다. 끝나기를 기다리지 않는다.

        응답의 event_id 뒤로 오는 이벤트를 /api/events에서 받으면 진행 상황을 놓치지 않는다.
        """
        if not consent:
            raise HTTPException(
                403, "촬영된 사람의 동의가 확인되지 않은 영상은 등록하지 않습니다."
            )
        name = Path(video.filename or "upload.mp4").name
        stem = re.sub(r"[^\w-]+", "_", Path(name).stem) or "upload"
        suffix = Path(name).suffix.lower() or ".mp4"
        with tempfile.TemporaryDirectory() as folder:
            received = Path(folder) / f"received{suffix}"
            with received.open("wb") as file:
                while chunk := video.file.read(1 << 20):
                    file.write(chunk)
            try:
                if suffix in KEEP_FORMATS:
                    ready = Path(folder) / f"{stem}{suffix}"
                    received.rename(ready)
                else:
                    ready = Path(folder) / f"{stem}.mp4"
                    _to_mp4(received, ready)
                clip = register_clip(ready, consent=True, settings=settings)
            except (ValueError, RuntimeError) as error:
                raise HTTPException(400, str(error)) from error

        with jobs_lock:
            busy = (jobs.get(clip.id) or {}).get("state") in ("queued", "representing")
        if busy:
            raise HTTPException(409, f"이미 기억을 만들고 있는 클립입니다: {clip.id}")
        set_job(clip.id, state="queued", step=None, error=None)
        before = events.last
        events.publish("registered", clip.id, {"clip": clip.model_dump()})
        worker.submit(represent, clip, before)
        return {"clip": clip.model_dump(), "state": "queued", "event_id": before}

    @app.get("/api/clips")
    def list_clips() -> list[dict[str, Any]]:
        clips = []
        for path in sorted(settings.clips_dir.glob("*/clip.json")):
            clip = Clip.model_validate_json(path.read_text(encoding="utf-8"))
            clips.append({"clip": clip.model_dump(), **clip_state(clip.id)})
        clips.sort(key=lambda item: item["clip"]["created_at"], reverse=True)
        return clips

    @app.get("/api/clips/{clip_id}")
    def get_clip(clip_id: str) -> dict[str, Any]:
        try:
            clip = load_clip(clip_id, settings)
        except FileNotFoundError as error:
            raise HTTPException(404, str(error)) from error
        memory = load_memory(clip_id, settings)
        scene = load_scene(clip_id, settings)
        cache = settings.clips_dir / clip_id / "transcript.json"
        transcript = (
            Transcript.model_validate_json(cache.read_text(encoding="utf-8")).model_dump()
            if cache.exists()
            else None
        )
        return {
            "clip": clip.model_dump(),
            **clip_state(clip_id),
            "transcript": transcript,
            "memory": memory.model_dump() if memory else None,
            "scene": scene.model_dump() if scene else None,
            "conditions": conditions(clip_id),
        }

    @app.get("/api/clips/{clip_id}/trace")
    def get_trace(clip_id: str) -> list[dict[str, Any]]:
        """마지막으로 이 클립의 기억을 만들 때의 기록. 서버로 만든 적이 없으면 빈 목록."""
        path = settings.clips_dir / clip_id / "trace.json"
        if not path.resolve().is_relative_to(settings.clips_dir.resolve()):
            raise HTTPException(404, "없는 클립입니다.")
        if not path.exists():
            return []
        return json.loads(path.read_text(encoding="utf-8"))

    def ask_and_publish(body: AskBody, extra: dict[str, Any] | None = None) -> dict[str, Any]:
        """질문에 답한다. 안경에 보낼 HudResponse에, 근거 이미지를 받을 주소를 붙인다."""
        asked = events.publish("asked", body.clip_id, {**body.model_dump(), **(extra or {})})
        calls: list[dict[str, Any]] = []
        recorded = recording(llm, settings.llm_model, None, calls)
        try:
            if body.presentation == "demo":
                response = demo_answer(
                    body.question, clip_id=body.clip_id, fresh=body.fresh,
                    llm=recorded, settings=settings,
                )
            else:
                response = answer_question(
                    body.question, body.presentation, clip_id=body.clip_id,
                    llm=recorded, settings=settings,
                )
        except RuntimeError as error:
            events.publish("ask_failed", body.clip_id, {"asked": asked, "error": str(error)})
            raise HTTPException(502, str(error)) from error
        result = response.model_dump()
        url = lambda path: f"/files/{path}" if path else None  # noqa: E731
        for view, step in zip(response.steps, result["steps"]):
            step["image_urls"] = [url(i) for i in view.images]
            step["image_url"] = url(view.image)
        result["image_url"] = url(result["image"])
        result["question"] = body.question
        events.publish(
            "answered",
            body.clip_id,
            {"asked": asked, **body.model_dump(), "response": result, "model": calls},
        )
        return result

    @app.post("/api/ask")
    def ask(body: AskBody) -> dict[str, Any]:
        return ask_and_publish(body)

    speech: list[Transcriber] = []  # 음성 질문용 Whisper. 처음 쓸 때 불러온다

    @app.post("/api/ask/voice")
    def ask_voice(
        audio: UploadFile = File(...),
        presentation: str = Form("grounded"),
        clip_id: str | None = Form(None),
    ) -> dict[str, Any]:
        """녹음한 질문을 글로 받아 적은 뒤 /api/ask와 같이 답한다. 받아 적은 질문은 응답의 question에 있다."""
        with tempfile.TemporaryDirectory() as folder:
            received = Path(folder) / ("question" + (Path(audio.filename or "").suffix or ".webm"))
            received.write_bytes(audio.file.read())
            wav = Path(folder) / "question.wav"
            try:
                run_tool(
                    "ffmpeg",
                    ["-y", "-loglevel", "error", "-i", str(received), "-ac", "1", "-ar", "16000", str(wav)],
                )
            except RuntimeError as error:
                raise HTTPException(400, f"녹음을 읽을 수 없습니다: {error}") from error
            if not speech:
                speech.append(transcriber or get_transcriber(settings))
            text = " ".join(s.text for s in speech[0].transcribe(wav).segments).strip()
        if not text:
            raise HTTPException(400, "질문을 알아듣지 못했습니다. 다시 말해 주세요.")
        return ask_and_publish(
            AskBody(question=text, presentation=presentation, clip_id=clip_id or None),  # type: ignore[arg-type]
            {"voice": True},
        )

    @app.get("/api/events/history")
    def history(after: int = 0) -> list[dict[str, Any]]:
        return events.after(after)

    @app.get("/api/events")
    async def stream(request: Request, after: int | None = None) -> StreamingResponse:
        """after 번호 뒤의 이벤트부터 흘려보낸다. 없으면 지금 이후의 것만 보낸다.

        브라우저가 끊겼다가 다시 붙을 때 보내는 Last-Event-ID가 있으면 그 뒤부터 보낸다.
        주소의 after는 처음 붙을 때의 값이라, 그대로 쓰면 이미 받은 이벤트를 다시 보내게 된다.
        """
        last_id = request.headers.get("last-event-id")
        if last_id and last_id.isdigit():
            start = int(last_id)
        else:
            start = after if after is not None else events.last

        async def generate():
            seen = start
            quiet = 0.0
            while not await request.is_disconnected():
                fresh = events.after(seen)
                for event in fresh:
                    seen = event["id"]
                    payload = json.dumps(event, ensure_ascii=False)
                    yield f"id: {seen}\nevent: {event['type']}\ndata: {payload}\n\n"
                if fresh:
                    quiet = 0.0
                else:
                    quiet += 0.25
                    if quiet >= 15:  # 연결이 끊기지 않게 가끔 빈 줄을 보낸다
                        quiet = 0.0
                        yield ": keep-alive\n\n"
                await asyncio.sleep(0.25)

        return StreamingResponse(
            generate(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @app.get("/files/{path:path}")
    def files(path: str) -> FileResponse:
        """데이터 폴더의 이미지(근거 프레임, 후보 프레임)만 내보낸다. 영상과 JSON은 내보내지 않는다."""
        target = (settings.data_dir / path).resolve()
        if (
            target.suffix.lower() != ".jpg"
            or not target.is_relative_to(settings.data_dir.resolve())
            or not target.is_file()
        ):
            raise HTTPException(404, "없는 파일입니다.")
        return FileResponse(target, media_type="image/jpeg")

    return app


def _to_mp4(source: Path, target: Path) -> None:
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


def serve(host: str = "127.0.0.1", port: int = 8000) -> None:
    import uvicorn  # 서버를 켤 때만 필요하다

    # 열린 실시간 연결(/api/events)이 있어도 Ctrl+C로 바로 꺼지게 기다리는 시간을 짧게 둔다.
    uvicorn.run(create_app(), host=host, port=port, timeout_graceful_shutdown=1)
