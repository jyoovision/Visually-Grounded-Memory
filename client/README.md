# client

Rokid 안경을 연결하기 전에, 안경이 할 일(영상 보내기, 질문하고 응답 받기)을 이 컴퓨터에서 대신 해 보는 클라이언트입니다. 서버와는 HTTP로만 이야기하고 `vgm` 패키지를 쓰지 않으므로, 안경 앱이 부를 API가 그대로 드러납니다.

## 실행

터미널 하나에서 서버를 켭니다.

```bash
conda activate vgm
vgm serve                  # 이 컴퓨터에서만. 안경 같은 다른 기기에서 접속하려면 --host 0.0.0.0
```

브라우저에서 http://127.0.0.1:8000/dev 를 열면 기억이 만들어지는 과정이 실시간으로 보입니다. http://127.0.0.1:8000 은 웹캠으로 녹화하고 질문하는 사용자 페이지입니다.

다른 터미널에서 영상을 보내고 질문합니다.

```bash
conda activate vgm
python client/vgm_client.py send data/samples/test_demo01.MOV --consent
python client/vgm_client.py ask "실험 어떻게 시작하라고 했지?"
python client/vgm_client.py ask "냉각 팬은 어떤 거였지?" --presentation text_only
python client/vgm_client.py ask "냉각 팬은 어떤 거였지?" --presentation demo
```

`send`는 기억이 다 만들어질 때까지 진행 상황을 출력합니다. `ask`가 받은 근거 이미지는 `client/out/`에 저장됩니다. `--presentation`은 실험 조건 `text_only`, `image_only`, `grounded`(기본), `grounded_text`, 또는 `demo`입니다. 서버 주소는 `--server` 또는 환경변수 `VGM_SERVER`로 바꿉니다.

## 서버 API (안경 앱이 부를 것)

| 요청 | 하는 일 | 응답 |
| --- | --- | --- |
| `POST /api/clips` (multipart: `video`, `consent=true`) | 클립 등록 후 기억 만들기를 줄 세움. 기다리지 않음 | 202 `{clip, state, event_id}`. 동의 없으면 403, 같은 클립을 만드는 중이면 409 |
| `GET /api/clips/{clip_id}` | 클립의 상태(`queued`, `representing`, `done`, `failed`), 전사, 기억(`memory`), 물체 목록, RQ1 조건별 기억(`conditions`) | JSON |
| `POST /api/ask` (JSON: `question`, `presentation`, `clip_id`, `fresh`) | 실험: `presentation`이 조건 이름이면 단계별 안내, 또는 질문이 가리킨 단계의 카드와 대상 이미지. 데모: `presentation: "demo"`면 AI의 안내와 답 (`fresh: true`면 안내 문장을 새로 만듦) | `HudResponse` (아래) |
| `POST /api/ask/voice` (multipart: `audio`, `presentation`, `clip_id`) | 녹음한 질문을 Whisper로 받아 적은 뒤 같은 응답 | `HudResponse`, `question`에 받아 적은 글 |
| `GET /files/<image>` | 근거 이미지 (jpg만) | 이미지 |
| `GET /api/quiz?clip_id=` | 실험 참가자가 풀 객관식 문제 (정답 제외) | JSON |
| `POST /api/sessions` | 참가자 기록 저장(`version` 1~5) → `data/eval/sessions/` | 201 `{file}` |

`HudResponse`:

- `kind`: `procedure`(단계별 안내), `answer`(질문 응답), `next`(다음 단계로 넘어가자는 말), `none`(찾지 못함)
- `presentation`: 조건(`text_only`, `image_only`, `grounded`, `grounded_text`) 또는 `demo`
- `clip_id`, `title`(작업 이름, `image_only`는 `null`)
- `lines`: 질문에는 카드 글(실험) 또는 AI의 답(데모). 단계별 안내에는 작업 이름(실험) 또는 첫마디(데모). `image_only`의 질문 응답은 빈 목록입니다
- `image`, `image_url`, `step_id`: 질문 응답의 이미지와 단계
- `steps`: 단계 카드. 카드마다 `id`, `order`(주의사항은 `null`), `lines`(지시, 이유, 결과), `images`와 `image_urls`(가리킨 대상마다), 대표 이미지 `image_url`, 데모의 안내 문장 `say`가 있습니다

`/api/events`의 이벤트 종류: `registered`, `started`, `model`(LLM 호출 하나의 프롬프트와 응답), `step`(`transcribed`, `steps`, `frames`, `grounded`, `located`. `steps`, `grounded`, `located`에는 그 시점의 기억 전체가 `memory` 키로 함께 옴), `saved`(`memory`, `scene`, `conditions`), `failed`, `asked`, `answered`, `ask_failed`, `session_saved`.

`GET /api/clips/{clip_id}/trace`는 그 클립을 마지막으로 처리할 때의 이벤트 기록입니다.
