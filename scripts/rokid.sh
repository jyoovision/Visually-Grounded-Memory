#!/usr/bin/env bash
# Rokid 안경을 같은 Wi-Fi(핫스팟 포함)로 맥에 무선 연결한다. 상태를 단계마다 알려 준다.
# macOS 전용이다 (맥 네트워크 명령, 아이폰 핫스팟, macOS 로컬 네트워크 권한에 맞춰져 있다).
# 다른 OS에서는 docs/GLASSES_APP.md 의 "macOS가 아닐 때: 손으로 연결"을 따른다.
#
#   scripts/rokid.sh            연결 (안경 찾기 → adb → 앱 서버 주소 → 화면 미러)
#   scripts/rokid.sh status     지금 상태만 보기
#   scripts/rokid.sh stop       미러·중계 끄기
#   scripts/rokid.sh --hot      안경을 아이폰 핫스팟에 붙인 뒤 연결 (핫스팟 이름·비밀번호는 ~/.cache/vgm-rokid/hotspot.conf)
#   scripts/rokid.sh wifi 이름  (USB 연결 필요) 안경을 그 Wi-Fi에 붙이기. 비밀번호는 입력받고 저장하지 않는다
#
# 왜 중계(relay)가 필요한가: macOS가 adb 프로그램의 "로컬 네트워크" 접근을 막아서
# adb가 안경에 직접 못 붙는다 ("No route to host"). 파이썬은 허용돼 있어서,
# 127.0.0.1:5556 → 안경:5555 로 이어 주는 작은 중계를 파이썬으로 띄우고 adb는 127.0.0.1:5556에 붙는다.

set -u
ADB="${ADB:-$(command -v adb || echo /opt/homebrew/share/android-commandlinetools/platform-tools/adb)}"
PORT_LOCAL=5556
DEV="127.0.0.1:$PORT_LOCAL"
SERVER_PORT=8000
STATE="$HOME/.cache/vgm-rokid"
mkdir -p "$STATE"
# 안경을 찾고 중계하는 파이썬은 macOS 시스템 파이썬을 쓴다. "로컬 네트워크" 허용이 그것에만 있어서,
# conda 파이썬(예: 허브에서 서버가 이 스크립트를 돌릴 때)으로는 "No route to host"가 난다
PY=/usr/bin/python3; [ -x "$PY" ] || PY=python3

ok()   { printf '  \033[32m✓\033[0m %s\n' "$*"; }
warn() { printf '  \033[33m!\033[0m %s\n' "$*"; }
fail() { printf '  \033[31m✗\033[0m %s\n' "$*"; }
step() { printf '\n\033[1m[%s] %s\033[0m\n' "$1" "$2"; }
hint() { printf '    → %s\n' "$*"; }
die()  { fail "$1"; shift; for h in "$@"; do hint "$h"; done; echo; exit 1; }

[ "$(uname -s)" = Darwin ] || die "scripts/rokid.sh 는 macOS 전용입니다." \
  "다른 OS에서는 손으로 연결하세요: docs/GLASSES_APP.md 의 \"macOS가 아닐 때: 손으로 연결\"" \
  "안경 없이 쓰려면: scripts/start.sh --no-glasses"
[ -x "$ADB" ] || die "adb를 찾지 못했습니다." "brew install --cask android-platform-tools"

# ── 중계 프로그램 (파이썬) ────────────────────────────────────────────────
cat > "$STATE/relay.py" <<'PY'
import socket, sys, threading
target, local = sys.argv[1], int(sys.argv[2])
def pipe(a, b):
    try:
        while data := a.recv(65536):
            b.sendall(data)
    except OSError:
        pass
    finally:
        for s in (a, b):
            try: s.shutdown(socket.SHUT_RDWR)
            except OSError: pass
srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
srv.bind(("127.0.0.1", local)); srv.listen()
print(f"relay 127.0.0.1:{local} -> [{target}]:5555", flush=True)
while True:
    c, _ = srv.accept()
    try:
        r = socket.create_connection((target, 5555), 5); r.settimeout(None)
        for s in (c, r):
            s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            s.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
    except OSError as e:
        print("connect failed:", e, flush=True); c.close(); continue
    for x, y in ((c, r), (r, c)):
        threading.Thread(target=pipe, args=(x, y), daemon=True).start()
