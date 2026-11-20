# Visually Grounded Memory

숙련자가 장비 앞에서 "먼저 이거 올리고, 그 옆에 있는 거 돌려"처럼 가리키며 설명한 절차를, 그 말을 하던 순간의 장면과 연결해 **단계별 기억**으로 만듭니다. 나중에 초보자가 "실험 어떻게 시작하라고 했지?"라고 물으면 단계 목록을, "냉각 팬은 어떤 거였지?"라고 물으면 그 단계와 근거 이미지를 안경 화면에 보여 줍니다.

| 문서 | 내용 |
| --- | --- |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | 작동 원리와 파이프라인 (다이어그램, 단계별 설명) |
| [docs/SCENARIO.md](docs/SCENARIO.md) | 시연 영상 하나가 Capture → Represent → Transfer → Verify를 거치는 실제 예시 |
| [client/README.md](client/README.md) | 서버 API와 명령줄 클라이언트 |

## 설치

### 필요한 것

- macOS 또는 Linux
- [conda](https://docs.conda.io/) (Miniconda로 충분합니다)
- OpenAI 호환 API 키. 이미지 입력과 structured outputs(JSON 스키마 응답)를 지원하는 모델이어야 합니다.

ffmpeg와 Python 3.11은 conda 환경에 함께 설치되므로 따로 깔지 않아도 됩니다.

> **Windows는 아직 확인하지 않았습니다.** macOS에서만 실행해 봤습니다. Windows에서 설치하면 아래를 확인하고 결과를 알려 주세요.
>
> - 명령은 Anaconda Prompt(또는 `conda init powershell`을 한 PowerShell)에서 실행합니다. `cp .env.example .env` 대신 `copy .env.example .env`를 씁니다.
> - `pytest`가 모두 통과하는지. 특히 `tests/test_server.py`의 webm → mp4 변환 테스트가 실패하면 conda ffmpeg에 H.264 인코더(libx264)가 없는 것입니다. 이 경우 웹캠 녹화 업로드만 안 되고, mp4/mov 파일은 문제없습니다. `ffmpeg -hide_banner -encoders | findstr libx264`로 확인할 수 있습니다.
> - 같은 클립의 기억을 다시 만들 때 `represent` 단계에서 파일 이름 바꾸기 오류가 나는지. Windows는 열려 있는 파일을 지우지 못해서, 서버가 그 클립의 이미지를 보내는 순간과 겹치면 실패할 수 있습니다.

### 순서

```bash
git clone <저장소 주소>
cd Visually-Grounded-Memory

conda env create -f environment.yml   # Python 3.11 + ffmpeg + 이 패키지(-e .[dev])
conda activate vgm

cp .env.example .env                  # 값 채우기 (아래 표)
pytest                                # 설치 확인. API 키 없이 돌아갑니다
```

`environment.yml`이 이 저장소를 편집 가능 모드(`pip install -e .[dev]`)로 설치하므로, 코드를 고치면 다시 설치하지 않아도 바로 반영됩니다. 의존성(`pyproject.toml`)을 바꾼 뒤에는 `pip install -e '.[dev]'`를 다시 실행합니다.

### `.env`

| 변수 | 필수 | 설명 |
| --- | --- | --- |
| `OPENAI_API_KEY` | 예 | LLM API 키 |
| `VGM_LLM_MODEL` | 예 | 단계 정리, 대상 찾기, 질문 고르기, RQ1 풀이에 쓰는 모델. `gpt-6.2-astra` 권장: `gpt-5.4-mini`는 단계를 잘게 쪼개거나 합쳤습니다 |
| `VGM_BOX_MODEL` | 권장 | 물체 위치(사각형)를 찾는 데만 쓰는 모델. 비우면 `VGM_LLM_MODEL`을 씁니다. `gpt-5.4-mini`는 사각형이 물체에서 벗어났고 `gpt-6.2-astra`는 맞았습니다 |
| `OPENAI_BASE_URL` | 아니오 | OpenAI가 아닌 호환 서버를 쓸 때만 |
| `VGM_ASR_MODEL` | 아니오 | Whisper 크기: `tiny` / `base` / `small`(기본) / `medium`(권장) / `large-v3`. `small`은 "덮개"를 "덥게"로, 문장 끝 "안 돼"를 빠뜨린 적이 있습니다 |
| `VGM_ASR_LANGUAGE` | 아니오 | 전사 언어 (예: `ko`). 비우면 자동 감지 |
| `VGM_DATA_DIR` | 아니오 | 생성물을 쌓을 폴더. 기본은 `data/` |

음성 인식은 로컬 faster-whisper라 키가 필요 없습니다. 처음 전사할 때 Whisper 모델을 내려받으므로(`medium`은 약 1.5GB) 첫 실행은 조금 느립니다.

### 샘플 영상

영상에는 사람이 찍혀 있어 저장소에 올리지 않습니다. 시연 영상(`test_demo00.MOV` 등)은 따로 받아 `data/samples/`에 넣습니다. 직접 찍은 영상을 써도 됩니다.

촬영할 때는 조작할 대상을 부르는 단어("레버", "가운데 거", "이거")를 말하는 동안 손가락이 그 대상에 닿아 있게 하고, 단계 사이에 1초쯤 쉬고, 마지막 말 뒤에 1~2초 더 찍습니다.

## 실행

### 명령줄

```bash
vgm capture data/samples/test_demo00.MOV --consent      # 클립 등록 → clip id 출력
vgm represent <clip_id>                                 # 절차 기억과 RQ1 조건 파일 3개 생성
vgm ask "실험 어떻게 시작하라고 했지?"                    # 안경 화면용 응답 (JSON)
vgm ask "냉각 팬은 어떤 거였지?" --presentation text_only  # 보여 주는 방식, --clip으로 클립 지정
vgm verify rq1 [--repeats 3] [--model ...]              # 표 1: 기억을 모르는 VLM이 객관식 문제를 조건별로 풂
vgm verify rq2                                          # 표 2: 사용자 페이지에서 저장한 참가자 기록 집계
```

### 서버와 웹 페이지

```bash
vgm serve                    # http://127.0.0.1:8000
vgm serve --host 0.0.0.0     # 같은 네트워크의 다른 기기(안경, 휴대폰)에서 접속할 때
```

| 주소 | 페이지 |
| --- | --- |
| `/?v=1` ~ `/?v=5` | 사용자 페이지. 웹캠으로 녹화해 보내고, 글이나 음성으로 물으면 안경 HUD 모양으로 단계 목록이나 한 단계를 보여 줍니다. 버전은 아래 표 |
| `/dev` | 개발자 페이지. 영상이 들어오면 기억이 단계별로 채워지는 과정과 모델 응답, JSON 변화를 보여 줍니다 |

| 버전 | 한 단계 화면 | 실험 | 조건 파일 |
| --- | --- | --- | --- |
| 1 텍스트만 | 숙련자가 한 말에서 온 문장 ("이 3개 중에 가운데 거 오른쪽으로 돌린다") | RQ1 | `text_only` |
| 2 이미지만 | 근거 이미지(박스 없음)와 단계 번호 | RQ1 | `image_only` |
| 3 그라운딩 | 물체를 밝힌 문장 ("가운데 회전 스위치: 오른쪽으로 돌린다") + 박스 이미지 | RQ1 | `grounded` |
| 4 동시 | 3과 같은 내용을 처음부터 함께 | RQ2 | `grounded` |
| 5 점진 | 문장 먼저, "이미지 보기"를 누르면 박스 이미지 | RQ2 | `grounded` |

3과 4는 보여 주는 내용이 같지만, 화면에서는 RQ1의 한 조건(3)과 RQ2의 "동시" 조건(4)으로 따로 둡니다. 페이지 위쪽 버전 선택도 RQ1(1~3)과 RQ2(4~5)로 나뉘어 있습니다.

절차 목록은 모든 버전에서 텍스트만 보여 줍니다(안경 화면이 작아서). 모든 버전에 단계별 안내(완료 체크, "다음" 버튼)가 있고, RQ2 참가자 기록(문제 풀이, 선호도) 칸은 4, 5에만 있습니다.

브라우저는 `localhost`(또는 `127.0.0.1`)나 https 주소에서만 웹캠을 켭니다. 다른 기기에서 http로 접속하면 웹캠 대신 파일 선택으로 올려야 합니다.

명령줄 클라이언트(`client/vgm_client.py`)로도 같은 API를 부를 수 있습니다. [client/README.md](client/README.md)를 보세요.

## 파일 구조

```
Visually-Grounded-Memory/
├── README.md
├── environment.yml           conda 환경 (Python 3.11, ffmpeg, 이 패키지)
├── pyproject.toml            의존성과 `vgm` 명령 등록
├── .env.example              설정 견본. .env로 복사해 채움 (.env는 올리지 않음)
│
├── docs/
│   ├── ARCHITECTURE.md       작동 원리와 파이프라인
│   └── SCENARIO.md           시연 영상 하나의 Capture → Verify 예시
│
├── src/vgm/
│   ├── cli.py                `vgm` 명령 (capture / represent / ask / verify / serve)
│   ├── config.py             .env와 환경변수 읽기, 데이터 폴더 경로
│   ├── schemas.py            단계 사이의 데이터 계약 (Clip, Transcript, Step, ClipMemory, HudResponse …)
│   ├── memory_store.py       기억 저장과 읽기 (data/memories/<clip_id>/)
│   ├── presentation.py       기억 → RQ1 조건 3개(텍스트만/이미지만/그라운딩)의 화면 내용 규칙
│   ├── ffmpeg.py             ffmpeg / ffprobe 실행
│   │
│   ├── capture/
│   │   └── intake.py         ① 영상을 클립으로 등록 (길이, 음성 유무, 동의)
│   ├── represent/            ② 클립 → 기억
│   │   ├── build.py          진입 함수 build_memories: 아래 단계를 순서대로 부르고 저장
│   │   ├── transcribe.py     음성 추출 + 전사 (단어 시각 포함)
│   │   ├── steps.py          전사를 순서 있는 단계와 주의사항으로 정리, "가리킨 말" 찾기 (LLM)
│   │   ├── frames.py         가리킨 말을 하던 구간에서 후보 프레임 추출
│   │   ├── grounding.py      후보 프레임에서 물체와 근거 프레임 고르기 (LLM, 이미지)
│   │   └── boxes.py          근거 프레임에서 물체 위치(사각형) 찾기와 그리기 (LLM, 이미지)
│   ├── transfer/
│   │   └── answer.py         ③ 질문 → 절차나 단계 고르기 → 보여 주는 방식대로 화면 내용
│   ├── verify/
│   │   ├── rq1.py            ④ 표 1: 조건별 화면 내용만 주고 VLM에 객관식 문제 풀게 하기
│   │   └── rq2.py            ④ 표 2: 참가자 기록(동시/점진) 저장과 집계
│   ├── providers/
│   │   ├── llm.py            OpenAI 호환 멀티모달 LLM (다른 제공자는 여기서 교체)
│   │   └── asr.py            faster-whisper 음성 인식 (다른 엔진은 여기서 교체)
│   │
│   ├── server.py             FastAPI 서버: 영상 업로드, 질문(글·음성), 실시간 이벤트(SSE), RQ2 기록
│   ├── app.html              사용자 페이지 (/)
│   └── dev.html              개발자 페이지 (/dev)
│
├── client/
│   ├── vgm_client.py         안경 대신 HTTP로 서버를 부르는 명령줄 클라이언트
│   └── README.md             서버 API 문서
│
├── tests/                    pytest. 가짜 ASR·LLM을 써서 API 키 없이 돈다
│   ├── fakes.py              가짜 ASR·LLM과 미리 정해 둔 모델 응답
│   ├── conftest.py           공용 fixture (빈 데이터 폴더, 3초짜리 테스트 영상)
│   ├── test_pipeline.py      Capture → Represent → Transfer → Verify (RQ1, RQ2)
│   ├── test_server.py        서버 API, 업로드 변환, 음성 질문, 이벤트, RQ2 기록
│   ├── test_llm_provider.py
│   └── test_config.py
│
└── data/
    ├── eval/rq1/<clip_id>.json  클립별 RQ1 객관식 문제와 정답 (사람이 정함) ← 저장소에 있음
    ├── eval/rq1_report.json  vgm verify rq1 결과                     ← 생성물, 올리지 않음
    ├── eval/rq2/             RQ2 참가자 기록 (세션마다 JSON)          ← 사람의 응답, 올리지 않음
    ├── samples/              시연 영상                               ← 올리지 않음
    ├── clips/<clip_id>/      등록된 영상, 전사, 후보 프레임 ← 생성물, 올리지 않음
    └── memories/<clip_id>/   클립 하나의 기억 전부                    ← 생성물, 올리지 않음
        ├── memory.json       기억 원본 (단계, 주의사항, 가리킨 말·물체·근거 프레임·박스)
        ├── scene.json        물체 목록 (짧은 이름, 설명)
        ├── frames/           근거 프레임 s1-0.jpg와 박스를 그린 s1-0.box.jpg
        └── conditions/       RQ1 조건별 화면 내용: text_only.json, image_only.json, grounded.json
    _backup/<날짜>/           지난 클립·기억·결과를 옮겨 두는 곳 (clips, samples, memories, eval) ← 올리지 않음
```

`data/` 아래 생성물과 영상, `.env`, 모든 `_backup/` 폴더는 `.gitignore`로 빠져 있습니다. 더 쓰지 않는 클립은 `clips/`, `memories/`에서 그 클립 폴더를 `data/_backup/<날짜>/` 아래 같은 이름의 폴더로 옮기면 됩니다. 코드는 `_backup`을 읽지 않습니다. 새로 clone하면 `data/eval/rq1/`만 있고, 나머지는 위 명령을 실행하면 만들어집니다. 문제 파일의 `clip_id`는 영상 내용으로 정해지므로, 같은 영상 파일을 등록하면 같은 id가 나옵니다.

## 모델 바꾸기

- **LLM:** OpenAI 호환이면 `.env`의 `OPENAI_BASE_URL`과 모델 이름만 바꿉니다. 다른 형식의 API는 `src/vgm/providers/llm.py`에 `MultimodalLLM`(`generate(system, user, schema, images)`)을 구현합니다.
- **ASR:** 다른 엔진은 `src/vgm/providers/asr.py`에 `Transcriber`(`transcribe(audio_path) -> Transcript`)를 구현합니다.
