"""안경 대신 서버에 영상과 질문을 보내 보는 클라이언트.

안경 앱이 할 일과 똑같이 HTTP로만 서버와 이야기한다. vgm 패키지를 import하지 않는다.

  python client/vgm_client.py send data/samples/test_demo01.MOV --consent
  python client/vgm_client.py ask "실험 어떻게 시작하라고 했지?"
  python client/vgm_client.py ask "냉각 팬은 어떤 거였지?" --presentation text_only

서버 주소는 --server 또는 환경변수 VGM_SERVER (기본 http://127.0.0.1:8000).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

import httpx

DEFAULT_SERVER = os.environ.get("VGM_SERVER", "http://127.0.0.1:8000")
OUT = Path(__file__).with_name("out")  # 받은 근거 프레임을 저장하는 곳

STEP_NAMES = {
    "transcribed": "전사",
    "steps": "단계 정리",
    "frames": "프레임 추출",
    "grounded": "대상 찾기",
    "located": "위치 찾기",
}


def send(server: str, video: Path, consent: bool, wait: bool) -> int:
    """영상을 올리고, 기억이 다 만들어질 때까지 진행 상황을 받아 출력한다."""
    if not video.is_file():
        print(f"영상 파일이 없습니다: {video}", file=sys.stderr)
        return 1
    with video.open("rb") as file:
        response = httpx.post(
            f"{server}/api/clips",
            files={"video": (video.name, file, "video/quicktime")},
            data={"consent": "true" if consent else "false"},
            timeout=120,
        )
    if response.status_code != 202:
        print(f"업로드 실패 ({response.status_code}): {_detail(response)}", file=sys.stderr)
        return 1
    body = response.json()
    clip = body["clip"]
    print(f"등록됨: {clip['id']} ({clip['duration']:.1f}초, 음성 {'있음' if clip['has_audio'] else '없음'})")
    print(f"뷰어: {server}/")
    if not wait:
        return 0

    # 업로드 응답의 event_id 뒤부터 받으므로, 업로드와 구독 사이에 지나간 진행 상황도 놓치지 않는다.
    for event in _events(server, after=body["event_id"]):
        if event["clip_id"] != clip["id"]:
            continue
        kind, data = event["type"], event["data"]
        if kind == "started":
            print("기억 만들기 시작")
        elif kind == "step":
            print(f"  - {STEP_NAMES.get(data['step'], data['step'])} 끝{_step_summary(data)}")
        elif kind == "failed":
            print(f"실패: {data['error']}", file=sys.stderr)
            return 1
        elif kind == "saved":
            _print_memory(data)
            return 0
    return 1


def ask(server: str, question: str, presentation: str, clip_id: str | None) -> int:
    """질문하고, 안경 화면에 띄울 문장과 근거 이미지를 받는다."""
    response = httpx.post(
        f"{server}/api/ask",
        json={"question": question, "presentation": presentation, "clip_id": clip_id},
        timeout=120,
    )
    if response.status_code != 200:
        print(f"질문 실패 ({response.status_code}): {_detail(response)}", file=sys.stderr)
        return 1
    hud = response.json()
    print(f"[{presentation}] {question}")
    print(f"응답 종류: {hud['kind']}" + (f" · {hud['title']}" if hud["title"] else ""))
    print("┌" + "─" * 40)
    if hud["kind"] in ("procedure", "next"):
        if hud["presentation"] == "demo" and hud["lines"]:
            print(f"│ {hud['lines'][0]}")
        for step in hud["steps"]:
            print(f"│ {(step.get('say') or '') + ' ' if step.get('say') else ''}{step['lines'][0] if step['lines'] else '(사진)'}")
    else:
        for line in hud["lines"]:
            print(f"│ {line}")
    print("└" + "─" * 40)
    # 단계별 안내는 첫 단계의 이미지를, 질문 답변은 답의 근거 이미지를 받아 둔다.
    if hud["kind"] == "answer":
        wanted = [(hud["image"], hud["image_url"])]
    else:
        wanted = [(s["image"], s["image_url"]) for s in hud["steps"][:1]]
    for path, url in wanted:
        if not url:
            continue
        image = httpx.get(f"{server}{url}", timeout=30)
        image.raise_for_status()
        OUT.mkdir(exist_ok=True)
        # 근거 이미지 경로는 memories/<clip_id>/frames/s1-0.box.jpg 형식이다. 클립 id를 붙여 저장한다.
        frame = Path(path)
        saved = OUT / f"{frame.parent.parent.name}-{frame.name}"
        saved.write_bytes(image.content)
        print(f"근거 이미지: {saved}")
    return 0


def _events(server: str, after: int):
    """서버가 보내는 이벤트(SSE)를 하나씩 돌려준다."""
    with httpx.stream(
        "GET", f"{server}/api/events", params={"after": after}, timeout=None
    ) as stream:
        data = []
        for line in stream.iter_lines():
            if line.startswith("data:"):
                data.append(line[5:].strip())
            elif line == "" and data:
                yield json.loads("\n".join(data))
                data = []


def _step_summary(data: dict) -> str:
    step = data["step"]
    if step == "transcribed":
        texts = [s["text"] for s in data["transcript"]["segments"]]
        return f": {' '.join(texts)}"
    if step == "steps":
        memory = data["memory"]
        return f": \"{memory['task']}\" 단계 {len(memory['steps'])}개, 주의 {len(memory['cautions'])}개"
    if step == "frames":
        count = sum(len(q["frames"]) for q in data["queries"])
        return f": 대상 {len(data['queries'])}개, 프레임 {count}장"
    if step == "grounded":
        return f": 물체 {len(data['objects'])}개"
    if step == "located":
        got = sum(box is not None for box in data["boxes"])
        return f": 사각형 {got}/{len(data['boxes'])}개"
    return ""


def _print_memory(data: dict) -> None:
    objects = {o["id"]: o["name"] for o in (data["scene"] or {}).get("objects", [])}
    memory = data["memory"]
    print(f"저장됨: {memory['task']}" + (f" (목적: {memory['goal']})" if memory["goal"] else ""))
    for step in memory["steps"] + memory["cautions"]:
        head = f"{step['order']}." if step["order"] else "주의:"
        print(f"  {head} {step['instruction']}")
        for reference in step["references"]:
            said = f"\"{reference['said']}\"" if reference["said"] else "(가리킨 말 없음)"
            target = objects.get(reference["object_id"], "찾지 못함")
            box = "사각형 있음" if reference["box"] else "사각형 없음"
            print(f"     {said} -> {target} [{reference['time']}초, {box}]")


def _detail(response: httpx.Response) -> str:
    try:
        return response.json().get("detail", response.text)
    except ValueError:
        return response.text


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--server", default=DEFAULT_SERVER)
    commands = parser.add_subparsers(dest="command", required=True)

    send_cmd = commands.add_parser("send", help="영상을 보내 기억을 만든다")
    send_cmd.add_argument("video", type=Path)
    send_cmd.add_argument("--consent", action="store_true", help="촬영된 사람의 동의를 받았음")
    send_cmd.add_argument("--no-wait", action="store_true", help="올리기만 하고 기다리지 않는다")

    ask_cmd = commands.add_parser("ask", help="질문하고 안경 화면용 응답을 받는다")
    ask_cmd.add_argument("question")
    ask_cmd.add_argument(
        "--presentation",
        choices=["text_only", "image_only", "grounded", "grounded_text", "demo"],
        default="grounded",
        help="실험 조건, 또는 demo (AI가 자연스럽게 답함)",
    )
    ask_cmd.add_argument("--clip", help="이 클립의 기억 안에서만 찾는다")

    args = parser.parse_args()
    server = args.server.rstrip("/")
    try:
        if args.command == "send":
            return send(server, args.video, args.consent, not args.no_wait)
        return ask(server, args.question, args.presentation, args.clip)
    except httpx.ConnectError:
        print(f"서버에 연결할 수 없습니다: {server} (vgm serve로 서버를 켰는지 확인하세요)", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