PY

# 후보 주소들 중 5555(adb)가 열린 곳을 찾는다. 파이썬으로 동시에 두드린다.
cat > "$STATE/scan.py" <<'PY'
import socket, sys, concurrent.futures as cf
def probe(a):
    try:
        socket.create_connection((a, 5555), 1.5).close(); return a
    except OSError:
        return None
cands = list(dict.fromkeys(x for x in sys.argv[1:] if x))
with cf.ThreadPoolExecutor(32) as ex:
    for a in ex.map(probe, cands):
        if a: print(a)
PY

usb_serial() { "$ADB" devices | awk 'NR>1 && $2=="device" && $1 !~ /:/ && $1 !~ /^emulator/ {print $1; exit}'; }
wifi_ok()    { "$ADB" -s "$DEV" shell echo ok 2>/dev/null | grep -q ok; }

mac_ipv4() { ipconfig getifaddr en0 2>/dev/null | grep -v '^192\.0\.0\.' ; }  # 192.0.0.x 는 IPv6 전용망의 가짜 주소
mac_ipv6() { ifconfig en0 | awk '/inet6 2|inet6 3/ && /secured/ && !/temporary/ {print $2; exit}'; }

stop_all() {
  pkill -f "$STATE/relay.py" 2>/dev/null
  lsof -ti "tcp:$PORT_LOCAL" -sTCP:LISTEN 2>/dev/null | xargs kill 2>/dev/null  # 예전에 띄운 다른 중계
  pkill -f "scrcpy -s $DEV" 2>/dev/null
  "$ADB" disconnect "$DEV" >/dev/null 2>&1
}

show_status() {
  step "상태" ""
  if v4=$(mac_ipv4) && [ -n "$v4" ]; then ok "맥 Wi-Fi IPv4: $v4"; else warn "맥에 IPv4 없음 (핫스팟은 IPv6만 주는 경우가 많습니다)"; fi
  v6=$(mac_ipv6); [ -n "$v6" ] && ok "맥 Wi-Fi IPv6: $v6"
  [ -f "$STATE/last_ip" ] && ok "마지막 안경 주소: $(cat "$STATE/last_ip")"
  if pgrep -f "$STATE/relay.py" >/dev/null; then ok "중계 실행 중"; else warn "중계 꺼짐"; fi
  if wifi_ok; then ok "안경 무선 adb 연결됨 ($DEV)"; else warn "안경 무선 adb 연결 안 됨"; fi
  s=$(usb_serial); [ -n "$s" ] && ok "USB로 안경 보임 ($s)"
  if curl -s -m 2 "http://127.0.0.1:$SERVER_PORT/api/health" | grep -q '"ok":true'; then ok "VGM 서버 켜짐 (:$SERVER_PORT)"; else warn "VGM 서버 꺼짐"; fi
  if pgrep -f "scrcpy -s $DEV" >/dev/null; then ok "화면 미러 켜짐"; else warn "화면 미러 꺼짐"; fi
  echo
}

# 안경을 Wi-Fi 하나에 붙인다. $1=adb 기기, $2=이름, $3=비밀번호. 붙으면 0
join_wifi() {
  "$ADB" -s "$1" shell svc wifi enable 2>/dev/null
  "$ADB" -s "$1" shell cmd wifi connect-network "'$2'" wpa2 "'$3'" >/dev/null 2>&1
  for _ in $(seq 1 20); do
    sleep 1; "$ADB" -s "$1" shell cmd wifi status 2>/dev/null | grep -q "connected to \"$2\"" && return 0
  done
  return 1
}
glasses_ssid() { "$ADB" -s "$1" shell cmd wifi status 2>/dev/null | sed -n 's/.*connected to "\(.*\)".*/\1/p' | head -1; }

