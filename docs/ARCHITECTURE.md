# 작동 원리와 파이프라인

## 무엇을 하는가

대화 중에 사람들은 "이 버튼으로 시작하고, 그 옆에 있는 건 누르지 마세요"처럼 말합니다. 전사만 남겨 두면 나중에 "그 옆에 있는 거"가 무엇이었는지 알 수 없습니다. 이 시스템은 화자가 대상을 가리킨 말을 하던 **바로 그 순간의 프레임**에서 대상을 찾아, 요청과 함께 기억해 둡니다. 나중에 질문하면 "흰색 받침 왼쪽의 빨간 버튼"처럼 대상을 밝혀 답하고, 사각형을 그린 근거 이미지를 함께 보여 줍니다.

비교를 위해 기억을 두 조건으로 만듭니다.

| 조건 | 내용 |
| --- | --- |
| `audio_only` | 전사만으로 정리한 요청. 대상은 화자가 한 말(`said`)로만 남습니다 |
| `grounded` | 같은 요청에 프레임에서 찾은 물체, 근거 프레임, 그 프레임 속 물체의 위치를 연결한 것 |

두 조건은 같은 전사와 같은 요청 목록에서 출발하므로, 차이는 시각적 연결뿐입니다.

## 전체 흐름

```mermaid
flowchart LR
    V[/"영상<br/>(안경 · 웹캠 · 파일)"/] --> C

    subgraph P["vgm 파이프라인"]
        C["① Capture<br/>클립 등록"] --> R["② Represent<br/>클립 → 기억"]
        R --> M[("기억<br/>audio_only / grounded")]
        M --> T["③ Transfer<br/>질문 → 응답"]
        M --> E["④ Verify<br/>두 조건 비교"]
    end

    Q[/"질문"/] --> T
    T --> H[/"HUD 응답<br/>문장 + 근거 이미지"/]
    CASES[/"cases.json<br/>ground truth"/] --> E
    E --> REP[/"report.json"/]
```

네 단계는 각각 폴더 하나(`src/vgm/<단계>/`)이고 진입 함수도 하나씩입니다. 단계끼리는 서로의 내부를 import하지 않고, `schemas.py`의 데이터 모델과 `memory_store.py`로만 주고받습니다.

| 단계 | 진입 함수 | 입력 → 출력 |
| --- | --- | --- |
| ① Capture | `register_clip(video, consent)` | 영상 파일 → `Clip` (`data/clips/<id>/clip.json`) |
| ② Represent | `build_memories(clip)` | `Clip` → `ClipMemory` 두 개 (`data/memories/<조건>/<id>.json`) |
| ③ Transfer | `answer_question(question, condition)` | 질문 → `HudResponse` (문장, 근거 요청, 근거 이미지) |
| ④ Verify | `evaluate(cases_path)` | 평가 사례 → `report.json` (두 조건의 답, 채점 집계) |

## ① Capture: 클립 등록

`capture/intake.py`. 영상을 `data/clips/<clip_id>/source.*`로 복사하고 ffprobe로 길이와 음성 트랙 유무를 기록합니다. 분석은 하지 않습니다.

- **동의가 없으면 등록하지 않습니다** (`--consent`). 영상에 사람이 찍히기 때문입니다.
- `clip_id`는 `파일이름-내용해시8자리`입니다. 같은 영상을 다시 올리면 같은 id가 나옵니다.

## ② Represent: 클립 → 기억

이 시스템의 핵심입니다. `represent/build.py`의 `build_memories`가 아래 단계를 차례로 부릅니다.

```mermaid
flowchart TD
    A["클립 영상"] --> T1["음성 인식<br/><i>transcribe.py</i><br/>faster-whisper, 단어마다 시각"]
    T1 --> T2["요청 정리 · LLM 1회<br/><i>requests.py</i><br/>요청마다 action, goal,<br/>대상을 가리킨 말의 단어 범위"]
    T2 -->|"전사만으로"| AO[("audio_only 기억")]
    T2 --> T3["프레임 추출<br/><i>frames.py</i><br/>대상을 부른 단어 구간에서 3장씩"]
    T3 --> T4["대상 찾기 · LLM 1회 (이미지 전부)<br/><i>grounding.py</i><br/>대상마다 물체와 근거 프레임 1장"]
    T4 --> T5["위치 찾기 · 물체마다 LLM 1회, 동시에<br/><i>boxes.py</i><br/>근거 프레임에서 사각형"]
    T5 --> GR[("grounded 기억<br/>+ scene.json + 근거 프레임")]
```

### 음성 인식 (`transcribe.py`)

ffmpeg로 첫 번째 음성 트랙을 16kHz 모노 WAV로 뽑아 faster-whisper로 전사합니다. **단어마다 시작·끝 시각**을 받아 두는 것이 중요합니다. 뒤에서 "어느 순간의 프레임을 볼지"를 이 시각으로 정합니다. 전사 결과는 `transcript.json`에 캐시해 두고, 같은 ASR 모델이면 다시 돌리지 않습니다.

### 요청 정리 (`requests.py`, LLM · 텍스트만)

