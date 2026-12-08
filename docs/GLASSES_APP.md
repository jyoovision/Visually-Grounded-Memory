# 안경 앱 (Rokid Glasses용 안드로이드 앱)

`glasses/` 폴더의 안드로이드 앱입니다. 이 문서는 명령어와 문제 해결 모음이고, 앱이 어떻게 동작하는지 처음부터 설명한 글은 [GLASSES_BASICS.md](GLASSES_BASICS.md)에 있습니다.

안경이 할 일은 세 가지입니다.

1. **시연 녹화**: 영상과 음성을 찍어 서버로 보내고, 서버가 만든 기억을 단계별 안내로 받아 띄운다
2. **음성 질문**: 말한 질문을 녹음해 서버로 보내고, 답(글과 근거 이미지)을 띄운다
3. **단계 넘기기**: 터치패드로 다음/이전 단계를 본다

똑똑한 일(받아 적기, 단계 정리, 대상 찾기, 질문 답하기)은 모두 노트북의 서버(`vgm serve`)가 합니다. 앱은 찍고, 보내고, 받은 것을 보여 주기만 합니다.

```
 안경 앱                                   노트북 서버 (vgm serve)
 ┌──────────────┐  영상 (POST /api/clips)   ┌──────────────────────┐
 │ 녹화 (카메라·마이크)│ ───────────────────────▶ │ 받아 적기 → 단계 → 대상 찾기 │
 │              │ ◀─────────────────────── │ (GET /api/clips/{id})  │
 │ 단계별 안내 보기   │   진행 상황, 버전별 안내 카드   │                      │
 │              │  녹음 (POST /api/ask/voice)│                      │
 │ 질문 (마이크)     │ ───────────────────────▶ │ Whisper → 기억에서 답  │
 │              │ ◀─────────────────────── │                      │
 └──────────────┘   답, 근거 이미지 (/files/)  └──────────────────────┘
```

## 1. 무엇이 어디에 있나

| 파일 (`glasses/app/src/main/`) | 하는 일 | 이럴 때 고친다 |
| --- | --- | --- |
| `java/.../MainActivity.kt` | **앱의 중심.** 지금 화면이 무엇인지 기억하고, 버튼에 따라 다음 화면으로 바꾼다. 녹화·질문 흐름 | 버튼 동작, 화면 순서, 메뉴를 바꿀 때 |
| `java/.../Server.kt` | 서버와 통신 (영상 올리기, 상태 묻기, 음성·글 질문, 이미지 받기) | 서버 주소 규칙이나 새 API를 쓸 때 |
| `java/.../Recorders.kt` | 영상+음성 녹화 (`VideoRecorder`, Camera2 + MediaRecorder), 질문 녹음 (`VoiceRecorder`) | 화질, 녹음 형식을 바꿀 때 |
| `java/.../Guide.kt` | 서버가 준 안내(JSON)를 단계 카드로 바꾼다 | 카드에 보여 줄 내용을 바꿀 때 |
| `java/.../Hud.kt` | 화면 그리기 (제목, 본문, 이미지, 조작 안내 네 칸). 단색 미리보기 | 글자 크기, 색, 이미지 처리 |
| `java/.../Settings.kt` | 설정: 서버 주소, 버전(1~5), 질문 범위 클립, 이미지 컬러/단색 | 설정 항목을 늘릴 때 |
| `res/layout/activity_main.xml` | 화면 배치 (네 칸) | 배치를 바꿀 때 |
| `res/values/colors.xml` | 화면 색 (초록 HUD) | 색을 바꿀 때 |
| `AndroidManifest.xml` | 권한 (인터넷, 카메라, 마이크), 앱 이름 | 권한을 더할 때 |
| `glasses/app/build.gradle.kts` | 빌드 설정, 쓰는 라이브러리 | 라이브러리를 더할 때 |

**화면 흐름** (`MainActivity.kt`의 `Screen`)

```
처음(Home) ─ 시연 녹화 → 녹화 중(Recording) → 기다림(Busy: 보내는 중, 기억 만드는 중) → 단계별 안내(Steps)
          ├ 질문하기 → 듣는 중(Listening) → 기다림(Busy: 생각하는 중) → 답(Answer) 또는 단계별 안내(Steps)
          ├ 마지막 안내 다시 보기 → 단계별 안내(Steps)
          ├ 버전: 1~5 (탭할 때마다 바뀜)
          └ 이미지: 컬러 / 초록 단색 (탭할 때마다 바뀜)
오류나 알림은 Notice 화면. 탭하면 처음으로.
```

**버튼** (Rokid Glasses 터치패드 → 안드로이드 키)