case "${1:-connect}" in
  status) show_status; exit 0 ;;
  stop)   stop_all; echo "미러·중계를 껐습니다."; exit 0 ;;
  wifi)
    [ -n "${2:-}" ] || die "Wi-Fi 이름을 주세요." "예: scripts/rokid.sh wifi \"내 아이폰\""
    S=$(usb_serial); [ -n "$S" ] || die "USB로 안경이 안 보입니다." "케이블을 다시 꽂고, 안경에서 USB 디버깅 허용을 눌러 주세요."
    printf '  "%s" 비밀번호: ' "$2"; read -rs PW; echo
    join_wifi "$S" "$2" "$PW" || { unset PW; die "20초 안에 붙지 않았습니다." "이름/비밀번호 확인, 핫스팟이면 아이폰의 '개인용 핫스팟' 화면을 켜 둔 채로 다시."; }
    unset PW; ok "안경이 \"$2\"에 붙었습니다. 이제 scripts/rokid.sh 를 실행하세요."; exit 0
    ;;
  --hot|hot)
    CONF="$STATE/hotspot.conf"
    [ -f "$CONF" ] || die "핫스팟 정보가 없습니다 ($CONF)." "두 줄로 만들어 주세요:  HOT_SSID=\"이름\"  /  HOT_PASS=\"비밀번호\""
    . "$CONF"
    step 0 "안경을 핫스팟 \"$HOT_SSID\"에 붙이기"
    S=$(usb_serial); [ -z "$S" ] && wifi_ok && S="$DEV"   # USB가 없으면 지금 무선 연결로
    if [ -z "$S" ]; then
      warn "USB도 무선 연결도 없어서 안경 Wi-Fi를 바꿀 수 없습니다. 이미 핫스팟에 붙어 있다고 보고 찾아봅니다"
    elif [ "$(glasses_ssid "$S")" = "$HOT_SSID" ]; then
      ok "이미 핫스팟에 붙어 있습니다"
    else
      ok "지금 안경 Wi-Fi: $(glasses_ssid "$S" || true) → 핫스팟으로 바꿉니다"
      if [ "$S" = "$DEV" ]; then
        # 무선으로 바꾸면 이 연결이 끊긴다. 명령만 보내 두고, 아래에서 핫스팟 쪽에서 다시 찾는다
        "$ADB" -s "$S" shell "svc wifi enable; cmd wifi connect-network '$HOT_SSID' wpa2 '$HOT_PASS'" >/dev/null 2>&1
        stop_all; rm -f "$STATE/last_ip"; sleep 12
        ok "바꾸라고 보냈습니다 (무선이라 결과는 아래 '안경 찾기'에서 확인)"
      else
        join_wifi "$S" "$HOT_SSID" "$HOT_PASS" || die "20초 안에 핫스팟에 붙지 않았습니다." \
          "아이폰: 설정 → 개인용 핫스팟 → '다른 사람의 연결 허용'과 '호환성 최대화'를 켜고, 그 화면을 열어 둔 채 다시." \
          "이름/비밀번호가 바뀌었으면 $CONF 를 고치세요."
        stop_all; sleep 3
        ok "안경이 핫스팟에 붙었습니다"
      fi
    fi
    case "$(mac_ipv4)" in ""|172.20.10.*) ;; *) false ;; esac || warn "맥에 IPv4 주소가 있어 핫스팟이 아닌 Wi-Fi일 수 있습니다. 맥도 \"$HOT_SSID\"에 붙여 주세요"
    ;;
  connect) ;;
  *) sed -n 2,9p "$0"; exit 1 ;;
esac

# ── 1. 맥 네트워크 ───────────────────────────────────────────────────────
step 1 "맥 네트워크"
V4=$(mac_ipv4); V6=$(mac_ipv6)
[ -n "$V4$V6" ] || die "맥이 Wi-Fi에 연결돼 있지 않습니다." "메뉴 막대 Wi-Fi에서 핫스팟(또는 연구실 Wi-Fi)을 고르세요."
[ -n "$V4" ] && ok "IPv4 $V4"
[ -n "$V6" ] && ok "IPv6 $V6"

# ── 2. 안경 찾기 ─────────────────────────────────────────────────────────
step 2 "안경 찾기"
GIP=""
if wifi_ok; then
  GIP=$(cat "$STATE/last_ip" 2>/dev/null); ok "이미 연결돼 있습니다 ($GIP)"
