"""HTTP 서버를 조립한다: 화면(web/*.html)과, 기능별 라우트 파일을 붙인다.

화면
- GET /        데모 화면: 안경(시뮬레이터 또는 실물) · 기억 만들기 과정 · 모의 CNC 를 한 장에 (web/demo.html)
- GET /glasses 안경 시뮬레이터: 안경 앱과 같은 메뉴·화면·조작, 웹캠으로 장면 기록 (web/glasses.html)
- GET /dev     개발자 화면: 기억이 단계별로 채워지는 과정과 모델 응답, 클립 지우기 (web/dev.html)
- GET /cnc     모의 CNC 조작반 (web/cnc.html). ?study=1 사람 실험, ?scenario=finish 데모 대본
- GET /stage   데모 무대: Capture · Represent · Verify · Transfer 네 칸을 한 화면에 (web/stage.html)
- GET /hub     허브: 안경 연결 버튼과 모든 화면 링크 (web/hub.html, 명령은 이 맥에서만)

API (파일별)
- clips.py   영상 올리기 → 기억 만들기, 클립 목록·지우기, 근거 이미지
- ask.py     질문에 답하기 (글, 음성)
- study.py   사람 실험 세션·기록·결과
- events.py  진행 상황 실시간 전달 (Server-Sent Events)
- hub.py     허브 명령 (안경 연결 등 scripts/)

단계의 진입 함수만 부른다. 모델 응답은 LLM을 감싸서(RecordingLLM) 기록하므로 단계 코드는 모른다.

실행: vgm serve [--host ::] [--port 8000]  (보통은 scripts/start.sh 가 켠다)
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.responses import FileResponse

from vgm.config import Settings, get_settings
from vgm.providers.asr import Transcriber
from vgm.providers.llm import MultimodalLLM
from vgm.server.ask import add_ask_routes
from vgm.server.clips import add_clip_routes
from vgm.server.context import Context
from vgm.server.events import add_event_routes
from vgm.server.hub import add_hub_routes
from vgm.server.study import add_study_routes

WEB = Path(__file__).resolve().parents[1] / "web"
PAGES = {"/": "demo.html", "/glasses": "glasses.html", "/dev": "dev.html", "/cnc": "cnc.html",
         "/stage": "stage.html", "/hub": "hub.html"}


def create_app(
    settings: Settings | None = None,
    *,
    transcriber: Transcriber | None = None,
    llm: MultimodalLLM | None = None,
    box_llm: MultimodalLLM | None = None,
) -> FastAPI:
    """서버를 만든다. 모델을 주지 않으면 .env의 설정으로 연결한다 (테스트에서는 가짜를 준다)."""
    ctx = Context(settings or get_settings(), transcriber=transcriber, llm=llm, box_llm=box_llm)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        yield
        ctx.worker.shutdown(wait=False, cancel_futures=True)

    app = FastAPI(title="Visually Grounded Memory", lifespan=lifespan)
    app.state.events = ctx.events
    app.state.jobs = ctx.jobs

    for route, name in PAGES.items():
        app.add_api_route(route, _page(name), methods=["GET"], include_in_schema=False)

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        s = ctx.settings
        return {"ok": True, "llm_model": s.llm_model, "box_model": s.box_model or s.llm_model,
                "asr_model": s.asr_model}

    add_clip_routes(app, ctx)
    add_ask_routes(app, ctx)
    add_study_routes(app, ctx)
    add_event_routes(app, ctx.events)
    add_hub_routes(app, ctx.settings, ctx.active)
    return app


def _page(name: str):
    def page() -> FileResponse:
        return FileResponse(WEB / name, media_type="text/html", headers={"Cache-Control": "no-store"})

    return page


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
