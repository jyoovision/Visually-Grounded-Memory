"""vgm start: 지금의 .env로 서버를 켜고, 허브를 열고, 이 터미널에서 돈다. Ctrl+C(또는 터미널 닫기)로 끈다.

- 이미 켜 둔 VGM 서버가 그 포트에 있으면 끄고 새로 켠다 (.env는 켤 때 읽으므로 늘 지금의 .env가 반영된다)
- 그 포트를 다른 프로그램이 쓰면 다음 빈 포트로
- 터미널에는 주소 하나와 지금 무엇으로 도는지, 그 뒤로는 굵직한 일(영상 받음, 기억함, 질문)만 한 줄씩
- --glasses: 켠 뒤 실물 안경을 연결한다 (macOS, scripts/rokid.sh). 끌 때 미러·중계도 끈다
"""

from __future__ import annotations

import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

from vgm.config import PROJECT_ROOT, get_settings

STATE = Path.home() / ".cache" / "vgm-rokid"
ROKID = PROJECT_ROOT / "scripts" / "rokid.sh"
IS_MAC = sys.platform == "darwin"

GREEN, YELLOW, RED, DIM, BOLD, RESET = "\033[32m", "\033[33m", "\033[31m", "\033[2m", "\033[1m", "\033[0m"
if not sys.stdout.isatty():
    GREEN = YELLOW = RED = DIM = BOLD = RESET = ""


def _health(port: int) -> dict | None:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=1) as response:
            body = json.loads(response.read())
        return body if isinstance(body, dict) and body.get("ok") else None
    except (OSError, ValueError):
        return None


def _busy(port: int) -> bool:
    with socket.socket() as sock:
        sock.settimeout(0.5)
        return sock.connect_ex(("127.0.0.1", port)) == 0


def _listening_pids(port: int) -> list[int]:
    if shutil.which("lsof"):
        out = subprocess.run(["lsof", "-ti", f"tcp:{port}", "-sTCP:LISTEN"], capture_output=True, text=True).stdout
        return [int(p) for p in out.split()]
    out = subprocess.run(["ss", "-ltnpH", f"sport = :{port}"], capture_output=True, text=True).stdout
    return sorted({int(pid) for pid in re.findall(r"pid=(\d+)", out)})


