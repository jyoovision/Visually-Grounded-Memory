# Visually Grounded Memory

[![KAIST 2026 XR·AI 윈터스쿨 해커톤 우수상](https://img.shields.io/badge/KAIST_XR%C2%B7AI_%ED%95%B4%EC%BB%A4%ED%86%A4_2026-%EC%9A%B0%EC%88%98%EC%83%81-f2b705)](https://meta.kaist.ac.kr/board/post/2389/?lang=ko)
[![발표 자료 PDF](https://img.shields.io/badge/%EB%B0%9C%ED%91%9C_%EC%9E%90%EB%A3%8C-PDF-e5484d)](docs/presentation.pdf)

**한 번 들은 설명으로, 복잡한 장비를 혼자 다룰 수 있을까?**

숙련자의 말과 그 순간의 장면을 단계별 기억으로 묶어, 초보자에게 스마트 안경(Rokid Glasses)으로 전달합니다.

KAIST 2026 XR·AI 윈터스쿨 해커톤 우수상 (대한전자공학회 컴퓨터소사이어티 회장상)

![숙련자의 설명이 단계별 기억이 되고, 안경 안내로 전달되는 과정](docs/media/overview.gif)

## 개요

버튼과 다이얼이 많은 장비는 숙련자의 설명을 한 번 듣는 것만으로 혼자 다루기 어렵습니다. 예를 들어 CNC 조작반 앞에서 숙련자는 "이거 MDI로 돌리고, 여기 오버라이드 낮춘 다음에 저거 눌러"처럼 설명하고, 이 한 문장에는 세 가지 어려움이 있습니다.

| | 문제 | 처리 |
| --- | --- | --- |
| P1 절차 | 여러 단계를 한 번에 말한다 | 단계별로 나눠 저장 |
| P2 지시어 | "이거", "저거"가 무엇인지 남지 않는다 | 말한 시각의 프레임에서 대상을 찾아 상자로 표시 |
| P3 용어 | MDI, 오버라이드 같은 현장 약어 | 안내 문장에 짧은 풀이를 붙임 |

## 동작 방식

### 1. Capture

숙련자가 안경(또는 웹캠)으로 설명을 녹화합니다. 말은 단어마다 시각과 함께 받아 적습니다 (faster-whisper).

![숙련자가 "이거"라고 말하며 MDI 버튼을 가리키는 장면](docs/media/stages/1-capture.jpg)

### 2. Represent

단계를 나누고, "이거"·"저거"를 말한 시각의 프레임에서 대상을 찾아 상자를 그린 뒤 `memory.json`에 저장합니다 (LLM).

![지시어마다 대상과 상자가 정해지고 memory.json이 쌓이는 과정](docs/media/stages/2-represent.gif)

### 3. Transfer

초보자가 안경에 물으면 맞는 기억을 찾아 단계별 안내와 근거 이미지를 보여 줍니다.

![데모 화면: 안경 시뮬레이터의 안내를 보며 모의 CNC를 조작한다](docs/media/stages/3-transfer.gif)

### 4. Verify

모의 CNC에서 조건 A(영상만) · B(안내와 이미지 함께) · C(이미지는 요청할 때)로 완료율·시간·오류를 기록하는 실험 화면입니다.

![실험 화면: 참가자와 퀴즈 고르기](docs/media/stages/4-experiment.png)

## 기능

- **안경 앱** (Android, Kotlin): 데모 · 실험 · 조작 익히기 · 장면 기록하기
- **안경 시뮬레이터** (`/glasses`): 안경 앱과 같은 메뉴·화면·조작을 웹에서. 장면 기록은 웹캠
- **데모 화면** (`/`): 안경 · 기억 생성 과정 · 모의 CNC를 한 화면에
- **모의 CNC 조작반** (`/cnc`): 실험과 데모에 쓰는 가상 장비
- **사람 실험** (`/study`): 조건 A(영상만) · B(안내와 이미지 함께) · C(이미지는 요청할 때). 완료율 · 걸린 시간 · 오류 수 기록
- **개발자 화면** (`/dev`): 단계별 모델 입력·출력과 기억 JSON 변화

## 빠른 시작

필요한 것: macOS, [conda](https://docs.conda.io/), OpenAI 호환 API 키 (이미지 입력과 JSON 스키마 응답 지원)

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
tests/                                       pytest (가짜 ASR·LLM 사용)
docs/                                        문서, README 그림
```

## 문서

- [GUIDE.md](docs/GUIDE.md): 설치, 설정, 화면, 명령줄, 실험 진행
- [ARCHITECTURE.md](docs/ARCHITECTURE.md): 파이프라인, 프롬프트, 데이터 구조
- [GLASSES_APP.md](docs/GLASSES_APP.md): 안경 앱 빌드, 설치, 연결, 디버깅
- [GLASSES_BASICS.md](docs/GLASSES_BASICS.md): 안경 앱 구조 입문
- [presentation.pdf](docs/presentation.pdf): 해커톤 발표 자료

녹화 영상, 생성된 기억, 실험 기록은 저장소에 포함하지 않습니다.
