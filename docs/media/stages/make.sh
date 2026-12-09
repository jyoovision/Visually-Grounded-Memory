#!/usr/bin/env bash
# README "동작 방식"의 그림 (docs/media/stages/, 모두 960×540).
#   1-capture.jpg    MDI 시연 영상에서 "이거"라고 말하며 MDI 버튼을 가리킨 순간 (0.78초)
#   2-represent.gif  docs/media/hero/make.sh 가 대표 GIF와 함께 만든다
#   3-transfer.gif   NOVICE 화면(/novice)에서 안경 시뮬레이터에 묻고, 안내대로 모의 CNC를 누르는 장면
#   4-experiment.png     실험 화면(/study) 첫 장면
#
#   docs/media/stages/make.sh            모두. 서버(:8000)가 켜져 있어야 한다
#   docs/media/stages/make.sh transfer   3-transfer.gif만
#
# Transfer는 MDI 기억(예제 demo_mdi-*)으로 답한다. 없으면 EXPERT 화면의 "예제 클립 넣기"(mock이면 비용 없음)로 먼저 만든다.
# 그 기억에 보관 표시(archived)가 있으면 녹화하는 동안만 뗀다. 질문 답은 실제 모델이라 서버에 API 키가 있어야 한다.
# 필요: node 22+, Google Chrome, ffmpeg
set -euo pipefail
cd "$(dirname "$0")/../../.."
OUT=docs/media/stages
BUILD=$(mktemp -d)
MDI=$(ls -d data/memories/demo_mdi-* | head -1)
ARCHIVED=0; [ -f "$MDI/archived" ] && ARCHIVED=1 && rm "$MDI/archived"
trap '[ $ARCHIVED = 1 ] && touch "$MDI/archived"; rm -rf "$BUILD"' EXIT

[ "${1:-}" = transfer ] || ffmpeg -loglevel error -y -ss 0.78 -i examples/demo_mdi/demo_mdi.mp4 -frames:v 1 -vf scale=960:540:flags=lanczos -q:v 3 $OUT/1-capture.jpg

node $OUT/record.mjs transfer "$BUILD/transfer"
# 시각대로 이어 붙이되 한 장면이 1.2초 넘게 머물면 줄인다 (모델을 기다리는 곳)
python3 - "$BUILD/transfer" <<'PY'
import json, sys
folder = sys.argv[1]
t = json.load(open(f"{folder}/times.json"))
lines = ["ffconcat version 1.0"]
for i in range(len(t)):
    d = min((t[i + 1] - t[i]) if i + 1 < len(t) else 2.0, 1.2)
    lines += [f"file {i:05d}.png", f"duration {d:.3f}"]
lines.append(lines[-2])
open(f"{folder}/list.txt", "w").write("\n".join(lines) + "\n")
PY
ffmpeg -loglevel error -y -f concat -i "$BUILD/transfer/list.txt" \
  -vf "fps=10,scale=960:540:flags=lanczos,split[a][b];[a]palettegen=max_colors=128:stats_mode=diff[p];[b][p]paletteuse=dither=none:diff_mode=rectangle" \
  $OUT/3-transfer.gif
[ "${1:-}" = transfer ] && { ls -la $OUT/3-transfer.gif; exit 0; }

node $OUT/record.mjs verify "$BUILD/verify.png"
ffmpeg -loglevel error -y -i "$BUILD/verify.png" -vf scale=960:540:flags=lanczos $OUT/4-experiment.png
[ -f docs/media/banner/model.glb ] && node docs/media/banner/render-glasses.mjs   # 배너 안경 (모델이 있을 때만)
node $OUT/record.mjs banner docs/media/banner.png            # README 맨 위 배너
ls -la $OUT
