# 안경 앱 처음 읽는 사람을 위한 설명

안드로이드 개발이 처음인 사람이 `glasses/` 앱이 **무엇이고, 어떻게 안경까지 가서 돌고, 코드 어디가 무엇을 하는지** 이해하도록 쓴 글입니다.
명령어 모음과 문제 해결표는 [GLASSES_APP.md](GLASSES_APP.md)에 있습니다. 이 글은 "왜 그렇게 되는지"를 설명합니다.

---

## 1. 큰 그림: 세 덩어리

```
 ┌─────────────────────────┐        연결선           ┌──────────────────────────┐
 │ 안경 (Rokid Glasses)       │  USB 케이블 또는 Wi-Fi    │ 맥 (vgm serve, Python)      │
 │                         │ ◀───────────────────▶ │                          │
 │ "VGM 안경" 앱 (Kotlin)     │                        │ 받아 적기 (Whisper)         │
 │  - 버튼 받기               │   영상 ▶                │ 단계 나누기 (LLM)           │
 │  - 카메라/마이크로 찍기       │   음성 질문 ▶            │ 가리킨 대상 찾기 → 박스 이미지  │
 │  - 받은 안내를 화면에 그리기   │   ◀ 단계별 안내, 답, 이미지  │ 기억에서 답 찾기             │
 └─────────────────────────┘                        └──────────────────────────┘
```

- **안경 앱은 "눈과 손"만 합니다.** 찍고, 보내고, 받은 것을 보여 주고, 버튼을 받습니다.
- **똑똑한 일은 전부 맥의 서버가 합니다.** 이미 만들어 둔 Python 코드(`src/vgm/`) 그대로입니다. 그래서 답을 더 잘 만들고 싶으면 Python을 고치고, 화면이나 버튼을 바꾸고 싶으면 안경 앱(Kotlin)을 고칩니다.
- 둘은 **HTTP**로 이야기합니다. 웹 페이지(`/`, `/dev`)가 서버와 이야기하는 방식과 똑같습니다. 안경 앱은 "화면이 안경에 있는 또 하나의 웹 클라이언트"라고 생각하면 됩니다.

---

## 2. 처음 보는 도구들 (Python 세계와 비교)

| 안드로이드 | 하는 일 | Python에서 비슷한 것 |
| --- | --- | --- |
| **Kotlin** | 앱을 쓰는 언어 | Python |
| **Gradle** (`./gradlew`) | 코드를 모아 앱 파일로 빌드. 필요한 라이브러리도 받아 옴 | `pip install` + 패키지 빌드 |
| `build.gradle.kts` | 빌드 설정, 쓰는 라이브러리 목록 | `pyproject.toml` |
| **APK** | 완성된 앱 파일 하나 (`app-debug.apk`) | 배포용 wheel 파일 |
| **Android SDK** | 빌드에 필요한 안드로이드 부품들 | Python 설치본 자체 |
| **adb** | 맥에서 안드로이드 기기에 명령을 보내는 도구 (설치, 실행, 로그, 화면 캡처) | `ssh`로 서버에 접속해 명령 실행 |
| **에뮬레이터** | 맥 안에서 도는 가짜 안드로이드 기기 | 가상 환경(VM) |
| **logcat** | 기기에서 나오는 로그 | 서버 터미널에 찍히는 `print`/`logging` |

`./gradlew`의 `./`는 "이 폴더에 있는 gradlew 스크립트"라는 뜻입니다. Gradle을 따로 설치하지 않아도, 이 스크립트가 맞는 버전을 받아서 씁니다.

---

## 3. 코드가 안경 화면에 뜨기까지

```
 ① 코드 고치기           ② 빌드                 ③ 설치                ④ 실행
 glasses/app/src/  →  ./gradlew        →   adb install      →   홈의 "VGM 안경" 아이콘
 *.kt, *.xml          assembleDebug         (USB로 안경에)         또는 adb shell am start
                      → app-debug.apk
                 └──── ./gradlew installDebug 는 ②+③을 한 번에 ────┘
```

- **홈 화면의 "VGM 안경" 아이콘이 이 앱입니다.** ③을 하면 안경에 앱이 깔리고 아이콘이 생깁니다. 다시 설치하면 아이콘은 그대로 있고 내용만 새것으로 바뀝니다.
- 앱 이름 "VGM 안경"은 `AndroidManifest.xml`의 `android:label`에 적혀 있습니다.
- 앱의 고유 이름(패키지 이름)은 `com.vgm.glasses`입니다. adb 명령에서 앱을 가리킬 때 이 이름을 씁니다.
  `adb shell am start -n com.vgm.glasses/.MainActivity`는 "com.vgm.glasses 앱의 MainActivity 화면을 켜라"는 뜻입니다.
