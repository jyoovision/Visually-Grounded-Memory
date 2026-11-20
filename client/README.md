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
python client/vgm_client.py send data/samples/test_sample01.MOV --consent
python client/vgm_client.py ask "누르면 안 된다고 한 버튼이 어떤 거였지?"
python client/vgm_client.py ask "누르면 안 된다고 한 버튼이 어떤 거였지?" --condition audio_only
```

`send`는 기억이 다 만들어질 때까지 단계별 진행 상황을 출력합니다. `ask`가 받은 근거 프레임은 `client/out/`에 저장됩니다. 서버 주소는 `--server` 또는 환경변수 `VGM_SERVER`로 바꿉니다.

## 서버 API (안경 앱이 부를 것)

| 요청 | 하는 일 | 응답 |
| --- | --- | --- |
| `POST /api/clips` (multipart: `video`, `consent=true`) | 클립 등록 후 기억 만들기를 줄 세움. 기다리지 않음 | 202 `{clip, state, event_id}`. 동의 없으면 403, 같은 클립을 만드는 중이면 409 |
| `GET /api/clips/{clip_id}` | 클립의 상태(`queued`, `representing`, `done`, `failed`)와 저장된 기억 | JSON |
| `POST /api/ask` (JSON: `question`, `condition`, `clip_id`) | 질문에 답함 | `HudResponse` + `evidence_url` |
| `GET /files/<evidence_frame>` | 근거 프레임 이미지 (jpg만) | 이미지 |
| `GET /api/events?after=<id>` | 진행 상황과 질문·응답 (Server-Sent Events) | 이벤트 스트림 |

`/api/events`의 이벤트 종류: `registered`, `started`, `model`(LLM 호출 하나의 프롬프트와 응답), `step`(`transcribed`, `requests`, `frames`, `grounded`, `located`. 뒤의 셋에는 그 시점의 grounded 기억 `grounded`가 함께 옴), `saved`, `failed`, `asked`, `answered`, `ask_failed`.

`GET /api/clips/{clip_id}/trace`는 그 클립을 마지막으로 처리할 때의 이벤트 기록입니다.
