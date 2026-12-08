#!/usr/bin/env bash
# 실험 3문제의 촬영 대본 (0 상황 첫마디 → ① → ②) 그림 (docs/demo_cnc/scene*.png 와 같은 꼴). 모의 CNC(src/vgm/web/cnc.html)를 헤드리스 Chrome으로 찍는다.
#   docs/study_tasks/make.sh   → docs/study_tasks/<문제>/scene0.png (전체) scene1.png scene2.png (지시마다)
set -eu
cd "$(dirname "$0")"
C="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
TMP=$(mktemp -d); trap 'rm -rf "$TMP"' EXIT
sed 's#</body>#<script src="story.js"></script></body>#' ../../src/vgm/web/cnc.html > "$TMP/cnc.html"; cp story.js "$TMP/"
python3 - "$TMP" <<'PY' | while IFS=$'\t' read -r out query; do
import json, sys, urllib.parse
PRE = {'check': '자, 이제 가공 돌릴 거예요. 돌리기 전에 두 가지만 해 둘게요.', 'tool': '다음 공구로 바꿀 거라 두 가지만 준비해 둘게요.', 'dry': '새 프로그램이라 깎기 전에 빈 걸로 한 번 돌려 볼 거예요. 두 가지만 할게요.'}
S = {
 "check": [
  ("\"저기 [오른쪽 위 거], [그거] 닫아서 문부터 잠그고, [쿨런트]는 [오토]로 걸어 두세요.\"", "문제 1 · 시작 전 점검 — 상황을 한마디 하고, 패널을 보며 두 지시를 이어서 말합니다", 9, [],
   [("DCL", "그거 = AUTO DOOR CLOSE"), ("CA", "쿨런트 오토 = COOLANT AUTO")]),
  ("① \"저기 [오른쪽 위 거], [그거] 닫아서 문부터 잠그고,\"", "AUTO DOOR → CLOSE (2초 뒤 문이 닫힘 · 화면 MACHINE STATE의 DOOR = CLOSED)", 3, [],
   [("DCL", "오른쪽 위 거 = CLOSE")]),
  ("② \"[쿨런트]는 [오토]로 걸어 두세요.\"", "COOLANT → AUTO (화면 MACHINE STATE의 COOLANT = AUTO)", 3, ["DCL"],
   [("CA", "쿨런트 오토 = AUTO")]),
 ],
 "tool": [
  ("\"[스핀들] 먼저 세우고, 그다음 [저 아래] [매거진] [그거] 한 칸만 돌려 놔요.\"", "문제 2 · 공구 교체 준비 — 상황을 한마디 하고 두 지시 (스핀들이 1200rpm으로 도는 상태에서 시작)", 9, [],
   [("SSTP", "스핀들 세우기 = SPINDLE STOP"), ("MGCW", "매거진 그거 = MAG CW")]),
  ("① \"[스핀들] 먼저 세우고,\"", "SPINDLE → STOP (스핀들 회전이 멈춤 · 돌고 있으면 매거진이 돌지 않음)", 2, [],
   [("SSTP", "스핀들 세우기 = STOP")]),
  ("② \"그다음 [저 아래] [매거진] [그거] 한 칸만 돌려 놔요.\"", "ATC / MAG → MAG CW 한 번 (화면 TOOL의 MAG 02/24)", 4, ["SSTP"],
   [("MGCW", "저 아래 그거 = MAG CW")]),
 ],
 "dry": [
  ("\"[드라이런] 걸고, [그 옆에] [옵스탑]도 같이 켜 둬요.\"", "문제 3 · 시험 운전 준비 — 상황을 한마디 하고, 패널을 보며 두 지시를 이어서 말합니다", 7, [],
   [("DRN", "드라이런 = DRY RUN"), ("OPT", "그 옆 옵스탑 = OPT STOP")]),
  ("① \"[드라이런] 걸고,\"", "FUNCTION → DRY RUN (버튼 LED 켜짐)", 2, [],
   [("DRN", "드라이런 = DRY RUN")]),
  ("② \"[그 옆에] [옵스탑]도 같이 켜 둬요.\"", "FUNCTION → OPT STOP (DRY RUN 바로 왼쪽 · 버튼 LED 켜짐)", 3, ["DRN"],
   [("OPT", "그 옆 옵스탑 = OPT STOP")]),
 ],
}
# 발표 예시 (실험 문제 아님): "이거 MDI로 돌리고, 여기 오버라이드 낮춘 다음에 저거 눌러." 깨끗한 시작 상태인 finish 대본 위에 그린다
S["mdi"] = [
  ("\"[이거] [MDI]로 돌리고, [여기] [오버라이드] 낮춘 [다음에] [저거] 눌러.\"", "발표 예시 · 지시어 3개(이거·여기·저거) · 전문 용어 2개(MDI·오버라이드) · 순서가 있는 3단계", 6, [],
   [("MDI", "이거 = MDI"), ("#kFeed", "여기 오버라이드 = FEED OVERRIDE"), ("CS", "저거 = CYCLE START")]),
  ("① \"[이거] [MDI]로 돌리고,\"", "MODE SELECT → MDI (손으로 입력한 프로그램을 바로 실행하는 모드)", 2, [],
   [("MDI", "이거 = MDI")]),
  ("② \"[여기] [오버라이드] 낮춘 [다음에]\"", "FEED OVERRIDE 손잡이를 왼쪽으로 · 오버라이드 3종(이송·스핀들·급속) 중 손끝이 가리킨 것", 3, ["MDI"],
   [("#kFeed", "여기 오버라이드 = FEED OVERRIDE")]),
  ("③ \"[저거] 눌러.\"", "왼쪽 아래 CYCLE START (실행 시작) · 오버라이드를 낮춘 다음에", 1, ["MDI"],
   [("CS", "저거 = CYCLE START")]),
]
SCENARIO = {"mdi": "finish"}
for task, scenes in S.items():
    for i, (cap, sub, t, press, marks) in enumerate(scenes):
        spec = dict(pre=PRE.get(task) if i == 0 else None, cap=cap, sub=sub, time=t, press=press, marks=[dict(k=k, label=l, n=i if i > 0 else j + 1) for j, (k, l) in enumerate(marks)])
        print(f"{task}/scene{i}.png\tscenario={SCENARIO.get(task, task)}&spec={urllib.parse.quote(json.dumps(spec, ensure_ascii=False))}")
PY
  mkdir -p "$(dirname "$out")"
  "$C" --headless --disable-gpu --allow-file-access-from-files --hide-scrollbars --window-size=1740,1030 \
    --virtual-time-budget=5000 --screenshot="$out" "file://$TMP/cnc.html?$query" >/dev/null 2>&1
  echo "  $out"
done