- **코드를 고친 뒤에는 반드시 ②③을 다시 해야** 안경에 반영됩니다. 파일을 저장하는 것만으로는 안경이 모릅니다.
  Python처럼 바로 실행되는 게 아니라, 빌드해서 앱 파일을 새로 만들고 다시 설치하는 구조라서 그렇습니다.

### 기기가 둘일 때
지금은 맥에 에뮬레이터(`emulator-5554`)와 실제 안경(`1901092546050247`)이 함께 연결될 수 있습니다. adb는 어느 쪽에 보낼지 모르면 오류를 냅니다.

```bash
adb devices -l                               # 연결된 기기 목록
export ANDROID_SERIAL=1901092546050247       # 이 터미널에서는 실제 안경에 보낸다
export ANDROID_SERIAL=emulator-5554          # 이 터미널에서는 에뮬레이터에 보낸다
adb -s emulator-5554 shell ...               # 명령 하나만 골라 보낼 때
```

---

## 4. 파일 지도

```
glasses/
├── build.gradle.kts, settings.gradle.kts   프로젝트 전체 빌드 설정 (거의 안 건드림)
├── gradlew                                  빌드 실행 스크립트
└── app/
    ├── build.gradle.kts                     이 앱의 빌드 설정, 라이브러리 목록
    └── src/main/
        ├── AndroidManifest.xml              앱 이름, 권한(인터넷·카메라·마이크), 시작 화면
        ├── res/                             "리소스": 코드가 아닌 것들
        │   ├── layout/activity_main.xml     화면 배치 (칸의 위치, 글자 크기)
        │   └── values/colors.xml, themes.xml 색, 전체 테마
        └── java/com/vgm/glasses/            Kotlin 코드
            ├── MainActivity.kt   ★ 중심. 지금 어떤 화면인지, 버튼에 따라 무엇을 할지
            ├── Hud.kt            화면 칸에 글과 이미지를 넣는 일
            ├── Server.kt         맥 서버와 HTTP로 이야기하기
            ├── Recorders.kt      카메라 녹화(VideoRecorder), 마이크 녹음(VoiceRecorder)
            ├── Guide.kt          서버가 준 JSON을 "단계 카드" 목록으로 바꾸기
            └── Settings.kt       서버 주소, 버전 1~5 같은 설정 저장
```

**어떤 걸 바꾸려면 어디를 여나**

| 바꾸고 싶은 것 | 열 파일 | 찾을 곳 |
| --- | --- | --- |
| 글자 크기, 칸 배치, 가로 칸으로 바꾸기 | `res/layout/activity_main.xml` | `textSize`, `layout_*` |
| 글자색 | `res/values/colors.xml` | `hud`, `hud_dim` |
| 메뉴 항목 이름 | `MainActivity.kt` | 맨 아래 `MENU` |
| 화면마다 나오는 문구 | `MainActivity.kt` | `render()` |
| 버튼을 눌렀을 때 하는 일 | `MainActivity.kt` | `tap()`, `move()`, `back()` |
| 어떤 키를 어떤 동작으로 볼지 | `MainActivity.kt` | `onKeyDown()` |
| 영상 화질, 크기, 회전 | `Recorders.kt` | `newRecorder()`, `pickSize()`, `ROTATION_FIX` |
| 서버 주소 기본값, 버전 이름 | `Settings.kt` | `DEFAULT_SERVER`, `VERSIONS` |

---

## 5. 앱의 뼈대: 화면은 한 장, 상태만 바뀐다

### 5-1. Activity = 앱의 화면 하나
안드로이드에서 화면 하나를 **Activity**라고 부릅니다. 이 앱은 Activity가 `MainActivity` 하나뿐입니다.
안드로이드가 앱을 켤 때 `MainActivity`의 `onCreate()`를 부르고, 여기서 준비를 합니다.

```kotlin
override fun onCreate(...) {
    setContentView(R.layout.activity_main)   // res/layout/activity_main.xml 화면을 띄운다
    window.addFlags(FLAG_KEEP_SCREEN_ON)     // 앱을 켜 둔 동안 화면이 꺼지지 않게
    settings = Settings(this)                // 저장된 설정 읽기
    hud = Hud(this)                          // 화면 칸들 찾아 두기
    video = VideoRecorder(this)              // 카메라 준비 (아직 켜지는 않음)
    askPermissions.launch(...)               // 카메라·마이크 권한 묻기
    render()                                 // 처음 화면 그리기
}
```