| 안경 동작 | 안드로이드 키 | 에뮬레이터 키보드 | 앱에서 |
| --- | --- | --- | --- |
| 탭 | `ENTER` | Enter | 고르기, 녹화·녹음 시작/끝, (버전 5) 이미지 보기, (안내 중) 질문하기 |
| 앞으로 쓸기 | `DPAD_RIGHT` + `DPAD_DOWN` (한 번에 둘 다 온다, 앱은 한 번으로 침) | ↓ 또는 → | 다음 항목, 다음 단계 |
| 뒤로 쓸기 | `DPAD_UP`/`LEFT`로 예상 (실기기 확인 전) | ↑ 또는 ← | 이전 항목, 이전 단계 |
| 더블탭 | `BACK` (실기기 확인) | Esc | 처음 화면으로. 처음 화면에서는 앱 끄기 |

실제 안경에서 확인한 것: 탭은 `ENTER`, 앞으로 쓸기는 `NOTIFICATION`, `DPAD_RIGHT`, `DPAD_DOWN`이 연달아 옵니다 (`NOTIFICATION`은 터치패드를 건드릴 때마다 오며 앱이 무시합니다). 더블탭은 `BACK`입니다. 뒤로 쓸기는 아직 확인하지 않았습니다. 앱은 모든 키를 로그에 `키 누름: KEYCODE_...`로 남깁니다.

## 2. 한 번만 하는 설치 (이 맥에는 이미 되어 있음)

```bash
brew install --cask android-commandlinetools           # SDK 명령줄 도구 (sdkmanager, avdmanager)
export ANDROID_HOME=/opt/homebrew/share/android-commandlinetools
export JAVA_HOME=$(/usr/libexec/java_home)              # Java 17 이상 (이 맥은 21)
yes | sdkmanager --licenses                              # 라이선스 동의
sdkmanager "platform-tools" "platforms;android-34" "build-tools;34.0.0" \
           "emulator" "system-images;android-32;google_apis;arm64-v8a"
```

**터미널 설정 (꼭 한 번 해 주세요).** 아래 세 줄을 `~/.zshrc` 맨 아래에 넣으면, 새 터미널에서 `adb`, `emulator`를 이름만으로 쓸 수 있습니다. 이 문서의 명령어는 이 설정을 했다고 보고 씁니다.

```bash
export ANDROID_HOME=/opt/homebrew/share/android-commandlinetools
export JAVA_HOME=$(/usr/libexec/java_home)
export PATH="$ANDROID_HOME/platform-tools:$ANDROID_HOME/emulator:$PATH"
```

넣은 뒤 `source ~/.zshrc` 하거나 터미널을 새로 엽니다. 확인: `adb version`

**에뮬레이터 만들기** (실제 안경과 같은 480×640 화면, 키보드, 카메라, 마이크). 이 맥에는 `vgm_glasses`라는 이름으로 이미 만들어 두었습니다.

```bash
avdmanager create avd -n vgm_glasses -k "system-images;android-32;google_apis;arm64-v8a"
# ~/.android/avd/vgm_glasses.avd/config.ini 에서 바꾼 값:
#   hw.lcd.width=480  hw.lcd.height=640  hw.lcd.density=240
#   hw.keyboard=yes  hw.camera.back=emulated  hw.audioInput=yes
```

## 3. 매일 하는 순서

터미널을 세 개 쓰면 편합니다: ① 서버, ② 에뮬레이터, ③ 빌드·명령.

**① 서버 켜기** (저장소 폴더에서)
```bash
conda activate vgm
vgm serve                        # 에뮬레이터만 쓸 때
vgm serve --host 0.0.0.0         # 실제 안경처럼 다른 기기가 접속할 때
```

**② 에뮬레이터 켜기** (창이 하나 뜹니다. 이게 안경 화면입니다)
```bash
emulator -avd vgm_glasses -no-snapshot-save
adb devices                      # emulator-5554  device 가 보이면 준비됨
```

**③ 빌드하고 설치하고 실행하기** (`glasses/` 폴더에서)
```bash
cd glasses
./gradlew assembleDebug                                   # 빌드 → app/build/outputs/apk/debug/app-debug.apk
adb install -r app/build/outputs/apk/debug/app-debug.apk  # 설치 (-r: 이미 있으면 덮어쓰기)
adb shell am start -n com.vgm.glasses/.MainActivity       # 실행
```

빌드와 설치를 한 번에: `./gradlew installDebug` 후 `adb shell am start -n com.vgm.glasses/.MainActivity`

**코드를 고친 뒤**에는 ③만 다시 하면 됩니다. 앱 화면이 처음 화면으로 돌아옵니다.

## 4. 조작하고 설정 바꾸기

