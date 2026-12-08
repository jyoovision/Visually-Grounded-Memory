#!/usr/bin/env bash
# 안경 카메라 장면 위에 초록 UI를 겹친 화면을 웹 페이지로 본다. 옵션은 glasses/live_web.py 참고.
#   glasses/live-web.sh         먼저 glasses/rokid.sh 로 안경을 연결해 두세요. 브라우저가 자동으로 열린다
eval "$(conda shell.bash hook)" && conda activate vgm || { echo "conda 환경 vgm이 필요합니다"; exit 1; }
PORT=8090
for ((i = 1; i <= $#; i++)); do [ "${!i}" = "--port" ] && j=$((i + 1)) && PORT=${!j}; done
(sleep 1.5; open "http://127.0.0.1:$PORT") &
exec python "$(dirname "$0")/live_web.py" "$@"
