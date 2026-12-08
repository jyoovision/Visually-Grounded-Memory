#!/usr/bin/env bash
# README Represent GIF (docs/media/represent.gif): MDI 시연 영상이 올라온 뒤 기억이 단계별로 채워지는 과정.
# 지금 데이터를 건드리지 않도록 임시 데이터 폴더를 쓰는 서버를 따로(:8010) 띄워, 거기에 영상을 올리고 개발자 화면을 녹화한다.
# 기억 만들기는 1~2분 걸리고 API를 부른다. 기다리는 구간은 GIF에서 빨리 감는다.
#
#   docs/media/represent/make.sh
#
# 필요: data/videos/demo/demo_mdi.MOV, .env(API 키), conda 환경 vgm, node 22+, Google Chrome, ffmpeg
set -euo pipefail
cd "$(dirname "$0")/../../.."
PORT=8010
BUILD=$(mktemp -d)
mkdir -p "$BUILD/data"
eval "$(conda shell.bash hook)" && conda activate vgm
VGM_DATA_DIR="$BUILD/data" vgm serve --port $PORT > "$BUILD/server.log" 2>&1 &
SERVER_PID=$!
trap 'kill $SERVER_PID 2>/dev/null; rm -rf "$BUILD"' EXIT
for _ in $(seq 1 30); do curl -s -m 1 "http://127.0.0.1:$PORT/api/health" >/dev/null && break; sleep 1; done

node docs/media/represent/record.mjs "$BUILD" data/videos/demo/demo_mdi.MOV "http://127.0.0.1:$PORT"

# 편집: 진행 단계가 바뀐 직후 2초는 실제 속도로(내용이 채워지고 화면이 내려간다), 그 뒤 다음 단계까지 기다리는 구간은 0.6초로 빨리 감는다
python3 - "$BUILD/frames" <<'PY'
import bisect, json, sys
folder = sys.argv[1]
t = json.load(open(f"{folder}/times.json"))
marks = sorted(json.load(open(f"{folder}/marks.json"))) + [t[-1]]
SHOW, SKIP, FPS = 2.0, 0.6, 10
real = []  # 출력 한 프레임마다 실제 시각
start = t[0]
for a, b in zip([start] + marks[:-1], marks):
    if b <= a: continue
    show = min(SHOW, b - a)
    real += [a + i / FPS for i in range(int(show * FPS))]
    rest = b - a - show
    if rest > 0:
        n = int(SKIP * FPS)
        real += [a + show + rest * i / n for i in range(n)]
real += [t[-1]] * int(2.5 * FPS)  # 끝 장면에 머문다
lines = ["ffconcat version 1.0"]
for r in real:
    i = max(0, bisect.bisect_right(t, r) - 1)
    lines += [f"file {i:05d}.jpg", f"duration {1 / FPS:.3f}"]
lines.append(lines[-2])
open(f"{folder}/list.txt", "w").write("\n".join(lines) + "\n")
print(f"GIF {len(real) / FPS:.1f}초 (실제 {t[-1] - t[0]:.1f}초)")
PY
ffmpeg -loglevel error -y -f concat -i "$BUILD/frames/list.txt" \
  -vf "fps=10,split[a][b];[a]palettegen=max_colors=160:stats_mode=diff[p];[b][p]paletteuse=dither=bayer:bayer_scale=4:diff_mode=rectangle" \
  docs/media/represent.gif
ls -la docs/media/represent.gif
