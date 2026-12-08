"""HTTP 서버: 안경이 영상과 질문을 보내는 입구이자, 데모·실험·개발자 화면.

- GET  /           웹 데모: 안경 화면과 같은 HUD로 질문·응답을 본다. 웹캠 녹화도 된다 (app.html)
- GET  /dev        개발자 화면: 기억이 단계별로 채워지는 과정과 모델 응답, 클립 지우기 (dev.html)
- GET  /cnc        모의 CNC 조작반 (cnc.html). ?study=1 사람 실험, ?scenario=finish 데모 대본
- GET  /hub        허브: 안경 연결·라이브 버튼과 모든 화면 링크 (hub.html, hub.py. 명령은 이 맥에서만)
- GET  /stage      데모 무대: Capture · Represent · Transfer · Verify 네 칸을 한 화면에 (stage.html)
- POST /api/clips  영상 업로드 -> data/videos/expert/에 원본 보관 -> register_clip -> build_memories (백그라운드)
- DELETE /api/clips/{id}  클립과 그 기억을 함께 지운다 (원본 영상은 data/videos/에 남는다)
- POST /api/ask    질문 -> 실험: answer_question (AI는 고르기만), 데모(presentation="demo"): demo_answer
- POST /api/ask/voice  음성 질문 -> 받아 적기 API -> /api/ask와 같음
- POST /api/study/cnc-records  모의 CNC 실험 세션 기록 저장
- GET  /api/study/results      실험 결과 요약 (RQ1, RQ2)
- GET  /api/events 진행 상황, 모델 응답, 질문·응답을 실시간으로 흘려보낸다 (Server-Sent Events)

단계의 진입 함수만 부른다. 모델 응답은 LLM을 감싸서(RecordingLLM) 기록하므로 단계 코드는 모른다.
한 클립을 처리한 기록은 data/clips/<clip_id>/trace.json에 남겨, 서버를 다시 켜도 개발자 페이지에서 볼 수 있다.

실행: vgm serve [--host ::] [--port 8000]  (보통은 glasses/start.sh 가 켠다)
"""

from __future__ import annotations

import asyncio
import json
import re
import shutil
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Callable, Literal, Sequence

from fastapi import Body, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel

