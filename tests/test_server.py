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
        for path, marker in (("/", "시작하기"), ("/expert", "REPRESENT"), ("/novice", "TRANSFER"),
                             ("/glasses", "조작 익히기"), ("/dev", "개발자 뷰")):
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
        # 클립 조회에 안내 카드도 함께 온다.
        assert sorted(state["conditions"]) == ["guide"]
        assert state["conditions"]["guide"]["steps"][0]["lines"][0] == "1. 왼쪽 컵: 옮긴다"
        # 업로드한 원본은 data/videos/expert/ 에 모인다
        assert (settings.videos_dir / "expert" / "sample_clip.mp4").is_file()

        # 처리 기록은 클립 폴더에 남아, 서버를 다시 켜도 개발자 페이지에서 볼 수 있다.
        trace = client.get(f"/api/clips/{clip_id}/trace").json()
        assert [e["id"] for e in trace] == [e["id"] for e in events]
        saved = json.loads((settings.clips_dir / clip_id / "trace.json").read_text("utf-8"))
        assert saved == trace

        # 질문하면 보여 주는 방식에 맞는 화면 내용과, 근거 이미지를 받을 주소, 그때의 모델 응답이 온다.
        llm.answers.append({"kind": "procedure", "clip_id": clip_id, "step_id": None, "target": None})
        hud = client.post(
            "/api/ask", json={"question": "어떻게 하라고 했지?", "presentation": "guide"}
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
        assert answered["presentation"] == "guide" and answered["response"]["kind"] == "procedure"
        assert [c["schema"] for c in answered["model"]] == ["Route"]

        # 실험의 질문: AI는 단계와 대상을 고르기만 하고, 그 조건의 카드와 그 대상의 이미지가 온다.
        llm.answers.append({"kind": "question", "clip_id": clip_id, "step_id": f"{clip_id}-s1", "target": 2})
        hud = client.post("/api/ask", json={"question": "어디로 옮겨?"}).json()
        assert (hud["kind"], hud["lines"][0], hud["step_id"]) == ("answer", "1. 왼쪽 컵: 옮긴다", f"{clip_id}-s1")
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

        # 음성 질문: 녹음을 받아 적은 글로 같은 질문을 한다.
        audio = tmp_path / "question.webm"
        run_tool("ffmpeg", ["-loglevel", "error", "-f", "lavfi", "-i", "sine=duration=1", "-c:a", "libopus", str(audio)])
        llm.answers.append({"kind": "none", "clip_id": None, "step_id": None, "target": None})
        with audio.open("rb") as file:
            hud = client.post(
                "/api/ask/voice",
                files={"audio": ("question.webm", file, "audio/webm")},
                data={"presentation": "guide"},
            ).json()
        assert hud["question"] == "이거 저기로 옮기고 저건 닦아 주세요."  # 가짜 ASR의 전사
        assert hud["kind"] == "none" and hud["presentation"] == "guide"

        # 클립을 지우면 그 기억도 함께 지워지고, 원본 영상은 남는다.
        assert client.delete(f"/api/clips/{clip_id}").json()["deleted"] == clip_id
        assert not (settings.clips_dir / clip_id).exists() and not (settings.memories_dir / clip_id).exists()
        assert (settings.videos_dir / "expert" / "sample_clip.mp4").is_file()
        assert client.delete(f"/api/clips/{clip_id}").status_code == 404
        assert client.delete("/api/clips/..").status_code == 404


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


def test_cnc_study_records_and_results(settings):
    """모의 CNC 실험: 세션 기록을 참가자 폴더에 저장하고, 조건별로 요약한다 (같은 세션을 다시 하면 마지막 것)."""
    def record(p, n, task, cond, done, dur, errors):
        return {"participant": p, "session": n, "task": task, "condition": cond, "completed": done,
                "duration_s": dur, "errors": errors, "limit_s": 180}
    with TestClient(create_app(settings, llm=FakeLLM([]))) as client:
        assert "참가자" in client.get("/study").text and "wait" in client.get("/cnc").text
        for r in (record("P1", 1, "check", "A", False, 180, 4), record("P1", 1, "check", "A", True, 90, 2),
                  record("P1", 2, "tool", "B", True, 40, 0), record("P2", 1, "tool", "C", True, 60, 1),
                  record("TEST", 1, "check", "B", True, 5, 0)):
            saved = client.post("/api/study/cnc-records", json=r).json()["file"]
            assert saved.startswith(f"study/records/{r['participant']}/cnc-{r['task']}-")
        assert client.post("/api/study/cnc-records", json=record("P1", 1, "nope", "A", True, 1, 0)).status_code == 400
        assert client.post("/api/study/cnc-records", json=record("../", 1, "check", "A", True, 1, 0)).status_code == 400
        res = client.get("/api/study/results").json()
        assert (res["participants"], res["sessions"]) == (["P1", "P2"], 3)
        assert res["conditions"]["A"] == {"label": "영상만", "n": 1, "completed": 1.0, "time": 90, "errors": 2}
        assert res["rq1"]["glasses"]["n"] == 2 and res["rq1"]["glasses"]["time"] == 50
        assert client.get("/stage").status_code == 404  # 예전 무대는 없다 (결과는 /study)


def test_study_session_picks_the_task_memory(video, settings, tmp_path):
    """실험 화면이 세션을 열면 그 문제의 기억(study_<문제>-…)을 골라 두고, clip_id 없는 안경 질문을 그 기억으로 보낸다."""
    import shutil

    from vgm.capture import register_clip
    from vgm.memory_store import save_memory
    from vgm.schemas import ClipMemory, Scene

    named = tmp_path / "study_check.mp4"
    shutil.copy(video, named)
    clip = register_clip(named, consent=True, settings=settings)
    save_memory(ClipMemory(clip_id=clip.id, task="점검", goal=None, context="", steps=[], cautions=[]),
                Scene(clip_id=clip.id, objects=[]), settings)
    with TestClient(create_app(settings, llm=FakeLLM([]))) as client:
        assert client.get("/api/study/active").json() == {}
        assert client.post("/api/study/active", json={"task": "nope"}).status_code == 400
        assert client.post("/api/study/active", json={"task": "tool"}).status_code == 404  # 기억이 없다
        active = client.post("/api/study/active", json={"participant": "P1", "session": 1, "task": "check", "condition": "B"}).json()
        assert active == {"participant": "P1", "session": 1, "condition": "B", "task": "check", "clip_id": clip.id}
        assert client.get("/api/study/active").json() == active
        client.post("/api/ask", json={"question": "문 어떻게 닫아?"})
        # 데모는 study_ 기억을 쓰지 않는다: 찍은 장면이 없으면 먼저 찍으라고 한다
        demo = client.post("/api/ask", json={"question": "데모", "presentation": "demo"}).json()
        assert demo["kind"] == "none" and "장면 기록하기" in demo["lines"][1]
        asked = [e for e in client.get("/api/events/history").json() if e["type"] == "asked"]
        assert [e["clip_id"] for e in asked if e["data"]["presentation"] != "demo"] == [clip.id]
        assert client.delete("/api/study/active").json() == {} and client.get("/api/study/active").json() == {}
        assert client.get("/api/study/video/nope").status_code == 404
        assert client.get("/api/study/video/check").status_code == 404  # data/videos/study/에 영상이 없다


def test_old_addresses_go_to_the_new_pages(settings):
    """예전 링크와 북마크: /hub → 허브(/), 예전 데모 화면 /?view=… → /expert · /novice."""
    with TestClient(create_app(settings, llm=FakeLLM([]))) as client:
        for old, new in (("/hub", "/"), ("/?view=novice", "/novice"), ("/?view=demo&cnc=check", "/novice?cnc=check"),
                         ("/?view=expert&glasses=sim", "/expert?glasses=sim"), ("/?glasses=real", "/expert?glasses=real")):
            moved = client.get(old, follow_redirects=False)
            assert moved.status_code in (302, 307) and moved.headers["location"] == new, old


def test_hub_page_status_and_commands(settings):
    """허브: 페이지, 상태, 모르는 명령은 거절."""
    with TestClient(create_app(settings, llm=FakeLLM([]))) as client:
        assert "시작하기" in client.get("/").text
        status = client.get("/api/hub/status").json()
        assert set(status) == {"glasses", "relay", "mirror", "study", "memories", "mac", "known"}
        assert client.post("/api/hub/run", json={"action": "rm -rf"}).status_code == 400
        assert client.get("/api/hub/jobs").json() == []


def test_hub_glasses_buttons_are_macos_only(settings, monkeypatch, tmp_path):
    """안경 연결 버튼(scripts/rokid.sh)은 macOS 전용: 다른 OS에서는 실행하지 않고 이유를 알린다. adb는 PATH를 먼저 본다."""
    from vgm.server import hub

    monkeypatch.setattr(hub, "IS_MAC", False)
    with TestClient(create_app(settings, llm=FakeLLM([]))) as client:
        assert client.get("/api/hub/status").json()["mac"] is False
        for action in ("connect_hot", "connect"):
            refused = client.post("/api/hub/run", json={"action": action})
            assert refused.status_code == 400 and "macOS 전용" in refused.json()["detail"]
        assert client.get("/api/hub/jobs").json() == []  # 아무것도 실행하지 않았다

    fake = tmp_path / "bin" / "adb"
    fake.parent.mkdir()
    fake.write_text("#!/bin/sh\n")
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", str(fake.parent))
    assert hub._adb() == str(fake)


def test_demo_uses_all_memories_and_portrait_is_cropped(video, settings, tmp_path):
    """데모 질문은 실험용(study_)을 뺀 모든 기억에서 고른다. 같은 작업을 다시 찍었으면 최근 것만 후보다.
    고른 기억은 응답과 answered 이벤트의 clip_id. 세로 영상은 가로 4:3으로 잘라 기억을 만든다."""
    import shutil

    from vgm.capture import register_clip
    from vgm.memory_store import save_memory
    from vgm.schemas import ClipMemory, Scene, Step, Utterance
    from vgm.server.videos import crop_portrait as _crop_portrait, is_portrait as _is_portrait

    def remember(name, task):
        named = tmp_path / name
        shutil.copy(video, named)
        clip = register_clip(named, consent=True, settings=settings)
        step = Step(id=f"{clip.id}-s1", order=1, instruction="누른다", reason=None, result=None,
                    utterance=Utterance(text="이거 눌러", start=0, end=1), references=[])
        save_memory(ClipMemory(clip_id=clip.id, task=task, goal=None, context="", steps=[step], cautions=[]),
                    Scene(clip_id=clip.id, objects=[]), settings)
        time.sleep(1.1)  # created_at은 초 단위
        return clip.id

    old = remember("old_demo.mp4", "가공 준비")
    other = remember("tool_demo.mp4", "공구 교체")
    new = remember("new_demo.mp4", "가공  준비")  # 같은 작업을 다시 찍음 (띄어쓰기만 다름)
    study = remember("study_check.mp4", "시작 전 점검")  # 가장 늦어도 실험 기억은 데모에 쓰지 않는다
    kept = remember("kept_demo.mp4", "가공 준비")  # 가장 늦은 같은 작업이지만 보관한 기억은 쓰지 않는다
    (settings.memories_dir / kept / "archived").touch()
    narration = {"intro": "시작해요.", "steps": [{"id": f"{new}-s1", "say": "눌러요."}]}
    llm = FakeLLM([{"kind": "procedure", "clip_id": new, "step_id": None, "target": None}, narration])
    with TestClient(create_app(settings, llm=llm)) as client:
        hud = client.post("/api/ask", json={"question": "가공 어떻게 준비해?", "presentation": "demo"}).json()
        assert (hud["kind"], hud["clip_id"], hud["lines"]) == ("procedure", new, ["시작해요."])
        offered = llm.calls[0][1]  # 고르기에 보낸 기억 목록
        assert new in offered and other in offered and old not in offered and study not in offered and kept not in offered
        assert offered.index(new) < offered.index(other)  # 최근 것부터
        answered = [e for e in client.get("/api/events/history").json() if e["type"] == "answered"]
        assert [e["clip_id"] for e in answered] == [new]

    portrait = tmp_path / "portrait.mp4"
    run_tool("ffmpeg", ["-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=size=360x480:rate=10",
                        "-t", "1", "-pix_fmt", "yuv420p", str(portrait)])
    assert _is_portrait(portrait) and not _is_portrait(video)
    cropped = tmp_path / "cropped.mp4"
    _crop_portrait(portrait, cropped, crop_y=0.5, zoom=1.0)
    size = run_tool("ffprobe", ["-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
                                "-of", "csv=p=0", str(cropped)]).strip()
    assert size == "360,270"
