"""질문에 답하기 (Transfer): 안경·웹 화면이 묻고, 안경 HUD에 그릴 응답을 돌려준다.

- POST /api/ask        질문 -> 실험: answer_question (AI는 고르기만), 데모(presentation="demo"): demo_answer
- POST /api/ask/voice  음성 질문 -> 받아 적기 API -> /api/ask와 같음

어느 기억으로 답할지: clip_id를 주면 그것. 없으면 실험 세션이 열려 있을 때 그 문제의 기억(실험),
데모는 마지막으로 찍은 클립(study_ 가 아닌 것).
"""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from pydantic import BaseModel

from vgm.capture import load_clip
from vgm.memory_store import load_memory
from vgm.providers.asr import Transcriber, get_question_transcriber
from vgm.schemas import HudResponse, Presentation
from vgm.server.context import Context
from vgm.server.videos import to_wav
from vgm.transfer import answer_question, demo_answer


class AskBody(BaseModel):
    question: str
    presentation: Presentation | Literal["demo"] = "guide"  # demo면 데모 응답
    clip_id: str | None = None
    fresh: bool = False  # 데모: 저장해 둔 안내 문장 대신 새로 만든다


def add_ask_routes(app: FastAPI, ctx: Context) -> None:
    settings, events = ctx.settings, ctx.events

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
        if body.presentation != "demo" and body.clip_id is None and ctx.active:
            body = body.model_copy(update={"clip_id": ctx.active["clip_id"]})  # 실험 세션의 기억으로 답한다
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
        recorded = ctx.recording(ctx.llm, settings.llm_model, None, calls)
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
                to_wav(received, wav)
            except RuntimeError as error:
                raise HTTPException(400, f"녹음을 읽을 수 없습니다: {error}") from error
            if not speech:
                speech.append(ctx.transcriber or get_question_transcriber(settings))
            text = " ".join(s.text for s in speech[0].transcribe(wav).segments).strip()
        if not text:
            raise HTTPException(400, "질문을 알아듣지 못했습니다. 다시 말해 주세요.")
        return ask_and_publish(
            AskBody(question=text, presentation=presentation, clip_id=clip_id or None),  # type: ignore[arg-type]
            {"voice": True},
        )