전사를 단어마다 번호를 붙여 모델에 보여 주고, 요청마다 다음을 받습니다.

- `action`: 무엇을 하라고 했는지
- `goal`: 화자가 말한 이유. 말하지 않았으면 `null`
- 대상을 가리킨 말의 **단어 번호 범위** (예: 5~8 "그 옆에 있는 버튼은")

모델이 다시 쓴 글이 아니라 전사의 단어를 번호로 집게 하므로, `said`와 발화 원문은 전사에 있던 그대로입니다. 대상이 다르면 한 발화 안에서도 요청을 나눕니다.

여기까지의 결과가 **audio_only 기억**입니다.

### 프레임 추출 (`frames.py`)

화자는 대상을 가리키거나 바라보면서 그것을 부릅니다. 그래서 가리킨 말 중 **마지막 단어**, 곧 대상을 부른 단어("버튼은")를 말하던 구간에서 1/4, 2/4, 3/4 지점의 프레임 3장을 뽑습니다.

앞쪽 지시어("그", "이")를 말할 때는 손이 아직 대상에 닿지 않았거나, "그 옆"의 기준이 되는 다른 물체를 짚고 있을 수 있어 쓰지 않습니다. 대상이 10개를 넘으면 한 번에 보내는 이미지가 30장을 넘지 않도록 대상마다 1장만 뽑습니다.

### 대상 찾기 (`grounding.py`, LLM · 이미지 여러 장)

한 클립에서 찾을 대상들의 프레임을 **한 번의 호출에 모두** 보여 줍니다. 서로 다른 물체를 구별하고, "그 옆에 있는 것"처럼 다른 대상에 기댄 말을 풀기 위해서입니다. 이미지마다 "대상 2의 프레임 4 (3.83초)" 같은 라벨이 붙습니다.

모델에게 주는 규칙은 다음과 같습니다.

1. 손짓이 보이면 손짓이 가리킨 것이 대상입니다. 말의 뜻을 풀이해 바꾸지 않습니다.
2. 손짓이 없으면 말의 묘사와 대화 맥락으로 찾습니다.
3. 하나로 좁혀지지 않으면 비웁니다.

대상마다 받는 것은 다음과 같습니다.

- **물체**: 다른 것과 헷갈리지 않는 설명. 같은 물체는 같은 id로 묶여 `scene.json`에 한 번만 저장됩니다.
- **근거 프레임**: 그 대상의 후보 3장 중 가장 잘 보이는 1장. 다른 대상의 프레임을 고르면 버립니다.
- **observation**: 모델이 본 것. 저장하지 않고, 결과가 틀렸을 때 원인을 보는 데 씁니다.

### 위치 찾기 (`boxes.py`, LLM · 이미지 1장)

물체마다 근거 프레임 한 장과 물체 설명을 보내 사각형을 받습니다. 호출은 서로 독립적이라 동시에 보냅니다(최대 8개).

- 좌표는 0~1000으로 묻고 0~1 비율로 바꿔 저장합니다. 그래서 이미지 크기와 상관이 없습니다.
- 사진을 벗어나거나 넓이가 없는 사각형은 버립니다.
- 하나가 실패해도 나머지는 저장합니다. 위치는 덧붙이는 정보이기 때문입니다.
- 받은 사각형은 ffmpeg로 근거 프레임에 그려 `r0-0.box.jpg`로 저장합니다.

이 호출만 `VGM_BOX_MODEL`을 씁니다. 좌표 정확도가 모델마다 크게 다르기 때문입니다. 시험해 본 영상에서 `gpt-5.4-mini`는 사각형이 물체에서 벗어났고 `gpt-6.2-astra`는 맞았습니다.

### 저장

grounded 기억의 파일(근거 프레임, `scene.json`)은 먼저 `<clip_id>.partial` 임시 폴더에 만들고, 모든 단계가 끝난 뒤 한 번에 바꿔 넣습니다. 중간에 모델 호출이 실패하면 임시 폴더만 지우므로, **이전에 만든 기억이 그대로 남습니다.**

```
data/memories/
├── audio_only/<clip_id>.json
└── grounded/
    ├── <clip_id>.json
    └── <clip_id>/
        ├── scene.json          클립에서 찾은 물체 목록
        ├── r0-0.jpg            요청 0의 0번째 대상의 근거 프레임
        └── r0-0.box.jpg        같은 프레임에 사각형을 그린 것
```

### 기억의 모양

기억은 요청 단위입니다. 아래는 grounded 기억의 요청 하나입니다. audio_only에서는 `said` 외의 칸이 모두 `null`입니다.

```json
{
  "id": "test_sample01-05e15565-r1",
  "action": "절대 누르지 않는다",
  "goal": null,
  "utterance": { "text": "이 버튼으로 … 그 옆에 있는 버튼은 절대 누르면 안 돼요.", "start": 0.21, "end": 5.21 },
  "references": [
    {
      "said": "그 옆에 있는 버튼은",
      "object_id": "obj2",
      "frame": "memories/grounded/test_sample01-05e15565/r1-0.jpg",
      "time": 3.83,
      "box": { "left": 0.425, "top": 0.485, "right": 0.485, "bottom": 0.591 }
    }
  ]
}
```

