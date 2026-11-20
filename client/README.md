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
python client/vgm_client.py send data/samples/test_demo00.MOV --consent
python client/vgm_client.py ask "실험 어떻게 시작하라고 했지?"
python client/vgm_client.py ask "냉각 팬은 어떤 거였지?" --presentation text_only
```

`send`는 기억이 다 만들어질 때까지 진행 상황을 출력합니다. `ask`가 받은 근거 이미지는 `client/out/`에 저장됩니다. `--presentation`은 `grounded`(기본), `text_only`, `image_only`입니다. 서버 주소는 `--server` 또는 환경변수 `VGM_SERVER`로 바꿉니다.

## 서버 API (안경 앱이 부를 것)

| 요청 | 하는 일 | 응답 |
| --- | --- | --- |
| `POST /api/clips` (multipart: `video`, `consent=true`) | 클립 등록 후 기억 만들기를 줄 세움. 기다리지 않음 | 202 `{clip, state, event_id}`. 동의 없으면 403, 같은 클립을 만드는 중이면 409 |
| `GET /api/clips/{clip_id}` | 클립의 상태(`queued`, `representing`, `done`, `failed`), 전사, 기억(`memory`), 물체 목록, RQ1 조건별 화면 내용(`conditions`) | JSON |
| `POST /api/ask` (JSON: `question`, `presentation`, `clip_id`) | 질문에 답함 | `HudResponse` (아래) |
| `POST /api/ask/voice` (multipart: `audio`, `presentation`, `clip_id`) | 녹음한 질문을 Whisper로 받아 적은 뒤 같은 답 | `HudResponse`, `question`에 받아 적은 글 |
| `GET /files/<image>` | 근거 이미지 (jpg만) | 이미지 |
| `GET /api/rq2/quiz?clip_id=` | RQ2 참가자가 풀 문제 (정답 제외) | JSON |
| `POST /api/rq2/sessions` | RQ2 참가자 기록 저장 → `data/eval/rq2/` | 201 `{file}` |
| `GET /api/events?after=<id>` | 진행 상황과 질문·응답 (Server-Sent Events) | 이벤트 스트림 |

`HudResponse`:

- `kind`: `procedure`(절차 전체), `step`(단계 하나), `none`(찾지 못함)
- `presentation`, `clip_id`, `title`(작업 이름), `lines`(맨 위에 띄울 짧은 답)
- `steps`: 단계마다 `id`, `order`(주의사항은 `null`), `lines`(지시, 이유, 결과), `image`, `image_url`. `text_only`에서는 이미지가 없고, `image_only`에서는 문장이 단계 번호뿐입니다.

`/api/events`의 이벤트 종류: `registered`, `started`, `model`(LLM 호출 하나의 프롬프트와 응답), `step`(`transcribed`, `steps`, `frames`, `grounded`, `located`. `steps`, `grounded`, `located`에는 그 시점의 기억 전체가 `memory` 키로 함께 옴), `saved`(`memory`, `scene`, `conditions`), `failed`, `asked`, `answered`, `ask_failed`, `rq2_saved`.

`GET /api/clips/{clip_id}/trace`는 그 클립을 마지막으로 처리할 때의 이벤트 기록입니다.
