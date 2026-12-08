# Visually Grounded Memory

[![KAIST 2026 XR·AI 윈터스쿨 해커톤 우수상](https://img.shields.io/badge/KAIST_XR%C2%B7AI_%ED%95%B4%EC%BB%A4%ED%86%A4_2026-%EC%9A%B0%EC%88%98%EC%83%81-f2b705)](https://meta.kaist.ac.kr/board/post/2389/?lang=ko)
[![발표 자료 PDF](https://img.shields.io/badge/%EB%B0%9C%ED%91%9C_%EC%9E%90%EB%A3%8C-PDF-e5484d)](docs/presentation.pdf)

**한 번 들은 설명으로, 복잡한 장비를 혼자 다룰 수 있을까?**

초보자가 쓴 스마트 안경(Rokid Glasses)이 숙련자의 설명을 1인칭 영상으로 캡처해 step 단위 memory로 구조화하고, 혼자 작업할 때 같은 안경이 그 memory로 안내합니다.

KAIST 2026 XR·AI 윈터스쿨 해커톤 우수상 (대한전자공학회 컴퓨터소사이어티 회장상)

![숙련자의 설명이 step 단위 memory가 되고, 안경 HUD 안내로 전달되는 과정](docs/media/overview.gif)

## 개요

버튼과 다이얼이 많은 장비는 숙련자의 설명을 한 번 듣는 것만으로 혼자 다루기 어렵습니다. 예를 들어 CNC 조작반 앞에서 숙련자는 "이거 MDI로 돌리고, 여기 오버라이드 낮춘 다음에 저거 눌러"처럼 설명하고, 이 한 문장에는 세 가지 어려움이 있습니다.

| | 문제 | 처리 |
| --- | --- | --- |
| P1 절차 | 여러 단계를 한 번에 말한다 | step 단위로 구조화 |
| P2 지시어 | "이거", "저거"가 무엇인지 남지 않는다 | 발화 시점 프레임에서 visual grounding, bounding box 저장 |
| P3 용어 | MDI, 오버라이드 같은 현장 약어 | 안내 문장에 용어 풀이 추가 |

## 동작 방식

### 1. Capture

숙련자가 설명하는 동안 초보자가 쓴 안경(또는 웹캠)이 1인칭 영상으로 녹화하고, 음성을 word-level timestamp와 함께 전사합니다 (faster-whisper).

![숙련자가 "이거"라고 말하며 MDI 버튼을 가리키는 장면](docs/media/stages/1-capture.jpg)

### 2. Represent

전사를 step 단위로 구조화하고, 지시어("이거", "저거") 발화 시점의 프레임에서 대상을 visual grounding해 bounding box와 함께 `memory.json`에 저장합니다 (multimodal LLM).

![지시어마다 grounding된 대상과 bounding box가 memory.json에 쌓이는 과정](docs/media/stages/2-represent.gif)

### 3. Transfer

혼자 작업하다 막히면 초보자가 안경에 질문합니다. LLM이 질문을 해당 memory와 step으로 라우팅하고, step별 안내와 grounding 이미지(bounding box)를 안경 HUD에 표시합니다.

![데모 화면: 안경 시뮬레이터의 안내를 보며 모의 CNC를 조작한다](docs/media/stages/3-transfer.gif)

### 4. Verify

안경 안내가 숙련자 영상을 다시 보는 것보다 과제 수행에 도움이 되는지(A 영상만 vs B·C 안경 안내), grounding 이미지를 언제 보여 줄지(B 동시 vs C on-demand)를 모의 CNC 과제의 완료율 · 소요 시간 · 오류 수로 측정합니다 (user study).

![User study 화면: 참가자와 과제 선택](docs/media/stages/4-experiment.png)

## 기능

- **안경 앱** (Android, Kotlin): 데모 · 실험 · 조작 익히기 · 장면 기록하기
- **안경 시뮬레이터** (`/glasses`): 안경 앱과 같은 메뉴·화면·조작을 웹에서. 장면 기록은 웹캠
- **데모 화면** (`/`): 안경 HUD · memory 생성 과정 · 모의 CNC를 한 화면에
- **모의 CNC 조작반** (`/cnc`): 실험과 데모에 쓰는 가상 장비
- **User study** (`/study`): 조건 A · B · C 배정(counterbalancing), 완료율 · 소요 시간 · 오류 수 기록
- **개발자 화면** (`/dev`): 파이프라인 단계별 모델 입력·출력과 memory JSON diff

## 빠른 시작

필요한 것: macOS, [conda](https://docs.conda.io/), OpenAI 호환 API 키 (vision 입력과 structured outputs 지원)

```bash
conda env create -f environment.yml
conda activate vgm
cp .env.example .env          # OPENAI_API_KEY, VGM_LLM_MODEL
pytest                        # API 키 없이 실행된다
scripts/start.sh --no-glasses # 서버를 켜고 http://127.0.0.1:8000/ 을 연다
```

안경을 쓸 때는 `scripts/start.sh` (핫스팟 연결) 또는 `scripts/start.sh --wifi`. 설정, 명령줄, 실험 진행은 [docs/GUIDE.md](docs/GUIDE.md)에 있습니다.

## 구조

```
src/vgm/
  capture/  represent/  transfer/  verify/   파이프라인 단계
  providers/                                 LLM (OpenAI 호환), ASR (faster-whisper)
  server/                                    FastAPI
  web/                                       웹 화면
glasses/                                     Rokid 안경 앱
scripts/                                     실행·안경 연결 스크립트
tests/                                       pytest (mock ASR·LLM)
docs/                                        문서, README 그림
```

## 문서

- [GUIDE.md](docs/GUIDE.md): 설치, 설정, 화면, CLI, user study 진행
- [ARCHITECTURE.md](docs/ARCHITECTURE.md): 파이프라인, 프롬프트, 데이터 구조
- [GLASSES_APP.md](docs/GLASSES_APP.md): 안경 앱 빌드, 설치, 연결, 디버깅
- [GLASSES_BASICS.md](docs/GLASSES_BASICS.md): 안경 앱 구조 입문
- [presentation.pdf](docs/presentation.pdf): 해커톤 발표 자료

녹화 영상, 생성된 memory, user study 기록은 저장소에 포함하지 않습니다.
