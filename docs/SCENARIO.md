# 예시: 영상 하나가 Capture → Verify를 거치는 과정

샘플 영상 `test_sample01.MOV`(10.9초)를 실제로 돌린 결과입니다. 아래의 JSON과 문장은 모두 시스템이 낸 그대로입니다. 모델 응답은 실행할 때마다 문구가 조금씩 다를 수 있습니다. 사용한 모델은 `VGM_LLM_MODEL=gpt-5.4-mini`, `VGM_BOX_MODEL=gpt-6.2-astra`, `VGM_ASR_MODEL=small`입니다.

**영상 내용:** 흰색 받침 위에 버튼 세 개(위 노랑, 가운데 왼쪽 빨강, 가운데 오른쪽 파랑)가 있습니다. 화자가 손가락으로 버튼을 차례로 짚으며 말합니다.

> 이 버튼으로 실험을 시작하면 되고 그 옆에 있는 버튼은 절대 누르면 안 돼요. 그리고 이 위에는 반드시 전원이 들어왔는지 확인하고 시작하셔야 돼요.

전사만 보면 "이 버튼", "그 옆에 있는 버튼", "이 위"가 각각 무엇인지 알 수 없습니다. 이 예시는 시스템이 그것을 어떻게 채우는지 보여 줍니다.

---

## 1. Capture: 클립 등록

```bash
vgm capture data/samples/test_sample01.MOV --consent
```

```json
{
  "id": "test_sample01-05e15565",
  "video_path": "clips/test_sample01-05e15565/source.mov",
  "duration": 10.875,
  "has_audio": true,
  "consent": true,
  "created_at": "2026-11-19T21:34:19+00:00"
}
```

영상이 `data/clips/test_sample01-05e15565/`로 복사됩니다. `--consent`가 없으면 등록이 거부됩니다.

## 2. Represent: 기억 만들기

```bash
vgm represent test_sample01-05e15565
```

### 2-1. 음성 인식

발화 2개, 단어 22개가 시각과 함께 나옵니다 (`transcript.json`). 아래는 일부입니다.

| 번호 | 단어 | 시각(초) |
| --- | --- | --- |
| 0 | 이 | 0.21–0.71 |
| 1 | **버튼으로** | 0.71–1.29 |
| 5 | 그 | 2.47–3.27 |
| 6 | 옆에 | 3.27–3.59 |
| 7 | 있는 | 3.59–3.69 |
| 8 | **버튼은** | 3.69–4.23 |
| 14 | 이 | 5.97–6.21 |
| 15 | **위에는** | 6.21–6.61 |

### 2-2. 요청 정리 (LLM 1회)

모델은 맥락 한 문장과 요청 3개를 돌려줍니다. 가리킨 말은 단어 번호 범위로 받고, 글은 전사에서 그대로 가져옵니다.

| 요청 | 가리킨 말 (`said`) | `action` |
| --- | --- | --- |
| r0 | 이 버튼으로 (단어 0–1) | 실험을 시작한다 |
| r1 | 그 옆에 있는 버튼은 (단어 5–8) | 절대 누르지 않는다 |
| r2 | 이 위에는 (단어 14–15) | 전원이 들어왔는지 확인하고 시작한다 |

`context`는 "실험을 시작하기 전에 버튼을 조작할 때 주의사항을 안내하는 대화입니다."입니다. 이 시점에 **audio_only 기억**이 정해집니다. r1의 대상은 끝까지 "그 옆에 있는 버튼은"으로만 남습니다.

### 2-3. 프레임 추출

가리킨 말의 마지막 단어(굵게 표시한 단어)를 말하던 구간에서 1/4, 2/4, 3/4 지점의 프레임을 뽑습니다.

| 요청 | 구간 | 후보 프레임 |
| --- | --- | --- |
| r0 | "버튼으로" 0.71–1.29초 | 0.85초, 1.00초, 1.15초 |
| r1 | "버튼은" 3.69–4.23초 | 3.83초, 3.96초, 4.10초 |
| r2 | "위에는" 6.21–6.61초 | 6.31초, 6.41초, 6.51초 |

프레임은 `data/clips/test_sample01-05e15565/frames/`에 저장됩니다. 지시어 "그 옆에"(2.47–3.59초)를 말할 때는 손이 아직 기준이 되는 다른 버튼을 짚고 있을 수 있어 그 구간은 쓰지 않습니다.

### 2-4. 대상 찾기 (LLM 1회, 이미지 9장)

대상 3개의 후보 9장을 한 번에 보여 주고, 대상마다 물체와 근거 프레임을 받습니다.

| 요청 | 고른 근거 프레임 | 물체 |
| --- | --- | --- |
| r0 | 0.85초 | obj1: 흰색 사각 받침 위에 달린 가운데 오른쪽 **파란색** 원형 버튼 |
| r1 | 3.83초 | obj2: 흰색 사각 받침 위에 달린 가운데 왼쪽 **빨간색** 원형 버튼 |
| r2 | 6.31초 | obj3: 흰색 사각 받침 위에 달린 맨 위 중앙의 **노란색** 원형 버튼 |

물체 목록은 `scene.json`에 한 번만 적히고, 요청은 `object_id`로 가리킵니다. 근거 프레임은 `memories/grounded/test_sample01-05e15565/r1-0.jpg`처럼 복사됩니다.

