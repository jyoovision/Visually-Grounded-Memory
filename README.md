<p align="center">
  <img src="docs/media/banner.png" alt="Visually Grounded Memory" width="100%">
</p>

<p align="center">
  <a href="https://meta.kaist.ac.kr/board/post/2389/?lang=ko"><img src="https://img.shields.io/badge/%F0%9F%8F%85_KAIST_XR%C2%B7AI_Hackathon_2026-Excellence_Award-f2b705?style=for-the-badge&labelColor=black" alt="KAIST 2026 XR·AI Winter School Hackathon, Excellence Award"></a>
  <a href="docs/presentation.pdf"><img src="https://img.shields.io/badge/Slides-PDF-e5484d?style=for-the-badge&labelColor=black&logo=adobeacrobatreader&logoColor=white" alt="발표 자료 PDF"></a>
  <a href="glasses/"><img src="https://img.shields.io/badge/Rokid-Kotlin-7F52FF?style=for-the-badge&labelColor=black&logo=kotlin&logoColor=white" alt="Rokid 안경 앱 (Android, Kotlin)"></a>
  <a href="pyproject.toml"><img src="https://img.shields.io/badge/Python-3.11-3776AB?style=for-the-badge&labelColor=black&logo=python&logoColor=white" alt="Python 3.11"></a>
</p>

> **한 번 들은 설명으로, 복잡한 장비를 혼자 다룰 수 있을까?**
>
> 초보자가 쓴 스마트 안경(Rokid Glasses)이 숙련자의 설명을 1인칭 영상으로 캡처해 step 단위 memory로 구조화하고, 혼자 작업할 때 같은 안경이 그 memory로 안내합니다.

* ✅ **Visual grounding**: "이거", "저거" 같은 지시어를 발화 시점 프레임의 대상과 bounding box로 연결
* ✅ **Step 단위 memory**: 발화 · 대상 · grounding 이미지를 묶은 `memory.json`
* ✅ **안경에서 바로**: Rokid 안경 앱과, 같은 화면·조작의 웹 시뮬레이터
* ✅ **User study 내장**: 영상만(A) vs 안경 안내(B·C), 이미지 제시 시점(B vs C) 비교

## 📣 News

