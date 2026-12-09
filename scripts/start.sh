#!/usr/bin/env bash
# 데모를 한 번에 켠다: 준비물 확인 → VGM 서버 → 안경 연결(화면 미러 포함) → 데모 화면 창.
# 단계마다 ✓ / ✗ 와 고칠 방법을 알려 주고, 안 되는 곳에서 멈춘다.
# 켠 뒤에는 이 터미널에 붙어 서버 기록을 보여 준다. Ctrl+C(또는 터미널 닫기)로 모두 끈다.
#
#   scripts/start.sh                 핫스팟으로 안경 연결 (rokid.sh --hot)
#   scripts/start.sh --wifi          안경이 지금 붙어 있는 Wi-Fi 그대로 (rokid.sh)
#   scripts/start.sh --no-glasses    안경 없이 (데모 화면의 안경 시뮬레이터가 대신한다)
#   ... --background                 켜 두고 터미널을 바로 돌려준다 (끄기는 scripts/start.sh stop)
#   scripts/start.sh status          무엇이 켜져 있는지
#   scripts/start.sh stop            미러·안경 연결·서버 끄기 (--background로 켰거나 다른 터미널에서 켠 것)
#
# 안경 연결(기본, --wifi)은 macOS 전용이다 (scripts/rokid.sh). Linux 등에서는 --no-glasses 로 켜고,
# 실물 안경은 docs/GLASSES_APP.md 의 "macOS가 아닐 때: 손으로 연결"을 따른다.
#
# 데모 화면: http://127.0.0.1:8000/   (안경 · 기억 만들기 과정 · 모의 CNC. 안경을 연결하면 안경 칸이 실물 안경)
# 허브: /hub     실험: /study     개발자: /dev     안경 시뮬레이터: /glasses
set -u
cd "$(dirname "$0")/.." || exit 1
ROOT=$(pwd)
STATE="$HOME/.cache/vgm-rokid"; mkdir -p "$STATE"
SERVER=http://127.0.0.1:8000

ok()   { printf '  \033[32m✓\033[0m %s\n' "$*"; }
warn() { printf '  \033[33m!\033[0m %s\n' "$*"; }
fail() { printf '  \033[31m✗\033[0m %s\n' "$*"; }
step() { printf '\n\033[1m[%s] %s\033[0m\n' "$1" "$2"; }
hint() { printf '    → %s\n' "$*"; }
die()  { fail "$1"; shift; for h in "$@"; do hint "$h"; done; echo; exit 1; }
up()   { curl -s -m 2 "$1" >/dev/null 2>&1; }

OS=$(uname -s)   # Darwin (macOS) · Linux
# 설치 안내: macOS는 Homebrew, 그 밖은 apt 예시
install_hint() { if [ "$OS" = Darwin ]; then echo "brew install $1"; else echo "sudo apt install $1 (또는 배포판의 패키지 관리자)"; fi; }
# 포트를 쓰는 프로세스 번호 (lsof가 없으면 ss)
port_pids() {
  if command -v lsof >/dev/null; then lsof -ti "tcp:$1" -sTCP:LISTEN 2>/dev/null
  else ss -ltnpH "sport = :$1" 2>/dev/null | grep -o 'pid=[0-9]*' | cut -d= -f2 | sort -u; fi
}
# 화면이 있으면 브라우저로 열고, 없으면(ssh로 접속한 서버 등) 주소만 알려 준다
open_page() {
  if [ "$OS" = Darwin ]; then
    CHROME="/Applications/Google Chrome.app"
    if [ -d "$CHROME" ]; then open -na "$CHROME" --args --new-window --app="$1" --start-maximized; ok "Chrome 앱 창으로 열었습니다 (전체 화면: ⌃⌘F)"
    else open "$1"; ok "기본 브라우저로 열었습니다"; fi
  elif [ -n "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ] && command -v xdg-open >/dev/null; then
    xdg-open "$1" >/dev/null 2>&1 &
    ok "기본 브라우저로 열었습니다"
  else
    warn "화면이 없어 브라우저를 열지 않았습니다. 브라우저에서 $1 을 여세요"
    hint "원격 서버라면: ssh -L 8000:localhost:8000 <서버> 로 접속한 뒤 이 컴퓨터에서 http://localhost:8000/"
    hint "(http://<서버 주소>:8000 으로 열면 브라우저가 웹캠·마이크를 막습니다)"
  fi
}

GLASSES=hot; BACKGROUND=0
for arg in "$@"; do case "$arg" in
  --wifi) GLASSES=wifi ;;
  --no-glasses) GLASSES=none ;;
  --background) BACKGROUND=1 ;;
  status)
    step "상태" ""
    up "$SERVER/api/health" && ok "VGM 서버 ($SERVER)" || warn "VGM 서버 꺼짐"
    [ "$OS" = Darwin ] && scripts/rokid.sh status | sed -n '3,$p'
    exit 0 ;;
  stop)
    [ "$OS" = Darwin ] && scripts/rokid.sh stop
    port_pids 8000 | xargs kill 2>/dev/null && echo "VGM 서버를 껐습니다."
    for _ in $(seq 1 20); do [ -z "$(port_pids 8000)" ] && break; sleep 0.25; done   # 다 꺼질 때까지 (곧바로 다시 켜도 옛 서버를 보지 않게)
    exit 0 ;;
  *) sed -n 2,17p "$0"; exit 1 ;;