from vgm.capture import load_clip, register_clip
from vgm.config import Settings, get_settings
from vgm.ffmpeg import run_tool
from vgm.hub import add_hub_routes
from vgm.memory_store import load_condition, load_memory, load_scene
from vgm.providers.asr import Transcriber, get_question_transcriber
from vgm.providers.llm import LabeledImage, MultimodalLLM, get_llm
from vgm.represent import build_memories
from vgm.schemas import PRESENTATIONS, Clip, HudResponse, Presentation, Transcript
from vgm.study.records import TASKS, save_record
from vgm.transfer import answer_question, demo_answer
from vgm.verify import study_results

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
    presentation: Presentation | Literal["demo"] = "guide"  # demo면 데모 응답
    clip_id: str | None = None
    fresh: bool = False  # 데모: 저장해 둔 안내 문장 대신 새로 만든다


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
        """클립의 안내 카드 (memories/<clip_id>/conditions/)."""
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
        return page("app.html")  # 예전 주소. / 와 같다

    @app.get("/cnc")
    def cnc_page() -> FileResponse:
        return page("cnc.html")

    @app.post("/api/study/cnc-records")
    def cnc_record(record: dict[str, Any] = Body(...)) -> dict[str, str]:
        """모의 CNC 실험(/cnc?study=1)의 세션 기록 하나를 저장한다: data/study/records/<참가자>/cnc-<문제>-<시각>.json"""
        try:
            path = save_record(record, settings)
        except ValueError as error:
            raise HTTPException(400, str(error)) from error
        events.publish("study", None, {k: record.get(k) for k in ("participant", "session", "task", "condition", "completed", "duration_s", "errors")})
        return {"file": str(path.relative_to(settings.data_dir))}

    # 지금 진행 중인 실험 세션. 실험 화면(/cnc?study=1)이 세션을 열면 그 문제의 기억을 골라 두고,
    # 안경 질문(clip_id 없이 오는 실험 B·C)은 그 기억 안에서만 답한다.
    active: dict[str, Any] = {}

    def study_clip(task: str) -> str | None:
        """문제(check, tool, dry)의 기억: data/videos/study/study_<문제>.mov로 만든 클립 중 가장 최근 것."""
        found = []
        for folder in settings.memories_dir.glob(f"study_{task}-*"):
            if load_memory(folder.name, settings) is None:
                continue
            try:
                found.append((load_clip(folder.name, settings).created_at, folder.name))
            except (FileNotFoundError, ValueError):
                continue
        return max(found)[1] if found else None

    @app.post("/api/study/active")
    def set_active(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
        task = body.get("task")
        if task not in TASKS:
            raise HTTPException(400, f"문제는 {', '.join(TASKS)} 중 하나여야 합니다.")
        clip_id = study_clip(task)
        if clip_id is None:
            raise HTTPException(404, f"문제 {task}의 기억이 없습니다. data/videos/study/study_{task}.mov를 서버에 올려 기억을 만드세요.")
        now = {**{k: body.get(k) for k in ("participant", "session", "condition")}, "task": task, "clip_id": clip_id}
        if now != active:  # 실험 화면은 3초마다 다시 알린다. 바뀐 때만 이벤트를 낸다
            active.clear()
            active.update(now)
            events.publish("study_active", clip_id, dict(active))
        return dict(active)

    add_hub_routes(app, settings, active)

    @app.get("/hub")
    def hub_page() -> FileResponse:
        return page("hub.html")

    @app.get("/api/study/active")
    def get_active() -> dict[str, Any]:
        return dict(active)

    @app.delete("/api/study/active")
    def clear_active() -> dict[str, Any]:
        """실험자가 참가자 표로 돌아가면 세션을 닫는다. 안경은 "실험 준비 중"에서 기다린다."""
        active.clear()
        events.publish("study_active", None, {})
        return {}

    @app.get("/api/study/video/{task}")
    def study_video(task: str) -> FileResponse:
        """문제의 숙련자 영상 (data/videos/study/study_<문제>.*). 브라우저가 재생할 수 있게 H.264 mp4로 바꿔 둔 것을 준다."""
        if task not in TASKS:
            raise HTTPException(404, "없는 문제입니다.")
        folder = settings.videos_dir / "study"
        sources = [p for p in folder.glob(f"study_{task}.*") if p.is_file()]
        if not sources:
            raise HTTPException(404, f"data/videos/study/study_{task}.mov가 없습니다.")
        source = max(sources, key=lambda p: p.stat().st_mtime)
        web = folder / ".web" / f"study_{task}.mp4"
        if not web.exists() or web.stat().st_mtime < source.stat().st_mtime:
            web.parent.mkdir(parents=True, exist_ok=True)
            run_tool("ffmpeg", ["-y", "-loglevel", "error", "-i", str(source), "-vf", "scale=-2:1080",
                                "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p",
                                "-c:a", "aac", "-movflags", "+faststart", str(web)])
        return FileResponse(web, media_type="video/mp4")

    @app.get("/api/study/results")
    def results() -> dict[str, Any]:
        """실험 결과 요약 (verify/results.py). 데모 무대의 Verify 칸이 읽는다."""
        return study_results(settings)

    @app.get("/stage")
    def stage_page() -> FileResponse:
        return page("stage.html")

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
                # 원본은 data/videos/ 에 모아 둔다 (안경 녹화는 demo/, 그 밖은 expert/).
                # 안경 녹화는 세로 광각이라 조작반이 작게 찍힌다 → 가로 4:3으로 잘라 그것으로 기억을 만든다
                portrait = _is_portrait(ready)
                kept = keep_video(ready, settings.videos_dir / ("demo" if portrait or stem.startswith("glasses") else "expert"))
                if portrait:
                    cropped = kept.with_name(f"{kept.stem}-crop.mp4")
                    _crop_portrait(kept, cropped, settings.capture_crop_y, settings.capture_zoom)
                    kept = cropped
                clip = register_clip(kept, consent=True, settings=settings)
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

    @app.delete("/api/clips/{clip_id}")
    def delete_clip(clip_id: str) -> dict[str, Any]:
        """클립과 그 기억(전사, 처리 기록, 기억, 근거 프레임, 안내 카드)을 함께 지운다.

        원본 영상은 data/videos/에 따로 있으므로 남는다 (같은 영상으로 다시 만들 수 있다).
        """
        clip_dir = (settings.clips_dir / clip_id).resolve()
        memory_dir = (settings.memories_dir / clip_id).resolve()
        if clip_dir.parent != settings.clips_dir.resolve() or not clip_dir.is_dir():
            raise HTTPException(404, f"없는 클립입니다: {clip_id}")
        with jobs_lock:
            busy = (jobs.get(clip_id) or {}).get("state") in ("queued", "representing")
            if busy:
                raise HTTPException(409, "기억을 만드는 중인 클립은 지울 수 없습니다. 끝난 뒤 지우세요.")
            jobs.pop(clip_id, None)
        removed = []
        for folder in (clip_dir, memory_dir):
            if folder.is_dir() and folder.parent in (settings.clips_dir.resolve(), settings.memories_dir.resolve()):
                shutil.rmtree(folder)
                removed.append(str(folder.relative_to(settings.data_dir.resolve())))
        events.publish("deleted", clip_id, {"removed": removed})
        return {"deleted": clip_id, "removed": removed}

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

    def latest_demo_clip() -> str | None:
        """데모에 쓸 기억: study_ 가 아닌 클립 중 가장 최근에 등록된 것 (기억이 다 만들어진 것)."""
        found = []
        for folder in settings.memories_dir.iterdir() if settings.memories_dir.exists() else []:
            if folder.name.startswith("study_") or load_memory(folder.name, settings) is None:
                continue
            try:
                found.append((load_clip(folder.name, settings).created_at, folder.name))
            except (FileNotFoundError, ValueError):
                continue
        return max(found)[1] if found else None

    def ask_and_publish(body: AskBody, extra: dict[str, Any] | None = None) -> dict[str, Any]:
        """질문에 답한다. 안경에 보낼 HudResponse에, 근거 이미지를 받을 주소를 붙인다."""
        if body.presentation != "demo" and body.clip_id is None and active:
            body = body.model_copy(update={"clip_id": active["clip_id"]})  # 실험 세션의 기억으로 답한다
        if body.presentation == "demo" and body.clip_id is None:
            # 데모는 무조건 마지막으로 찍은 클립 하나 (실험 study_ 기억과 예전 데모는 쓰지 않는다)
            latest = latest_demo_clip()
            if latest is None:
                nothing = HudResponse(kind="none", presentation="demo", clip_id=None, title=None, steps=[],
                                      lines=["아직 찍은 장면이 없습니다.", "먼저 '장면 기록하기'로 시연을 찍어 주세요."])
                return {**nothing.model_dump(), "image_url": None, "question": body.question}
            body = body.model_copy(update={"clip_id": latest})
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

    speech: list[Transcriber] = []  # 음성 질문용 받아 적기 (API, 실패하면 로컬). 처음 쓸 때 만든다

    @app.post("/api/ask/voice")
    def ask_voice(
        audio: UploadFile = File(...),
        presentation: str = Form("guide"),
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
                speech.append(transcriber or get_question_transcriber(settings))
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


def keep_video(source: Path, folder: Path) -> Path:
    """영상을 folder에 보관한다. 같은 이름이 있으면 시각을 붙인다."""
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / source.name
    if target.exists():
        target = folder / f"{source.stem}-{time.strftime('%Y%m%d-%H%M%S')}{source.suffix}"
    shutil.copyfile(source, target)
    return target


def _is_portrait(video: Path) -> bool:
    """세로 영상인가 (회전 정보를 반영한 크기로 본다)."""
    out = run_tool("ffprobe", ["-v", "error", "-select_streams", "v:0", "-show_entries",
                               "stream=width,height:stream_side_data=rotation", "-of", "json", str(video)])
    stream = (json.loads(out).get("streams") or [{}])[0]
    w, h = stream.get("width", 0), stream.get("height", 0)
    rotation = next((abs(int(d.get("rotation", 0))) for d in stream.get("side_data_list", []) if "rotation" in d), 0)
    if rotation in (90, 270):
        w, h = h, w
    return h > w


def _crop_portrait(source: Path, target: Path, crop_y: float, zoom: float) -> None:
    """세로 영상에서 가로 4:3 부분을 잘라낸다. 폭은 전체의 1/zoom, 세로 위치는 crop_y (0 위 ~ 1 아래)."""
    zoom = max(1.0, zoom)
    crop_y = min(1.0, max(0.0, crop_y))
    w = f"trunc(iw/{zoom}/2)*2"
    h = f"trunc(iw/{zoom}*3/4/2)*2"
    run_tool("ffmpeg", ["-y", "-loglevel", "error", "-i", str(source),
                        "-vf", f"crop={w}:{h}:(iw-{w})/2:(ih-{h})*{crop_y}",
                        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
                        "-c:a", "aac", "-movflags", "+faststart", str(target)])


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
    if host != "::":
        uvicorn.run(create_app(), host=host, port=port, timeout_graceful_shutdown=1)
        return
    # "::" = IPv6와 IPv4 둘 다 받기. 아이폰 핫스팟은 기기끼리 IPv6로만 통하고(안경),
    # 에뮬레이터와 브라우저는 127.0.0.1(IPv4)로 온다. 기본 설정은 IPv6만 받으므로 소켓을 직접 만든다.
    import socket

    sock = socket.socket(socket.AF_INET6, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
    sock.bind(("::", port))
    config = uvicorn.Config(create_app(), timeout_graceful_shutdown=1)
    uvicorn.Server(config).run(sockets=[sock])