**버튼 누르기**: 에뮬레이터 창을 클릭한 뒤 키보드(Enter, ↑↓, Esc)를 누르거나, 명령어로 보냅니다.
```bash
adb shell input keyevent KEYCODE_ENTER       # 탭
adb shell input keyevent KEYCODE_DPAD_DOWN   # 앞으로 쓸기
adb shell input keyevent KEYCODE_DPAD_UP     # 뒤로 쓸기
adb shell input keyevent KEYCODE_BACK        # 더블탭
```

**설정 바꾸기**: 서버 주소만 앱을 켤 때 넘깁니다. 한 번 넘긴 값은 앱을 꺼도 남습니다. 실제 안경은 `scripts/rokid.sh`가 알아서 넘겨 줍니다.
```bash
adb shell am start -n com.vgm.glasses/.MainActivity --es server http://10.0.2.2:8000
```
에뮬레이터에서 `10.0.2.2`는 이 맥을 뜻합니다. 앱 첫 화면 메뉴는 데모 · 실험 · 조작 익히기 · 장면 기록하기입니다. 조작 익히기는 탭 → 쓸기 → 반대로 쓸기 → 말로 묻기(연습, 보내지 않음) → 두 번 탭(뒤로)을 차례로 해 보게 합니다 (`--es open tutorial`). 실험의 조건(B 이미지 동시, C 이미지 필요할 때)은 서버(`/api/study/active`)가 정하고, 열린 세션이 없으면 "실험 준비 중"에서 기다립니다.

**시험용 명령** (마이크·카메라 없이 흐름 확인)
```bash
# 글로 질문하기 (음성 대신)
adb shell am start -n com.vgm.glasses/.MainActivity --es ask "'어떻게 하면 돼?'"

# 영상 파일을 시연으로 보내기 (녹화 대신). 먼저 앱 폴더에 넣는다
adb push 영상.MOV /sdcard/Android/data/com.vgm.glasses/files/
adb shell am start -n com.vgm.glasses/.MainActivity --es upload 영상.MOV
```
에뮬레이터의 마이크는 맥의 마이크를 씁니다. 맥에 대고 말하면 음성 질문도 시험할 수 있습니다.

## 5. 확인하고 디버깅하기

**앱 로그 보기 (가장 중요).** 앱의 모든 동작(버튼, 서버 요청, 오류)이 `VGM` 꼬리표로 찍힙니다.
```bash
adb logcat -s VGM          # 앱 로그만 계속 보기 (Ctrl+C로 멈춤)
adb logcat -c              # 지난 로그 지우기 (시험 전에 하면 보기 편함)
adb logcat -s VGM AndroidRuntime   # 앱이 꺼져 버렸을 때: 원인(예외)까지 같이 보기
```
로그 예시:
```
I VGM : 앱 시작: 서버 http://10.0.2.2:8000, 버전 3, ...
D VGM : 버튼: 탭 (Home)
I VGM : 녹화 시작: demo-....mp4
D VGM : POST /api/clips → 202
I VGM : 클립 등록: glasses-05e15565
I VGM : 질문: 어떻게 하면 돼? → procedure
```

**화면 캡처**
```bash
adb exec-out screencap -p > screen.png
```

**서버 쪽 확인**
- 서버를 켠 터미널: 요청마다 `POST /api/clips 202` 같은 줄이 찍힙니다.
- 브라우저 `http://127.0.0.1:8000/dev`: 안경이 보낸 영상의 기억이 단계별로 만들어지는 과정과 질문·응답을 봅니다.
- 직접 요청해 보기: `curl http://127.0.0.1:8000/api/health`

**자주 나는 문제**

| 화면이나 로그 | 원인 | 해결 |
| --- | --- | --- |
| 처음 화면 위에 `서버 연결 안 됨` | 서버가 꺼졌거나 주소가 틀림 | 서버를 켰는지, `--es server` 주소 확인. 에뮬레이터는 `http://10.0.2.2:8000` |
| `서버에 연결하지 못했습니다` (실제 안경) | 같은 네트워크가 아니거나 서버가 노트북 안에서만 열림 | `vgm serve --host 0.0.0.0`, 안경과 노트북을 같은 Wi-Fi(또는 휴대폰 핫스팟)에 |
| `서버 오류 403: ...동의...` | 촬영 동의 없이 보냄 | 앱은 항상 동의로 보낸다. 다른 클라이언트라면 consent=true |
| `영상 파일을 읽을 수 없습니다` | `--es upload` 파일이 앱 폴더에 없음 | `adb push`로 `/sdcard/Android/data/com.vgm.glasses/files/`에 넣었는지 |
| `영상에서 단계를 찾지 못했습니다` | 영상에 단계를 말한 소리가 없음 | 말로 단계를 설명하며 다시 찍기. 서버 `/dev`에서 받아 적은 글 확인 |
| `질문을 알아듣지 못했습니다` | 녹음이 비었거나 너무 작음 | 마이크 권한, 맥(또는 안경) 마이크 확인 |
| 앱이 꺼짐 | 코드 예외 | `adb logcat -s VGM AndroidRuntime`에서 `FATAL EXCEPTION` 아래 줄 확인 |
| 빌드 실패 `e: ...kt:줄:칸` | 코틀린 코드 오류 | 그 파일의 그 줄을 고친다. 오류 메시지가 무엇이 틀렸는지 알려 준다 |
| `adb: no devices` | 에뮬레이터가 안 켜졌거나 안경이 연결 안 됨 | `adb devices`로 확인. 안경은 개발자 케이블과 adb 허용 필요 |

