"""서버를 가짜 ASR·LLM으로 띄워, 영상 업로드부터 질문과 근거 프레임 받기까지 HTTP로 확인한다."""

from __future__ import annotations

import json
import time

import pytest
from fastapi.testclient import TestClient

from test_pipeline import (  # noqa: F401  (settings, video는 fixture)
    BOXES,
    EXTRACTED,
    GROUNDED,
    FakeBoxLLM,
    FakeLLM,
    FakeTranscriber,
    needs_ffmpeg,
    settings,
    video,
)
from vgm.ffmpeg import run_tool
from vgm.server import create_app


def wait_until_finished(client: TestClient, clip_id: str) -> dict:
    for _ in range(200):
        state = client.get(f"/api/clips/{clip_id}").json()
        if state["state"] in ("done", "failed"):
            return state
        time.sleep(0.05)
    raise AssertionError("기억 만들기가 끝나지 않았습니다")


def upload(client: TestClient, path, name: str, consent: str = "true"):
    with path.open("rb") as file:
        return client.post(
            "/api/clips",
            files={"video": (name, file, "application/octet-stream")},
            data={"consent": consent},
        )


def references(memory: dict) -> list[dict]:
    return [ref for request in memory["requests"] for ref in request["references"]]


def test_user_and_developer_pages_are_served(settings):
    with TestClient(create_app(settings, llm=FakeLLM([]))) as client:
        for path, marker in (("/", "기억에 묻기"), ("/dev", "개발자 뷰")):
            page = client.get(path)
            assert page.headers["content-type"].startswith("text/html")
            assert page.headers["cache-control"] == "no-store"
            assert marker in page.text


@needs_ffmpeg
def test_upload_then_ask_over_http(video, settings):
    llm = FakeLLM([EXTRACTED, GROUNDED])
    app = create_app(
        settings, transcriber=FakeTranscriber(), llm=llm, box_llm=FakeBoxLLM(BOXES)
    )
    with TestClient(app) as client:
        response = upload(client, video, "sample clip.mp4")
        assert response.status_code == 202
        body = response.json()
        clip_id = body["clip"]["id"]
        assert clip_id.startswith("sample_clip-")

        state = wait_until_finished(client, clip_id)
        assert state["state"] == "done", state["error"]
        assert [r["action"] for r in state["memories"]["grounded"]["requests"]] == [
            "옮긴다",
            "닦는다",
        ]

        # 업로드 응답의 event_id 뒤로, 등록부터 저장까지가 순서대로 기록된다.
        events = client.get("/api/events/history", params={"after": body["event_id"]}).json()
        assert all(e["clip_id"] == clip_id for e in events)
        steps = [e["data"]["step"] if e["type"] == "step" else e["type"] for e in events]
        assert [s for s in steps if s != "model"] == [
            "registered",
            "started",
            "transcribed",
            "requests",
            "frames",
            "grounded",
            "located",
            "saved",
        ]
        # 모델 응답은 그 응답을 쓰는 단계보다 먼저 기록된다. 위치 찾기는 물체마다 한 번이다.
        assert steps.index("model") == steps.index("transcribed") + 1
        calls = [e["data"] for e in events if e["type"] == "model"]
        assert [c["schema"] for c in calls] == [
            "_RequestsAnswer",
            "_GroundingAnswer",
            "_LocateAnswer",
            "_LocateAnswer",
            "_LocateAnswer",
        ]
        assert calls[0]["answer"] == EXTRACTED
        assert calls[1]["answer"] == GROUNDED
        assert len(calls[1]["images"]) == 9
        assert calls[1]["images"][0]["label"] == "대상 1의 프레임 1 (0.25초)"
        assert calls[1]["images"][0]["path"].startswith(f"clips/{clip_id}/frames/")

        # 단계마다 grounded 기억의 스냅샷이 온다: 뼈대 -> 물체와 근거 프레임 -> 위치.
        snapshot = {
            e["data"]["step"]: e["data"]["grounded"]
            for e in events
            if e["type"] == "step" and "grounded" in e["data"]
        }
        first, second, third = (
            references(snapshot[step]) for step in ("requests", "grounded", "located")
        )
        assert [r["object_id"] for r in first] == [None, None, None]
        assert [r["frame"] for r in first] == [None, None, None]
        assert [r["object_id"] for r in second] == ["obj1", "obj2", "obj3"]
        assert [r["box"] for r in second] == [None, None, None]
        assert [r["box"] is not None for r in third] == [True, False, True]
        assert snapshot["located"] == state["memories"]["grounded"]

        # 처리 기록은 클립 폴더에 남아, 서버를 다시 켜도 개발자 페이지에서 볼 수 있다.
        trace = client.get(f"/api/clips/{clip_id}/trace").json()
        assert [e["id"] for e in trace] == [e["id"] for e in events]
        saved = json.loads((settings.clips_dir / clip_id / "trace.json").read_text("utf-8"))
        assert saved == trace

        # 질문하면 안경 화면용 응답과, 근거 프레임을 받을 주소, 그때의 모델 응답이 온다.
        llm.answers.append({"request_id": f"{clip_id}-r0", "lines": ["왼쪽 컵을 선반으로"]})
        hud = client.post("/api/ask", json={"question": "뭘 옮기라고 했지?"}).json()
        assert hud["lines"] == ["왼쪽 컵을 선반으로"]
        assert hud["evidence_url"] == f"/files/memories/grounded/{clip_id}/r0-0.box.jpg"
        image = client.get(hud["evidence_url"])
        assert image.status_code == 200 and image.content[:2] == b"\xff\xd8"

        last = client.get("/api/events/history", params={"after": events[-1]["id"]}).json()
        assert [e["type"] for e in last] == ["asked", "model", "answered"]
        answered = last[-1]["data"]
        assert answered["response"]["lines"] == ["왼쪽 컵을 선반으로"]
        assert answered["model"][0]["schema"] == "_Answer"


