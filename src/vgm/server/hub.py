"""허브 페이지(/hub): 안경 연결·미러 같은 scripts/ 스크립트를 버튼으로 돌리고 상태를 본다.

서버는 핫스팟·연구실 망에도 열려 있으므로, 명령 실행은 이 맥에서 연 요청(127.0.0.1, ::1)만 받는다.
명령은 서버와 따로 살도록 새 세션으로 띄우고, 출력은 ~/.cache/vgm-rokid/hub-<id>.log 에 남긴다.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

from fastapi import Body, FastAPI, HTTPException, Request

from vgm.config import Settings

ROOT = Path(__file__).resolve().parents[3]  # 저장소 맨 위 (scripts/ 가 있는 곳)
STATE = Path.home() / ".cache" / "vgm-rokid"
DEVICE = "127.0.0.1:5556"  # rokid.sh 가 무선 adb를 붙이는 주소 (중계)
ANSI = re.compile(r"\x1b\[[0-9;]*m")
LOCAL = {"127.0.0.1", "::1", "::ffff:127.0.0.1", "localhost", "testclient"}

_ADB = "/opt/homebrew/share/android-commandlinetools/platform-tools/adb"
_CHROME = "/Applications/Google Chrome.app"

# 미러 띄우기: 켜져 있으면 창을 앞으로, 꺼져 있으면 (안경이 붙어 있을 때) scrcpy를 띄운다 (rokid.sh 6단계와 같은 옵션)
MIRROR_SHOW = f"""
DEV={DEVICE}; ADB="${{ADB:-{_ADB}}}"; command -v "$ADB" >/dev/null || ADB=adb
front() {{ osascript -e 'tell application "System Events" to set frontmost of (first process whose name is "scrcpy") to true' >/dev/null 2>&1; }}
if pgrep -f "scrcpy -s $DEV" >/dev/null; then front; echo "✓ 미러 창(Rokid)을 앞으로 꺼냈습니다"; exit 0; fi
[ "$("$ADB" -s $DEV get-state 2>/dev/null)" = device ] || {{ echo "✗ 안경이 연결돼 있지 않습니다 → 먼저 '핫스팟으로 안경 연결'을 누르세요"; exit 1; }}
command -v scrcpy >/dev/null || {{ echo "✗ scrcpy가 없습니다 (brew install scrcpy)"; exit 1; }}
ADB="$ADB" nohup scrcpy -s $DEV --force-adb-forward --window-title Rokid > "{STATE}/scrcpy.log" 2>&1 &
for _ in 1 2 3 4 5 6 7 8; do sleep 1; osascript -e 'tell application "System Events" to get name of every window of (every process whose name is "scrcpy")' 2>/dev/null | grep -q Rokid && break; done
if pgrep -f "scrcpy -s $DEV" >/dev/null; then front; echo "✓ 미러 창(Rokid)을 띄웠습니다 · 까맣게 나오면 안경 터치패드를 한 번 건드리세요"
else echo "✗ 미러가 켜지지 않았습니다 · 기록: {STATE}/scrcpy.log"; exit 1; fi
"""

# 버튼 이름 → (명령, 설명). 명령은 저장소 맨 위에서 돈다
ACTIONS: dict[str, tuple[list[str], str]] = {
    "connect_hot": (["scripts/rokid.sh", "--hot"], "핫스팟으로 안경 연결 (앱 서버 주소·미러까지)"),
    "connect": (["scripts/rokid.sh"], "지금 Wi-Fi 그대로 안경 연결 (앱 서버 주소·미러까지)"),
    "status": (["scripts/rokid.sh", "status"], "안경 연결 상태 자세히"),
    "glasses_stop": (["scripts/rokid.sh", "stop"], "미러·중계 끄기"),
    "mirror_show": (["bash", "-c", MIRROR_SHOW], "미러 띄우기 (안경 화면 + 키 조작)"),
}


def _running(pattern: str) -> bool:
    return subprocess.run(["pgrep", "-f", pattern], capture_output=True).returncode == 0


def _adb() -> str | None:
    brew = Path("/opt/homebrew/share/android-commandlinetools/platform-tools/adb")
    return str(brew) if brew.exists() else shutil.which("adb")


def _glasses_online() -> bool:
    adb = _adb()
    if adb is None:
        return False
    try:
        out = subprocess.run([adb, "-s", DEVICE, "get-state"], capture_output=True, text=True, timeout=2)
    except subprocess.TimeoutExpired:
        return False
    return out.stdout.strip() == "device"


def add_hub_routes(app: FastAPI, settings: Settings, active: dict[str, Any]) -> None:
    jobs: dict[int, dict[str, Any]] = {}

    def local_only(request: Request) -> None:
        host = request.client.host if request.client else ""
        if host not in LOCAL:
            raise HTTPException(403, "명령 실행은 서버가 도는 맥에서 연 허브에서만 됩니다.")

    def view(job_id: int, job: dict[str, Any]) -> dict[str, Any]:
        code = job["proc"].poll()
        text = job["log"].read_text(encoding="utf-8", errors="replace") if job["log"].exists() else ""
        lines = [ANSI.sub("", line) for line in text.splitlines() if line.strip()]
        return {"id": job_id, "action": job["action"], "label": ACTIONS[job["action"]][1],
                "started": job["started"], "running": code is None, "code": code, "log": lines[-60:]}

    @app.get("/api/hub/status")
    def hub_status() -> dict[str, Any]:
        """한눈에 보는 상태: 안경 adb, 미러, 중계, 열린 실험 세션, 기억 수."""
        memories = sum(1 for _ in settings.memories_dir.glob("*/memory.json"))
        return {
            "glasses": _glasses_online(),
            "relay": _running(str(STATE / "relay.py")),
            "mirror": _running(f"scrcpy -s {DEVICE}"),
            "study": dict(active),
            "memories": memories,
        }

    @app.get("/api/hub/jobs")
    def hub_jobs() -> list[dict[str, Any]]:
        return [view(i, j) for i, j in sorted(jobs.items(), reverse=True)[:8]]

    @app.post("/api/hub/run")
    def hub_run(request: Request, body: dict[str, Any] = Body(...)) -> dict[str, Any]:
        local_only(request)
        action = body.get("action")
        if action not in ACTIONS:
            raise HTTPException(400, f"모르는 명령입니다: {action}")
        for i, job in jobs.items():
            if job["action"] == action and job["proc"].poll() is None:
                return view(i, job)  # 이미 도는 중이면 그것을 보여 준다
        STATE.mkdir(parents=True, exist_ok=True)
        job_id = (max(jobs) + 1) if jobs else 1
        log = STATE / f"hub-{job_id}.log"
        command, _ = ACTIONS[action]
        with log.open("w") as out:
            proc = subprocess.Popen(command, cwd=ROOT, stdout=out, stderr=subprocess.STDOUT,
                                    stdin=subprocess.DEVNULL, start_new_session=True)
        jobs[job_id] = {"action": action, "started": time.time(), "log": log, "proc": proc}
        return view(job_id, jobs[job_id])
