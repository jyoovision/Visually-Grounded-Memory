# 설치 · 실행 · 실험 안내

프로젝트 소개는 [README](../README.md)에 있습니다. 이 문서는 직접 설치해 돌리고, 사람 실험을 진행하는 데 필요한 것을 모았습니다.

| 문서 | 내용 |
| --- | --- |
| [ARCHITECTURE.md](ARCHITECTURE.md) | 작동 원리와 파이프라인 (Capture → Represent → Transfer → Verify) |
| [GLASSES_BASICS.md](GLASSES_BASICS.md) | 안경 앱이 어떻게 동작하는지 처음부터 |
| [GLASSES_APP.md](GLASSES_APP.md) | 안경 앱 설치·빌드·연결·디버깅 명령어 (macOS가 아닐 때 손으로 연결하는 방법 포함) |

## 설치

### 필요한 것

- macOS 또는 Linux. Windows는 WSL2(Ubuntu)에서 Linux 안내를 따르는 것을 권합니다 (확인하지 않았습니다)
- [conda](https://docs.conda.io/) (Miniconda로 충분합니다)
- (실제 모델을 쓸 때) OpenAI 호환 API 키. 이미지 입력과 structured outputs(JSON 스키마 응답)를 지원하는 모델이어야 합니다. 키가 없으면 MOCK 모드로 예제만 돌아갑니다 (아래 "예제와 MOCK 모드")

ffmpeg와 Python 3.11은 conda 환경에 함께 설치되므로 따로 깔지 않아도 됩니다.

**확인한 환경:** macOS (Apple Silicon)와 Linux (Ubuntu, NVIDIA GPU 서버)에서 아래 순서 그대로 설치하고 테스트했습니다. Ubuntu 설치·테스트는 push마다 GitHub Actions가 다시 확인합니다.

**macOS에만 있는 것:** 실물 안경을 한 번에 연결하는 `scripts/rokid.sh`와, 그것을 부르는 `vgm start --glasses`·`vgm glasses`·허브의 안경 연결 버튼입니다. 다른 OS에서는 `vgm start`로 켜고, 실물 안경은 [GLASSES_APP.md의 "macOS가 아닐 때: 손으로 연결"](GLASSES_APP.md#macos가-아닐-때-손으로-연결)을 따릅니다.

### 순서

```bash
git clone <저장소 주소>
cd Visually-Grounded-Memory

conda env create -f environment.yml   # Python 3.11 + ffmpeg + 이 패키지(-e .[dev])
conda activate vgm

cp .env.example .env                  # 값 채우기 (아래 표). 키 없이 MOCK으로만 볼 거면 건너뛰어도 됩니다
pytest                                # 설치 확인. API 키 없이 돌아갑니다
```

`environment.yml`이 이 저장소를 편집 가능 모드(`pip install -e .[dev]`)로 설치하므로, 코드를 고치면 다시 설치하지 않아도 바로 반영됩니다. 의존성(`pyproject.toml`)을 바꾼 뒤에는 `pip install -e '.[dev]'`를 다시 실행합니다.

### 테스트

| 테스트 | 명령 | 무엇을 | 언제 (GitHub Actions) |
| --- | --- | --- | --- |
| 기본 | `pytest` | 파이프라인·서버·웹 API (가짜 ASR·LLM, API 키 없음) | push·PR마다 |
| 브라우저 화면 | `pip install -e '.[browser]'` 후 `pytest` | 화면마다 JS 오류 없이 열리는지, 허브 → 시작하기 → EXPERT(예제 mock) → NOVICE(예시 질문), 안경 시뮬레이터 조작, 모의 CNC (Playwright. playwright가 없으면 건너뜀) | push·PR마다 |
| 안경 앱 빌드 | `cd glasses && ./gradlew assembleDebug` | 안경 앱이 빌드되는지 (Java 17, Android SDK) | push·PR마다, APK를 결과물로 남김 |
| 예제 MOCK | `pytest tests/test_example.py` | 키 없이 예제 영상으로 기억 만들기(예제 기록) → 예시 질문, 자유 질문·내 영상은 거절 | push·PR마다 |
| 실제 API | `VGM_LIVE=1 pytest tests/test_live.py -v -s` | README 클립(`examples/demo_mdi/demo_mdi.mp4`)으로 받아 적기 → 단계 → bounding box → 질문 → 시뮬레이터 화면까지. API 비용이 든다 | 직접 돌릴 때만 (`gh workflow run live.yml`) |

브라우저는 설치된 Chrome을 쓰고, 없으면 `playwright install chromium`으로 받습니다. 실제 API 테스트를 GitHub Actions에서 돌리려면 키를 한 번 등록합니다 (`.github/workflows/live.yml` 맨 위).

### `.env`

| 변수 | 필수 | 설명 |
| --- | --- | --- |
| `OPENAI_API_KEY` | 실제 모델에 | LLM API 키. 없으면 MOCK 모드 (아래) |
| `VGM_LLM_MODEL` | 실제 모델에 | 단계 정리, 대상 찾기, 질문 고르기, 데모 답에 쓰는 모델. `gpt-6.2-astra` 권장: `gpt-5.4-mini`는 단계를 잘게 쪼개거나 합쳤습니다 |
| `VGM_BOX_MODEL` | 권장 | 물체 위치(사각형)를 찾는 데만 쓰는 모델. 비우면 `VGM_LLM_MODEL`을 씁니다. `gpt-5.4-mini`는 사각형이 물체에서 벗어났고 `gpt-6.2-astra`는 맞았습니다 |
| `OPENAI_BASE_URL` | 아니오 | OpenAI가 아닌 호환 서버를 쓸 때만 |
| `VGM_ASR_MODEL` | 아니오 | Whisper 크기: `tiny` / `base` / `small`(기본) / `medium`(권장) / `large-v3`. `small`은 "덮개"를 "덥게"로, 문장 끝 "안 돼"를 빠뜨린 적이 있습니다 |
| `VGM_ASR_LANGUAGE` | 아니오 | 전사 언어 (예: `ko`). 비우면 자동 감지 |
| `VGM_ASR_DEVICE` | 아니오 | 로컬 Whisper를 돌릴 곳: `auto`(기본) · `cpu` · `cuda`. `auto`는 NVIDIA GPU가 있으면 GPU를 쓰고, CUDA 12 라이브러리가 없어 실패하면 경고 후 CPU로 받아 적습니다 |
| `VGM_QUESTION_ASR_MODEL` | 아니오 | 음성 질문 받아 적기. 비우면 OpenAI `gpt-4o-transcribe` (약 1초), `local`이면 위의 Whisper. API가 실패하면 자동으로 Whisper |
| `VGM_CAPTURE_CROP_Y` | 아니오 | 안경 녹화(세로 광각)를 가로 4:3으로 자를 위치. 0 위 ~ 0.5 가운데(기본) ~ 1 아래. 원본은 `data/videos/demo/`에 남음 |
| `VGM_CAPTURE_ZOOM` | 아니오 | 자를 폭. 1 = 폭 전체(기본), 1.5 = 가운데 2/3만 (물체가 더 크게) |
| `VGM_DATA_DIR` | 아니오 | 생성물을 쌓을 폴더. 기본은 `data/` |

장면 기록(기억 만들기)의 음성 인식은 단어마다 시각이 필요해서 로컬 faster-whisper를 씁니다. 처음 전사할 때 Whisper 모델을 내려받으므로(`medium`은 약 1.5GB) 첫 실행은 조금 느립니다.

### 녹화본

영상에는 사람이 찍혀 있어 저장소에 올리지 않습니다. 모든 녹화본은 `data/videos/` 한곳에 모읍니다 ([data/videos/README.md](../data/videos/README.md)).

- `expert/` 숙련자 시연 원본 (기억의 재료). 안경·웹으로 올린 영상도 서버가 여기에 보관합니다
- `study/` 실험 참가자에게 보여 줄 숙련자 영상 (문제마다 하나)
- `demo/` 데모 촬영본

촬영할 때는 대상을 부르는 단어("레버", "가운데 거", "이거")를 말하는 동안 손가락이 그 대상에 닿아 있게 하고, 단계 사이에 1초쯤 쉬고, 마지막 말 뒤에 1~2초 더 찍습니다.

## 실행

### 켜기: `vgm start`

```bash
conda activate vgm
vgm start                  # 지금의 .env로 서버를 켜고 허브를 연다. Ctrl+C로 끈다
vgm start --glasses        # 켠 뒤 실물 안경 연결: 핫스팟 (macOS)
vgm start --glasses wifi   # 켠 뒤 실물 안경 연결: 지금 Wi-Fi 그대로 (macOS)
vgm glasses [--wifi]       # 켜 둔 채로 안경 연결만 다시 (허브의 연결 버튼과 같다)
```

```
  Visually Grounded Memory

  ➜  http://127.0.0.1:8000
     API 키 있음 · gpt-6.2-astra · Whisper medium
     기억 1개 · 안경 시뮬레이터

  Ctrl+C로 끄기

  14:02  영상을 받았어요 · demo_mdi-fbcb59ce → 기억 만드는 중
  14:02  기억했어요 · MDI 설정 및 오버라이드 조정 · 3단계
```

- 터미널에 붙어 돌고, 그 뒤로는 굵직한 일(영상 받음, 기억함, 질문)만 한 줄씩 보여 줍니다. **Ctrl+C**(또는 터미널 닫기)로 서버와 안경 미러·연결을 모두 끕니다.
- `.env`는 켤 때 읽습니다. 이미 켜 둔 VGM 서버가 있으면 끄고 새로 켜므로, 키를 바꿨으면 `vgm start`를 다시 치면 됩니다. 8000번을 다른 프로그램이 쓰면 다음 빈 포트로 켭니다.
- 브라우저: macOS는 Chrome 앱 창, Linux는 기본 브라우저 (`--no-open`으로 끄기). 화면이 없는 서버(ssh 접속)면 `ssh -L 8000:localhost:8000 <서버>`로 접속해 내 컴퓨터에서 `http://localhost:8000`을 엽니다. `http://<서버 주소>:8000`으로 열면 브라우저가 웹캠·마이크를 막습니다.
- 서버만 켜려면 `vgm serve --host ::` (브라우저·안경·짧은 기록 없이). 예전 `scripts/start.sh`는 `vgm start`로 넘겨 줍니다.

허브(`/`)에는 두 가지가 있습니다: **시작하기**(→ EXPERT)와 **안경** 줄(연결 상태와 그때 필요한 버튼 하나: 연결 · 다시 연결 · 미러 띄우기, macOS). 맨 아래 작은 링크로 Study와 Developer.

```
EXPERT /expert (Capture → Represent)                NOVICE /novice (Transfer)    탭, V 키
┌ GLASSES    ┬ CAPTURE       ┬ REPRESENT     ┐      ┌ GLASSES    ┬ TRANSFER          ┐
│ 숙련자 안경  │ 설명 영상 보기  │ 기억이 만들어   │      │ 초보자 안경  │ 모의 CNC (크게)    │
│ 장면 기록하기 │ 예제·웹캠·업로드 │ 지는 과정      │      │ 묻기·예시 질문│ (/cnc)            │
└    1/3     ┴     1/3       ┴     1/3       ┘      └    1/3     ┴       2/3         ┘
```

EXPERT에서 기억이 다 만들어지면 안경의 **NOVICE로 가서 묻기**를 탭해 초보자 탭으로 넘어갑니다. 탭을 바꾸면 안경 시뮬레이터도 따라 바뀝니다 (EXPERT는 메뉴의 장면 기록하기, NOVICE는 질문하기).

### 화면

| 주소 | 화면 |
| --- | --- |
| `/` | 허브: 시작하기와 안경 연결 상태·버튼. 연결 명령은 서버가 도는 컴퓨터에서 연 경우에만, macOS에서만 |
| `/expert` · `/novice` | 본체: 위 두 탭 (탭을 바꾸면 주소도 바뀐다, 왼쪽 위 이름을 누르면 허브). 안경 칸 위 버튼으로 시뮬레이터 ↔ 실물 안경 (`?glasses=real\|sim`, `?cnc=finish\|check\|tool\|dry`로 CNC 대본). 이 창에서 누른 Enter ←→ Esc는 안경 칸으로 간다 |
| `/glasses` | 안경 시뮬레이터: 안경 앱과 같은 메뉴(질문하기·실험하기·조작 익히기·장면 기록하기)·화면·조작. 터치패드 버튼과 키보드, 글로 묻기(키가 있을 때), 웹캠으로 장면 기록 |
| `/dev` | 개발자 화면: 기억이 단계별로 채워지는 과정, 모델 응답, JSON 변화. 클립마다 ✕로 **클립과 기억을 함께 지움** (원본 영상은 `data/videos/`에 남음) |
| `/study` | 사람 실험: 참가자 표와 결과 → 학습 장면 → 퀴즈(모의 CNC + 질문 배너, 3분) → 기록 저장 (아래 "실험") |
| `/cnc` | 모의 CNC 조작반. `?scenario=finish`(데모 대본, 기본) `setup` `free`, `?debug=1` 체크리스트, `?cursor=dot` 촬영용 커서 |

예전 주소도 열립니다: `/hub` → `/`, `/?view=novice` → `/novice`.

촬영용 CNC 주소 (숙련자 영상을 다시 찍을 때, 점 커서):

| 주소 | 장면 |
| --- | --- |
| `/cnc?scenario=finish&cursor=dot` | 데모 대본: 바이스 → 싱블 → 래피드 25 → 스타트 |
| `/cnc?scenario=check&cursor=dot` | 실험 문제 1: 시작 전 점검 |
| `/cnc?scenario=tool&cursor=dot` | 실험 문제 2: 공구 교체 준비 (스핀들이 도는 상태에서 시작) |
| `/cnc?scenario=dry&cursor=dot` | 실험 문제 3: 시험 운전 준비 |
| `/cnc?scenario=free` | 대본 없이 조작반만 |

### 예제와 MOCK 모드

README 클립(`examples/demo_mdi/demo_mdi.mp4`, "이거 MDI 돌리고 여기 오버라이드 낮춘 다음에 저거 눌러")으로 기억을 만들고 묻습니다.

| | API 키 없음 (MOCK) | API 키 있음 |
| --- | --- | --- |
| 예제로 기억 만들기 | 받아 적기와 모델 응답은 `examples/demo_mdi/mock.json`(한 번 실제로 돌린 기록), 프레임 뽑기·bounding box·저장은 실제로 | 실제 Whisper와 모델 (1~2분, API 비용). "mock으로 보기"도 고를 수 있다. 이미 있으면 다시 만들기는 작은 링크로, 실제 모델은 한 번 더 확인 |
| 질문 | 예시 질문 3개만 (`vgm/example.py`의 `QUESTIONS`), 글로 묻기 칸은 숨김 | 자유 질문, 말로 묻기 |
| 내 영상 | 안 됨 (키가 필요하다고 알림) | 됨 |

- 화면: 허브 시작하기 → EXPERT 화면 CAPTURE 칸의 **예제 클립 넣기**, 단독 안경 시뮬레이터(`/glasses`)에서는 **예제로 해 보기** 카드. 위 막대에 `MOCK · API 키 없음`, 개발자 화면에서 mock으로 만든 기억에 `mock` 표시 (`memories/<clip_id>/mock`).
- 터미널: `vgm example` (키가 없으면 mock, `--mock`으로 강제)
- 예제 기억의 clip id는 영상 내용으로 정해져서(`demo_mdi-fbcb59ce`) mock으로 만들든 실제로 만들든 같은 자리에 저장됩니다.
- 프롬프트나 스키마를 바꾸면 기록이 안 맞을 수 있습니다. `tests/test_example.py`가 잡아내고, 키가 있을 때 `vgm example --record`로 다시 만듭니다.

### 명령줄

```bash
vgm example                                               # 예제로 기억 만들고 예시 질문에 답하기 (키 없으면 mock)
vgm capture data/videos/expert/cnc_demo00.mov --consent   # 클립 등록 → clip id
vgm represent <clip_id>                                   # 기억과 안내 카드 만들기
vgm conditions                                            # 규칙을 바꾼 뒤 안내 카드만 다시 (LLM 없음)
vgm ask "가공 어떻게 시작해?" --demo                         # 데모 답 (JSON)
vgm ask "싱블은 어디 있어?"                                  # 실험 답: AI는 단계·대상만 고르고 카드 그대로
vgm results                                               # 사람 실험 결과 요약
vgm start                                                 # 켜기: 허브를 열고 이 터미널에서 돈다 (위 "켜기")
vgm serve --host ::                                       # 서버만
```

## 실험

모의 CNC 조작반에서 6명이 합니다. 모두 먼저 숙련자 영상 3개를 **2 → 1 → 3** 순서로 한 번씩 보고(다시 보기 없음), 퀴즈 3개를 **1 → 2 → 3** 순서로 풉니다. 퀴즈는 "시작 전 점검을 하려면 어떻게 해야 하나요? 배운 대로 진행해 보세요." 같은 질문입니다. 퀴즈마다 조건이 하나씩이고, 조건 순서는 A·B·C의 여섯 가지 순열을 한 명씩 받습니다 (`/study`의 표, `web/study.html`의 `ASSIGN`). 시험용 TEST 줄은 결과에 넣지 않습니다.

| 조건 | 안경 |
| --- | --- |
| A 영상만 | 없음 |
| B 이미지 동시 | 안내 글과 근거 이미지를 함께 |
| C 이미지 필요할 때 | 글 먼저, 이미지는 "이미지 보기"로 |

안경 앱 메뉴에서 **실험하기**를 고릅니다. 실험자가 `/study`에서 퀴즈를 열면 서버(`/api/study/active`)가 그 문제의 기억(`study_<문제>-…`)과 조건을 정하고, 안경은 B·C로 자동으로 바뀝니다. 열린 세션이 없으면 안경에 "실험 준비 중", 조건 A면 "안경 없이 진행"이 뜹니다. 참가자 표로 돌아가면 세션이 닫힙니다.

- **RQ1 (전이):** 영상만(A) vs 안경 안내(B·C)
- **RQ2 (제시 시점):** B vs C
- 제한 시간은 퀴즈마다 3분. 참가자가 "다 했어요"를 누르거나 두 단계를 다 하면 끝납니다.
- 문제 3개는 모두 지시 2개, 지시마다 버튼 하나: ① 시작 전 점검 (문 닫기 → 쿨런트 오토) ② 공구 교체 준비 (스핀들 정지 → 매거진 한 칸) ③ 시험 운전 준비 (드라이런 → 옵스탑)
- 지표: 완료 여부, 걸린 시간, **오류** = 지금 눌러야 할 정답이 아닌 조작(조작반 버튼·조그·핸들·손잡이·비상정지)마다 1회. 화면 키는 세지 않습니다.
- 기록은 `data/study/records/<참가자>/cnc-<문제>-<시각>.json`, 요약은 `vgm results`와 실험 화면(`/study`) 참가자 표 아래 결과.

## 파일 구조

```
Visually-Grounded-Memory/
├── docs/                     GUIDE, ARCHITECTURE, GLASSES_BASICS, GLASSES_APP, media/(README 그림), demo_cnc·study_tasks/(촬영 안내 그림)
├── src/vgm/
│   ├── cli.py                `vgm` 명령
│   ├── start.py              `vgm start`: 켜기 (허브 열기, 짧은 기록, Ctrl+C로 끄기, 안경 연결)
│   ├── config.py             .env 읽기, 데이터 폴더 경로
│   ├── schemas.py            단계 사이의 데이터 계약 (Clip, Transcript, Step, ClipMemory, HudResponse …)
│   ├── memory_store.py       기억 저장과 읽기 (data/memories/<clip_id>/)
│   ├── presentation.py       기억 → 안내 카드 (물체 이름을 밝힌 글 + 박스 이미지)
│   ├── capture/intake.py     ① 영상을 클립으로 등록
│   ├── represent/            ② 클립 → 기억 (전사, 단계 정리, 후보 프레임, 대상 찾기, 위치 찾기·빨간 상자)
│   ├── transfer/             ③ answer.py 실험 답 (고르기만) · demo.py 데모 답과 안내 문장 (전문용어 괄호 풀이)
│   ├── verify/results.py     ④ 사람 실험 결과 요약 (RQ1, RQ2)
│   ├── study/records.py      실험 세션 기록 저장·읽기
│   ├── providers/            llm.py (OpenAI 호환) · asr.py (Whisper, 받아 적기 API)
│   ├── server/               FastAPI 서버: app.py(조립·화면) · clips.py(올리기·기억 만들기) · ask.py(질문) ·
│   │                         study.py(실험) · events.py(실시간) · hub.py(허브의 안경 연결) · videos.py(ffmpeg)
│   └── web/                  화면: hub.html(/) · app.html(/expert, /novice) · glasses.html · dev.html · study.html · cnc.html
├── scripts/
│   ├── start.sh              예전 켜는 방법 (vgm start로 넘겨 준다)
│   └── rokid.sh              안경 무선 연결 (핫스팟/Wi-Fi), 상태, 끄기
├── glasses/                  안경 앱 (Rokid Glasses, 안드로이드·코틀린). cd glasses && ./gradlew installDebug
│   └── app/src/main/java/…   MainActivity(메뉴·화면) · Hud(그리기) · Server(API) · Recorders(녹화·녹음)
├── examples/demo_mdi/        예제: README 클립(demo_mdi.mp4)과 MOCK 기록(mock.json). vgm example
├── tests/                    pytest. 가짜 ASR·LLM으로 API 키 없이 돈다. test_example(MOCK) · test_browser(화면) · test_live(실제 API, VGM_LIVE=1)
└── data/
    ├── videos/               녹화본 한곳: expert/ study/ demo/          ← 올리지 않음
    ├── clips/<clip_id>/      등록된 영상(연결), 전사, 후보 프레임, 처리 기록 ← 생성물
    ├── memories/<clip_id>/   기억: memory.json, scene.json, frames/(근거와 .box.jpg), conditions/guide.json, demo.json
    ├── study/records/        실험 세션 기록                             ← 개인 정보, 올리지 않음
    └── _backup/<날짜>/       지난 데이터                                ← 올리지 않음
```

지난 코드(옛 실험 장치: 3D 모의 장비, VLM 평가, 버전 1~5, PC 클라이언트)는 `_backup/20261122/`에 있습니다. `_backup/` 폴더는 모두 `.gitignore`로 빠져 있습니다.

## 모델 바꾸기

- **LLM:** OpenAI 호환이면 `.env`의 `OPENAI_BASE_URL`과 모델 이름만 바꿉니다. 다른 형식의 API는 `src/vgm/providers/llm.py`에 `MultimodalLLM`(`generate(system, user, schema, images)`)을 구현합니다.
- **ASR:** 다른 엔진은 `src/vgm/providers/asr.py`에 `Transcriber`(`transcribe(audio_path) -> Transcript`)를 구현합니다.
