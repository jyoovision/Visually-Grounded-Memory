"""예제와 MOCK 모드 (API 키 없음): 예제 영상으로 기억을 만들고 예시 질문에 답한다. 키 없이 CI에서 매번 돈다.

받아 적기와 모델 응답은 examples/demo_mdi/mock.json 의 기록이고, 프레임 뽑기·박스 그리기·저장은 실제로 돈다.
기록이 지금의 스키마와 맞지 않거나(프롬프트·스키마를 바꾼 뒤) 프레임 뽑기가 달라지면 여기서 깨진다
→ 키가 있을 때 `vgm example --record`로 기록을 다시 만든다.
"""

from __future__ import annotations

import time

import pytest
from fastapi.testclient import TestClient

from vgm import example
from vgm.cli import main
from vgm.example import QUESTIONS, example_clip_id
from vgm.server import create_app


@pytest.fixture(autouse=True)
def no_pace(monkeypatch):
    monkeypatch.setattr(example, "PACE", 0)


def build(client: TestClient, **body) -> dict:
    response = client.post("/api/example", json=body)
    assert response.status_code == 202, response.text
    clip_id = response.json()["clip"]["id"]
    for _ in range(300):
        state = client.get(f"/api/clips/{clip_id}").json()
        if state["state"] in ("done", "failed"):
            return state
        time.sleep(0.05)
    raise AssertionError("기억이 끝나지 않았습니다")


def test_without_key_the_server_runs_in_mock_mode(settings):
    with TestClient(create_app(settings)) as client:
        assert client.get("/api/health").json()["mode"] == "mock"
        info = client.get("/api/example").json()
        assert info["mode"] == "mock" and info["questions"] == QUESTIONS and info["state"] is None

        state = build(client)
        assert state["state"] == "done", state["error"]
        assert state["clip"]["id"] == example_clip_id() and state["mock"] is True
        memory = state["memory"]
        assert len(memory["steps"]) == 3
        # 근거 장면과 bounding box는 실제로 만든다
        for step in memory["steps"]:
            reference = step["references"][0]
            assert reference["box"] and reference["frame"]
            assert client.get(f"/files/{reference['frame']}").status_code == 200
        assert client.get("/api/example").json()["state"] == "done"


def test_mock_boxes_go_to_their_own_steps(settings):
    """위치 찾기는 물체마다 동시에 돌아 끝나는 순서가 매번 다르다. 기록의 박스는 물은 물체로 짝지어야 한다."""
    expected = [0.392, 0.734, 0.183]   # MDI 버튼, FEED OVERRIDE 다이얼, CYCLE START 버튼
    with TestClient(create_app(settings)) as client:
        for _ in range(3):
            memory = build(client)["memory"]
            assert [s["references"][0]["box"]["left"] for s in memory["steps"]] == expected


def test_mock_answers_only_the_example_questions(settings):
    with TestClient(create_app(settings)) as client:
        build(client)
        procedure = client.post("/api/ask", json={"question": QUESTIONS[0], "presentation": "demo"}).json()
        assert procedure["kind"] == "procedure" and len(procedure["steps"]) == 3
        assert all(step["say"] and step["image_url"] for step in procedure["steps"])
        for question in QUESTIONS[1:]:
            answer = client.post("/api/ask", json={"question": question, "presentation": "demo"}).json()
            assert answer["kind"] == "answer" and answer["image_url"], answer

        free = client.post("/api/ask", json={"question": "스핀들은 어떻게 켜?", "presentation": "demo"})
        assert free.status_code == 400 and "예시 질문만" in free.json()["detail"]
        voice = client.post("/api/ask/voice", files={"audio": ("q.webm", b"x" * 10, "audio/webm")})
        assert voice.status_code == 400 and "API 키" in voice.json()["detail"]


def test_mock_refuses_own_videos(settings, video):
    with TestClient(create_app(settings)) as client, video.open("rb") as f:
        response = client.post("/api/clips", files={"video": ("mine.mp4", f, "video/mp4")}, data={"consent": "true"})
    assert response.status_code == 400 and "예제 영상으로만" in response.json()["detail"]


def test_cli_example_in_mock(settings, monkeypatch, capsys):
    monkeypatch.setenv("VGM_DATA_DIR", str(settings.data_dir))
    monkeypatch.setenv("OPENAI_API_KEY", "")
    assert main(["example"]) == 0
    out = capsys.readouterr().out
    assert "MOCK" in out and "bounding box 1개" in out
    for question in QUESTIONS:
        assert f"질문: {question}" in out
    assert (settings.memories_dir / example_clip_id() / "mock").exists()


def test_example_clip_video_and_reset(settings):
    with TestClient(create_app(settings)) as client:
        assert client.get("/api/example/video").headers["content-type"] == "video/mp4"
        assert "MDI" in client.get("/api/example").json()["said"]
        clip_id = build(client)["clip"]["id"]
        assert client.get(f"/api/clips/{clip_id}/video").status_code == 200
        assert client.delete(f"/api/clips/{clip_id}").status_code == 200   # 처음으로
        assert client.get("/api/example").json()["state"] is None
        assert build(client)["state"] == "done"                              # 다시 재생
