"""실제 API로 전체 흐름을 확인한다: README 클립(examples/demo_mdi/demo_mdi.mp4) 올리기 → 받아 적기 → 단계 정리 →
대상 찾기(bounding box) → memory → 질문 → 안경 시뮬레이터 화면에 단계와 근거 장면.

API 비용이 들어서 평소에는 건너뛴다. 켜려면 (.env의 OPENAI_API_KEY, VGM_LLM_MODEL을 쓴다):

    VGM_LIVE=1 pytest tests/test_live.py -v

받아 적기는 로컬 Whisper(VGM_ASR_MODEL)다. CPU만 있으면 VGM_ASR_MODEL=small 이 빠르다.
화면 확인은 playwright가 있을 때만 한다 (pip install -e '.[browser]').
"""

from __future__ import annotations

import dataclasses
import os
import time

import httpx
import pytest

from conftest import running
from vgm.config import get_settings
from vgm.example import QUESTIONS, VIDEO
from vgm.server import create_app

CLIP = VIDEO  # examples/demo_mdi/demo_mdi.mp4 (README 클립)
QUESTION = QUESTIONS[0]

pytestmark = pytest.mark.skipif(
    os.environ.get("VGM_LIVE") != "1" or not get_settings().llm_api_key,
    reason="실제 API 테스트: VGM_LIVE=1 과 OPENAI_API_KEY 가 있을 때만",
)


@pytest.fixture(scope="module")
def live(tmp_path_factory):
    """빈 데이터 폴더의 진짜 서버에 README 클립을 올리고, memory가 다 만들어질 때까지 기다린다."""
    settings = dataclasses.replace(get_settings(), data_dir=tmp_path_factory.mktemp("data"))
    with running(create_app(settings)) as url:
        with CLIP.open("rb") as f:
            response = httpx.post(f"{url}/api/clips", files={"video": (CLIP.name, f, "video/mp4")},
                                  data={"consent": "true"}, timeout=60)
        assert response.status_code == 202, response.text
        clip_id = response.json()["clip"]["id"]
        started = time.time()
        while True:
            state = httpx.get(f"{url}/api/clips/{clip_id}", timeout=30).json()
            if state["state"] in ("done", "failed") or time.time() - started > 900:
                break
            time.sleep(2)
        print(f"\nmemory: {time.time() - started:.0f}초")
        assert state["state"] == "done", state.get("error")
        yield url, state


def test_memory_has_grounded_steps(live):
    url, state = live
    transcript = " ".join(s["text"] for s in state["transcript"]["segments"])
    assert "MDI" in transcript.upper() or "엠디아이" in transcript, transcript
    memory = state["memory"]
    assert memory["task"] and memory["steps"], memory
    references = [r for step in memory["steps"] for r in step["references"]]
    boxed = [r for r in references if r.get("box")]
    assert boxed, f"bounding box가 하나도 없습니다: {references}"
    frame = next(r["frame"] for r in boxed if r.get("frame"))
    image = httpx.get(f"{url}/files/{frame}", timeout=30)
    assert image.status_code == 200 and image.headers["content-type"].startswith("image/")
    print(f"task: {memory['task']} · 단계 {len(memory['steps'])}개 · box {len(boxed)}/{len(references)}")


def test_demo_question_is_answered_from_the_memory(live):
    url, state = live
    reply = httpx.post(f"{url}/api/ask", json={"question": QUESTION, "presentation": "demo"}, timeout=180).json()
    assert reply["clip_id"] == state["clip"]["id"], reply
    assert reply["kind"] in ("procedure", "answer", "next"), reply
    print(f"응답 {reply['kind']}: {reply}"[:400])


def test_glasses_simulator_shows_steps_with_evidence(live, page):
    url, _ = live
    page.goto(url + "/glasses")
    page.wait_for_load_state("networkidle")
    page.keyboard.press("Enter")                                   # 메뉴: 질문하기
    page.wait_for_function("screen.t === 'idle'")
    page.fill("#question", QUESTION)
    page.press("#question", "Enter")                               # 글로 묻기
    page.wait_for_function("!['idle', 'thinking'].includes(screen.t)", timeout=180_000)
    assert page.evaluate("screen.t") in ("steps", "step", "answer"), page.locator("#hud").inner_text()
    if page.evaluate("screen.t") == "steps":
        page.keyboard.press("Enter")                               # 첫 단계 열기
        page.wait_for_function("screen.t === 'step'")
    page.wait_for_function(
        "[...document.querySelectorAll('#hud img')].some(i => i.complete && i.naturalWidth > 0)", timeout=30_000
    )
    print(page.locator("#hud").inner_text())
