# 예제

| 폴더 | 내용 |
| --- | --- |
| [`demo_mdi/`](demo_mdi/) | README 클립. 숙련자가 모의 CNC 앞에서 "이거 MDI 돌리고 여기 오버라이드 낮춘 다음에 저거 눌러"라고 가리키며 말한다 |

`demo_mdi/` 안:

- `demo_mdi.mp4`: 영상 (720p, 7초)
- `mock.json`: 이 영상을 실제 Whisper와 모델로 한 번 돌린 기록 (받아 적기, 단계 정리, 대상 찾기, 위치 찾기, 안내 문장, 예시 질문의 답). API 키가 없을 때 MOCK 모드가 이것을 그대로 돌려준다

```bash
vgm example            # 예제로 기억 만들고 예시 질문에 답하기 (키가 없으면 mock)
vgm example --record   # 프롬프트·스키마를 바꾼 뒤 mock.json 다시 만들기 (키 필요)
```

화면에서는 `scripts/start.sh --no-glasses` → 데모 화면 EXPERT 탭 CAPTURE 칸의 **예제 클립 넣기**. 자세한 것은 [docs/GUIDE.md](../docs/GUIDE.md#예제와-mock-모드).
