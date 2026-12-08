import asyncio
import datetime
import logging
import traceback
from collections import deque
from typing import Callable, Deque
from uuid import uuid4

from fastapi import WebSocket


class LogBroadcaster:
    def __init__(self, max_entries: int = 500):
        self.active_connections: dict[WebSocket, Callable[[], bool] | None] = {}
        self.entries: Deque[dict] = deque(maxlen=max_entries)

    async def connect(self, websocket: WebSocket, authorized: Callable[[], bool] | None = None):
        await websocket.accept()
        self.active_connections[websocket] = authorized

    def disconnect(self, websocket: WebSocket):
        self.active_connections.pop(websocket, None)

    def history(self, limit: int = 200) -> list[dict]:
        limit = max(1, min(limit, len(self.entries), 500))
        return list(self.entries)[-limit:]

    def live_batch(self, after: str | None) -> dict:
        entries = list(self.entries)
        cursor = entries[-1]["id"] if entries else None
        if after:
            for index, entry in enumerate(entries):
                if entry["id"] == after:
                    return {"entries": entries[index + 1:][-300:], "cursor": cursor, "reset": False}
        return {"entries": entries[-50:], "cursor": cursor, "reset": True}

    def ingest(self, level: str, module: str, msg: str, traceback_str: str = "") -> dict:
        log_entry = {
            "id": uuid4().hex,
            "time": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="milliseconds"),
            "level": level.upper(),
            "module": module,
            "msg": msg,
            "traceback": traceback_str,
        }
        self.entries.append(log_entry)
        return log_entry

    async def broadcast_entry(self, log_entry: dict):
        stale_connections: list[WebSocket] = []
        for connection, authorized in tuple(self.active_connections.items()):
            try:
                if authorized is None or authorized():
                    await connection.send_json(log_entry)
            except Exception:
                stale_connections.append(connection)

        for connection in stale_connections:
            self.disconnect(connection)

    async def broadcast(self, level: str, module: str, msg: str, traceback_str: str = ""):
        await self.broadcast_entry(self.ingest(level, module, msg, traceback_str))


class QuantAgentLogHandler(logging.Handler):
    def emit(self, record: logging.LogRecord):
        try:
            traceback_str = ""
            if record.exc_info:
                traceback_str = "".join(traceback.format_exception(*record.exc_info))

            entry = log_manager.ingest(
                level=record.levelname,
                module=record.name,
                msg=record.getMessage(),
                traceback_str=traceback_str,
            )

            try:
                loop = asyncio.get_running_loop()
            except RuntimeError:
                return
            loop.create_task(log_manager.broadcast_entry(entry))
        except Exception:
            self.handleError(record)


log_manager = LogBroadcaster()
_handler: QuantAgentLogHandler | None = None


def configure_engine_logging():
    global _handler

    root_logger = logging.getLogger()
    root_logger.setLevel(logging.INFO)

    if _handler is None:
        _handler = QuantAgentLogHandler()
        _handler.setLevel(logging.INFO)
        root_logger.addHandler(_handler)

    # API middleware publishes sanitized access logs; keep the raw Uvicorn access log quiet.
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)
    logging.getLogger("quantagent").info("QuantAgent engine logging bridge is active.")
