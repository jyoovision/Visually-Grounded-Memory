"""서버에서 일어난 일(진행 상황, 모델 응답, 질문·응답)을 모아 두고 화면에 실시간으로 흘려보낸다.

- GET /api/events          Server-Sent Events. after 번호 뒤부터, 없으면 지금 이후의 것만
- GET /api/events/history  after 번호 뒤의 이벤트 목록
"""

from __future__ import annotations

import asyncio
import json
import threading
import time
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import StreamingResponse

MAX_EVENTS = 5000  # 메모리에 남겨 두는 이벤트 수


class Events:
    """서버에서 일어난 일을 번호 순서대로 모아 둔다. 여러 스레드에서 쓰고 읽는다."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._items: list[dict[str, Any]] = []
        self._next = 1

    def publish(self, kind: str, clip_id: str | None, data: dict[str, Any]) -> int:
        with self._lock:
            event = {
                "id": self._next,
                "time": time.time(),
                "type": kind,
                "clip_id": clip_id,
                "data": data,
            }
            self._next += 1
            self._items.append(event)
            del self._items[:-MAX_EVENTS]
            return event["id"]

    def after(self, event_id: int) -> list[dict[str, Any]]:
        with self._lock:
            return [event for event in self._items if event["id"] > event_id]

    @property
    def last(self) -> int:
        with self._lock:
            return self._next - 1


def add_event_routes(app: FastAPI, events: Events) -> None:
    @app.get("/api/events/history")
    def history(after: int = 0) -> list[dict[str, Any]]:
        return events.after(after)

    @app.get("/api/events")
    async def stream(request: Request, after: int | None = None) -> StreamingResponse:
        """after 번호 뒤의 이벤트부터 흘려보낸다. 없으면 지금 이후의 것만 보낸다.

        브라우저가 끊겼다가 다시 붙을 때 보내는 Last-Event-ID가 있으면 그 뒤부터 보낸다.
        주소의 after는 처음 붙을 때의 값이라, 그대로 쓰면 이미 받은 이벤트를 다시 보내게 된다.
        """
        last_id = request.headers.get("last-event-id")
        if last_id and last_id.isdigit():
            start = int(last_id)
        else:
            start = after if after is not None else events.last

        async def generate():
            seen = start
            quiet = 0.0
            while not await request.is_disconnected():
                fresh = events.after(seen)
                for event in fresh:
                    seen = event["id"]
                    payload = json.dumps(event, ensure_ascii=False)
                    yield f"id: {seen}\nevent: {event['type']}\ndata: {payload}\n\n"
                if fresh:
                    quiet = 0.0
                else:
                    quiet += 0.25
                    if quiet >= 15:  # 연결이 끊기지 않게 가끔 빈 줄을 보낸다
                        quiet = 0.0
                        yield ": keep-alive\n\n"
                await asyncio.sleep(0.25)

        return StreamingResponse(
            generate(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )
