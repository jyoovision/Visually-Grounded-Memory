# 안경 앱 (Rokid Glasses용 안드로이드 앱)

`glasses/` 폴더의 안드로이드 앱입니다. 이 문서는 명령어와 문제 해결 모음이고, 앱이 어떻게 동작하는지 처음부터 설명한 글은 [GLASSES_BASICS.md](GLASSES_BASICS.md)에 있습니다.

안경 없이 같은 화면과 조작을 해 보려면 웹의 **안경 시뮬레이터**(`/glasses`)를 쓰면 됩니다. 메뉴, 화면, 조작(Enter 탭 · ←→ 쓸기 · Esc 뒤로)이 이 앱과 같습니다.

안경이 할 일은 세 가지입니다.

1. **장면 기록하기**: 숙련자의 설명을 영상과 음성으로 찍어 서버로 보낸다. 서버가 그것을 step 단위 memory로 만든다
2. **말로 묻기**: 혼자 작업하다 막히면 질문을 녹음해 서버로 보내고, 답(안내 문장과 근거 이미지)을 띄운다
3. **단계 넘기기**: 터치패드로 다음·이전 단계를 본다

똑똑한 일(받아 적기, 단계 정리, 대상 찾기, 질문 답하기)은 모두 서버(`vgm start`)가 합니다. 앱은 찍고, 보내고, 받은 것을 보여 주기만 합니다.

```
 안경 앱                                   서버 (vgm start)
 ┌──────────────┐  영상 (POST /api/clips)   ┌──────────────────────┐
 │ 장면 기록하기     │ ───────────────────────▶ │ 받아 적기 → 단계 → 대상 찾기 │
 │ (카메라·마이크)   │ ◀─────────────────────── │ (GET /api/clips/{id})  │
 │              │   진행 상황, 무엇을 기억했는지  │                      │
 │ 말로 묻기 (마이크) │  녹음 (POST /api/ask/voice)│                      │
 │              │ ───────────────────────▶ │ 받아 적기 → memory에서 답 │
 │ 단계별 안내 보기   │ ◀─────────────────────── │                      │
 └──────────────┘   답, 근거 이미지 (/files/)  └──────────────────────┘
```

## 1. 무엇이 어디에 있나

| 파일 (`glasses/app/src/main/`) | 하는 일 | 이럴 때 고친다 |
| --- | --- | --- |
| `java/.../MainActivity.kt` | **앱의 중심.** 지금 화면이 무엇인지 기억하고, 버튼에 따라 다음 화면으로 바꾼다. 메뉴, 묻기, 장면 기록, 실험, 조작 익히기 | 버튼 동작, 화면 순서, 메뉴를 바꿀 때 |
| `java/.../Server.kt` | 서버와 통신 (영상 올리기, 상태 묻기, 음성·글 질문, 실험 세션, 이미지 받기) | 새 API를 쓸 때 |
| `java/.../Recorders.kt` | 영상+음성 녹화 (`VideoRecorder`, Camera2 + MediaRecorder), 질문 녹음 (`VoiceRecorder`) | 화질, 녹음 형식을 바꿀 때 |
| `java/.../Guide.kt` | 서버 응답(JSON)을 단계 카드(`Card`)와 응답(`Reply`)으로 바꾼다 | 카드에 보여 줄 내용을 바꿀 때 |
| `java/.../Hud.kt` | 화면 그리기 (위 막대 · 줄들 · 근거 장면 · 조작 안내). 웹 시뮬레이터와 같은 모양 | 글자 크기, 색, 이미지 배치 |
| `java/.../Settings.kt` | 설정: 서버 주소, 안내 방식(데모 · 실험 B · 실험 C) | 설정 항목을 늘릴 때 |
| `res/layout/activity_main.xml` | 화면 배치 | 배치를 바꿀 때 |
| `res/values/colors.xml` | 화면 색 (초록 HUD) | 색을 바꿀 때 |
| `AndroidManifest.xml` | 권한 (인터넷, 카메라, 마이크), 앱 이름 | 권한을 더할 때 |
| `glasses/app/build.gradle.kts` | 빌드 설정, 쓰는 라이브러리 | 라이브러리를 더할 때 |

