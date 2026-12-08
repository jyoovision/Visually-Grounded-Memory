"""안경 카메라 장면 위에 안경 화면(초록 UI)을 겹쳐 웹 페이지로 실시간으로 보여 준다.

    glasses/live-web.sh                  켜고 브라우저로 http://127.0.0.1:8090 을 연다
    glasses/live-web.sh --host 0.0.0.0   같은 Wi-Fi의 다른 기기에서도 보게 (주의: 카메라 장면이 열린다)

앱·VGM 서버·시뮬레이터와 따로 돈다. 실제 안경에서 두 영상을 adb로 받는다 (먼저 glasses/rokid.sh).
  - 카메라: scrcpy 서버를 카메라 모드로 띄워 H.264를 받고, 바로 세워 JPEG 연속 영상(MJPEG)으로 보낸다
  - 화면:   scrcpy 서버를 화면 모드로 띄워 H.264를 받고, 실제 안경처럼 초록 단색 + 투명 배경 PNG로 만든다.
            밝은 글·선일수록 불투명하게 덮고, 둘레에 얇은 형광 초록 테두리를 두른다
겹치기·밝기·크기·위치는 브라우저가 한다 (페이지의 조절판). 연결이 끊기면 몇 초마다 다시 붙는다.
카메라를 쓰는 동안 안경 앱의 "장면 기록하기"는 못 한다 (카메라는 한 번에 한 쪽만).
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
from fractions import Fraction
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import av
import numpy as np

ADB = os.environ.get("ADB") or shutil.which("adb") or "/opt/homebrew/share/android-commandlinetools/platform-tools/adb"
SERVER_LOCAL = next(
    (p for p in [
        Path("/opt/homebrew/share/scrcpy/scrcpy-server"),
        *sorted(Path("/opt/homebrew/Cellar/scrcpy").glob("*/share/scrcpy/scrcpy-server")),
    ] if p.exists()),
    None,
)
SERVER_REMOTE = "/data/local/tmp/vgm-live-server.jar"
PAGE = Path(__file__).with_name("live_web.html")


def adb(device: str, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run([ADB, "-s", device, *args], capture_output=True, text=True)


def scrcpy_version() -> str:
    return subprocess.run(["scrcpy", "--version"], capture_output=True, text=True).stdout.split()[1]


class Stream:
    """scrcpy 서버 하나를 띄워 H.264를 받아 풀고, 새 장면마다 on_frame(RGB 배열)을 부른다."""

    def __init__(self, device: str, name: str, port: int, options: list[str], on_frame,
                 idle_timeout: float | None = 10) -> None:
        self.name = name
        self.idle_timeout = idle_timeout
        self.frames = 0
        self.error: str | None = None
        self.on_frame = on_frame
        self.device, self.port = device, port
        scid = f"{secrets.randbits(31):08x}"
        adb(device, "forward", f"tcp:{port}", f"localabstract:scrcpy_{scid}")
        args = [
            f"CLASSPATH={SERVER_REMOTE}", "app_process", "/", "com.genymobile.scrcpy.Server", scrcpy_version(),
            f"scid={scid}", "log_level=warn", "tunnel_forward=true", "audio=false", "control=false",
            "raw_stream=true", "cleanup=false", *options,
        ]
        self.proc = subprocess.Popen([ADB, "-s", device, "shell", " ".join(args)],
                                     stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
        threading.Thread(target=self._run, daemon=True).start()

    def _connect(self) -> tuple[socket.socket, bytes]:
        # 서버가 소켓을 열기 전에는 adb가 연결을 받았다가 바로 끊는다. 데이터가 올 때까지 다시 붙는다.
        for _ in range(60):
            if self.proc.poll() is not None:
                raise RuntimeError(f"{self.name} 서버가 꺼졌습니다: {self.proc.stderr.read().strip()[-200:]}")
            s = socket.create_connection(("127.0.0.1", self.port))
            s.settimeout(3)
            try:
                first = s.recv(65536)
                if first:
                    # 카메라는 10초 동안 아무것도 안 오면 끊긴 것으로 본다. 안경 화면은 바뀔 때만 프레임이 오므로
                    # (가만히 있는 화면은 몇 분이고 조용하다) 기다리기만 하고, 연결이 끊기면 recv가 b""를 돌려준다
                    s.settimeout(self.idle_timeout)
                    return s, first
            except socket.timeout:
                pass
            s.close()
            time.sleep(0.3)
        raise RuntimeError(f"{self.name} 영상이 오지 않습니다 (다른 앱이 카메라를 쓰는 중일 수 있어요)")

    def _run(self) -> None:
        try:
            sock, data = self._connect()
            codec = av.CodecContext.create("h264", "r")
            while data:
                for packet in codec.parse(data):
                    for frame in codec.decode(packet):
                        self.frames += 1
                        self.on_frame(frame.to_ndarray(format="rgb24"))
                data = sock.recv(65536)
            raise RuntimeError(f"{self.name} 연결이 끊겼습니다")
        except Exception as error:  # noqa: BLE001 - 어떤 오류든 상태로 알리고 다시 붙는다
            self.error = str(error) or type(error).__name__

    def close(self) -> None:
        self.proc.terminate()
        adb(self.device, "forward", "--remove", f"tcp:{self.port}")


def hud_png(hud: np.ndarray, height: int, opacity: float) -> bytes:
    """안경 화면 → 초록 단색, 투명 배경 PNG. 앱은 480×640 세로 화면의 가운데 정사각형만 쓴다."""
    h, w = hud.shape[:2]
    if h > w:
        top = (h - w) // 2
        hud = hud[top:top + w]
        h = w
    out_w = max(1, round(w * height / h))
    ys = (np.arange(height) * h / height).astype(int)
    xs = (np.arange(out_w) * w / out_w).astype(int)
    small = hud[ys][:, xs].astype(np.float32)
    light = (small[..., 0] * 77 + small[..., 1] * 150 + small[..., 2] * 29) / 256  # 밝기
    # 밝은 화소일수록 불투명 (흐린 글씨도 보이게 3배로 키워 자른다). 실제 안경 초록보다 조금 밝게.
    alpha = np.clip(light * (3 / 255), 0, 1) * opacity
    glow = np.clip(light * 1.3, 0, 255)
    green = np.stack([glow * 0x44 / 255, glow, glow * 0x96 / 255], axis=-1)
    # 얇은 형광 초록 테두리: 글·선을 위아래좌우로 1화소만 넓힌 자리에 깔고 그 위에 초록을 덮는다
    edge = alpha.copy()
    for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        edge = np.maximum(edge, np.roll(alpha, (dy, dx), axis=(0, 1)))
    neon = np.array([57.0, 255.0, 20.0])  # #39FF14
    total = alpha + edge * (1 - alpha)
    color = (green * alpha[..., None] + neon * (edge * (1 - alpha))[..., None]) / np.maximum(total, 1e-6)[..., None]
    rgba = np.dstack([np.clip(color, 0, 255), total * 255]).astype(np.uint8)
    return encode(rgba, "png", "rgba")


def encode(image: np.ndarray, codec: str, pix_fmt: str) -> bytes:
    enc = av.CodecContext.create(codec, "w")
    enc.width, enc.height = image.shape[1], image.shape[0]
    enc.pix_fmt = pix_fmt
    if codec == "mjpeg":
        enc.time_base = Fraction(1, 30)
        enc.bit_rate = 12_000_000
    src = av.VideoFrame.from_ndarray(np.ascontiguousarray(image), format="rgba" if pix_fmt == "rgba" else "rgb24")
    if src.format.name != pix_fmt:
        src = src.reformat(format=pix_fmt)
    return b"".join(bytes(p) for p in [*enc.encode(src), *enc.encode(None)])


class Live:
    """두 영상을 받아 최신 JPEG(카메라)과 PNG(화면)를 들고 있는다. 끊기면 다시 붙는다."""

    def __init__(self, a: argparse.Namespace) -> None:
        self.a = a
        self.jpeg: bytes | None = None
        self.jpeg_n = 0
        self.png: bytes | None = None
        self.png_n = 0
        self.size = (0, 0)
        self.status = "시작하는 중"
        self.cond = threading.Condition()
        self.streams: list[Stream] = []
        self.rate = (0.0, 0.0)
        self.cam_at = 0.0     # 마지막 카메라 프레임 시각
        self.cam_retry = 0.0  # 카메라만 다시 붙여 본 시각
        threading.Thread(target=self._supervise, daemon=True).start()

    def _camera(self, rgb: np.ndarray) -> None:
        if self.a.rotate:
            rgb = np.rot90(rgb, k=-self.a.rotate // 90)
        jpeg = encode(rgb, "mjpeg", "yuvj420p")
        self.cam_at = time.time()
        with self.cond:
            self.jpeg, self.size = jpeg, (rgb.shape[1], rgb.shape[0])
            self.jpeg_n += 1
            self.cond.notify_all()

    def _screen(self, rgb: np.ndarray) -> None:
        self.png = hud_png(rgb, self.a.hud_px, self.a.opacity)
        self.png_n += 1

    def _start(self) -> None:
        d = self.a.device
        if adb(d, "shell", "echo ok").stdout.strip() != "ok":
            raise RuntimeError("안경이 연결돼 있지 않습니다 → glasses/rokid.sh 로 연결하세요")
        if adb(d, "push", str(SERVER_LOCAL), SERVER_REMOTE).returncode:
            raise RuntimeError("안경에 프로그램을 올리지 못했습니다 (연결 확인)")
        adb(d, "shell", "input keyevent KEYCODE_WAKEUP")
        self.streams = [
            self._camera_stream(),
            Stream(d, "안경 화면", 27198, ["video_source=display", "max_fps=30", "video_bit_rate=2000000"],
                   self._screen, idle_timeout=None),
        ]
        self.cam_retry = time.time()

    def _camera_stream(self) -> Stream:
        return Stream(self.a.device, "카메라", 27199, ["video_source=camera", "camera_id=0", f"camera_size={self.a.size}",
                      f"max_fps={self.a.fps}", "video_bit_rate=6000000"], self._camera)

    @property
    def camera_live(self) -> bool:
        return time.time() - self.cam_at < 2

    def _stop(self) -> None:
        for s in self.streams:
            s.close()
        self.streams = []

    def _supervise(self) -> None:
        last = (time.time(), 0, 0)
        while True:
            try:
                if not self.streams:
                    self.status = "안경에 연결하는 중"
                    self._start()
                now = time.time()
                camera, screen = self.streams
                if screen.error:
                    raise RuntimeError(screen.error)
                # 카메라는 한 번에 한 앱만 쓴다 (안경에서 "장면 기록하기" 중이면 비어 있다).
                # 그동안 안경 화면은 그대로 보내고, 카메라만 다시 붙여 본다 (실패하면 5초, 소식이 없으면 10초마다)
                stale = now - max(self.cam_at, self.cam_retry) > 10  # 붙인 뒤나 마지막 프레임 뒤 10초 동안 아무것도 없다
                if (camera.error and now - self.cam_retry >= 5) or stale:
                    if camera.error:
                        print("! 카메라:", camera.error, "· 안경 화면만 보냅니다", flush=True)
                    camera.close()
                    self.streams[0] = self._camera_stream()
                    self.cam_retry = now
                if now - last[0] >= 2:
                    cam, scr = self.streams[0].frames, self.streams[1].frames
                    self.rate = ((cam - last[1]) / (now - last[0]), (scr - last[2]) / (now - last[0]))
                    last = (now, cam, scr)
                self.status = ("연결됨" if self.camera_live else
                               "안경 화면만 (카메라를 다른 앱이 쓰는 중)" if self.png else "카메라 기다리는 중")
                time.sleep(0.5)
            except RuntimeError as error:
                self._stop()
                self.status = f"{error} · 3초 뒤 다시 연결"
                print("✗", error, flush=True)
                time.sleep(3)
                last = (time.time(), 0, 0)

    def state(self) -> dict:
        return {"status": self.status, "hud": self.png_n, "camera": self.jpeg_n, "camera_live": self.camera_live,
                "connected": bool(self.streams),  # 안경에 붙어 있다 (끊기면 비운다)
                "size": self.size,
                "fps": [round(self.rate[0], 1), round(self.rate[1], 1)]}


def serve(live: Live, host: str, port: int) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args) -> None:  # 요청마다 찍지 않는다
            pass

        def send(self, body: bytes, kind: str) -> None:
            self.send_response(200)
            self.send_header("Content-Type", kind)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Access-Control-Allow-Origin", "*")  # 데모 무대(:8000/stage)가 상태를 읽는다
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:  # noqa: N802
            path = self.path.split("?")[0]
            if path == "/":
                self.send(PAGE.read_bytes(), "text/html; charset=utf-8")
            elif path == "/state":
                self.send(json.dumps(live.state()).encode(), "application/json")
            elif path == "/hud.png":
                self.send(live.png or b"", "image/png") if live.png else self.send_error(404)
            elif path == "/camera.mjpg":
                self.send_response(200)
                self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                seen = -1
                try:
                    while True:
                        with live.cond:
                            live.cond.wait_for(lambda: live.jpeg_n != seen, timeout=5)
                            jpeg, seen = live.jpeg, live.jpeg_n
                        if jpeg:
                            self.wfile.write(b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: "
                                             + str(len(jpeg)).encode() + b"\r\n\r\n" + jpeg + b"\r\n")
                except (BrokenPipeError, ConnectionResetError):
                    pass  # 페이지를 닫았다
            else:
                self.send_error(404)

    server = ThreadingHTTPServer((host, port), Handler)
    server.daemon_threads = True
    return server


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--device", default="127.0.0.1:5556", help="adb 기기 (rokid.sh로 연결한 것)")
    ap.add_argument("--host", default="127.0.0.1", help="0.0.0.0 이면 같은 Wi-Fi의 다른 기기에서도 볼 수 있다")
    ap.add_argument("--port", type=int, default=8090)
    # Rokid 카메라 센서는 270° 돌아가 붙어 있다 (dumpsys media.camera: Orientation 270). 바로 세워 보인다
    ap.add_argument("--rotate", type=int, default=270, choices=[0, 90, 180, 270], help="카메라 돌리기 (시계 방향)")
    # 센서 기준 가로×세로. 세우면 1080×1440 (3:4 세로, 안경 카메라 시야 전체. Rokid 사진 기본 비율과 같다)
    ap.add_argument("--size", default="1440x1080", help="카메라 해상도 (센서 기준)")
    ap.add_argument("--fps", type=int, default=30)
    ap.add_argument("--hud-px", type=int, default=1200, help="UI 그림의 높이 (픽셀). 화면 크기는 페이지에서 조절")
    ap.add_argument("--opacity", type=float, default=0.95, help="UI 불투명도 (0~1)")
    a = ap.parse_args()
    if SERVER_LOCAL is None:
        sys.exit("scrcpy가 없습니다: brew install scrcpy")
    live = Live(a)
    server = serve(live, a.host, a.port)
    url = f"http://{'127.0.0.1' if a.host in ('127.0.0.1', '0.0.0.0') else a.host}:{a.port}"
    print(f"✓ {url} 에서 볼 수 있습니다. 끄려면 Ctrl+C", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        live._stop()


if __name__ == "__main__":
    main()
