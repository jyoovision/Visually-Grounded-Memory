"""질문에 답하기 (Transfer): 안경·웹 화면이 묻고, 안경 HUD에 그릴 응답을 돌려준다.

- POST /api/ask        질문 -> 실험: answer_question (AI는 고르기만), 데모(presentation="demo"): demo_answer
- POST /api/ask/voice  음성 질문 -> 받아 적기 API -> /api/ask와 같음

어느 기억으로 답할지: clip_id를 주면 그것. 없으면
- 실험: 실험 세션이 열려 있을 때 그 문제의 기억 하나 (study.py)
- 데모: 실험용(study_)을 뺀 모든 기억 중에서 질문에 맞는 것 (transfer/demo.py demo_memories). 고른 기억은 응답의 clip_id
"""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from pydantic import BaseModel

from vgm.example import MOCK_NO_VOICE, MockMiss
from vgm.providers.asr import Transcriber, get_question_transcriber
from vgm.schemas import Presentation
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

    def ask_and_publish(body: AskBody, extra: dict[str, Any] | None = None) -> dict[str, Any]:
        """질문에 답한다. 안경에 보낼 HudResponse에, 근거 이미지를 받을 주소를 붙인다."""
        if body.presentation != "demo" and body.clip_id is None and ctx.active:
            body = body.model_copy(update={"clip_id": ctx.active["clip_id"]})  # 실험 세션의 기억으로 답한다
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
        except MockMiss as error:  # MOCK 모드에서 예시 질문이 아닌 것
            events.publish("ask_failed", body.clip_id, {"asked": asked, "error": str(error)})
            raise HTTPException(400, str(error)) from error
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
            response.clip_id or body.clip_id,  # 데모는 서버가 고른 기억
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
        if ctx.mock:
            raise HTTPException(400, MOCK_NO_VOICE)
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
