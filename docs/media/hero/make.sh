#!/usr/bin/env bash
# README 대표 GIF (docs/media/overview.gif): 숙련자의 한 마디 "이거 MDI 돌리고, 여기 오버라이드 낮춘 다음에 저거 눌러"가
# ① Capture → ② Represent → ③ Transfer 를 지나 안경 안내가 되기까지. 발표 2번 슬라이드와 같은 예시다.
#
#   docs/media/hero/make.sh            서버(:8000)가 켜져 있어야 한다 (모의 CNC 캡처)
#
# 재료: data/videos/demo/demo_mdi.MOV 와 그 기억 data/memories/demo_mdi-*/ (vgm capture · vgm represent 로 만든다,
#       안내 문장 demo.json 은 데모로 한 번 물으면 생긴다). 필요: node 22+, Google Chrome, ffmpeg
set -euo pipefail
cd "$(dirname "$0")/../../.."
CLIP=$(basename "$(ls -d data/memories/demo_mdi-* | head -1)")
BUILD=$(mktemp -d)
[ -n "${KEEP:-}" ] && echo "빌드 폴더: $BUILD" || trap 'rm -rf "$BUILD"' EXIT   # KEEP=1 이면 프레임을 남긴다

ffmpeg -loglevel error -i data/videos/demo/demo_mdi.MOV -vf scale=960:-2 -c:v libx264 -pix_fmt yuv420p -an "$BUILD/mdi.mp4"
cp data/memories/"$CLIP"/frames/s?-0.jpg docs/media/hero/hero.html "$BUILD/"
node docs/media/hero/make.mjs "$BUILD" "$CLIP" data

# 프레임 → GIF (128색, 장면마다 바뀐 부분만)
# 프레임 → GIF. 960px, 96색. 그대로인 곳은 다시 그리지 않아 작다 (README에서는 약 880px로 보인다)
ffmpeg -loglevel error -y -framerate 15 -i "$BUILD/frames/%04d.png" \
  -vf "scale=960:-1:flags=lanczos,split[a][b];[a]palettegen=max_colors=96:stats_mode=diff[p];[b][p]paletteuse=dither=none:diff_mode=rectangle" \
  docs/media/overview.gif
# README "동작 방식" 2. Represent: 같은 프레임에서 Represent 장면만 (7.9~13.5초). 위 띠를 잘라 내고 16:9로, 960×540
ffmpeg -loglevel error -y -framerate 15 -start_number 118 -i "$BUILD/frames/%04d.png" -frames:v 85 \
  -vf "crop=1200:536:0:64,pad=1200:675:0:69:color=0x07090b,scale=960:540:flags=lanczos,tpad=stop_mode=clone:stop_duration=1.5,split[a][b];[a]palettegen=max_colors=96:stats_mode=diff[p];[b][p]paletteuse=dither=none:diff_mode=rectangle" \
  docs/media/stages/2-represent.gif
ls -la docs/media/overview.gif docs/media/stages/2-represent.gif
