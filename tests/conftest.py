"""여러 테스트 파일이 함께 쓰는 fixture: 빈 데이터 폴더 설정, 3초짜리 테스트 영상, 실제 포트 서버와 브라우저."""

from __future__ import annotations

import socket
import threading
import time
from contextlib import contextmanager
from pathlib import Path

import pytest

from vgm.config import Settings
from vgm.ffmpeg import run_tool

@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        data_dir=tmp_path / "data",
        llm_api_key=None,
        llm_base_url=None,
        llm_model=None,
        asr_model="fake",
        asr_language=None,
    )


@pytest.fixture
def video(tmp_path: Path) -> Path:
    """소리가 있는 3초짜리 테스트 영상."""
    path = tmp_path / "sample clip.mp4"
    run_tool(
        "ffmpeg",
        [
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc=duration=3:size=320x240:rate=10",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=3",
            "-pix_fmt",
            "yuv420p",
            "-shortest",
            str(path),
        ],
    )
    return path


# ---- 실제 포트로 띄운 서버와 브라우저 (tests/test_browser.py, tests/test_live.py) ----


@contextmanager
def running(app):
    """앱을 빈 포트에 띄우고 주소를 준다. 브라우저가 붙을 수 있는 진짜 HTTP 서버."""
    import uvicorn

    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.05)
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        thread.join(timeout=5)


@pytest.fixture(scope="session")
def browser():
    """Playwright 브라우저. 설치된 Chrome이 있으면 그것, 없으면 `playwright install chromium`으로 받은 것.
    playwright가 없으면 이 fixture를 쓰는 테스트는 건너뛴다 (pip install -e '.[browser]')."""
    sync_api = pytest.importorskip("playwright.sync_api")
    with sync_api.sync_playwright() as pw:
        try:
            launched = pw.chromium.launch(channel="chrome")
        except Exception:
            try:
                launched = pw.chromium.launch()
            except Exception as error:
                pytest.skip(f"브라우저를 띄우지 못했습니다 (playwright install chromium): {error}")
        yield launched
        launched.close()


@pytest.fixture
def page(browser):
    """새 탭. 페이지의 JS 오류와 console.error를 모아 두고, 테스트가 끝날 때 없어야 한다."""
    context = browser.new_context(viewport={"width": 1400, "height": 900})
    tab = context.new_page()
    tab.errors = []
    tab.on("pageerror", lambda error: tab.errors.append(f"pageerror: {error}"))
    tab.on("console", lambda m: m.type == "error" and tab.errors.append(f"console: {m.text} ({m.location.get('url')})"))
    tab.on("response", lambda r: r.status >= 400 and tab.errors.append(f"HTTP {r.status}: {r.url}"))
    yield tab
    context.close()
    assert tab.errors == [], tab.errors