`onCreate`, `onResume`처럼 `on`으로 시작하는 함수는 **안드로이드가 알아서 부르는 함수**입니다. 우리가 부르는 게 아니라, "앱이 켜지면", "앱이 다시 앞으로 오면", "키가 눌리면" 같은 때에 안드로이드가 부릅니다. 웹의 `onclick`과 같은 생각입니다.

| 안드로이드가 부르는 함수 | 언제 | 이 앱이 하는 일 |
| --- | --- | --- |
| `onCreate` | 앱이 처음 켜질 때 | 위의 준비 |
| `onResume` | 앱이 화면 앞으로 올 때 | 서버 연결 확인 (`checkServer`). 이후 5초마다 다시 확인 (`watchServer`) |
| `onNewIntent` | 켜져 있는데 adb로 다시 `am start`를 받았을 때 | 넘긴 설정 반영, 시험 명령 실행 |
| `onKeyDown` | 키(터치패드)가 눌렸을 때 | 탭/쓸기/더블탭으로 나눠 처리 |

### 5-2. 화면 배치는 XML, 내용은 코드
`activity_main.xml`에는 위에서부터 네 칸이 있습니다.

```
┌──────────────────────┐
│ title   (작은 글씨)     │  예: "VGM · 서버 연결됨 · 버전 3"
│ body    (큰 글씨)       │  예: 메뉴, 단계 설명
│ image   (근거 이미지)    │  이미지가 없으면 숨김
│ hint    (작은 글씨)     │  예: "쓸기: 고르기 · 탭: 실행"
└──────────────────────┘
```

XML은 **틀**만 정합니다. 어떤 글을 넣을지는 코드(`Hud.show(제목, 본문, 안내, 이미지)`)가 정합니다.
그래서 "글자를 키우고 싶다"는 XML을, "다른 문구를 넣고 싶다"는 Kotlin을 고칩니다.

크기 단위: `sp`는 글자 크기, `dp`는 길이입니다. 안경은 화면 밀도가 240이라서 1dp가 1.5픽셀입니다. 화면 480×640픽셀은 320×427dp입니다.

### 5-3. 상태(Screen) → 그리기(render)
`MainActivity`는 **"지금 어떤 화면인가"를 변수 하나(`screen`)로 기억**합니다.

```kotlin
sealed class Screen {                       // 화면은 이 중 하나다
    Home(selected)                          // 처음 화면, 몇 번째 메뉴를 골랐는지
    Recording(startedAt)                    // 녹화 중, 언제 시작했는지
    Busy(title, message)                    // 기다리는 중 (보내는 중, 기억 만드는 중…)
    Listening                               // 질문 듣는 중
    Steps(guide, index, imageShown)         // 단계별 안내, 몇 번째 단계인지
    Answer(response, guide)                 // 질문의 답
    Notice(title, message)                  // 알림, 오류
}
```

화면을 바꾸는 방법은 **언제나 `show(새 화면)` 하나**입니다.

```kotlin
private fun show(next: Screen) {
    screen = next     // 상태를 바꾸고
    render()          // 그 상태대로 다시 그린다
}
```

`render()`는 `screen`을 보고 네 칸에 무엇을 넣을지 정합니다. 이 패턴 덕분에, 어떤 화면에 무엇이 보이는지는 `render()` 한 곳만 보면 됩니다.
안경 시뮬레이터(`/`, `web/glasses.html`)의 `render()`도 같은 방식으로 같은 화면을 그립니다.

### 5-4. 버튼이 들어오는 길
```
터치패드 ─▶ 안드로이드가 키로 바꿈 ─▶ dispatchKeyEvent (모든 키를 로그에 남김)
                                    ─▶ onKeyDown ─┬ ENTER          → tap()
                                                 ├ DPAD_DOWN/RIGHT → forward() → move(+1)
                                                 ├ DPAD_UP/LEFT    → backward() → move(-1)
                                                 └ BACK (더블탭)     → back()
```

`tap()`은 **지금 화면에 따라** 하는 일이 다릅니다. 처음 화면에서 탭하면 고른 메뉴를 실행하고, 녹화 중에 탭하면 녹화를 끝내고, 단계 안내 중에 탭하면 질문을 시작합니다.
`when (screen) { is Screen.Home -> ...; is Screen.Recording -> ... }` 형태로 쓰여 있어서, 화면별로 한 줄씩 읽으면 됩니다.

