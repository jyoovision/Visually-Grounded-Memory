# Visually Grounded Memory

대화 중 "이거", "그 옆에 있는 거"처럼 눈으로 봐야 알 수 있는 지시를, 그 말을 하던 순간의 장면과 연결해 기억하고, 나중에 질문하면 근거 이미지와 함께 답합니다.

| 문서 | 내용 |
| --- | --- |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | 작동 원리와 파이프라인 (다이어그램, 단계별 설명) |
| [docs/SCENARIO.md](docs/SCENARIO.md) | 영상 하나가 Capture → Represent → Transfer → Verify를 거치는 실제 예시 |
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
| `VGM_LLM_MODEL` | 예 | 요청 정리, 대상 찾기, 질문 답변에 쓰는 모델 (예: `gpt-5.4-mini`) |
| `VGM_BOX_MODEL` | 권장 | 물체 위치(사각형)를 찾는 데만 쓰는 모델. 비우면 `VGM_LLM_MODEL`을 씁니다. `gpt-5.4-mini`는 사각형이 물체에서 벗어났고 `gpt-6.2-astra`는 맞았습니다 |
| `OPENAI_BASE_URL` | 아니오 | OpenAI가 아닌 호환 서버를 쓸 때만 |
| `VGM_ASR_MODEL` | 아니오 | Whisper 크기: `tiny` / `base` / `small`(기본) / `medium` / `large-v3` |
| `VGM_ASR_LANGUAGE` | 아니오 | 전사 언어 (예: `ko`). 비우면 자동 감지 |
| `VGM_DATA_DIR` | 아니오 | 생성물을 쌓을 폴더. 기본은 `data/` |

음성 인식은 로컬 faster-whisper라 키가 필요 없습니다. 처음 전사할 때 Whisper 모델을 내려받으므로 첫 실행은 조금 느립니다.

### 샘플 영상

영상에는 사람이 찍혀 있어 저장소에 올리지 않습니다. 샘플 영상(`test_sample00.MOV`, `test_sample01.MOV`)은 따로 받아 `data/samples/`에 넣습니다. 직접 찍은 영상을 써도 됩니다.

## 실행

### 명령줄

```bash
vgm capture data/samples/test_sample01.MOV --consent   # 클립 등록 → clip id 출력
vgm represent <clip_id>                                # 기억 생성 (두 조건)
vgm ask "누르면 안 된다고 한 버튼이 어떤 거였지?"        # 안경 화면용 응답 (JSON)
vgm ask "..." --condition audio_only --clip <clip_id>  # 조건, 클립 지정
vgm verify                                             # 평가 사례의 두 조건 답을 data/eval/report.json에 모음
```

### 서버와 웹 페이지

```bash
vgm serve                    # http://127.0.0.1:8000
vgm serve --host 0.0.0.0     # 같은 네트워크의 다른 기기(안경, 휴대폰)에서 접속할 때
```

| 주소 | 페이지 |
| --- | --- |
| `/` | 사용자 페이지. 웹캠으로 녹화해 보내고, 질문하면 안경 HUD 모양으로 답과 근거 이미지를 보여 줍니다 |
| `/dev` | 개발자 페이지. 영상이 들어오면 기억이 단계별로 채워지는 과정과 모델 응답, JSON 변화를 보여 줍니다 |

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
│   └── SCENARIO.md           Capture → Verify 예시
│
├── src/vgm/
│   ├── cli.py                `vgm` 명령 (capture / represent / ask / verify / serve)
│   ├── config.py             .env와 환경변수 읽기, 데이터 폴더 경로
│   ├── schemas.py            단계 사이의 데이터 계약 (Clip, Transcript, ClipMemory, HudResponse …)
│   ├── memory_store.py       기억 저장과 읽기 (data/memories/)
│   ├── ffmpeg.py             ffmpeg / ffprobe 실행
│   │
│   ├── capture/
│   │   └── intake.py         ① 영상을 클립으로 등록 (길이, 음성 유무, 동의)
│   ├── represent/            ② 클립 → 기억
│   │   ├── build.py          진입 함수 build_memories: 아래 단계를 순서대로 부르고 저장
│   │   ├── transcribe.py     음성 추출 + 전사 (단어 시각 포함)
│   │   ├── requests.py       전사에서 요청과 "가리킨 말" 찾기 (LLM)
│   │   ├── frames.py         가리킨 말을 하던 구간에서 후보 프레임 추출
│   │   ├── grounding.py      후보 프레임에서 물체와 근거 프레임 고르기 (LLM, 이미지)
│   │   └── boxes.py          근거 프레임에서 물체 위치(사각형) 찾기와 그리기 (LLM, 이미지)
│   ├── transfer/
│   │   └── answer.py         ③ 질문 → 기억 검색 → 안경 화면용 응답
│   ├── verify/
│   │   └── evaluate.py       ④ 같은 질문을 두 조건에 던져 답 모으기, 채점 집계
│   ├── providers/
│   │   ├── llm.py            OpenAI 호환 멀티모달 LLM (다른 제공자는 여기서 교체)
│   │   └── asr.py            faster-whisper 음성 인식 (다른 엔진은 여기서 교체)
│   │
│   ├── server.py             FastAPI 서버: 영상 업로드, 질문, 실시간 이벤트(SSE)
│   ├── app.html              사용자 페이지 (/)
│   └── dev.html              개발자 페이지 (/dev)
│
├── client/
│   ├── vgm_client.py         안경 대신 HTTP로 서버를 부르는 명령줄 클라이언트
│   └── README.md             서버 API 문서
│
├── tests/                    pytest. 가짜 ASR·LLM을 써서 API 키 없이 돈다
│   ├── test_pipeline.py      Capture → Represent → Transfer → Verify
│   ├── test_server.py        서버 API, 업로드 변환, 이벤트
│   ├── test_llm_provider.py
│   └── test_config.py
│
└── data/
    ├── eval/cases.json       평가 사례 (질문과 ground truth)        ← 저장소에 있음
    ├── samples/              샘플 영상                               ← 올리지 않음
    ├── clips/<clip_id>/      등록된 영상, 전사, 추출한 프레임         ← 생성물, 올리지 않음
    ├── memories/             기억 (조건별 JSON, 근거 프레임)          ← 생성물, 올리지 않음
    └── eval/report.json      vgm verify 결과                         ← 생성물, 올리지 않음
```

`data/` 아래 생성물과 영상, `.env`는 `.gitignore`로 빠져 있습니다. 새로 clone하면 `data/eval/cases.json`만 있고, 나머지는 위 명령을 실행하면 만들어집니다.

## 모델 바꾸기

- **LLM:** OpenAI 호환이면 `.env`의 `OPENAI_BASE_URL`과 모델 이름만 바꿉니다. 다른 형식의 API는 `src/vgm/providers/llm.py`에 `MultimodalLLM`(`generate(system, user, schema, images)`)을 구현합니다.
- **ASR:** 다른 엔진은 `src/vgm/providers/asr.py`에 `Transcriber`(`transcribe(audio_path) -> Transcript`)를 구현합니다.