## 6. 실제 Rokid Glasses에 올리기

이 안경: 시리얼 `1901092546050247`, 안드로이드 12 (API 32), 화면 480×640 세로, 밀도 240, 컬러.

1. **개발자 모드**: Hi Rokid 휴대폰 앱의 개발자 설정에서 켭니다. 그 뒤 기본 USB 케이블로 맥에 꽂으면 `adb devices`에 보입니다.
2. **기기 고르기**: 에뮬레이터와 함께 연결되어 있으면 어느 쪽인지 정합니다.
   ```bash
   export ANDROID_SERIAL=1901092546050247
   ```
3. **설치와 권한**:
   ```bash
   cd glasses && ./gradlew installDebug
   adb shell pm grant com.vgm.glasses android.permission.CAMERA
   adb shell pm grant com.vgm.glasses android.permission.RECORD_AUDIO
   ```
4. **서버 연결 (USB, 권장)**: 케이블로 안경의 8000번을 맥의 8000번에 잇습니다. Wi-Fi가 필요 없습니다.
   ```bash
   adb reverse tcp:8000 tcp:8000
   adb shell am start -n com.vgm.glasses/.MainActivity --es server http://127.0.0.1:8000
   ```
   **케이블이 빠지거나 연결이 끊기면 `adb reverse`를 다시 해야 합니다.** 서버 주소는 앱에 남아 있습니다.
   USB 연결은 케이블을 그대로 둬도 저절로 다시 맺어질 때가 있고, 그때마다 `adb reverse`가 풀립니다. 아래를 터미널 하나에 켜 두면 풀릴 때마다 다시 잇습니다 (Ctrl+C로 끔).
   ```bash
   while true; do adb -s 1901092546050247 wait-for-device; adb -s 1901092546050247 reverse --list | grep -q tcp:8000 || { adb -s 1901092546050247 reverse tcp:8000 tcp:8000 && echo "$(date +%T) 다시 연결함"; }; sleep 2; done
   ```
5. **서버 연결 (Wi-Fi)**: 케이블 없이 쓸 때. 안경 Wi-Fi를 켜고 맥과 같은 네트워크에 연결합니다.
   ```bash
   vgm serve --host 0.0.0.0
   ipconfig getifaddr en0          # 맥 주소
   adb shell am start -n com.vgm.glasses/.MainActivity --es server http://<맥 주소>:8000
   ```
   학교 Wi-Fi가 기기끼리의 접속을 막으면 휴대폰 핫스팟에 안경과 맥을 함께 연결합니다.
6. **확인**: 처음 화면 위에 `서버 연결됨`. 버튼은 `adb logcat -s VGM`에서 `키 누름: ...`으로 확인합니다.
7. **화면이 꺼져 있으면**: 캡처가 검게 나옵니다. `adb shell input keyevent KEYCODE_WAKEUP`으로 깨웁니다. 앱이 켜져 있는 동안은 꺼지지 않습니다.

**아직 확인할 것**: 뒤로 쓸기·더블탭 키, 말하면서 찍은 시연의 녹음 크기, 안경 Wi-Fi로 맥에 붙는지, 화면 위아래 끝이 잘 보이는지.

## 7. 알려진 한계와 다음 할 일

- **화면 배치**: 지금은 세로 화면 전체를 씁니다. Rokid 홈 화면처럼 가운데 가로 띠에 모으는 배치를 검토 중입니다.
- **실험 조건은 서버가 정합니다**: 실험 화면(`/cnc?study=1`)에서 세션을 열면 서버가 그 문제의 기억과 조건(B·C)을 정하고, 안경 "실험"은 2초마다 확인해 따라갑니다. 질문은 그 문제의 기억 안에서만 찾습니다.
- **확장 아이디어**: 모호한 말("이거", "여기")이 들릴 때만 영상 보내기, 도구 앞에서 찍은 사진으로 맞는 단계 찾기, 카메라 움직임이 큰 영상 처리.
