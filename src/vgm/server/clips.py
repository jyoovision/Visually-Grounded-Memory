"""클립과 기억 (Capture → Represent): 영상을 받아 기억을 만들고, 만든 것을 보여 주고 지운다.

- POST   /api/clips             영상 업로드 -> data/videos/에 원본 보관 -> register_clip -> build_memories (백그라운드)
- GET    /api/clips             클립 목록과 상태
- GET    /api/clips/{id}        클립 하나: 전사, 기억, 장면, 안내 카드
- GET    /api/clips/{id}/trace  마지막으로 기억을 만들 때의 기록 (개발자 화면)
- DELETE /api/clips/{id}        클립과 그 기억을 함께 지운다 (원본 영상은 data/videos/에 남는다)
- GET    /files/{path}          데이터 폴더의 근거 이미지(jpg)만
- GET    /api/clips/{id}/video  클립 영상 (화면에서 무슨 클립인지 보여 준다)
- GET    /api/example           예제(README 클립): 모드(mock/live), 숙련자가 한 말, 예시 질문, 예제 기억의 상태
- GET    /api/example/video     예제 영상
- POST   /api/example           예제 영상으로 기억 만들기. {"mock": true}거나 API 키가 없으면 mock (vgm/example.py)

한 클립을 처리한 기록은 data/clips/<clip_id>/trace.json에 남겨, 서버를 다시 켜도 개발자 화면에서 볼 수 있다.
"""

from __future__ import annotations

from vgm.config import write_text_atomic

import json
import re
import shutil
import tempfile
from pathlib import Path
from typing import Any

from fastapi import Body, FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse

from vgm.capture import load_clip, register_clip
from vgm.example import (
    EXAMPLE_SAID, MOCK_ONLY_EXAMPLE, QUESTIONS, VIDEO, example_clip_id, is_mock, mark, mock_providers, register_example,
)
from vgm.memory_store import load_memory, load_scene
from vgm.represent import build_memories
from vgm.schemas import Clip, Transcript
from vgm.server.context import Context
from vgm.server.videos import crop_portrait, is_portrait, keep_video, to_mp4

# 그대로 등록하는 영상 형식. 나머지(브라우저가 녹화한 webm 등)는 mp4로 바꿔서 등록한다.
# 브라우저의 webm은 영상 길이가 비어 있는 경우가 많고, 원하는 시각의 프레임을 꺼내기도 어렵다.
KEEP_FORMATS = {".mp4", ".mov", ".m4v"}