esac; done

# ── 1. 준비물 ────────────────────────────────────────────────────────────
step 1 "준비물 확인"
eval "$(conda shell.bash hook 2>/dev/null)" && conda activate vgm 2>/dev/null \
  || die "conda 환경 vgm이 없습니다." "conda env create -f environment.yml"
ok "conda 환경 vgm"
for tool in ffmpeg ffprobe; do command -v $tool >/dev/null || die "$tool 이 없습니다 (conda 환경에 함께 설치됩니다)." "conda env update -f environment.yml"; done
ok "ffmpeg"
HAS_KEY=0
if [ -n "${OPENAI_API_KEY:-}" ] || grep -q '^OPENAI_API_KEY=..' .env 2>/dev/null; then
  HAS_KEY=1; ok "API 키 (값은 보이지 않음)"
else
  warn "API 키가 없어 MOCK 모드로 켭니다: 예제 영상과 예시 질문만 됩니다 (저장해 둔 예시 응답)"
  hint "실제 모델: cp .env.example .env 후 OPENAI_API_KEY를 채우고 다시 켜기"
fi
MEM=$(ls -d data/memories/*/ 2>/dev/null | while read -r d; do [ -f "$d/memory.json" ] && echo x; done | wc -l | tr -d ' ')
if [ "$MEM" -gt 0 ]; then ok "기억 ${MEM}개 (data/memories)"
else warn "기억이 없습니다. 데모 화면 EXPERT 탭 CAPTURE 칸의 '예제 클립 넣기'로 시작해 보세요"; fi
if [ "$GLASSES" != none ]; then
  [ "$OS" = Darwin ] || die "안경 연결 스크립트(scripts/rokid.sh)는 macOS 전용입니다." \
    "안경 없이: scripts/start.sh --no-glasses (데모 화면의 안경 시뮬레이터가 대신합니다)" \
    "실물 안경을 손으로 연결하려면: docs/GLASSES_APP.md 의 \"macOS가 아닐 때: 손으로 연결\""
  command -v scrcpy >/dev/null || die "scrcpy가 없습니다 (안경 화면 미러)." "$(install_hint scrcpy)" "또는 안경 없이: scripts/start.sh --no-glasses"
  ok "scrcpy"
fi

# ── 2. VGM 서버 ──────────────────────────────────────────────────────────
step 2 "VGM 서버"
STARTED=0
if up "$SERVER/api/health"; then
  ok "이미 켜져 있습니다"
  up "$SERVER/glasses" || warn "켜져 있는 서버가 옛 코드입니다 → scripts/start.sh stop 후 다시 실행하세요"
  # .env는 서버가 켜질 때 한 번 읽는다. 키를 넣기 전에 켠 서버는 MOCK 그대로다
  if [ $HAS_KEY = 1 ] && curl -s -m 2 "$SERVER/api/health" | grep -q '"mode":"mock"'; then
    warn "켜져 있는 서버는 키 없이(MOCK) 켠 것입니다. .env의 키는 서버를 다시 켜야 읽습니다"
    hint "그 서버를 켠 터미널에서 Ctrl+C 후 다시 켜기 (또는 scripts/start.sh stop)"
  fi
else
  if [ -n "$(port_pids 8000)" ]; then
    die "8000번 포트를 다른 프로그램이 쓰고 있습니다 (프로세스 $(port_pids 8000 | tr '\n' ' '))." "확인한 뒤 끄세요"
  fi
  nohup vgm serve --host :: --port 8000 > "$STATE/server.log" 2>&1 &
  for _ in $(seq 1 30); do up "$SERVER/api/health" && break; sleep 1; done
  up "$SERVER/api/health" || die "서버가 켜지지 않습니다." "기록: $STATE/server.log"
  STARTED=1; ok "켰습니다 (기록: $STATE/server.log)"
fi

# ── 3. 안경 ────────────────────────────────────────────────────────────
if [ "$GLASSES" = none ]; then
  step 3 "안경"; warn "안경 없이 진행합니다 (데모 화면의 안경 칸이 시뮬레이터로 대신합니다)"
else
  step 3 "안경 연결"
  if [ "$GLASSES" = wifi ]; then scripts/rokid.sh; else scripts/rokid.sh --hot; fi \
    || die "안경을 연결하지 못했습니다 (위의 ✗ 참고)." "고친 뒤 다시 실행하거나, 안경 없이: scripts/start.sh --no-glasses"
fi

# ── 4. 데모 화면 ─────────────────────────────────────────────────────────
step 4 "데모 화면 창"
open_page "$SERVER/?glasses=$([ "$GLASSES" = none ] && echo sim || echo real)"

printf '\n  데모 %s/ · 허브 %s/hub · 실험 %s/study · 개발자 %s/dev · 안경 시뮬레이터 %s/glasses\n' "$SERVER" "$SERVER" "$SERVER" "$SERVER" "$SERVER"
if [ $BACKGROUND = 1 ] || [ $STARTED = 0 ]; then
  [ $STARTED = 0 ] && warn "서버는 이미 켜져 있던 것을 씁니다. 끄기는 그 서버를 켠 터미널에서 Ctrl+C (또는 scripts/start.sh stop)"
  printf '\n\033[32m준비 끝.\033[0m 상태: scripts/start.sh status · 끄기: scripts/start.sh stop\n\n'
  exit 0
fi

# ── 켜 두기: 이 터미널에 붙어 서버 기록을 보여 주고, Ctrl+C(터미널 닫기)면 모두 끈다 ──
printf '\n\033[32m준비 끝. 켜져 있습니다.\033[0m 끄려면 \033[1mCtrl+C\033[0m (이 터미널을 닫아도 꺼집니다)\n\n'
shutdown() {
  trap - INT TERM HUP
  printf '\n끄는 중…\n'
  kill $(jobs -p) 2>/dev/null
  "$0" stop >/dev/null
  ok "모두 껐습니다 (다시 켜기: scripts/start.sh$( [ "$GLASSES" = none ] && echo ' --no-glasses'; [ "$GLASSES" = wifi ] && echo ' --wifi'))"
  exit 0
}
trap shutdown INT TERM HUP
# 화면이 2초마다 묻는 상태 확인(GET)은 빼고, 올리기·기억 만들기·질문(POST·DELETE)과 경고·오류만
tail -n 0 -F "$STATE/server.log" 2>/dev/null | grep --line-buffered -v '"GET ' &
while up "$SERVER/api/health"; do sleep 2; done
kill $(jobs -p) 2>/dev/null
fail "서버가 꺼졌습니다. 기록: $STATE/server.log"
exit 1