else
  stop_all
  S=$(usb_serial)
  if [ -n "$S" ]; then
    ok "USB로 안경 발견 ($S) → 무선 주소를 USB로 읽습니다"
    W=$("$ADB" -s "$S" shell cmd wifi status 2>/dev/null)
    if echo "$W" | grep -q "Wifi is disabled"; then
      warn "안경 Wi-Fi가 꺼져 있어 켭니다"; "$ADB" -s "$S" shell svc wifi enable; sleep 6
      W=$("$ADB" -s "$S" shell cmd wifi status 2>/dev/null)
    fi
    SSID=$(echo "$W" | sed -n 's/.*connected to "\(.*\)".*/\1/p' | head -1)
    [ -n "$SSID" ] || die "안경이 어떤 Wi-Fi에도 붙어 있지 않습니다." \
      "아이폰 '개인용 핫스팟' 설정 화면을 열어 두면 자동으로 붙는 경우가 많습니다. 10초 뒤 다시 실행하세요." \
      "처음 쓰는 Wi-Fi면: scripts/rokid.sh wifi \"Wi-Fi 이름\""
    ok "안경 Wi-Fi: $SSID"
    for _ in $(seq 1 10); do   # 막 붙었으면 주소 받는 데 몇 초 걸린다
      G4=$("$ADB" -s "$S" shell ip -4 addr show wlan0 2>/dev/null | awk '/inet /{print $2}' | cut -d/ -f1 | head -1)
      G6=$("$ADB" -s "$S" shell ip -6 addr show wlan0 2>/dev/null | awk '/global/ && !/deprecated/ {print $2}' | cut -d/ -f1 | head -1)
      [ -n "$G4$G6" ] && break; sleep 1
    done
    "$ADB" -s "$S" tcpip 5555 >/dev/null 2>&1
    for _ in $(seq 1 6); do   # 안경의 무선 adb가 다시 켜지는 데 3~10초 걸린다
      sleep 2; GIP=$("$PY" "$STATE/scan.py" $G4 $G6 | head -1); [ -n "$GIP" ] && break
    done
    if [ -z "$GIP" ]; then
      fail "맥과 안경이 서로 다른 Wi-Fi에 있습니다."
      hint "안경: $SSID (${G4:-IPv4 없음}${G6:+, IPv6 있음})"
      hint "맥:   ${V4:-IPv4 없음}${V6:+, IPv6 있음}$([ -z "$V4" ] && echo '  ← 아이폰 핫스팟으로 보입니다')"
      echo "    안경에 저장된 Wi-Fi:"
      "$ADB" -s "$S" shell cmd wifi list-networks 2>/dev/null | awk 'NR>1 {$1=""; sub(/^ /,""); print $1}' | sort -u | sed 's/^/      · /'
      hint "둘 중 하나를 맞추세요:"
      hint "  맥을 $SSID 에 붙이고 다시 실행, 또는"
      hint "  안경을 맥과 같은 Wi-Fi로: scripts/rokid.sh wifi \"Wi-Fi 이름\"  (USB 꽂은 채로)"
      echo; exit 1
    fi
  else
    warn "USB 없음 → 같은 Wi-Fi에서 무선으로 찾습니다"
    ping6 -c 2 -i 0.3 ff02::1%en0 >/dev/null 2>&1   # 이웃에게 한 번 외쳐서 주소 목록을 채운다
    CANDS="$(cat "$STATE/last_ip" 2>/dev/null) \
      $(ndp -an 2>/dev/null | awk '$3=="en0" || $2 ~ /en0/ {print $1}' | grep -v '^fe80' ) \
      $(arp -an -i en0 2>/dev/null | sed -n 's/.*(\(.*\)).*/\1/p')"
    GIP=$("$PY" "$STATE/scan.py" $CANDS | grep -v -e "^$V4$" -e "^$V6$" | head -1)
    [ -n "$GIP" ] || die "같은 Wi-Fi에서 안경을 찾지 못했습니다." \
      "안경이 켜져 있고 화면이 깨어 있는지 확인하세요." \
      "안경을 재부팅했다면 무선 adb가 꺼집니다 → USB를 한 번 꽂고 다시 실행하세요." \
      "안경이 다른 Wi-Fi에 붙어 있을 수 있습니다 → USB를 꽂고 실행하면 어디 붙었는지 알려 줍니다."
  fi
  ok "안경 주소 $GIP"
  echo "$GIP" > "$STATE/last_ip"

  # ── 3. 무선 adb ──
  step 3 "무선 adb 연결"
  nohup "$PY" "$STATE/relay.py" "$GIP" "$PORT_LOCAL" > "$STATE/relay.log" 2>&1 &
  sleep 1
  "$ADB" connect "$DEV" >/dev/null 2>&1
  for _ in 1 2 3 4 5; do wifi_ok && break; sleep 1; "$ADB" reconnect offline >/dev/null 2>&1; done
  wifi_ok || die "adb가 붙지 않습니다 (offline)." "안경 화면에 'USB 디버깅 허용' 창이 떴으면 허용을 누르고 다시 실행하세요." "중계 기록: $STATE/relay.log"