**화면 흐름** (`MainActivity.kt`의 `Screen`)

```
첫 화면 ─ 질문하기 (데모) ──────────┐
       ├ 실험하기 (조건 B·C는 서버) ─┴ 대기 → 듣는 중 → 찾는 중 → 단계 목록 → 단계
       │   └ 세션 없음: 실험 준비 중                      └→ 답 / 못 찾음
       ├ 조작 익히기: 탭 → 쓸기 → 반대로 쓸기 → 말로 묻기 → 두 번 탭
       └ 장면 기록하기 → 녹화 → 보내는 중 → 기억하는 중 → 기억했어요
```

질문하기(데모)와 실험하기는 같은 화면을 쓰고 두 가지만 다릅니다. 데모에서는 단계에서 탭이 다시 말하기("다음", "했어"라고 하면 다음 단계로)이고, 실험에서는 탭이 완료입니다. 실험 C(이미지 필요할 때)는 첫 탭이 "이미지 보기"입니다.

**버튼** (Rokid Glasses 터치패드 → 안드로이드 키)

| 안경 동작 | 안드로이드 키 | 키보드 (미러 창 · 시뮬레이터) | 앱에서 |
| --- | --- | --- | --- |
| 탭 | `ENTER` | Enter | 고르기, 녹화·녹음 시작/끝, (실험 C) 이미지 보기, 완료 |
| 앞으로 쓸기 | `DPAD_RIGHT` + `DPAD_DOWN` (한 번에 둘 다 온다, 앱은 한 번으로 침) | → 또는 ↓ | 다음 항목, 다음 단계 |
| 뒤로 쓸기 | `DPAD_UP`/`LEFT`로 예상 (실기기 확인 전) | ← 또는 ↑ | 이전 항목, 이전 단계 |
| 두 번 탭 | `BACK` | Esc | 한 칸 뒤로. 첫 화면에서는 앱 끄기 |

실제 안경에서 확인한 것: 탭은 `ENTER`, 앞으로 쓸기는 `NOTIFICATION`, `DPAD_RIGHT`, `DPAD_DOWN`이 연달아 옵니다 (`NOTIFICATION`은 터치패드를 건드릴 때마다 오며 앱이 무시합니다). 두 번 탭은 `BACK`입니다. 뒤로 쓸기는 아직 확인하지 않았습니다. 앱은 모든 키를 로그에 남깁니다.

## 2. 한 번만 하는 설치

앱을 빌드하고 안경에 올리려면 **Java 17 이상**과 **Android SDK**(platform-tools, platforms, build-tools)가 필요합니다. 에뮬레이터는 필요 없습니다.

**macOS** (Homebrew)

```bash
brew install --cask android-commandlinetools            # SDK 명령줄 도구 (sdkmanager)
export ANDROID_HOME=/opt/homebrew/share/android-commandlinetools
export JAVA_HOME=$(/usr/libexec/java_home)               # Java 17 이상
yes | sdkmanager --licenses
sdkmanager "platform-tools" "platforms;android-34" "build-tools;34.0.0"
```

**Linux** (Ubuntu 예시)

```bash
sudo apt install openjdk-17-jdk unzip
# https://developer.android.com/studio#command-line-tools-only 에서 명령줄 도구를 받아 ~/android-sdk/cmdline-tools/latest/ 에 푼다
export ANDROID_HOME=$HOME/android-sdk
export PATH="$ANDROID_HOME/cmdline-tools/latest/bin:$PATH"
yes | sdkmanager --licenses
sdkmanager "platform-tools" "platforms;android-34" "build-tools;34.0.0"
```