### 2-5. 위치 찾기 (물체마다 LLM 1회, 3회 동시에)

근거 프레임 한 장씩 보내고 0~1000 좌표로 사각형을 받아 0~1 비율로 저장합니다.

| 요청 | 모델 응답 (0~1000) | 저장된 `box` |
| --- | --- | --- |
| r0 | (552, 485)–(611, 593) | left 0.552, top 0.485, right 0.611, bottom 0.593 |
| r1 | (425, 485)–(485, 591) | left 0.425, top 0.485, right 0.485, bottom 0.591 |
| r2 | (500, 247)–(560, 357) | left 0.5, top 0.247, right 0.56, bottom 0.357 |

사각형을 그린 이미지가 `r0-0.box.jpg`, `r1-0.box.jpg`, `r2-0.box.jpg`로 저장됩니다. 이 클립에서 모델 호출은 모두 5회입니다(요청 정리 1, 대상 찾기 1, 위치 찾기 3).

### 2-6. 같은 요청, 두 기억

r1을 두 조건에서 나란히 보면 다음과 같습니다.

```jsonc
// audio_only
{ "said": "그 옆에 있는 버튼은", "object_id": null, "frame": null, "time": null, "box": null }

// grounded
{ "said": "그 옆에 있는 버튼은", "object_id": "obj2",
  "frame": "memories/grounded/test_sample01-05e15565/r1-0.jpg", "time": 3.83,
  "box": { "left": 0.425, "top": 0.485, "right": 0.485, "bottom": 0.591 } }
```

`vgm serve`로 서버를 켜고 이 영상을 올리면, 개발자 페이지(`/dev`)에서 이 과정이 ①→②→③ 순서로 채워지는 것을 볼 수 있습니다.

## 3. Transfer: 질문하기

나중에 그 자리에 없던 사람이 묻습니다.

```bash
vgm ask "누르면 안 된다고 한 버튼이 어떤 거였지?" --clip test_sample01-05e15565
vgm ask "누르면 안 된다고 한 버튼이 어떤 거였지?" --clip test_sample01-05e15565 --condition audio_only
```

**grounded**

```json
{
  "lines": [
    "누르면 안 된 버튼은",
    "흰색 사각 받침 위에 달린 가운데 왼쪽 빨간색 원형 버튼입니다."
  ],
  "request_id": "test_sample01-05e15565-r1",
  "evidence_frame": "memories/grounded/test_sample01-05e15565/r1-0.box.jpg"
}
```

**audio_only**

```json
{
  "lines": [
    "누르면 안 된 버튼은",
    "\"그 옆에 있는 버튼은\"입니다."
  ],
  "request_id": "test_sample01-05e15565-r1",
  "evidence_frame": null
}
```

두 조건 모두 맞는 요청(r1)을 찾습니다. 하지만 대상을 알 수 있는 것은 grounded뿐이고, 사각형을 그린 근거 이미지도 grounded에만 붙습니다. 사용자 페이지(`/`)에서는 이 문장과 이미지가 HUD 모양으로 함께 뜹니다.

## 4. Verify: 두 조건 비교

`data/eval/cases.json`에 영상을 직접 보고 정한 정답을 적습니다.

```json
{
  "id": "forbidden-button",
  "clip_id": "test_sample01-05e15565",
  "question": "누르면 안 된다고 한 버튼이 어떤 거였지?",
  "expected_referent": "빨간 버튼",
  "expected_action": "절대 누르지 않기"
}
```

```bash
vgm verify
```

사례마다 두 조건의 답이 `data/eval/report.json`에 모입니다. 아래는 이전 실행에서 저장된 답으로, 위의 Transfer와 문구가 조금 다릅니다. 채점 칸은 비어 있습니다.

```json
{
  "case_id": "forbidden-button",
  "question": "누르면 안 된다고 한 버튼이 어떤 거였지?",
  "results": {
    "grounded": {
      "answer": ["누르면 안 된 버튼은", "흰색 판 위 왼쪽 가운데에 있는", "빨간색 둥근 버튼입니다."],
      "human": { "referent_correct": null, "action_correct": null },
      "llm": null
    },
    "audio_only": {
      "answer": ["그 옆에 있는 버튼은", "절대 누르지 말라고 했어요."],
      "human": { "referent_correct": null, "action_correct": null },
      "llm": null
    }
  }
}
```

채점하는 사람은 정답과 비교해 `human` 칸을 채웁니다. 이 사례라면 다음과 같습니다.

- **grounded:** 빨간 버튼을 다른 버튼과 구별되게 지목했으므로 `referent_correct: true`, 지시 내용도 맞으므로 `action_correct: true`
- **audio_only:** "그 옆에 있는 버튼"만으로는 어느 것인지 알 수 없으므로 `referent_correct: false`, `action_correct: true`

다시 `vgm verify`를 실행하면 채점된 사례만으로 조건별 정확도(대상 / 지시 내용 / 둘 다)를 출력합니다. `vgm verify --llm-judge`는 같은 기준으로 LLM이 채점해 `llm` 칸에 따로 적습니다.

> 이 수치는 시스템 점검 결과입니다. 본 평가(그 자리에 없던 사람이 전달받은 정보로 얼마나 정확히 답하는지 보는 참가자 실험)의 결과가 아닙니다.