### 5-5. 오래 걸리는 일은 "뒤에서": 코루틴
서버에 영상을 보내거나 답을 기다리는 일은 몇 초에서 몇 분이 걸립니다. 그동안 화면이 멈추면 안 되므로, 이런 일은 **뒤에서(배경에서)** 합니다.

```kotlin
lifecycleScope.launch {            // 뒤에서 시작 (Python의 asyncio.create_task 와 비슷)
    val id = server.uploadClip(file)   // 기다리는 동안 화면은 계속 움직인다
    show(Screen.Steps(...))            // 끝나면 화면을 바꾼다
}
```

- `suspend fun`은 Python의 `async def`처럼 "기다릴 수 있는 함수"입니다. `Server.kt`의 함수가 모두 그렇습니다.
- `withContext(Dispatchers.IO) { ... }`는 "이 안의 일은 네트워크·파일 전용 일꾼에게 맡긴다"는 뜻입니다.
- `lifecycleScope`는 앱이 꺼지면 하던 일을 알아서 멈춰 줍니다.

---

## 6. 한 번 따라가 보기: "시연 녹화"를 탭하면

로그(`adb logcat -s VGM`)에 찍히는 줄과 코드를 나란히 봅니다.

| 순서 | 무슨 일 | 코드 | 로그 |
| --- | --- | --- | --- |
| 1 | 처음 화면에서 "시연 녹화"를 고르고 탭 | `onKeyDown` → `tap()` → `Home`의 0번 → `startRecording()` | `버튼: 탭 (Home)` |
| 2 | 화면을 "녹화 중"으로 바꾸고 1초마다 시간을 갱신 | `show(Screen.Recording(...))`, `ticker` | |
| 3 | 카메라를 켜고 녹화 시작 | `VideoRecorder.start()` (Recorders.kt) | `카메라 0 켜는 중 (1280x720)`, `녹화 시작: demo-….mp4` |
| 4 | 다시 탭 | `tap()` → `finishRecording()` → 화면 "녹화를 마무리하는 중…" → `video.stop()` | `버튼: 탭 (Recording)`, `녹화 멈춤` |
| 5 | 파일이 다 쓰이면 결과를 알림 | `VideoRecorder.finish()` → `start()`에 넘긴 콜백 | `녹화 끝: 2349 KB` |
| 6 | 서버로 보냄 | `upload(file)` → `Server.uploadClip()` = `POST /api/clips` | `영상 올리는 중`, `POST /api/clips → 202`, `클립 등록: glasses-…` |
| 7 | 2초마다 "다 됐어?"를 물음. 서버가 알려 주는 진행 단계를 화면에 보여 줌 | `Server.clip(id)` = `GET /api/clips/{id}`, `STEP_NAMES` | `GET /api/clips/… → 200` (여러 번) |
| 8 | 다 되면 이 버전의 안내를 꺼내 단계 카드로 만들고 보여 줌 | `Guide.fromCondition()` → `show(Screen.Steps(guide))` | |
| 9 | 앞으로 다음 질문은 방금 그 시연의 기억에서 찾도록 저장 | `settings.clip = id` | |

서버 쪽에서는 6~7 사이에 `/dev` 페이지에서 보던 것과 같은 일이 일어납니다: 받아 적기 → 단계 → 장면 → 대상 찾기 → 박스.
실패하면 어느 단계에서든 `Notice("시연 처리 실패", 이유)` 화면이 뜨고, 로그에 `시연 처리 실패`와 원인이 찍힙니다.

### "질문하기"를 탭하면
| 순서 | 무슨 일 | 코드 | 로그 |
| --- | --- | --- | --- |
| 1 | 마이크 녹음 시작, 화면 "말씀하세요…" | `startListening()` → `VoiceRecorder.start()` | `질문 녹음 시작` |
| 2 | 다 말하고 탭 | `finishListening()` → `voice.stop()` | `질문 녹음 끝: … bytes` |
| 3 | 녹음 파일을 서버로 | `Server.askVoice()` = `POST /api/ask/voice` | `음성 질문 보내는 중 (방식 demo, 클립 전체)` |
| 4 | 서버가 받아 적고 기억에서 답을 찾아 돌려줌 | `answer()` | `질문: 실험 어떻게 시작해? → procedure` |
| 5 | 답의 종류에 따라 화면 선택 | `procedure`/`next` → 단계 안내, `answer` → 답 화면, 그 밖 → 알림 | |

