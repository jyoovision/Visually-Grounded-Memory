"""OpenAI 호환 클라이언트가 보내는 요청과 응답 해석을, 로컬 가짜 서버로 확인한다."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest
from pydantic import BaseModel, Field

from vgm.providers.llm import OpenAICompatibleLLM, describe


class Inner(BaseModel):
    name: str = Field(description="이름")


class Answer(BaseModel):
    referent: str = Field(description="가리킨 것")


class Nested(BaseModel):
    items: list[Inner] = Field(description="목록")
    best: Inner | None = Field(description="가장 좋은 것")
    note: str


@pytest.fixture
def server():
    """Chat Completions 요청을 기록하고, replies에 넣어 둔 내용을 순서대로 돌려주는 서버."""
    requests: list[dict] = []
    replies: list[str] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = self.rfile.read(int(self.headers["Content-Length"]))
            requests.append({"path": self.path, "body": json.loads(body)})
            reply = {
                "id": "x",
                "object": "chat.completion",
                "created": 0,
                "model": "test-model",
                "choices": [
                    {
                        "index": 0,
                        "finish_reason": "stop",
                        "message": {"role": "assistant", "content": replies.pop(0)},
                    }
                ],
            }
            payload = json.dumps(reply).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *args):
            pass

    httpd = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_port}/v1", requests, replies
    httpd.shutdown()


def test_sends_schema_and_labeled_images_and_returns_validated_answer(
    server, tmp_path: Path
):
    base_url, requests, replies = server
    replies.append('{"referent": "왼쪽 컵"}')
    image = tmp_path / "frame.jpg"
    image.write_bytes(b"jpeg-bytes")

    llm = OpenAICompatibleLLM(api_key="k", base_url=base_url, model="test-model")
    answer = llm.generate("시스템", "사용자", Answer, images=[("프레임 1", image)])

    assert answer == Answer(referent="왼쪽 컵")
    (request,) = requests
    assert request["path"] == "/v1/chat/completions"
    body = request["body"]
    assert body["model"] == "test-model"
    # 답의 형식은 스키마로 넘긴다.
    assert body["response_format"]["type"] == "json_schema"
    assert body["response_format"]["json_schema"]["strict"] is True
    assert "referent" in body["response_format"]["json_schema"]["schema"]["properties"]
    system, user = body["messages"]
    assert system == {"role": "system", "content": "시스템"}
    text, label, picture = user["content"]
    # 스키마의 항목 설명이 프롬프트 끝에 글로도 붙는다.
    assert text == {
        "type": "text",
        "text": "사용자\n\n답의 각 항목에 적을 내용\n- referent: 가리킨 것",
    }
    assert label == {"type": "text", "text": "프레임 1"}
    assert picture["image_url"]["url"] == "data:image/jpeg;base64,anBlZy1ieXRlcw=="


def test_describe_lists_fields_of_nested_models():
    assert describe(Nested) == "\n".join(
        [
            "- items: 목록",
            "  - name: 이름",
            "- best: 가장 좋은 것",
            "  - name: 이름",
            "- note:",
        ]
    )


def test_retries_once_when_answer_does_not_fit_schema(server):
    base_url, requests, replies = server
    llm = OpenAICompatibleLLM(api_key="k", base_url=base_url, model="test-model")

    replies.extend(['{"other": 1}', '{"referent": "왼쪽 컵"}'])
    assert llm.generate("시스템", "사용자", Answer) == Answer(referent="왼쪽 컵")
    assert len(requests) == 2

    # 두 번 다 형식에 맞지 않으면 더 부르지 않고 오류를 낸다.
    replies.extend(['{"other": 1}', '{"other": 2}'])
    with pytest.raises(RuntimeError, match="Answer 형식에 맞지 않습니다"):
        llm.generate("시스템", "사용자", Answer)
    assert len(requests) == 4


def test_empty_base_url_env_falls_back_to_openai(monkeypatch):
    # 등록하지 않은 CI 비밀 값처럼 OPENAI_BASE_URL이 빈 문자열이어도 빈 주소로 접속하지 않는다.
    monkeypatch.setenv("OPENAI_BASE_URL", "")
    llm = OpenAICompatibleLLM(api_key="test", base_url=None, model="m")
    assert str(llm._client.base_url).startswith("https://api.openai.com/v1")