@needs_ffmpeg
def test_browser_recording_is_converted_to_mp4(tmp_path, settings):
    # 브라우저(MediaRecorder)처럼 스트리밍 방식으로 쓴 webm은 영상 길이가 비어 있다.
    webm = tmp_path / "webcam.webm"
    run_tool(
        "ffmpeg",
        [
            "-loglevel", "error",
            "-f", "lavfi", "-i", "testsrc=duration=2:size=320x240:rate=10",
            "-f", "lavfi", "-i", "sine=duration=2",
            "-c:v", "libvpx", "-c:a", "libopus", "-shortest",
            "-live", "1", "-f", "webm", str(webm),
        ],
    )

    probe = run_tool("ffprobe", ["-v", "error", "-show_entries", "format=duration", "-of", "json", str(webm)])
    assert "duration" not in json.loads(probe)["format"]

    app = create_app(settings, transcriber=FakeTranscriber(), llm=FakeLLM([]))
    with TestClient(app) as client:
        response = upload(client, webm, "webcam-20261120.webm")
        assert response.status_code == 202, response.text
        clip = response.json()["clip"]
        assert clip["id"].startswith("webcam-20261120-")
        assert clip["video_path"].endswith("/source.mp4")
        assert clip["duration"] == pytest.approx(2.0, abs=0.3) and clip["has_audio"]
        wait_until_finished(client, clip["id"])


@needs_ffmpeg
def test_upload_without_consent_is_refused(video, settings):
    app = create_app(settings, transcriber=FakeTranscriber(), llm=FakeLLM([]))
    with TestClient(app) as client:
        response = upload(client, video, "clip.mp4", consent="false")
    assert response.status_code == 403
    assert not settings.clips_dir.exists()


@needs_ffmpeg
def test_failed_represent_is_reported_and_traced(video, settings):
    app = create_app(settings, transcriber=FakeTranscriber(), llm=FakeLLM([]))
    with TestClient(app) as client:
        clip_id = upload(client, video, "clip.mp4").json()["clip"]["id"]
        state = wait_until_finished(client, clip_id)
        assert state["state"] == "failed" and state["error"]
        trace = client.get(f"/api/clips/{clip_id}/trace").json()
        assert trace[0]["type"] == "registered" and trace[-1]["type"] == "failed"


def test_files_serves_only_images_inside_data(settings, tmp_path):
    settings.data_dir.mkdir(parents=True)
    (settings.data_dir / "a.jpg").write_bytes(b"\xff\xd8x")
    (settings.data_dir / "memo.json").write_text("{}", encoding="utf-8")
    (tmp_path / "secret.jpg").write_bytes(b"\xff\xd8x")
    with TestClient(create_app(settings, llm=FakeLLM([]))) as client:
        assert client.get("/files/a.jpg").status_code == 200
        assert client.get("/files/memo.json").status_code == 404
        assert client.get("/files/..%2Fsecret.jpg").status_code == 404