fi
ok "무선 adb 연결됨 ($DEV)"

# ── 4. 서버 ──────────────────────────────────────────────────────────────
step 4 "VGM 서버"
curl -s -m 2 "http://127.0.0.1:$SERVER_PORT/api/health" | grep -q '"ok":true' || die "맥에서 VGM 서버가 꺼져 있습니다." \
  "다른 터미널에서: conda activate vgm && vgm serve --host :: --port $SERVER_PORT"
lsof -nP -iTCP:$SERVER_PORT -sTCP:LISTEN | grep -q -e '\*:' -e '\[::\]' || warn "서버가 127.0.0.1에서만 듣고 있으면 안경이 못 닿습니다 → --host :: 로 켜세요"
case "$GIP" in
  *:*) URL="http://[$V6]:$SERVER_PORT" ;;   # 안경이 IPv6로 보이면 맥도 IPv6 주소로
  *)   URL="http://$V4:$SERVER_PORT" ;;
esac
ok "서버 켜짐, 안경에 알려 줄 주소: $URL"

# ── 5. 앱 ────────────────────────────────────────────────────────────────
step 5 "안경 앱"
"$ADB" -s "$DEV" shell input keyevent KEYCODE_WAKEUP
"$ADB" -s "$DEV" logcat -c 2>/dev/null
"$ADB" -s "$DEV" shell am start -S -n com.vgm.glasses/.MainActivity --es server "$URL" >/dev/null 2>&1 \
  || die "앱을 켜지 못했습니다." "앱이 설치돼 있는지: cd glasses && ./gradlew installDebug"
R=""
for _ in $(seq 1 10); do
  sleep 1
  L=$("$ADB" -s "$DEV" logcat -d -s VGM 2>/dev/null)
  echo "$L" | grep -q "api/health → 200" && { R=ok; break; }
  echo "$L" | grep -qiE "failed to connect|timeout|unreachable|refused" && { R=bad; break; }
done
case "$R" in
  ok)  ok "앱이 서버에 닿았습니다" ;;
  bad) warn "앱이 서버에 못 닿습니다 ($URL)"; hint "맥 방화벽(시스템 설정 → 네트워크 → 방화벽)이 python 들어오는 연결을 막는지 확인" ;;
  *)   warn "10초 안에 서버 확인 기록이 없습니다. 안경 화면 위 막대가 READY인지 보세요" ;;
esac

# ── 6. 화면 미러 ─────────────────────────────────────────────────────────
step 6 "화면 미러"
if ! command -v scrcpy >/dev/null; then
  warn "scrcpy가 없어 미러는 건너뜁니다 (brew install scrcpy)"
elif pgrep -f "scrcpy -s $DEV" >/dev/null; then
  ok "이미 켜져 있습니다"
else
  ADB="$ADB" nohup scrcpy -s "$DEV" --force-adb-forward --window-title "Rokid" > "$STATE/scrcpy.log" 2>&1 &
  # scrcpy는 기록 파일에 늦게 써서, 창이 떴는지로 확인한다
  win() { osascript -e 'tell application "System Events" to get name of every window of (every process whose name is "scrcpy")' 2>/dev/null | grep -q Rokid; }
  for _ in $(seq 1 10); do sleep 1; win && break; pgrep -f "scrcpy -s $DEV" >/dev/null || break; done
  if win; then ok "미러 창을 띄웠습니다 (창이 까맣게 나오면 안경 터치패드를 한 번 건드리세요)"
  elif pgrep -f "scrcpy -s $DEV" >/dev/null; then ok "미러 켜짐 (창이 안 보이면 Dock에서 scrcpy를 누르세요)"
  else warn "미러가 꺼졌습니다. 기록: $STATE/scrcpy.log"; fi
fi

printf '\n\033[32m완료.\033[0m 상태 보기: scripts/rokid.sh status · 끄기: scripts/rokid.sh stop\n\n'
