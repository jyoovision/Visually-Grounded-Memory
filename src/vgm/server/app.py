"""HTTP 서버를 조립한다: 화면(web/*.html)과, 기능별 라우트 파일을 붙인다.

화면
- GET /         허브: 시작하기(→ /expert)와 안경 연결 상태·버튼 하나 (web/hub.html). vgm start 가 여는 곳
- GET /expert   본체, 숙련자 탭: 안경 · Capture · Represent (web/app.html)
- GET /novice   본체, 초보자 탭: 안경 · Transfer (web/app.html)
- GET /study    사람 실험: 참가자 표와 결과 → 학습 장면 → 퀴즈 3개 (web/study.html)
- GET /dev      개발자 화면: 기억이 단계별로 채워지는 과정과 모델 응답, 클립 지우기 (web/dev.html)
본체 안에 들어가는 부품
- GET /glasses  안경 시뮬레이터: 안경 앱과 같은 메뉴·화면·조작, 웹캠으로 장면 기록 (web/glasses.html)
- GET /cnc      모의 CNC 조작반 (web/cnc.html). ?scenario=finish 데모 대본, check|tool|dry 실험 문제
옛 주소: /hub → /, /?view=novice → /novice (예전 링크와 북마크)

API (파일별)
- clips.py   영상 올리기 → 기억 만들기, 클립 목록·지우기, 근거 이미지
- ask.py     질문에 답하기 (글, 음성)
- study.py   사람 실험 세션·기록·결과
- events.py  진행 상황 실시간 전달 (Server-Sent Events)
- hub.py     허브의 안경 연결 (scripts/rokid.sh)

단계의 진입 함수만 부른다. 모델 응답은 LLM을 감싸서(RecordingLLM) 기록하므로 단계 코드는 모른다.

실행: vgm start (허브를 열고 이 터미널에서 돈다, vgm/start.py) · 서버만: vgm serve [--host ::] [--port 8000]
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, RedirectResponse, Response

from vgm.config import Settings, get_settings
from vgm.example import MOCK_FILE, MockLLM, load_record
from vgm.providers.asr import Transcriber
from vgm.providers.llm import MultimodalLLM
from vgm.server.ask import add_ask_routes
from vgm.server.clips import add_clip_routes
from vgm.server.context import Context
from vgm.server.events import add_event_routes
from vgm.server.hub import add_hub_routes
from vgm.server.study import add_study_routes

WEB = Path(__file__).resolve().parents[1] / "web"
PAGES = {"/expert": "app.html", "/novice": "app.html", "/glasses": "glasses.html", "/study": "study.html",
         "/cnc": "cnc.html", "/dev": "dev.html"}


def create_app(
    settings: Settings | None = None,
    *,
    transcriber: Transcriber | None = None,
    llm: MultimodalLLM | None = None,
    box_llm: MultimodalLLM | None = None,
) -> FastAPI:
    """서버를 만든다. 모델을 주지 않으면 .env의 설정으로 연결한다 (테스트에서는 가짜를 준다)."""
    settings = settings or get_settings()
    # API 키가 없으면 MOCK 모드: 질문은 예제 기록으로 답하고, 기억은 예제 영상으로만 만든다 (vgm/example.py)
    mock = llm is None and not settings.llm_api_key and MOCK_FILE.exists()
    ctx = Context(settings, transcriber=transcriber, llm=MockLLM(load_record()) if mock else llm,
                  box_llm=box_llm, mock=mock)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        yield
        ctx.worker.shutdown(wait=False, cancel_futures=True)

    app = FastAPI(title="Visually Grounded Memory", lifespan=lifespan)
    app.state.events = ctx.events
    app.state.jobs = ctx.jobs
    app.state.mock = ctx.mock

    for route, name in PAGES.items():
        app.add_api_route(route, _page(name), methods=["GET"], include_in_schema=False)

    @app.get("/", include_in_schema=False)
    def home(request: Request) -> Response:
        """허브. 예전 데모 화면 주소(/?view=…, /?glasses=…)는 본체로 넘겨 준다."""
        query = request.query_params
        if any(k in query for k in ("view", "glasses", "cnc")):
            rest = "&".join(f"{k}={v}" for k, v in query.multi_items() if k != "view")
            target = "/novice" if query.get("view") in ("novice", "demo") else "/expert"
            return RedirectResponse(target + (f"?{rest}" if rest else ""))
        return _page("hub.html")()

    @app.get("/hub", include_in_schema=False)
    def old_hub() -> RedirectResponse:
        return RedirectResponse("/")

    @app.get("/favicon.ico", include_in_schema=False)
    def favicon() -> Response:  # 브라우저가 늘 찾는 아이콘 (없으면 화면마다 404가 콘솔에 찍힌다)
        return Response(FAVICON, media_type="image/svg+xml", headers={"Cache-Control": "max-age=86400"})

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        s = ctx.settings
        if ctx.mock:
            return {"ok": True, "mode": "mock", "llm_model": "mock", "box_model": "mock", "asr_model": "mock"}
        return {"ok": True, "mode": "live", "llm_model": s.llm_model, "box_model": s.box_model or s.llm_model,
                "asr_model": s.asr_model}

    add_clip_routes(app, ctx)
    add_ask_routes(app, ctx)
    add_study_routes(app, ctx)
    add_event_routes(app, ctx.events)
    add_hub_routes(app, ctx.settings, ctx.active)
    return app


# 탭 아이콘: 초록 HUD 색의 bounding box 모서리
FAVICON = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32">'
    '<rect width="32" height="32" rx="7" fill="#0b1013"/>'
    '<path d="M7 13V7h6M19 7h6v6M25 19v6h-6M13 25H7v-6" fill="none" stroke="#44ff96" stroke-width="3"/>'
    "</svg>"
)


def _page(name: str):
    def page() -> FileResponse:
        return FileResponse(WEB / name, media_type="text/html", headers={"Cache-Control": "no-store"})

    return page


def serve(host: str = "127.0.0.1", port: int = 8000, app: FastAPI | None = None, quiet: bool = False) -> None:
    """서버를 이 프로세스에서 돌린다 (Ctrl+C로 끝). quiet면 요청 기록을 찍지 않는다 (vgm start가 따로 알린다)."""
    import uvicorn  # 서버를 켤 때만 필요하다

    app = app or create_app()
    # 열린 실시간 연결(/api/events)이 있어도 Ctrl+C로 바로 꺼지게 기다리는 시간을 짧게 둔다.
    options = {"timeout_graceful_shutdown": 1, **({"log_level": "warning", "access_log": False} if quiet else {})}
    if host != "::":
        uvicorn.run(app, host=host, port=port, **options)
        return
    # "::" = IPv6와 IPv4 둘 다 받기. 아이폰 핫스팟은 기기끼리 IPv6로만 통하고(안경),
    # 에뮬레이터와 브라우저는 127.0.0.1(IPv4)로 온다. 기본 설정은 IPv6만 받으므로 소켓을 직접 만든다.
    import socket

    sock = socket.socket(socket.AF_INET6, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
    sock.bind(("::", port))
    config = uvicorn.Config(app, **options)
    uvicorn.Server(config).run(sockets=[sock])