def _stop_old_server(port: int) -> bool:
    """그 포트에 VGM 서버가 떠 있으면 끈다. 껐으면 True."""
    if _health(port) is None:
        return False
    pids = [p for p in _listening_pids(port) if p != os.getpid()]
    for pid in pids:
        try:
            os.kill(pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
    for _ in range(40):
        if not _busy(port):
            return True
        time.sleep(0.15)
    for pid in pids:
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    time.sleep(0.5)
    return True


# 허브를 띄운 Chrome 창을 찾는 즉시 화면에서 쓸 수 있는 영역(메뉴 막대·Dock 제외)에 꽉 맞춘다 (전체 화면이 아니라 최대화).
# --start-maximized는 Chrome이 이미 켜져 있으면 무시되므로, 창이 생기자마자(0.05초 간격, 최대 5초) 직접 맞춘다
FILL_CHROME_WINDOW = """
function run(argv) {
  ObjC.import("AppKit");
  const s = $.NSScreen.mainScreen, f = s.frame, v = s.visibleFrame;
  const box = {x: v.origin.x, y: f.size.height - (v.origin.y + v.size.height), width: v.size.width, height: v.size.height};
  const chrome = Application("Google Chrome");
  for (let i = 0; i < 100; i++) {
    for (const w of chrome.windows()) {
      try { if (w.activeTab.url().startsWith(argv[0])) { w.bounds = box; return "ok"; } } catch (e) {}
    }
    delay(0.05);
  }
  return "not found";
}
"""


def _fill_chrome_window(url: str) -> None:
    subprocess.run(["osascript", "-l", "JavaScript", "-e", FILL_CHROME_WINDOW, url], capture_output=True)


def _open(url: str) -> str:
    """브라우저로 연다. 어떻게 열었는지 (또는 못 열었는지) 한 줄로 돌려준다."""
    if IS_MAC:
        chrome = Path("/Applications/Google Chrome.app")
        if chrome.exists():  # 주소창 없는 앱 창 (웹캠·마이크도 Chrome에서 확인했다)
            subprocess.Popen(["open", "-na", str(chrome), "--args", "--new-window", f"--app={url}", "--start-maximized"])
            threading.Thread(target=_fill_chrome_window, args=(url,), daemon=True).start()
            return "Chrome 창으로 열었어요"
        subprocess.Popen(["open", url])
        return "브라우저로 열었어요"
    if os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"):
        return "브라우저로 열었어요" if webbrowser.open(url) else ""
    return "화면이 없는 컴퓨터예요. 내 컴퓨터에서: ssh -L 8000:localhost:8000 <이 서버> 후 http://localhost:8000"


def _say(line: str) -> None:
    print(f"  {DIM}{time.strftime('%H:%M')}{RESET}  {line}", flush=True)


def _follow(events) -> None:
    """서버에서 일어난 굵직한 일을 한 줄씩 알린다 (영상 받음, 기억함, 질문, 지움)."""
    last = events.last
    while True:
        time.sleep(0.3)
        for event in events.after(last):
            last = event["id"]
            kind, data, clip = event["type"], event["data"], event["clip_id"]
            if kind == "registered":
                _say(f"영상을 받았어요 · {clip}{' (mock)' if data.get('mock') else ''} → 기억 만드는 중")
            elif kind == "saved":
                memory = data.get("memory") or {}
                _say(f"{GREEN}기억했어요{RESET} · {memory.get('task') or clip} · {len(memory.get('steps') or [])}단계")
            elif kind == "failed":
                _say(f"{RED}기억하지 못했어요{RESET} · {clip} · {data.get('error')}")
            elif kind == "asked" and data.get("question"):
                _say(f"질문 · {data['question']}")
            elif kind == "ask_failed":
                _say(f"{RED}답하지 못했어요{RESET} · {data.get('error')}")
            elif kind == "deleted":
                _say(f"기억을 지웠어요 · {clip}")
            elif kind == "study":
                _say(f"실험 기록 · {data.get('participant')} · 퀴즈 {data.get('session')} · {data.get('condition')}")


def _connect_glasses(mode: str, port: int) -> None:
    STATE.mkdir(parents=True, exist_ok=True)
    log = STATE / "glasses.log"
    _say("안경 연결 중…")
    with log.open("w") as out:
        code = subprocess.run([str(ROKID), *(["--hot"] if mode == "hot" else [])], cwd=PROJECT_ROOT,
                              stdout=out, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                              env={**os.environ, "VGM_PORT": str(port)}).returncode
    if code == 0:
        _say(f"{GREEN}안경 연결됨{RESET}")
    else:
        _say(f"{RED}안경을 연결하지 못했어요{RESET} · 허브에서 다시 연결 (기록: {log})")


def run_start(port: int = 8000, glasses: str | None = None, open_browser: bool = True) -> int:
    if not shutil.which("ffmpeg"):
        print(f"{RED}✗ ffmpeg가 없어요.{RESET} conda 환경에 함께 설치돼요: conda env update -f environment.yml")
        return 1
    settings = get_settings()  # 지금의 .env
    replaced = _stop_old_server(port)
    wanted = port
    while _busy(port):
        port += 1
    if glasses and not IS_MAC:
        print(f"{YELLOW}!{RESET} 실물 안경 한 번에 연결은 macOS에서만 돼요 (docs/GLASSES_APP.md). 안경 없이 켭니다.")
        glasses = None

    from vgm.server.app import create_app, serve  # FastAPI는 켤 때만 불러온다

    app = create_app(settings)
    url = f"http://127.0.0.1:{port}"
    memories = sum(1 for _ in settings.memories_dir.glob("*/memory.json"))
    if app.state.mock:
        mode = f"{YELLOW}MOCK{RESET} · API 키 없음 (.env의 OPENAI_API_KEY를 채우고 다시 켜면 실제 모델)"
    else:
        mode = f"{GREEN}API 키 있음{RESET} · {settings.llm_model} · Whisper {settings.asr_model}"
    print(f"\n  {BOLD}Visually Grounded Memory{RESET}\n")
    print(f"  ➜  {BOLD}{url}{RESET}")
    print(f"     {mode}")
    print(f"     기억 {memories}개 · 안경 {'연결 (' + ('핫스팟' if glasses == 'hot' else 'Wi-Fi') + ')' if glasses else '시뮬레이터'}")
    notes = []
    if replaced:
        notes.append("켜져 있던 서버를 끄고 새로 켰어요 (.env 다시 읽음)")
    if port != wanted:
        notes.append(f"{wanted}번 포트를 다른 프로그램이 써서 {port}번으로 켰어요")
    for note in notes:
        print(f"     {DIM}{note}{RESET}")
    print(f"\n  {DIM}Ctrl+C로 끄기{RESET}\n", flush=True)

    def after_start() -> None:
        for _ in range(100):
            if _health(port):
                break
            time.sleep(0.1)
        if open_browser:
            opened = _open(url)
            if opened.startswith("화면이"):
                _say(opened)
        if glasses:
            _connect_glasses(glasses, port)

    threading.Thread(target=after_start, daemon=True).start()
    threading.Thread(target=_follow, args=(app.state.events,), daemon=True).start()
    # Ctrl+C · 터미널 닫기(SIGHUP) · 새 vgm start가 끔(SIGTERM): 모두 조용히 끝낸다.
    # uvicorn은 끈 뒤 받은 신호를 다시 일으키므로, 그때 오류 기록 대신 여기로 오게 한다
    def stop(*_):
        raise KeyboardInterrupt
    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, stop)
    try:
        serve("::", port, app=app, quiet=True)
    except KeyboardInterrupt:
        pass
    finally:
        if glasses:
            subprocess.run([str(ROKID), "stop"], cwd=PROJECT_ROOT, capture_output=True)
        print(f"\n  껐어요. 다시 켜기: vgm start{' --glasses' if glasses else ''}\n")
    return 0


def run_glasses(wifi: bool) -> int:
    """vgm glasses: 실물 안경 연결만 (서버는 따로 켜 둔다). scripts/rokid.sh 를 이 터미널에서 돌린다."""
    if not IS_MAC:
        print("실물 안경 한 번에 연결은 macOS에서만 돼요. 손으로 연결: docs/GLASSES_APP.md 의 \"macOS가 아닐 때\"")
        return 1
    return subprocess.run([str(ROKID), *([] if wifi else ["--hot"])], cwd=PROJECT_ROOT).returncode
