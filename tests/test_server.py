"""서버를 가짜 ASR·LLM으로 띄워, 영상 업로드부터 질문과 근거 프레임 받기까지 HTTP로 확인한다."""

from __future__ import annotations

import json
import time

import pytest
from fastapi.testclient import TestClient

from fakes import (
    BOXES,
    EXTRACTED,
    GROUNDED,
    FakeBoxLLM,
    FakeLLM,
    FakeTranscriber,
    needs_ffmpeg,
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
    items = memory["steps"] + memory["cautions"]
    return [ref for step in items for ref in step["references"]]


def test_user_and_developer_pages_are_served(settings):
    with TestClient(create_app(settings, llm=FakeLLM([]))) as client:
        for path, marker in (("/", "기억에 묻기"), ("/dev", "개발자 뷰")):
            page = client.get(path)
            assert page.headers["content-type"].startswith("text/html")
            assert page.headers["cache-control"] == "no-store"
            assert marker in page.text


@needs_ffmpeg
def test_upload_then_ask_over_http(video, settings, tmp_path):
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
        memory = state["memory"]
        assert [s["instruction"] for s in memory["steps"] + memory["cautions"]] == [
            "옮긴다",
            "닦지 않는다",
        ]

        # 업로드 응답의 event_id 뒤로, 등록부터 저장까지가 순서대로 기록된다.
        events = client.get("/api/events/history", params={"after": body["event_id"]}).json()
        assert all(e["clip_id"] == clip_id for e in events)
        steps = [e["data"]["step"] if e["type"] == "step" else e["type"] for e in events]
        assert [s for s in steps if s != "model"] == [
            "registered",
            "started",
            "transcribed",
            "steps",
            "frames",
            "grounded",
            "located",
            "saved",
        ]
        # 모델 응답은 그 응답을 쓰는 단계보다 먼저 기록된다. 위치 찾기는 물체마다 한 번이다.
        assert steps.index("model") == steps.index("transcribed") + 1
        calls = [e["data"] for e in events if e["type"] == "model"]
        assert [c["schema"] for c in calls] == [
            "_ProcedureAnswer",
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

        # 단계마다 그 시점의 기억이 온다: 뼈대 -> 물체와 근거 프레임 -> 위치.
        snapshot = {
            e["data"]["step"]: e["data"]["memory"]
            for e in events
            if e["type"] == "step" and "memory" in e["data"]
        }
        first, second, third = (
            references(snapshot[step]) for step in ("steps", "grounded", "located")
        )
        assert [r["object_id"] for r in first] == [None, None, None]
        assert [r["frame"] for r in first] == [None, None, None]
        assert [r["object_id"] for r in second] == ["obj1", "obj2", "obj3"]
        assert [r["box"] for r in second] == [None, None, None]
        assert [r["box"] is not None for r in third] == [True, False, True]
        assert snapshot["located"] == state["memory"]
        # 클립 조회에 조건별로 보여 줄 내용도 함께 온다.
        assert sorted(state["conditions"]) == ["grounded", "grounded_text", "image_only", "text_only"]
        assert state["conditions"]["image_only"]["steps"][0]["lines"] == []

        # 처리 기록은 클립 폴더에 남아, 서버를 다시 켜도 개발자 페이지에서 볼 수 있다.
        trace = client.get(f"/api/clips/{clip_id}/trace").json()
        assert [e["id"] for e in trace] == [e["id"] for e in events]
        saved = json.loads((settings.clips_dir / clip_id / "trace.json").read_text("utf-8"))
        assert saved == trace

        # 질문하면 보여 주는 방식에 맞는 화면 내용과, 근거 이미지를 받을 주소, 그때의 모델 응답이 온다.
        llm.answers.append({"kind": "procedure", "clip_id": clip_id, "step_id": None, "target": None})
        hud = client.post(
            "/api/ask", json={"question": "어떻게 하라고 했지?", "presentation": "grounded_text"}
        ).json()
        assert (hud["kind"], hud["title"], hud["question"]) == ("procedure", "책상 정리", "어떻게 하라고 했지?")
        assert [s["lines"][0] for s in hud["steps"]] == ["1. 왼쪽 컵: 옮긴다", "주의: 파란 접시: 닦지 않는다"]
        assert hud["steps"][0]["image_url"] == f"/files/memories/{clip_id}/frames/s1-0.box.jpg"
        assert hud["steps"][0]["image_urls"] == [hud["steps"][0]["image_url"], f"/files/memories/{clip_id}/frames/s1-1.jpg"]
        image = client.get(hud["steps"][0]["image_url"])
        assert image.status_code == 200 and image.content[:2] == b"\xff\xd8"

        last = client.get("/api/events/history", params={"after": events[-1]["id"]}).json()
        assert [e["type"] for e in last] == ["asked", "model", "answered"]
        answered = last[-1]["data"]
        assert answered["presentation"] == "grounded_text" and answered["response"]["kind"] == "procedure"
        assert [c["schema"] for c in answered["model"]] == ["Route"]

        # 실험의 질문: AI는 단계와 대상을 고르기만 하고, 그 조건의 카드와 그 대상의 이미지가 온다.
        llm.answers.append({"kind": "question", "clip_id": clip_id, "step_id": f"{clip_id}-s1", "target": 2})
        hud = client.post("/api/ask", json={"question": "어디로 옮겨?", "presentation": "image_only"}).json()
        assert (hud["kind"], hud["lines"], hud["step_id"]) == ("answer", [], f"{clip_id}-s1")
        assert hud["image_url"] == f"/files/memories/{clip_id}/frames/s1-1.jpg"
        assert client.get(hud["image_url"]).status_code == 200
        answered = client.get("/api/events/history", params={"after": last[-1]["id"]}).json()[-1]["data"]
        assert [c["schema"] for c in answered["model"]] == ["Route"]

        # 데모: AI가 안내 문장을 만들고(처음 한 번), 질문에는 그라운딩 기억으로 답을 쓴다.
        llm.answers.append({"kind": "procedure", "clip_id": clip_id, "step_id": None, "target": None})
        llm.answers.append({"intro": "한 단계예요.", "steps": [{"id": f"{clip_id}-s1", "say": "컵을 옮겨요."}]})
        hud = client.post("/api/ask", json={"question": "어떻게 해?", "presentation": "demo"}).json()
        assert (hud["presentation"], hud["lines"], hud["steps"][0]["say"]) == ("demo", ["한 단계예요."], "컵을 옮겨요.")
        llm.answers.append({"kind": "question", "clip_id": clip_id, "step_id": None, "target": None})
        llm.answers.append({"answer": ["선반이에요."], "image": 2})
        hud = client.post("/api/ask", json={"question": "어디로 옮겨?", "presentation": "demo"}).json()
        assert (hud["kind"], hud["lines"], hud["image_url"]) == ("answer", ["선반이에요."], f"/files/memories/{clip_id}/frames/s1-1.jpg")
        assert client.get("/demo").status_code == 200

        # 음성 질문: 녹음을 받아 적은 글로 같은 질문을 한다.
        audio = tmp_path / "question.webm"
        run_tool("ffmpeg", ["-loglevel", "error", "-f", "lavfi", "-i", "sine=duration=1", "-c:a", "libopus", str(audio)])
        llm.answers.append({"kind": "none", "clip_id": None, "step_id": None, "target": None})
        with audio.open("rb") as file:
            hud = client.post(
                "/api/ask/voice",
                files={"audio": ("question.webm", file, "audio/webm")},
                data={"presentation": "image_only"},
            ).json()
        assert hud["question"] == "이거 저기로 옮기고 저건 닦아 주세요."  # 가짜 ASR의 전사
        assert hud["kind"] == "none" and hud["presentation"] == "image_only"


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


def test_device_page_and_tasks_are_served(settings):
    folder = settings.data_dir / "study" / "tasks"
    folder.mkdir(parents=True)
    for task in (
        {"id": "A", "rq": "RQ1", "theme": "kitchen", "place": "?", "story": "?", "mission": "?", "ask": "?", "objects": [], "questions": [{"id": "q1", "type": "pick", "choices": [], "answer": "x"}]},
        {"id": "P", "rq": "practice", "theme": "office", "place": "?", "story": "?", "mission": "?", "ask": "?", "objects": [], "questions": []},
    ):
        (folder / f"{task['id']}.json").write_text(json.dumps(task), encoding="utf-8")
    with TestClient(create_app(settings, llm=FakeLLM([]))) as client:
        assert "모의 장비" in client.get("/device").text
        # 연습 과제가 맨 앞에 온다.
        listed = client.get("/api/study/tasks").json()
        assert [t["id"] for t in listed] == ["P", "A"]
        assert "answer" not in listed[1]["questions"][0]  # 정답은 장비 화면에 보내지 않는다

        # 제출한 기록은 참가자 폴더에 하나씩 저장되고, 다시 하면 새 파일로 남는다.
        record = {"participant": "P01", "task": "A",
                  "answers": [{"question": "q1", "type": "pick", "value": "jar2", "answer_text": "가운데 양념통"}],
                  "actions": [{"object": "jar2", "action": "select", "value": "jar2"}], "final_state": {"q1": "jar2"}}
        first = client.post("/api/study/records", json=record).json()["file"]
        second = client.post("/api/study/records", json=record).json()["file"]
        assert first != second and first.startswith("study/records/P01/A-")
        saved = json.loads((settings.data_dir / first).read_text(encoding="utf-8"))
        assert saved["answers"][0]["value"] == "jar2" and "saved_at" in saved
        assert client.post("/api/study/records", json={**record, "participant": "../"}).status_code == 400
        # 질문에 모두 답해야 저장된다
        partial = {**record, "task": "P"}  # P의 질문은 비어 있어 통과, A는 q1이 있어야 한다
        assert client.post("/api/study/records", json={**record, "answers": []}).status_code == 400
        assert client.post("/api/study/records", json={**record, "task": "Z"}).status_code == 400
        assert client.post("/api/study/records", json=partial).status_code == 200
        # Three.js는 저장소에서 준다 (인터넷 없이)
        assert client.get("/vendor/three/build/three.module.js").status_code == 200
        assert client.get("/vendor/three/examples/jsm/postprocessing/UnrealBloomPass.js").status_code == 200
        (folder / "B.json").write_text(json.dumps({"id": "B"}), encoding="utf-8")
        assert client.get("/api/study/tasks").status_code == 500