def add_clip_routes(app: FastAPI, ctx: Context) -> None:
    settings, events = ctx.settings, ctx.events

    def represent(clip: Clip, since: int, mock: bool | None = None) -> None:
        """기억을 만든다. mock이 None이면 서버의 모델로, True면 예제 기록으로, False면 실제 모델로 (예제)."""
        ctx.set_job(clip.id, state="representing", step=None, error=None)
        events.publish("started", clip.id, {})

        def progress(step: str, data: dict[str, Any]) -> None:
            ctx.set_job(clip.id, step=step)
            events.publish("step", clip.id, {"step": step, **data})

        transcriber, llm, box_llm = ctx.transcriber, ctx.llm, ctx.box_llm
        if mock:
            transcriber, recorded = mock_providers()
            llm = box_llm = recorded.fresh()  # 기록을 처음부터 (대상 위치 찾기도 같은 기록에서)
        try:
            memory, observations = build_memories(
                clip,
                transcriber=transcriber,
                llm=ctx.recording(llm, settings.llm_model, clip.id),
                box_llm=ctx.recording(box_llm, settings.box_model or settings.llm_model, clip.id),
                settings=settings,
                progress=progress,
            )
            if mock is not None:
                mark(clip.id, settings, mock)
        except Exception as error:  # 서버는 계속 돌고, 실패를 화면과 클라이언트에 알린다
            ctx.set_job(clip.id, state="failed", error=str(error))
            events.publish("failed", clip.id, {"error": str(error)})
        else:
            ctx.set_job(clip.id, state="done")
            scene = load_scene(clip.id, settings)
            events.publish(
                "saved",
                clip.id,
                {
                    "memory": memory.model_dump(),
                    "scene": scene.model_dump() if scene else None,
                    "conditions": ctx.conditions(clip.id),
                    "observations": observations,
                },
            )
        # 이번 처리의 기록(등록부터 저장 또는 실패까지)을 클립 폴더에 남긴다.
        trace = [event for event in events.after(since) if event["clip_id"] == clip.id]
        write_text_atomic(settings.clips_dir / clip.id / "trace.json", json.dumps(trace, ensure_ascii=False, indent=1))

    @app.post("/api/clips", status_code=202)
    def upload_clip(
        video: UploadFile = File(...), consent: bool = Form(False)
    ) -> dict[str, Any]:
        """영상을 받아 클립으로 등록하고, 기억 만들기를 줄 세운다. 끝나기를 기다리지 않는다.

        응답의 event_id 뒤로 오는 이벤트를 /api/events에서 받으면 진행 상황을 놓치지 않는다.
        """
        if ctx.mock:
            raise HTTPException(400, MOCK_ONLY_EXAMPLE)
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
                    to_mp4(received, ready)
                # 원본은 data/videos/ 에 모아 둔다 (안경 녹화는 demo/, 그 밖은 expert/).
                # 안경 녹화는 세로 광각이라 조작반이 작게 찍힌다 → 가로 4:3으로 잘라 그것으로 기억을 만든다
                portrait = is_portrait(ready)
                kept = keep_video(ready, settings.videos_dir / ("demo" if portrait or stem.startswith("glasses") else "expert"))
                if portrait:
                    cropped = kept.with_name(f"{kept.stem}-crop.mp4")
                    crop_portrait(kept, cropped, settings.capture_crop_y, settings.capture_zoom)
                    kept = cropped
                clip = register_clip(kept, consent=True, settings=settings)
            except (ValueError, RuntimeError) as error:
                raise HTTPException(400, str(error)) from error

        return queue(clip)

    def queue(clip: Clip, mock: bool | None = None) -> dict[str, Any]:
        if ctx.busy(clip.id):
            raise HTTPException(409, f"이미 기억을 만들고 있는 클립입니다: {clip.id}")
        ctx.set_job(clip.id, state="queued", step=None, error=None)
        before = events.last
        events.publish("registered", clip.id, {"clip": clip.model_dump(), "mock": bool(mock)})
        ctx.worker.submit(represent, clip, before, mock)
        return {"clip": clip.model_dump(), "state": "queued", "event_id": before}

    @app.get("/api/example")
    def example() -> dict[str, Any]:
        clip_id = example_clip_id()
        registered = (settings.clips_dir / clip_id / "clip.json").exists()
        return {
            "mode": "mock" if ctx.mock else "live",
            "said": EXAMPLE_SAID,
            "questions": QUESTIONS,
            "clip_id": clip_id,
            **(ctx.clip_state(clip_id) if registered else {"state": None}),
            "mock": is_mock(clip_id, settings),
        }

    @app.get("/api/example/video")
    def example_video() -> FileResponse:
        return FileResponse(VIDEO, media_type="video/mp4")

    @app.post("/api/example", status_code=202)
    def make_example(body: dict[str, Any] = Body(default={})) -> dict[str, Any]:
        """예제 영상으로 기억을 만든다. 키가 없거나 {"mock": true}면 예제 기록(mock)으로."""
        mock = bool(body.get("mock")) or ctx.mock
        return {**queue(register_example(settings), mock), "mock": mock}

    @app.delete("/api/clips/{clip_id}")
    def delete_clip(clip_id: str) -> dict[str, Any]:
        """클립과 그 기억(전사, 처리 기록, 기억, 근거 프레임, 안내 카드)을 함께 지운다.

        원본 영상은 data/videos/에 따로 있으므로 남는다 (같은 영상으로 다시 만들 수 있다).
        """
        clip_dir = (settings.clips_dir / clip_id).resolve()
        memory_dir = (settings.memories_dir / clip_id).resolve()
        if clip_dir.parent != settings.clips_dir.resolve() or not clip_dir.is_dir():
            raise HTTPException(404, f"없는 클립입니다: {clip_id}")
        with ctx.jobs_lock:
            if (ctx.jobs.get(clip_id) or {}).get("state") in ("queued", "representing"):
                raise HTTPException(409, "기억을 만드는 중인 클립은 지울 수 없습니다. 끝난 뒤 지우세요.")
            ctx.jobs.pop(clip_id, None)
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
            clips.append({"clip": clip.model_dump(), **ctx.clip_state(clip.id), "mock": is_mock(clip.id, settings)})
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
            **ctx.clip_state(clip_id),
            "mock": is_mock(clip_id, settings),
            "transcript": transcript,
            "memory": memory.model_dump() if memory else None,
            "scene": scene.model_dump() if scene else None,
            "conditions": ctx.conditions(clip_id),
        }

    @app.get("/api/clips/{clip_id}/video")
    def clip_video(clip_id: str) -> FileResponse:
        try:
            clip = load_clip(clip_id, settings)
        except FileNotFoundError as error:
            raise HTTPException(404, str(error)) from error
        path = settings.resolve(clip.video_path)
        if not path.is_file():
            raise HTTPException(404, f"영상 파일이 없습니다: {clip.video_path}")
        return FileResponse(path, media_type={".mov": "video/quicktime", ".webm": "video/webm"}.get(path.suffix.lower(), "video/mp4"))

    @app.get("/api/clips/{clip_id}/trace")
    def get_trace(clip_id: str) -> list[dict[str, Any]]:
        """마지막으로 이 클립의 기억을 만들 때의 기록. 서버로 만든 적이 없으면 빈 목록."""
        path = settings.clips_dir / clip_id / "trace.json"
        if not path.resolve().is_relative_to(settings.clips_dir.resolve()):
            raise HTTPException(404, "없는 클립입니다.")
        if not path.exists():
            return []
        return json.loads(path.read_text(encoding="utf-8"))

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