* 2026.11.22: KAIST 2026 XR·AI 윈터스쿨 해커톤 **우수상** (대한전자공학회 컴퓨터소사이어티 회장상) · [수상 소식과 언론보도](https://meta.kaist.ac.kr/board/post/2389/?lang=ko)

<p align="center">
  <img src="docs/media/overview.gif" alt="숙련자의 설명이 step 단위 memory가 되고, 안경 HUD 안내로 전달되는 과정" width="100%">
</p>

## 🔍 Overview

버튼과 다이얼이 많은 장비는 숙련자의 설명을 한 번 듣는 것만으로 혼자 다루기 어렵습니다. 예를 들어 CNC 조작반 앞에서 숙련자는 "이거 MDI로 돌리고, 여기 오버라이드 낮춘 다음에 저거 눌러"처럼 설명하고, 이 한 문장에는 세 가지 어려움이 있습니다.

| | 문제 | 처리 |
| --- | --- | --- |
| P1 절차 | 여러 단계를 한 번에 말한다 | step 단위로 구조화 |
| P2 지시어 | "이거", "저거"가 무엇인지 남지 않는다 | 발화 시점 프레임에서 visual grounding, bounding box 저장 |
| P3 용어 | MDI, 오버라이드 같은 현장 약어 | 안내 문장에 용어 풀이 추가 |

## ⚙️ How it works

### 1. Capture

숙련자가 설명하는 동안 초보자가 쓴 안경(또는 웹캠)이 1인칭 영상으로 녹화하고, 음성을 word-level timestamp와 함께 전사합니다 (faster-whisper).

![숙련자가 "이거"라고 말하며 MDI 버튼을 가리키는 장면](docs/media/stages/1-capture.jpg)

### 2. Represent

전사를 step 단위로 구조화하고, 지시어("이거", "저거") 발화 시점의 프레임에서 대상을 visual grounding해 bounding box와 함께 `memory.json`에 저장합니다 (multimodal LLM).

![지시어마다 grounding된 대상과 bounding box가 memory.json에 쌓이는 과정](docs/media/stages/2-represent.gif)

### 3. Transfer

혼자 작업하다 막히면 초보자가 안경에 질문합니다. LLM이 질문을 해당 memory와 step으로 라우팅하고, step별 안내와 grounding 이미지(bounding box)를 안경 HUD에 표시합니다.

![NOVICE 화면: 안경 시뮬레이터의 안내를 보며 모의 CNC를 조작한다](docs/media/stages/3-transfer.gif)

### 4. Verify

안경 안내가 숙련자 영상을 다시 보는 것보다 과제 수행에 도움이 되는지(A 영상만 vs B·C 안경 안내), grounding 이미지를 언제 보여 줄지(B 동시 vs C on-demand)를 모의 CNC 과제의 완료율 · 소요 시간 · 오류 수로 측정합니다 (user study).

![User study 화면: 참가자와 과제 선택](docs/media/stages/4-experiment.png)

## ✨ Features

- **안경 앱** (Android, Kotlin): 질문하기 · 실험하기 · 조작 익히기 · 장면 기록하기
- **안경 시뮬레이터** (`/glasses`): 안경 앱과 같은 메뉴·화면·조작을 웹에서. 장면 기록은 웹캠
- **허브** (`/`)와 **본체**: EXPERT(`/expert`, 안경 · Capture · Represent: 설명이 memory가 되는 과정)와 NOVICE(`/novice`, 안경 · 모의 CNC: 혼자 해 보기)
- **모의 CNC 조작반** (`/cnc`): 실험과 데모에 쓰는 가상 장비
- **User study** (`/study`): 조건 A · B · C 배정(counterbalancing), 완료율 · 소요 시간 · 오류 수 기록
- **개발자 화면** (`/dev`): 파이프라인 단계별 모델 입력·출력과 memory JSON diff

## 🚀 Quick start

필요한 것: [conda](https://docs.conda.io/) (Miniconda로 충분). API 키 없이 시작하고, 실제 모델을 쓸 때 OpenAI 호환 API 키(vision 입력과 structured outputs 지원)를 넣습니다.

**1. 설치**

```bash
git clone https://github.com/jyoovision/Visually-Grounded-Memory.git   # 비공개 저장소: 먼저 gh auth login (또는 SSH 주소 git@github.com:…)
cd Visually-Grounded-Memory
conda env create -f environment.yml
conda activate vgm
pytest                        # API 키 없이 실행된다
```

**2. 키 없이 예제 해 보기 (MOCK)**

```bash
vgm start                     # 서버를 켜고 허브(http://127.0.0.1:8000)를 연다. 끄기: Ctrl+C
```

허브의 **시작하기** → **EXPERT** 화면 CAPTURE 칸에서 **예제 클립 넣기 (mock)** → Represent 칸에서 받아 적기 → 단계 → 대상 찾기 → bounding box가 채워지는 것을 보고 → **NOVICE** 탭에서 **예시 질문**을 눌러 안경 화면의 안내와 근거 장면을 봅니다. 예제는 README 클립([`examples/demo_mdi/`](examples/demo_mdi/))이고, 키가 없으면 받아 적기와 모델 응답은 한 번 실제로 돌려 저장해 둔 기록을 씁니다. 프레임 뽑기, bounding box, 저장, 화면은 실제로 돕니다. 터미널에서는 `vgm example`.

**3. API 키 넣고 실제 모델로**

```bash
cp .env.example .env          # OPENAI_API_KEY 채우기 (모델은 VGM_LLM_MODEL)
vgm start                     # .env는 켤 때 읽는다 (켜 둔 서버가 있으면 끄고 새로 켠다)
```

같은 **예제 클립 넣기**가 실제 Whisper와 모델로 돌고(1~2분), 자유 질문과 말로 묻기가 열립니다.

**4. 내 기억 만들기**: CAPTURE 칸의 **웹캠으로 촬영**(안경 카메라)이나 **영상 파일 올리기**, 또는 실물 안경으로 찍습니다.

| | macOS | Linux | Windows |
| --- | --- | --- | --- |
| 서버 · 웹 화면 · 파이프라인 (`vgm start`) | ✅ | ✅ | WSL2 권장 (확인 안 됨) |
| 실물 안경 한 번에 연결 (`vgm start --glasses`, 허브의 연결 버튼) | ✅ | 손으로 연결 ([방법](docs/GLASSES_APP.md#macos가-아닐-때-손으로-연결)) | – |
| 받아 적기 GPU | – (CPU) | NVIDIA GPU + CUDA 12, 없으면 자동으로 CPU | – |

push마다 GitHub Actions가 Ubuntu에서 설치·테스트·브라우저 화면·안경 앱 빌드를 확인하고, 실제 API 전체 흐름은 직접 돌려 확인합니다 ([테스트](docs/GUIDE.md#테스트)). 설정, 명령줄, 실험 진행은 [docs/GUIDE.md](docs/GUIDE.md)에 있습니다.

## 🗂️ Project structure

```
src/vgm/
  capture/  represent/  transfer/  verify/   파이프라인 단계
  providers/                                 LLM (OpenAI 호환), ASR (faster-whisper)
  start.py                                   vgm start: 켜기 (허브 열기, Ctrl+C로 끄기)
  example.py                                 예제와 MOCK 모드 (API 키 없이)
  server/                                    FastAPI
  web/                                       웹 화면
examples/demo_mdi/                           예제 영상(README 클립)과 MOCK 기록
glasses/                                     Rokid 안경 앱
scripts/                                     실물 안경 연결 (rokid.sh)
tests/                                       pytest (fake ASR·LLM, example MOCK, browser, live API)
docs/                                        문서, README 그림
```

## 📚 Documentation

- [GUIDE.md](docs/GUIDE.md): 설치, 설정, 화면, CLI, user study 진행
- [ARCHITECTURE.md](docs/ARCHITECTURE.md): 파이프라인, 프롬프트, 데이터 구조
- [GLASSES_APP.md](docs/GLASSES_APP.md): 안경 앱 빌드, 설치, 연결, 디버깅
- [GLASSES_BASICS.md](docs/GLASSES_BASICS.md): 안경 앱 구조 입문
- [presentation.pdf](docs/presentation.pdf): 해커톤 발표 자료