### 데모와 실험 B·C는 어디서 갈리나
안내 방식(`Settings.Mode`)이 **서버에 보낼 "보여 주기 방식"**을 정합니다. 데모는 메뉴에서 고르고, 실험 B·C는 메뉴 "실험"에 들어가면 서버의 열린 세션(`/api/study/active`)을 따라 정해집니다 (`MainActivity.checkStudy`).
데모는 `demo`(AI가 쓴 안내와 답), 실험 B·C는 `guide`(안내 카드 그대로)입니다. 내용은 서버가 만들어 줍니다.
실험 C만 앱이 따로 처리합니다: 이미지를 처음엔 숨기고, 탭하면 보여 주고, 로그에 `이미지 보기: N단계`를 남깁니다.

---

## 7. 실제 안경을 연결해서 알게 된 것 (2026-11-21)

| 알아낸 것 | 그래서 한 일 |
| --- | --- |
| 안드로이드 12 (API 32), 화면 **480×640 세로**, 밀도 240, **컬러** 표시 | 에뮬레이터도 480×640, 밀도 240으로 맞춤 |
| Rokid 홈 화면은 위쪽을 비우고 **가운데 아래 가로 띠**에만 내용을 놓음 | 우리 앱도 그 띠 안으로 배치를 옮길지 검토 중 |
| 화면이 **10초 뒤 꺼짐** | 앱이 켜져 있는 동안은 계속 켜 두게 함 (`FLAG_KEEP_SCREEN_ON`) |
| 탭 = `ENTER`. 쓸기 한 번 = `NOTIFICATION` + `DPAD_RIGHT` + `DPAD_DOWN` **세 키가 연달아** | 0.15초 안의 방향키는 한 번으로 침 (`firstOfSwipe`). `NOTIFICATION`은 무시 |
| 더블탭 = `BACK`. 뒤로 쓸기가 어떤 키로 오는지는 **아직 확인 못 함** | 로그로 확인 예정 |
| CameraX(카메라 라이브러리)가 안경 카메라를 제대로 못 알아봄 → 켜는 데 3초, 영상 한 장도 안 들어와 "녹화 마무리 중"에서 멈춤 | 안드로이드 기본 카메라 기능(Camera2 + MediaRecorder)으로 바꿈. 이제 0.3초에 켜지고 1280×720 영상+소리가 저장됨 |
| 카메라 센서가 270° 돌아가 있음 | 영상 파일에 회전 표시를 넣음. 받은 영상은 세로로 바로 서 있음 |
| 녹음 소리가 작게 들어옴 (최대 −30dB, 말을 안 한 상태) | 말하면서 다시 찍어 보고 판단 |
| 안경 Wi-Fi가 꺼져 있음 | 당분간 USB로 서버에 연결 (아래) |

### USB로 서버 연결하기: `adb reverse`
안경 앱은 서버 주소로 접속합니다. 안경에게 "맥"이 어디인지 알려 주는 방법이 두 가지입니다.

```
Wi-Fi:   안경 ──(같은 Wi-Fi)──▶ http://<맥 IP>:8000          (vgm serve --host 0.0.0.0 필요)
USB:     안경의 127.0.0.1:8000 ──(USB 케이블 터널)──▶ 맥의 8000    (adb reverse)
```

```bash
adb reverse tcp:8000 tcp:8000      # "안경의 8000번으로 오는 요청을 맥의 8000번으로 보내라"
adb shell am start -n com.vgm.glasses/.MainActivity --es server http://127.0.0.1:8000
```

- USB 방식은 학교 Wi-Fi 사정과 상관없이 늘 됩니다. 그래서 개발할 때 편합니다.
- 단, **케이블을 뽑거나 연결이 한 번 끊기면 `adb reverse`도 풀립니다.** 케이블을 그대로 둬도 USB 연결이 저절로 다시 맺어지며 풀리는 일이 있었습니다. 풀릴 때마다 다시 잇는 명령은 GLASSES_APP.md 6장에 있습니다. 다시 꽂은 뒤 `adb reverse ...`를 다시 해야 합니다. 서버 주소 설정은 앱에 남아 있으니 다시 넘길 필요는 없습니다.
- 에뮬레이터에서는 `10.0.2.2`가 곧 맥이라서, 이런 설정 없이 `http://10.0.2.2:8000`을 씁니다.

---

## 8. 직접 고쳐 보기 (연습)

**예제: 단계 설명 글씨를 키우기**

