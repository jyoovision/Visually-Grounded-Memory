#!/usr/bin/env bash
# 예전 켜는 방법. 이제는: conda activate vgm && vgm start   (허브를 열고 이 터미널에서 돈다. Ctrl+C로 끈다)
# 이 스크립트는 conda 환경을 켜고 vgm start 로 넘긴다. 예전 옵션은 이렇게 바뀐다:
#   scripts/start.sh               → vgm start --glasses        (핫스팟으로 실물 안경)
#   scripts/start.sh --wifi        → vgm start --glasses wifi
#   scripts/start.sh --no-glasses  → vgm start
#   scripts/start.sh stop          → 켜 둔 VGM 서버와 안경 미러·중계 끄기
set -u
cd "$(dirname "$0")/.." || exit 1
eval "$(conda shell.bash hook 2>/dev/null)" && conda activate vgm 2>/dev/null \
  || { echo "conda 환경 vgm이 없습니다 → conda env create -f environment.yml"; exit 1; }
case "${1:-}" in
  --no-glasses) exec vgm start ;;
  --wifi) exec vgm start --glasses wifi ;;
  "") exec vgm start --glasses ;;
  stop)
    [ "$(uname -s)" = Darwin ] && scripts/rokid.sh stop >/dev/null
    pids=$(lsof -ti tcp:8000 -sTCP:LISTEN 2>/dev/null || ss -ltnpH "sport = :8000" 2>/dev/null | grep -o 'pid=[0-9]*' | cut -d= -f2)
    [ -n "$pids" ] && kill $pids && echo "VGM 서버를 껐습니다."
    exit 0 ;;
  *) sed -n 2,7p "$0"; exit 1 ;;
esac
