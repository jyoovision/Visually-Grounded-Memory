"""사람 실험 (Verify): 실험 화면이 세션을 열고 기록을 남기며, 결과를 모아 본다.

- POST   /api/study/active       실험 화면이 세션(참가자·퀴즈·문제·조건)을 연다. 3초마다 다시 알린다
- GET    /api/study/active       안경이 2초마다 묻는다: 지금 무슨 조건인가
- DELETE /api/study/active       참가자 표로 돌아가면 닫는다 (안경은 "실험 준비 중")
- GET    /api/study/video/{task} 학습 장면 영상 (브라우저용 H.264로 바꿔 둔 것)
- POST   /api/study/cnc-records  퀴즈 하나의 기록 저장
- GET    /api/study/results      결과 요약 (verify/results.py)
"""

from __future__ import annotations

from typing import Any

from fastapi import Body, FastAPI, HTTPException
from fastapi.responses import FileResponse

from vgm.capture import load_clip
from vgm.memory_store import load_memory
from vgm.server.context import Context
from vgm.server.videos import to_web_mp4
from vgm.study.records import TASKS, save_record
from vgm.verify import study_results


def add_study_routes(app: FastAPI, ctx: Context) -> None:
    settings, events, active = ctx.settings, ctx.events, ctx.active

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

    @app.post("/api/study/cnc-records")
    def cnc_record(record: dict[str, Any] = Body(...)) -> dict[str, str]:
        """모의 CNC 실험(/cnc?study=1)의 세션 기록 하나를 저장한다: data/study/records/<참가자>/cnc-<문제>-<시각>.json"""
        try:
            path = save_record(record, settings)
        except ValueError as error:
            raise HTTPException(400, str(error)) from error
        events.publish("study", None, {k: record.get(k) for k in ("participant", "session", "task", "condition", "completed", "duration_s", "errors")})
        return {"file": str(path.relative_to(settings.data_dir))}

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
            to_web_mp4(source, web)
        return FileResponse(web, media_type="video/mp4")

    @app.get("/api/study/results")
    def results() -> dict[str, Any]:
        """실험 결과 요약 (verify/results.py). 데모 무대의 Verify 칸이 읽는다."""
        return study_results(settings)