`object_id`는 `scene.json`의 물체를 가리킵니다. 예를 들어 `obj2`는 "흰색 사각 받침 위에 달린 가운데 왼쪽 빨간색 원형 버튼"입니다. 파일 경로는 모두 `data/` 기준 상대 경로입니다.

## ③ Transfer: 질문 → 응답

`transfer/answer.py`. 저장된 기억만 검색하고 영상은 다시 보지 않습니다.

1. 조건의 기억을 모두 읽어 요청 목록을 만듭니다. `--clip`을 주면 그 클립만 읽습니다. grounded이면 `object_id`를 물체 설명으로 풀어 넣습니다.
2. LLM이 질문에 맞는 요청 하나를 고르고 4줄 이하의 HUD 문장을 씁니다.
   - 물체가 있으면 대상을 그 설명으로 밝힙니다.
   - 없으면 추측하지 않고 `said`를 그대로 인용합니다.
3. 고른 요청의 근거 프레임을 붙입니다. 사각형을 그린 이미지가 있으면 그것을 씁니다.

응답 `HudResponse`는 `lines`, `request_id`, `evidence_frame`입니다. 맞는 요청이 없으면 "관련된 기억을 찾지 못했습니다."를 돌려줍니다.

## ④ Verify: 두 조건 비교

`verify/evaluate.py`. **시스템 점검**이지, 참가자 실험이 아닙니다. 참가자 실험 코드는 아직 없습니다.

1. `data/eval/cases.json`에 사례를 적습니다. 영상을 직접 보고 시스템과 독립적으로 정한 질문과 정답(`expected_referent`, `expected_action`)입니다.
2. `vgm verify`가 사례마다 같은 질문을 두 조건에 던져 답을 `data/eval/report.json`에 모읍니다.
3. 사람이 각 답의 `human` 항목에 `referent_correct`, `action_correct`를 `true`/`false`로 적고 다시 실행하면 조건별 정확도를 집계합니다.

이미 있는 답과 채점은 다시 만들지 않으므로 여러 번 실행해도 LLM 호출이 늘지 않습니다. 기억을 다시 만든 뒤에는 `report.json`을 지우고 실행해야 답이 새로 만들어집니다. `--llm-judge`를 주면 LLM 채점을 `llm` 항목에 따로 적습니다. 사람 채점과 섞이지 않습니다.

## 서버

`server.py`(FastAPI)는 같은 진입 함수들을 HTTP로 엽니다.

```mermaid
sequenceDiagram
    participant B as 브라우저 / 안경 / client
    participant S as server.py
    participant W as 작업 스레드 (1개)
    participant L as LLM

    B->>S: POST /api/clips (영상, consent)
    Note over S: webm 등은 mp4로 변환 후 register_clip
    S-->>B: 202 {clip, event_id}
    S->>W: build_memories(progress=…)
    loop 단계마다
        W->>L: 모델 호출 (기록됨)
        W-->>S: step 이벤트 + 그 시점의 기억
    end
    S-->>B: SSE /api/events (started · model · step · saved)
    B->>S: POST /api/ask {question}
    S->>L: answer_question
    S-->>B: HudResponse + evidence_url
    B->>S: GET /files/… (근거 이미지)
```

- **업로드:** 브라우저가 녹화한 webm은 영상 길이 정보가 비어 있어, mp4가 아니면 서버가 H.264/AAC mp4로 바꾼 뒤 등록합니다.
- **기억 만들기:** 작업 스레드 하나가 차례로 처리합니다. 같은 클립을 만드는 중에 다시 올리면 409를 돌려줍니다.
- **이벤트:** `build_memories`의 `progress` 콜백이 단계마다 결과를 알리고, LLM 호출은 감싸서 프롬프트와 응답을 `model` 이벤트로 남깁니다.
  - 모델을 부르지 않은 단계는 `skipped`에 이유가 옵니다. 예를 들어 발화가 없을 때입니다.
  - 클립 하나의 기록은 `data/clips/<id>/trace.json`에 남아, 서버를 다시 켜도 개발자 페이지에서 볼 수 있습니다.
- **페이지:**
  - `/`: 웹캠 녹화 → 업로드 → 질문 → HUD 응답. 질문은 모든 클립의 grounded 기억에서 찾습니다.
  - `/dev`: ① 요청 정리, ② 후보 프레임 중 선택, ③ 사각형을 단계별로 보여 줍니다. 단계마다 모델 응답과 grounded 기억 JSON이 어떻게 바뀌는지 표시합니다.

API 목록과 이벤트 종류는 [client/README.md](../client/README.md)에 있습니다.

## 모델 호출 수

클립 하나에서 요청 정리 1회, 대상 찾기 1회, 위치 찾기는 물체 수만큼 부릅니다. 질문 하나에는 1회입니다. 발화가 없으면 요청 정리부터 건너뛰고, 요청이 없으면 프레임 추출 이후를 건너뜁니다. 이때 두 기억은 요청이 빈 채로 저장됩니다.
