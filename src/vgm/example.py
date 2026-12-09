"""예제: README 클립(examples/demo_mdi/demo_mdi.mp4)으로 기억을 만들고 묻기. API 키가 없으면 mock으로 돈다.

처음 설치한 사람이 키 없이도 "기억이 만들어지는 과정"과 "그 기억 위에서 묻기"를 볼 수 있게 한다.

- mock: 받아 적기와 모델 응답은 examples/demo_mdi/mock.json 에 저장해 둔 것(한 번 실제로 돌린 기록)을 쓴다.
  프레임 뽑기, 근거 장면 자르기, bounding box 그리기, 저장, 화면은 실제로 돈다.
  질문은 예시 질문(QUESTIONS)만 답한다. 그 밖의 질문과 내 영상은 API 키가 필요하다.
- 키가 있으면 같은 예제를 실제 Whisper와 모델로 만든다 (mock으로 보기도 고를 수 있다).

클립 id는 영상 내용으로 정해지므로(이름-sha1) mock으로 만들든 실제로 만들든 같은 기억 자리에 저장된다.
mock으로 만든 기억에는 memories/<clip_id>/mock 표시가 붙는다.

기록 다시 만들기 (키 필요, 프롬프트나 스키마를 바꾼 뒤): vgm example --record
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import tempfile
import time
from pathlib import Path
from typing import Any, Sequence

from pydantic import BaseModel

from vgm.capture import register_clip
from vgm.config import PROJECT_ROOT, Settings
from vgm.memory_store import memory_folder
from vgm.providers.llm import LabeledImage
from vgm.schemas import Clip, ClipMemory, Transcript

EXAMPLE_DIR = PROJECT_ROOT / "examples" / "demo_mdi"
VIDEO = EXAMPLE_DIR / "demo_mdi.mp4"
MOCK_FILE = EXAMPLE_DIR / "mock.json"
MOCK_FLAG = "mock"  # memories/<clip_id>/mock: mock으로 만든 기억
# mock 응답 하나마다 기다리는 초. 너무 빨리 끝나면 기억이 채워지는 과정이 보이지 않는다 (테스트에서는 0)
PACE = 1.0

# 숙련자가 예제 영상에서 한 말 (화면에 무슨 클립인지 보여 줄 때)
EXAMPLE_SAID = "이거 MDI 돌리고 여기 오버라이드 낮춘 다음에 저거 눌러"

# 예시 질문. mock은 이 질문만 답한다 (기록에 답이 있다)
QUESTIONS = [
    "MDI로 바꾸고 오버라이드 낮추는 거 어떻게 해?",
    "MDI 버튼은 어디 있어?",
    "마지막에 누르는 저거는 뭐야?",
]

NEEDS_KEY = "API 키가 필요합니다. .env의 OPENAI_API_KEY를 채우고 서버를 다시 켜 주세요 (.env.example 참고)."
MOCK_ONLY_QUESTIONS = "MOCK 모드(API 키 없음)에서는 예시 질문만 답할 수 있어요. 자유 질문은 " + NEEDS_KEY
MOCK_ONLY_EXAMPLE = "MOCK 모드(API 키 없음)에서는 예제 영상으로만 기억을 만들 수 있어요. 내 영상은 " + NEEDS_KEY
MOCK_NO_VOICE = "MOCK 모드(API 키 없음)에서는 말로 묻기를 받아 적지 않아요. 예시 질문을 눌러 보세요. 말로 묻기는 " + NEEDS_KEY


class MockMiss(RuntimeError):
    """mock 기록에 없는 호출 (자유 질문, 다른 영상)."""


def load_record() -> dict[str, Any]:
    return json.loads(MOCK_FILE.read_text(encoding="utf-8"))


class MockTranscriber:
    """예제 영상의 받아 적기 기록을 돌려준다."""

    def __init__(self, record: dict[str, Any]) -> None:
        self._transcript = Transcript.model_validate(record["transcript"])
        self.name = f"mock:{self._transcript.asr_model}"

    def transcribe(self, audio_path: Path) -> Transcript:
        time.sleep(PACE * 1.5)
        return self._transcript.model_copy(update={"asr_model": self.name})


def _asked(user: str) -> str | None:
    """프롬프트에서 찾으라는 물체 줄 (위치 찾기 프롬프트의 '물체: …')."""
    for line in user.splitlines():
        if line.startswith("물체: "):
            return line.removeprefix("물체: ")
    return None


class MockLLM:
    """기록해 둔 모델 응답을 돌려준다.

    - 기억 만들기: 스키마마다 기록한 순서대로 (대상 위치 찾기는 대상마다 한 번씩 여러 번)
    - 질문: 프롬프트에 든 예시 질문으로 그 질문의 기록을 찾는다
    - 안내 문장(_Narration): 하나
    기록에 없으면 MockMiss를 낸다. 응답은 지금의 스키마로 검증해서 돌려준다.
    """

    def __init__(self, record: dict[str, Any]) -> None:
        self._represent = record["represent"]
        self._narration = record["narration"]
        self._questions = {q["question"]: q["calls"] for q in record["questions"]}
        self._used: dict[str, int] = {}

    def fresh(self) -> MockLLM:
        """기억 만들기 한 번에 쓰는 새 것 (기록을 처음부터 다시 쓴다)."""
        return MockLLM({"represent": self._represent, "narration": self._narration,
                        "questions": [{"question": q, "calls": c} for q, c in self._questions.items()]})

    def generate(self, system: str, user: str, schema: type[BaseModel], images: Sequence[LabeledImage] = ()):
        name = schema.__name__
        time.sleep(PACE)
        if name == "_Narration":
            return schema.model_validate(self._narration)
        for question, calls in self._questions.items():
            if f"질문: {question}" in user:
                if name not in calls:
                    raise MockMiss(f"예시 질문 기록에 {name} 응답이 없습니다: {question}")
                return schema.model_validate(calls[name])
        if "질문:" in user:
            raise MockMiss(MOCK_ONLY_QUESTIONS)
        calls = [c for c in self._represent if c["schema"] == name]
        # 물체마다 따로 부르는 호출(위치 찾기)은 동시에 돌아 순서가 정해지지 않는다 → 물은 물체로 찾는다
        asked = _asked(user)
        if asked and any("asked" in c for c in calls):
            for call in calls:
                if call.get("asked") == asked:
                    return schema.model_validate(call["answer"])
            raise MockMiss(MOCK_ONLY_EXAMPLE)
        answers = [c["answer"] for c in calls]
        index = self._used.get(name, 0)
        if index >= len(answers):
            raise MockMiss(MOCK_ONLY_EXAMPLE)
        self._used[name] = index + 1
        return schema.model_validate(answers[index])


def mock_providers() -> tuple[MockTranscriber, MockLLM]:
    record = load_record()
    return MockTranscriber(record), MockLLM(record)


def example_clip_id() -> str:
    """예제 영상의 클립 id (register_clip과 같은 규칙: 이름-sha1 앞 8자리)."""
    return f"{VIDEO.stem}-{hashlib.sha1(VIDEO.read_bytes()).hexdigest()[:8]}"


def register_example(settings: Settings) -> Clip:
    """예제 영상을 클립으로 등록한다 (우리 예제라 촬영 동의는 받아 두었다)."""
    return register_clip(VIDEO, consent=True, settings=settings)


def mark(clip_id: str, settings: Settings, mock: bool) -> None:
    """기억에 mock 표시를 붙이거나 뗀다."""
    flag = memory_folder(clip_id, settings) / MOCK_FLAG
    if mock:
        flag.write_text("examples/demo_mdi/mock.json 의 기록으로 만든 기억\n", encoding="utf-8")
    else:
        flag.unlink(missing_ok=True)


def is_mock(clip_id: str, settings: Settings) -> bool:
    return (memory_folder(clip_id, settings) / MOCK_FLAG).exists()


def record_example(settings: Settings) -> dict[str, Any]:
    """실제 Whisper와 모델로 예제를 한 번 돌려 mock 기록(examples/demo_mdi/mock.json)을 새로 만든다. 키가 필요하다."""
    from vgm.providers.asr import get_transcriber
    from vgm.providers.llm import get_llm
    from vgm.represent import build_memories
    from vgm.transfer.demo import demo_answer

    class Recorder:
        def __init__(self, inner, calls: list) -> None:
            self.inner, self.calls = inner, calls

        def generate(self, system, user, schema, images=()):
            answer = self.inner.generate(system, user, schema, images)
            call = {"schema": schema.__name__, "answer": answer.model_dump()}
            if asked := _asked(user):  # 동시에 도는 호출은 순서가 아니라 물은 물체로 짝짓는다
                call["asked"] = asked
            self.calls.append(call)
            return answer

    with tempfile.TemporaryDirectory() as folder:
        local = dataclasses.replace(settings, data_dir=Path(folder))
        clip = register_example(local)
        represent: list[dict[str, Any]] = []
        build_memories(
            clip, transcriber=get_transcriber(local),
            llm=Recorder(get_llm(local), represent),
            box_llm=Recorder(get_llm(local, local.box_model), represent),
            settings=local,
        )
        transcript = json.loads((local.clips_dir / clip.id / "transcript.json").read_text(encoding="utf-8"))
        narration = None
        questions = []
        for question in QUESTIONS:
            calls: list[dict[str, Any]] = []
            demo_answer(question, llm=Recorder(get_llm(local), calls), settings=local)
            for call in calls:
                if call["schema"] == "_Narration":
                    narration = call["answer"]
            questions.append({"question": question,
                              "calls": {c["schema"]: c["answer"] for c in calls if c["schema"] != "_Narration"}})
    record = {
        "about": "예제 영상을 실제 모델로 한 번 돌린 기록. MOCK 모드가 이것을 그대로 돌려준다 (vgm example --record 로 다시 만든다)",
        "recorded": time.strftime("%Y-%m-%d"),
        "clip_id": clip.id,
        "llm_model": settings.llm_model,
        "box_model": settings.box_model or settings.llm_model,
        "transcript": transcript,
        "represent": represent,
        "narration": narration,
        "questions": questions,
    }
    MOCK_FILE.write_text(json.dumps(record, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return record


def summary(memory: ClipMemory) -> list[str]:
    lines = [f"작업: {memory.task}"]
    for step in memory.items():
        boxed = sum(1 for r in step.references if r.box)
        head = f"{step.order}." if step.order is not None else "주의:"
        lines.append(f"  {head} {step.instruction}  (가리킨 것 {len(step.references)}개, bounding box {boxed}개)")
    return lines
