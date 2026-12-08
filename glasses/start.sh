#!/usr/bin/env bash
# 데모를 한 번에 켠다: 준비물 확인 → VGM 서버 → 안경 연결 → 안경 시점 라이브 → 데모 무대 창.
# 단계마다 ✓ / ✗ 와 고칠 방법을 알려 주고, 안 되는 곳에서 멈춘다.
#
#   glasses/start.sh                 핫스팟으로 안경 연결 (rokid.sh --hot)
#   glasses/start.sh --wifi          안경이 지금 붙어 있는 Wi-Fi 그대로 (rokid.sh)
#   glasses/start.sh --no-glasses    안경 없이 (Capture 칸은 비고 나머지는 된다)
#   glasses/start.sh status          무엇이 켜져 있는지
#   glasses/start.sh stop            라이브·미러·안경 연결·서버 끄기
#
# 데모 무대: http://127.0.0.1:8000/stage   (Capture · Represent · Verify · Transfer)
# 실험:      http://127.0.0.1:8000/cnc?study=1     개발자: /dev     웹 데모: /
set -u
cd "$(dirname "$0")/.." || exit 1
ROOT=$(pwd)
STATE="$HOME/.cache/vgm-rokid"; mkdir -p "$STATE"
SERVER=http://127.0.0.1:8000
LIVE=http://127.0.0.1:8090

ok()   { printf '  \033[32m✓\033[0m %s\n' "$*"; }
warn() { printf '  \033[33m!\033[0m %s\n' "$*"; }
fail() { printf '  \033[31m✗\033[0m %s\n' "$*"; }
step() { printf '\n\033[1m[%s] %s\033[0m\n' "$1" "$2"; }
hint() { printf '    → %s\n' "$*"; }
die()  { fail "$1"; shift; for h in "$@"; do hint "$h"; done; echo; exit 1; }
up()   { curl -s -m 2 "$1" >/dev/null 2>&1; }

GLASSES=hot
case "${1:-}" in
  --wifi) GLASSES=wifi ;;
  --no-glasses) GLASSES=none ;;
  status)
    step "상태" ""
    up "$SERVER/api/health" && ok "VGM 서버 ($SERVER)" || warn "VGM 서버 꺼짐"
    up "$LIVE/state" && ok "안경 시점 라이브 ($LIVE)" || warn "안경 시점 라이브 꺼짐"
    glasses/rokid.sh status | sed -n '3,$p'
    exit 0 ;;
  stop)
    pkill -f "glasses/live_web.py" 2>/dev/null && echo "안경 시점 라이브를 껐습니다."
    glasses/rokid.sh stop
    lsof -ti tcp:8000 -sTCP:LISTEN 2>/dev/null | xargs kill 2>/dev/null && echo "VGM 서버를 껐습니다."
    exit 0 ;;
  "") ;;
  *) sed -n 2,14p "$0"; exit 1 ;;
esac

# ── 1. 준비물 ────────────────────────────────────────────────────────────
step 1 "준비물 확인"
eval "$(conda shell.bash hook 2>/dev/null)" && conda activate vgm 2>/dev/null \
  || die "conda 환경 vgm이 없습니다." "conda env create -f environment.yml"