1. `glasses/app/src/main/res/layout/activity_main.xml`을 엽니다.
2. `android:id="@+id/body"`인 `TextView`에서 `android:textSize="22sp"`를 `26sp`로 바꾸고 저장합니다.
3. 빌드하고 설치하고 실행합니다.
   ```bash
   cd ~/Visually-Grounded-Memory/glasses
   export ANDROID_SERIAL=emulator-5554          # 또는 안경 시리얼
   ./gradlew installDebug
   adb shell am start -n com.vgm.glasses/.MainActivity
   ```
4. 화면에서 바뀐 것을 확인합니다. 화면을 캡처해서 볼 수도 있습니다:
   `adb exec-out screencap -p > ~/Desktop/screen.png`

**예제: 메뉴 이름 바꾸기**

`MainActivity.kt` 맨 아래의 `MENU`에서 `"시연 녹화"`를 `"시연 찍기"`로 바꾸고, 위의 3번을 하면 됩니다.
`MENU`의 순서를 바꾸면 `tap()`의 `0 -> startRecording()` 번호도 같이 맞춰야 합니다.

**빌드가 실패하면** 이런 줄이 나옵니다.
```
e: file:///…/MainActivity.kt:180:13 Unresolved reference: startRecordin
```
"MainActivity.kt의 180번째 줄 13번째 칸에서, `startRecordin`이라는 이름을 모른다(오타)"라는 뜻입니다. 그 자리를 고치고 다시 빌드합니다.

**앱이 갑자기 꺼지면**
```bash
adb logcat -s VGM AndroidRuntime
```
`FATAL EXCEPTION` 아래에 원인과 `(MainActivity.kt:123)` 같은 위치가 찍힙니다.

### Kotlin을 Python 눈으로 읽기

| Kotlin | Python |
| --- | --- |
| `val x = 3` (바꿀 수 없음) / `var x = 3` (바꿀 수 있음) | `x = 3` |
| `fun add(a: Int, b: Int): Int { return a + b }` | `def add(a: int, b: int) -> int: return a + b` |
| `"서버 ${settings.server}"` | `f"서버 {settings.server}"` |
| `when (x) { 0 -> a(); 1 -> b(); else -> c() }` | `match x: case 0: a() ...` |
| `is Screen.Home ->` | `isinstance(screen, Home)` |
| `String?` (null일 수 있음), `x?.length`, `x ?: "기본값"` | `Optional[str]`, `x and len(x)`, `x or "기본값"` |
| `listOf(1, 2)`, `mapOf("a" to 1)` | `[1, 2]`, `{"a": 1}` |
| `data class Card(val label: String)` | `@dataclass class Card: label: str` |
| `try { } catch (e: IOException) { }` | `try: ... except IOError as e: ...` |
| `Log.i(TAG, "…")` | `logging.info("…")` |
| `{ file, error -> ... }` (람다) | `lambda file, error: ...` |

---

## 9. 용어 모음

| 용어 | 뜻 |
| --- | --- |
| Activity | 앱의 화면 하나. 이 앱은 `MainActivity` 하나 |
| Intent | "이 앱의 이 화면을 켜라"는 요청. `am start`가 보낸다. `--es`, `--ei`, `--ez`로 값(문자열, 숫자, 참/거짓)을 붙일 수 있다 |
| Manifest | 앱 소개서. 이름, 권한, 첫 화면 |
| 권한 (permission) | 카메라·마이크처럼 사용자가 허락해야 쓰는 기능. 처음 켤 때 묻고, `adb shell pm grant`로도 줄 수 있다 |
| 리소스 (`res/`) | 코드가 아닌 것: 화면 배치 XML, 색, 문구 |
| `R.layout.activity_main`, `R.id.title` | 리소스를 코드에서 가리키는 이름. 빌드할 때 자동으로 만들어진다 |
| 코루틴, `suspend`, `launch` | 화면을 멈추지 않고 오래 걸리는 일을 하는 방법 (Python의 async) |
| debug 빌드 | 개발용 앱. 서명을 따로 안 해도 설치된다. 우리는 늘 이것을 쓴다 |
| 패키지 이름 | 앱의 고유 이름 `com.vgm.glasses` |
| 시리얼 | adb가 기기를 구분하는 이름. 안경 `1901092546050247`, 에뮬레이터 `emulator-5554` |
| `adb reverse` | 기기에서 맥으로 가는 USB 터널 |
| 에뮬레이터 `10.0.2.2` | 에뮬레이터 안에서 본 "맥" 주소 |