**터미널 설정 (꼭 한 번).** `ANDROID_HOME`과 `adb`가 새 터미널에서도 잡히도록 셸 설정 파일(`~/.zshrc`, `~/.bashrc`)에 넣습니다. 이 문서의 명령어는 이 설정을 했다고 보고 씁니다.

```bash
export ANDROID_HOME=…                                     # 위에서 쓴 경로
export PATH="$ANDROID_HOME/platform-tools:$PATH"
```

확인: `adb version`

> **에뮬레이터 (선택):** 안경 화면을 맥에서 안드로이드 그대로 띄워 보고 싶을 때만 씁니다. `sdkmanager "emulator" "system-images;android-32;google_apis;arm64-v8a"`로 받고, 480×640 · 밀도 240 · 키보드 · 카메라 · 마이크를 켠 가상기기를 만듭니다. 용량이 5GB 넘게 들어서, 평소에는 웹 안경 시뮬레이터를 쓰는 것을 권합니다. 에뮬레이터 안에서 서버 주소는 `http://10.0.2.2:8000`입니다.

## 3. 매일 하는 순서

**① 서버 켜기** (저장소 폴더에서)
```bash
conda activate vgm
vgm start                        # 허브가 열린다. 안경 같은 다른 기기도 접속할 수 있게 모든 주소에서 받는다
```