ok "conda 환경 vgm"
for tool in ffmpeg ffprobe; do command -v $tool >/dev/null || die "$tool 이 없습니다." "brew install ffmpeg"; done
ok "ffmpeg"
grep -q '^OPENAI_API_KEY=..' .env 2>/dev/null || die ".env에 OPENAI_API_KEY가 없습니다 (기억 만들기와 답하기에 필요)." "cp .env.example .env 후 키를 채우세요"
ok "API 키 (.env, 값은 보이지 않음)"
MEM=$(ls -d data/memories/*/ 2>/dev/null | while read -r d; do [ -f "$d/memory.json" ] && echo x; done | wc -l | tr -d ' ')
if [ "$MEM" -gt 0 ]; then ok "기억 ${MEM}개 (data/memories)"
else warn "기억이 없습니다. 데모 중 영상을 올리면 Represent 칸에서 만들어집니다"; fi
if [ "$GLASSES" != none ]; then
  command -v scrcpy >/dev/null || die "scrcpy가 없습니다 (안경 화면·카메라 받기)." "brew install scrcpy" "또는 안경 없이: glasses/start.sh --no-glasses"
  ok "scrcpy"
fi

# ── 2. VGM 서버 ──────────────────────────────────────────────────────────
step 2 "VGM 서버"
if up "$SERVER/api/health"; then
  ok "이미 켜져 있습니다"
  up "$SERVER/stage" || warn "켜져 있는 서버가 옛 코드입니다 → glasses/start.sh stop 후 다시 실행하세요"
else
  if lsof -ti tcp:8000 -sTCP:LISTEN >/dev/null 2>&1; then
    die "8000번 포트를 다른 프로그램이 쓰고 있습니다." "lsof -i :8000 으로 확인 후 끄세요"
  fi
  nohup vgm serve --host :: --port 8000 > "$STATE/server.log" 2>&1 &
  for _ in $(seq 1 30); do up "$SERVER/api/health" && break; sleep 1; done
  up "$SERVER/api/health" || die "서버가 켜지지 않습니다." "기록: $STATE/server.log"
  ok "켰습니다 (기록: $STATE/server.log)"
fi

# ── 3·4. 안경 ────────────────────────────────────────────────────────────
if [ "$GLASSES" = none ]; then
  step 3 "안경"; warn "안경 없이 진행합니다 (Capture 칸은 비어 있습니다)"
else
  step 3 "안경 연결"
  if [ "$GLASSES" = wifi ]; then glasses/rokid.sh; else glasses/rokid.sh --hot; fi \
    || die "안경을 연결하지 못했습니다 (위의 ✗ 참고)." "고친 뒤 다시 실행하거나, 안경 없이: glasses/start.sh --no-glasses"

  step 4 "안경 시점 라이브 (카메라 + 안경 화면)"
  if up "$LIVE/state"; then ok "이미 켜져 있습니다"
  else
    nohup python "$ROOT/glasses/live_web.py" > "$STATE/live.log" 2>&1 &
    for _ in $(seq 1 10); do up "$LIVE/state" && break; sleep 1; done
    up "$LIVE/state" || die "라이브 페이지가 켜지지 않습니다." "기록: $STATE/live.log"
    ok "켰습니다 ($LIVE)"
  fi
  printf '    카메라 기다리는 중'
  for _ in $(seq 1 20); do
    s=$(curl -s -m 2 "$LIVE/state"); echo "$s" | grep -q '"camera": [1-9]' && break; printf '.'; sleep 1
  done; echo
  if echo "$s" | grep -q '"camera": [1-9]'; then ok "카메라 영상이 들어옵니다"
  else warn "카메라 영상이 아직 없습니다: $(echo "$s" | python3 -c 'import json,sys;print(json.load(sys.stdin)["status"])' 2>/dev/null)"
       hint "안경을 깨우고, 장면 기록하기 중이면 끝내세요 (카메라는 한 번에 한 앱만). 무대는 그대로 엽니다"; fi
fi

# ── 5. 데모 무대 ─────────────────────────────────────────────────────────
step 5 "데모 무대 창"
CHROME="/Applications/Google Chrome.app"
if [ -d "$CHROME" ]; then
  open -na "$CHROME" --args --new-window --app="$SERVER/stage" --start-maximized
  ok "Chrome 앱 창으로 열었습니다 (전체 화면: ⌃⌘F)"
else
  open "$SERVER/stage"; ok "기본 브라우저로 열었습니다"
fi

printf '\n\033[32m준비 끝.\033[0m 상태: glasses/start.sh status · 끄기: glasses/start.sh stop\n'
printf '  허브 %s/hub · 데모 무대 %s/stage · 실험 %s/cnc?study=1 · 개발자 %s/dev · 웹 데모 %s/\n\n' "$SERVER" "$SERVER" "$SERVER" "$SERVER" "$SERVER"
