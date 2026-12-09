"""브라우저 화면 테스트 (API 키 없이, 가짜 모델). 진짜 브라우저(Playwright)로 화면을 열고 조작한다.

playwright가 없으면 건너뛴다: pip install -e '.[browser]' (브라우저는 설치된 Chrome 또는 `playwright install chromium`)
화면마다 JS 오류와 console.error가 없어야 한다 (conftest.py의 page fixture).
"""

from __future__ import annotations

import time

import httpx
import pytest

from conftest import running
from fakes import BOXES, EXTRACTED, GROUNDED, FakeBoxLLM, FakeLLM, FakeTranscriber
from vgm.server import create_app

PAGES = {  # 주소 → 열리면 보여야 하는 요소
    "/": "a.start",
    "/expert": "#simFrame",
    "/novice": "#cncFrame",
    "/glasses": "#hud",
    "/study": "#study",
    "/cnc": '[data-k="CS"]',
    "/dev": "body",
}


@pytest.fixture
def server(settings, video):
    """가짜 모델로 기억 하나를 만들어 둔 서버."""
    app = create_app(settings, transcriber=FakeTranscriber(), llm=FakeLLM([EXTRACTED, GROUNDED]),
                     box_llm=FakeBoxLLM(BOXES))
    with running(app) as url:
        with video.open("rb") as f:
            clip = httpx.post(f"{url}/api/clips", files={"video": ("sample.mp4", f, "video/mp4")},
                              data={"consent": "true"}).json()["clip"]["id"]
        for _ in range(100):
            if httpx.get(f"{url}/api/clips/{clip}").json()["state"] in ("done", "failed"):
                break
            time.sleep(0.1)
        yield url


@pytest.mark.parametrize("path", PAGES)
def test_page_opens_without_errors(server, page, path):
    page.goto(server + path)
    page.wait_for_load_state("networkidle")
    page.locator(PAGES[path]).first.wait_for(state="attached")
    page.wait_for_timeout(500)  # 처음 그리기·첫 요청이 끝날 때까지


def hud(page) -> str:
    return page.locator("#hud").inner_text()


def test_glasses_simulator_menu_and_controls(server, page):
    page.goto(server + "/glasses")
    page.wait_for_load_state("networkidle")
    state = lambda: page.evaluate("[screen.t, screen.selected ?? screen.step ?? null]")  # noqa: E731
    assert state() == ["index", 0]

    page.keyboard.press("ArrowRight")                     # 앞으로 쓸기: 실험
    assert state() == ["index", 1]
    page.keyboard.press("Enter")                          # 열린 실험 세션이 없으면 기다린다
    page.wait_for_function("screen.t === 'studyWait'")
    assert "실험 준비 중" in hud(page)
    page.keyboard.press("Escape")                         # 두 번 탭: 메뉴로
    page.wait_for_function("screen.t === 'index'")

    page.keyboard.press("ArrowRight")                     # 조작 익히기
    page.keyboard.press("Enter")
    page.wait_for_function("screen.t === 'tutorial'")
    assert page.evaluate("screen.step") == 0
    page.keyboard.press("Enter")                          # 1단계: 탭 → 다음 단계로
    page.wait_for_function("screen.t === 'tutorial' && screen.step === 1", timeout=5000)
    page.keyboard.press("Escape")
    page.wait_for_function("screen.t === 'index'")

    page.click("#padNext")                                # 화면의 터치패드 버튼도 같은 동작
    assert page.evaluate("screen.selected") == 3          # 장면 기록하기
    page.keyboard.press("Enter")
    page.wait_for_function("screen.t === 'captureReady'")


def test_dev_page_lists_the_memory(server, page):
    page.goto(server + "/dev")
    page.wait_for_load_state("networkidle")
    page.get_by_text("옮긴다").first.wait_for()          # 가짜 모델이 만든 기억의 단계


def test_cnc_buttons_respond(server, page):
    page.goto(server + "/cnc?scenario=free")
    page.wait_for_load_state("networkidle")
    before = page.evaluate("document.body.innerText")
    page.locator('[data-k="MDI"]').first.dispatch_event("pointerdown", {"pointerId": 1})
    page.locator('[data-k="MDI"]').first.dispatch_event("pointerup", {"pointerId": 1})
    page.wait_for_function(f"document.body.innerText !== {before!r}", timeout=3000)


def test_mock_example_in_glasses_simulator(settings, page, monkeypatch):
    """API 키 없이: 예제로 기억 만들기(mock) → 기억하는 중 → 기억했어요 → 예시 질문 → 단계와 근거 장면."""
    from vgm import example

    monkeypatch.setattr(example, "PACE", 0)
    with running(create_app(settings)) as url:   # 모델을 주지 않고 키도 없다 → MOCK
        page.goto(url + "/glasses")
        page.wait_for_load_state("networkidle")
        page.get_by_text("MOCK", exact=True).wait_for()
        page.click("#exampleButton")
        page.wait_for_function("screen.t === 'saved'", timeout=30_000)
        assert "3단계" in hud(page)
        page.locator("#exampleQuestions button").first.click()   # 예시 질문: 절차
        page.wait_for_function("screen.t === 'steps'", timeout=10_000)
        page.keyboard.press("Enter")
        page.wait_for_function("screen.t === 'step'")
        page.wait_for_function(
            "[...document.querySelectorAll('#hud img')].some(i => i.complete && i.naturalWidth > 0)", timeout=10_000
        )
        assert not page.is_visible("#askCard")                    # 직접 적어 묻기는 키가 있을 때만
        page.goto("about:blank")  # 서버를 끄기 전에 화면을 닫는다


def test_hub_then_expert_then_novice(settings, page, monkeypatch):
    """허브의 시작하기 → EXPERT 탭 CAPTURE 칸에서 예제 클립 넣기(mock) → 안경 '기억했어요' → NOVICE로 → 예시 질문."""
    from vgm import example

    monkeypatch.setattr(example, "PACE", 0)
    with running(create_app(settings)) as url:
        page.goto(url + "/")
        page.click("a.start")                                         # 허브: 시작하기
        page.wait_for_url(url + "/expert")
        page.wait_for_load_state("networkidle")
        assert page.is_visible("#capture") and page.is_visible("#represent") and not page.is_visible("#transfer")
        sim = page.frame_locator("#simFrame")
        page.locator("#capExample").wait_for()
        # typeof로 묻는다 (함수를 그대로 돌려주면 Playwright가 그 함수를 불러 버린다)
        page.wait_for_function("typeof document.getElementById('simFrame').contentWindow.makeExample === 'function'")
        page.click("#capExample")
        frame = page.frame(url=lambda u: "/glasses" in u)
        frame.wait_for_function("screen.t === 'saved'", timeout=30_000)
        page.keyboard.press("Enter")                                  # 안경: NOVICE로 가서 묻기
        page.wait_for_function("view === 'novice'")
        assert page.url == url + "/novice"                            # 탭을 따라 주소도
        assert page.is_visible("#transfer") and not page.is_visible("#capture")
        frame.wait_for_function("screen.t === 'idle'")
        sim.locator("#exampleQuestions button").nth(1).click()        # MDI 버튼은 어디 있어?
        frame.wait_for_function("screen.t === 'answer'", timeout=10_000)
        page.go_back()                                                # 뒤로 가기: 직전 탭
        page.wait_for_function("view === 'expert'")
        page.click("h1 a")                                            # 이름을 누르면 허브
        page.wait_for_url(url + "/")
        page.goto("about:blank")  # 서버를 끄기 전에 화면을 닫는다 (남은 상태 확인 요청이 오류로 잡히지 않게)