**② 안경 연결**
- macOS: `vgm start --glasses` (서버부터 한 번에), 켜 둔 채로는 `vgm glasses` 또는 허브의 연결 버튼 (모두 `scripts/rokid.sh`). 안경 찾기 → 무선 adb → 앱에 서버 주소 → 화면 미러까지 합니다.
- 그 밖의 OS: [6장의 "macOS가 아닐 때: 손으로 연결"](#macos가-아닐-때-손으로-연결)

**③ 빌드하고 설치하고 실행하기** (`glasses/` 폴더에서)
```bash
cd glasses
./gradlew installDebug                                    # 빌드하고 연결된 안경에 설치
adb shell am start -n com.vgm.glasses/.MainActivity       # 실행
```

**코드를 고친 뒤**에는 ③만 다시 하면 됩니다. 앱이 첫 화면으로 돌아옵니다.

## 4. 조작하고 설정 바꾸기

**버튼 누르기**: 미러 창(scrcpy)을 클릭한 뒤 키보드(Enter, ←→, Esc)를 누르거나, 명령어로 보냅니다.
```bash
adb shell input keyevent KEYCODE_ENTER       # 탭
adb shell input keyevent KEYCODE_DPAD_DOWN   # 앞으로 쓸기
adb shell input keyevent KEYCODE_DPAD_UP     # 뒤로 쓸기
adb shell input keyevent KEYCODE_BACK        # 두 번 탭
```

**서버 주소 바꾸기**: 앱을 켤 때 넘깁니다. 한 번 넘긴 값은 앱을 꺼도 남습니다. macOS에서는 `scripts/rokid.sh`가 알아서 넘겨 줍니다.
```bash
adb shell am start -n com.vgm.glasses/.MainActivity --es server http://<서버 주소>:8000
```

앱 첫 화면 메뉴는 질문하기 · 실험하기 · 조작 익히기 · 장면 기록하기입니다. 조작 익히기는 탭 → 쓸기 → 반대로 쓸기 → 말로 묻기(연습, 보내지 않음) → 두 번 탭(뒤로)을 차례로 해 보게 합니다. 실험의 조건(B 이미지 동시, C 이미지 필요할 때)은 서버(`/api/study/active`)가 정하고, 열린 세션이 없으면 "실험 준비 중"에서 기다립니다.

**시험용 명령** (마이크·카메라 없이 흐름 확인)
```bash
# 그 화면으로 바로 가기: demo · study · tutorial · capture
adb shell am start -n com.vgm.glasses/.MainActivity --es open tutorial

# 글로 질문하기 (음성 대신)
adb shell am start -n com.vgm.glasses/.MainActivity --es ask "'어떻게 하면 돼?'"

# 영상 파일을 시연으로 보내기 (녹화 대신). 먼저 앱 폴더에 넣는다
adb push 영상.MOV /sdcard/Android/data/com.vgm.glasses/files/
adb shell am start -n com.vgm.glasses/.MainActivity --es upload 영상.MOV
```

## 5. 확인하고 디버깅하기

**앱 로그 보기 (가장 중요).** 앱의 모든 동작(버튼, 서버 요청, 오류)이 `VGM` 꼬리표로 찍힙니다.
```bash
adb logcat -s VGM          # 앱 로그만 계속 보기 (Ctrl+C로 멈춤)
adb logcat -c              # 지난 로그 지우기 (시험 전에 하면 보기 편함)
adb logcat -s VGM AndroidRuntime   # 앱이 꺼져 버렸을 때: 원인(예외)까지 같이 보기
```
로그 예시:
```
I VGM : 앱 시작: 서버 http://192.168.0.10:8000, 앱 폴더 /storage/emulated/0/Android/data/com.vgm.glasses/files
D VGM : 버튼: 탭 (Index)
I VGM : 영상 올리는 중: 6123 KB
D VGM : POST /api/clips → 202
I VGM : 클립 등록: glasses-20261122-163907-crop-204dee0c
I VGM : 질문: 어떻게 하면 돼? → procedure
```

**화면 캡처**
```bash
adb exec-out screencap -p > screen.png
```

**서버 쪽 확인**
- 서버를 켠 터미널: 요청마다 `POST /api/clips 202` 같은 줄이 찍힙니다.
- 브라우저 `http://127.0.0.1:8000/dev`: 안경이 보낸 영상의 memory가 단계별로 만들어지는 과정과 질문·응답을 봅니다.
- 직접 요청해 보기: `curl http://127.0.0.1:8000/api/health`

**자주 나는 문제**

| 화면이나 로그 | 원인 | 해결 |
| --- | --- | --- |
| 위 막대 오른쪽이 `OFFLINE` | 서버가 꺼졌거나 주소가 틀림 | 서버를 켰는지, `--es server` 주소 확인 |
| `응답을 받지 못했습니다.` | 같은 네트워크가 아니거나 서버가 그 컴퓨터 안에서만 열림 | `vgm start`로 켜기 (`vgm serve`면 `--host ::`), 안경과 서버를 같은 Wi-Fi(또는 휴대폰 핫스팟)에. 아니면 USB `adb reverse` |
| `기억하지 못했습니다.` | 서버에서 기억 만들기가 실패 | 아래 줄의 오류 확인, 서버 `/dev`에서 단계별 기록 확인 |
| `단계를 찾지 못했어요.` | 영상에 단계를 말한 소리가 없음 | 말로 단계를 설명하며 다시 찍기. `/dev`에서 받아 적은 글 확인 |
| `녹음이 너무 짧습니다.` · `마이크를 열 수 없습니다.` | 녹음이 비었거나 권한 없음 | 마이크 권한 (`pm grant … RECORD_AUDIO`) |
| 앱이 꺼짐 | 코드 예외 | `adb logcat -s VGM AndroidRuntime`에서 `FATAL EXCEPTION` 아래 줄 확인 |
| 빌드 실패 `e: ...kt:줄:칸` | 코틀린 코드 오류 | 그 파일의 그 줄을 고친다 |
| `adb: no devices` | 안경이 연결 안 됨 | `adb devices`로 확인. 개발자 모드와 adb 허용 필요 |

## 6. 실제 Rokid Glasses에 올리기

이 안경: 시리얼 `1901092546050247`, 안드로이드 12 (API 32), 화면 480×640 세로, 밀도 240, 컬러.

1. **개발자 모드**: Hi Rokid 휴대폰 앱의 개발자 설정에서 켭니다. 그 뒤 USB 케이블로 컴퓨터에 꽂으면 `adb devices`에 보입니다.
2. **설치와 권한**:
   ```bash
   cd glasses && ./gradlew installDebug
   adb shell pm grant com.vgm.glasses android.permission.CAMERA
   adb shell pm grant com.vgm.glasses android.permission.RECORD_AUDIO
   ```
3. **서버 연결**: macOS에서는 `scripts/rokid.sh`(핫스팟은 `--hot`)가 무선 연결부터 앱 서버 주소, 화면 미러까지 한 번에 합니다. 그 밖의 OS는 아래 "손으로 연결"을 따릅니다.
4. **확인**: 첫 화면 위 막대 오른쪽이 `ONLINE`. 버튼은 `adb logcat -s VGM`에서 `버튼: 탭 (...)`으로 확인합니다.
5. **화면이 꺼져 있으면**: 캡처가 검게 나옵니다. `adb shell input keyevent KEYCODE_WAKEUP`으로 깨웁니다. 앱이 켜져 있는 동안은 꺼지지 않습니다.

### macOS가 아닐 때: 손으로 연결

`scripts/rokid.sh`(`vgm start --glasses`, `vgm glasses`, 허브의 안경 연결 버튼)는 macOS 전용입니다 (맥 네트워크 명령, 아이폰 핫스팟, macOS 로컬 네트워크 권한에 맞춰져 있습니다). Linux 등에서는 아래처럼 손으로 연결합니다. 서버는 `vgm start`로 켜 둡니다.

**USB (권장, Wi-Fi 필요 없음)**: 케이블로 안경의 8000번을 서버 컴퓨터의 8000번에 잇습니다.
```bash
adb reverse tcp:8000 tcp:8000
adb shell am start -n com.vgm.glasses/.MainActivity --es server http://127.0.0.1:8000
```
케이블이 빠지거나 USB 연결이 다시 맺어지면 `adb reverse`가 풀립니다. 아래를 터미널 하나에 켜 두면 풀릴 때마다 다시 잇습니다 (Ctrl+C로 끔).
```bash
while true; do adb wait-for-device; adb reverse --list | grep -q tcp:8000 || { adb reverse tcp:8000 tcp:8000 && echo "$(date +%T) 다시 연결함"; }; sleep 2; done
```

**Wi-Fi**: 안경과 서버 컴퓨터를 같은 네트워크(또는 휴대폰 핫스팟)에 둡니다. 처음 한 번은 USB가 필요합니다.
```bash
adb tcpip 5555                                   # USB로: 안경의 무선 adb 켜기
adb shell ip -4 addr show wlan0                  # 안경 주소 (inet 뒤)
adb connect <안경 주소>:5555                      # 이제 케이블을 빼도 된다
hostname -I                                      # 서버 컴퓨터 주소 (Linux)
adb shell am start -n com.vgm.glasses/.MainActivity --es server http://<서버 주소>:8000
scrcpy --window-title Rokid                      # (선택) 안경 화면 미러
```
학교·회사 Wi-Fi가 기기끼리의 접속을 막으면 휴대폰 핫스팟에 안경과 서버 컴퓨터를 함께 연결합니다.

## 7. 알려진 한계와 다음 할 일

- **화면 배치**: 지금은 세로 화면 전체를 씁니다. Rokid 홈 화면처럼 가운데 가로 띠에 모으는 배치를 검토 중입니다.
- **실험 조건은 서버가 정합니다**: 실험 화면(`/study`)에서 세션을 열면 서버가 그 문제의 memory와 조건(B·C)을 정하고, 안경 "실험하기"는 2초마다 확인해 따라갑니다. 질문은 그 문제의 memory 안에서만 찾습니다.
- **확인할 것**: 뒤로 쓸기 키, 화면 위아래 끝이 잘 보이는지.
