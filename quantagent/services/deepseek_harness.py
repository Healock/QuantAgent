from __future__ import annotations

import asyncio
import itertools
import json
from contextlib import suppress
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from uuid import UUID

from quantagent.services.dsh_model_metrics import ModelRequestMetrics

PROMPT_CHAR_LIMIT = 12_000


class Role(StrEnum):
    RESEARCHER = "researcher"
    REVIEWER = "reviewer"
    JUDGE = "judge"


def role_session_id(group_id: UUID, role: Role) -> str:
    return f"qa-{group_id.hex}-{role.value}"


# Project only known values from the pinned SDK protocol, never provider text.
TURN_END_KINDS = frozenset({"completed", "aborted", "blocked", "error", "max-tokens", "interrupted", "forked"})
TURN_CANCEL_KINDS = frozenset({"user", "parent", "hook", "disposed", "legacy"})
TURN_ERROR_CODES = frozenset({
    "AUTH", "CONTENT_REFUSED", "CONTEXT_WINDOW_EXCEEDED", "EMPTY_RESPONSE", "INVALID_REQUEST",
    "INVALID_RESPONSE", "MALFORMED_RESPONSE", "MODEL_UNSUPPORTED", "QUOTA", "ACCOUNT_QUOTA", "RATE_LIMIT",
    "SERVER", "STREAM_CLOSED", "TIMEOUT", "TOOL_ACTIVATION_FAILED", "TRANSPORT", "UNKNOWN",
})


def _known_value(value, allowed):
    return value if isinstance(value, str) and value in allowed else "unknown"


def _turn_end_fields(reason):
    reason = reason if isinstance(reason, dict) else {}
    kind = _known_value(reason.get("kind"), TURN_END_KINDS)
    fields = {"reason": kind}
    if kind == "error":
        error = reason.get("error")
        fields["error_code"] = _known_value(error.get("code") if isinstance(error, dict) else None, TURN_ERROR_CODES)
    if kind == "aborted":
        cancel = reason.get("reason")
        fields["cancel_kind"] = _known_value(cancel.get("kind") if isinstance(cancel, dict) else None, TURN_CANCEL_KINDS)
    return fields


class HarnessError(RuntimeError):
    pass


@dataclass(frozen=True)
class HarnessEvent:
    method: str
    session_id: str
    data: dict


def project_event(message: dict, allowed_sessions: set[str]) -> HarnessEvent | None:
    """Project durable, externally visible DSH activity, not raw prompts or private reasoning."""
    method, params = message.get("method"), message.get("params")
    if not isinstance(params, dict):
        return None
    session_id = params.get("sessionId")
    if not isinstance(session_id, str) or session_id not in allowed_sessions:
        return None
    if method == "session.status" and params.get("status") in ("idle", "running"):
        return HarnessEvent(method, session_id, {"status": params["status"]})
    event = params.get("event")
    if method != "session.event" or not isinstance(event, dict) or not isinstance(event.get("data"), dict):
        return None
    name, data = event.get("type"), event["data"]
    envelope = {key: event[key] for key in ("seq", "timestamp", "ts") if type(event.get(key)) is int}
    if name in ("user/message", "assistant/message", "tool/result"):
        item = data if name == "user/message" else data.get("message")
        if not isinstance(item, dict) or not isinstance(item.get("content"), list):
            return None
        blocks = item["content"]
        texts = [part["text"] for part in blocks if isinstance(part, dict) and part.get("type") == "text"
                 and isinstance(part.get("text"), str)]
        if name != "tool/result" and not texts:
            return None
        envelope["text"] = "\n".join(texts)[:16_000]
        for key in ("id", "toolCallId"):
            if isinstance(item.get(key), str):
                envelope[key] = item[key][:200]
        if name == "tool/result":
            envelope["failed"] = item.get("isError") is True
    elif name == "tool/call":
        for key in ("callId", "name", "arguments"):
            if isinstance(data.get(key), str):
                envelope[key] = data[key][:4_000]
    elif name in ("turn/start", "turn/end"):
        if type(data.get("turn")) is int and 0 <= data["turn"] <= 2**53 - 1:
            envelope["turn"] = data["turn"]
        if name == "turn/end":
            envelope.update(_turn_end_fields(data.get("reason")))
    else:
        return None
    return HarnessEvent(name, session_id, envelope)


class DeepSeekHarness:
    """One long-lived SDK connection, owned by an isolated worker, not a model HTTP wrapper."""

    FRAME_LIMIT = 4 * 1024 * 1024
    REQUEST_TIMEOUT = 30

    def __init__(self, process: asyncio.subprocess.Process, group_id: UUID, *, excluded_values: tuple[str, ...]):
        self.process = process
        self.group_id = group_id
        self._allowed_sessions = {role_session_id(group_id, role) for role in Role}
        self._ids = itertools.count(1)
        self._pending: dict[int, asyncio.Future] = {}
        self._events: asyncio.Queue[HarnessEvent] = asyncio.Queue(1024)
        self._excluded_values = tuple(value for value in excluded_values if value)
        self._failed = False
        self.model_failure: str | None = None
        self.model_work_id: UUID | None = None
        self.last_model_request: ModelRequestMetrics | None = None
        self._reader = asyncio.create_task(self._read())

    @classmethod
    async def start(cls, argv: tuple[str, ...], group_id: UUID, *, cwd: Path, workspace: str, env: dict[str, str],
                    provider: str, model: str, excluded_values: tuple[str, ...] = ()) -> DeepSeekHarness:
        # argv/cwd/env are trusted launcher configuration, never generated from chat or model output.
        process = await asyncio.create_subprocess_exec(
            *argv, cwd=cwd, env=env, limit=cls.FRAME_LIMIT, stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
        )
        harness = cls(process, group_id, excluded_values=excluded_values)
        try:
            reply = await harness._request("initialize", {
                "cwd": workspace, "provider": provider, "model": model, "approvalRequests": True,
            })
            if not isinstance(reply.get("serverInfo"), dict) or reply["serverInfo"].get("name") != "deepseek-harness-sdk-runtime":
                raise HarnessError("Unexpected DeepSeek Harness handshake.")
            return harness
        except BaseException:
            await harness.close(graceful=False)
            raise

    async def prompt(self, role: Role, text: str) -> str:
        if not text.strip() or len(text) > PROMPT_CHAR_LIMIT:
            raise ValueError(f"Expected a non-empty prompt of up to {PROMPT_CHAR_LIMIT} characters.")
        reply = await self._request("session/prompt", {
            "sessionId": role_session_id(self.group_id, role),
            "contentBlocks": [{"type": "text", "text": text}],
        })
        message_id = reply.get("messageId")
        if not isinstance(message_id, str) or not message_id:
            raise HarnessError("DeepSeek Harness did not acknowledge the prompt.")
        return message_id

    async def resume(self, role: Role) -> None:
        await self._request("session/resume", {"sessionId": role_session_id(self.group_id, role)})

    async def wait_idle(self, role: Role, *, timeout: float = 120) -> None:
        await self._request("session/wait", {"sessionId": role_session_id(self.group_id, role)}, timeout=timeout)

    async def next_event(self) -> HarnessEvent:
        if not self._events.empty():
            return self._events.get_nowait()
        if self._reader.done():
            raise HarnessError("DeepSeek Harness disconnected.")
        receiver = asyncio.create_task(self._events.get())
        try:
            await asyncio.wait({receiver, self._reader}, return_when=asyncio.FIRST_COMPLETED)
            if receiver.done():
                return receiver.result()
            raise HarnessError("DeepSeek Harness disconnected.")
        finally:
            if not receiver.done():
                receiver.cancel()
                with suppress(asyncio.CancelledError):
                    await receiver

    async def close(self, *, graceful: bool = True) -> None:
        if graceful and not self._reader.done():
            with suppress(HarnessError, OSError):
                await self._request("shutdown", None, timeout=5)
        self.process.stdin.close()
        try:
            await asyncio.wait_for(self.process.wait(), 5 if graceful else 0.1)
        except TimeoutError:
            with suppress(ProcessLookupError):
                self.process.kill()
            await self.process.wait()
        await self._reader

    async def _request(self, method: str, params: dict | None, *, timeout: float = REQUEST_TIMEOUT) -> dict:
        if self._failed or self._reader.done():
            raise HarnessError("DeepSeek Harness disconnected.")
        request_id = next(self._ids)
        reply = asyncio.get_running_loop().create_future()
        self._pending[request_id] = reply
        try:
            async with asyncio.timeout(timeout):
                await self._send({"jsonrpc": "2.0", "id": request_id, "method": method, "params": params})
                return await reply
        except (TimeoutError, OSError):
            raise HarnessError(f"DeepSeek Harness {method} did not complete; request outcome is unknown.") from None
        finally:
            self._pending.pop(request_id, None)

    async def _send(self, message: dict) -> None:
        self.process.stdin.write(json.dumps(message, ensure_ascii=False).encode("utf-8") + b"\n")
        await self.process.stdin.drain()

    async def _read(self) -> None:
        try:
            while data := await self.process.stdout.readline():
                frame = json.loads(data)
                if not isinstance(frame, dict) or frame.get("jsonrpc") != "2.0":
                    raise ValueError("Invalid runtime frame")
                request_id = frame.get("id")
                if "method" in frame and "id" in frame:
                    # No host tools, secondary sessions, or automatic approvals via SDK requests.
                    decision = ({"result": {"outcome": "rejected"}} if frame["method"] == "approval/request"
                                else {"error": {"code": -32601, "message": "Host request is not supported"}})
                    await self._send({"jsonrpc": "2.0", "id": request_id, **decision})
                elif type(request_id) is int:
                    reply = self._pending.get(request_id)
                    if reply and not reply.done():
                        if "error" in frame or not isinstance(frame.get("result"), dict):
                            reply.set_exception(HarnessError("DeepSeek Harness rejected the request."))
                        else:
                            reply.set_result(frame["result"])
                else:
                    event = project_event(frame, self._allowed_sessions)
                    if event:
                        for key, value in event.data.items():
                            if isinstance(value, str):
                                for secret in self._excluded_values:
                                    value = value.replace(secret, "[redacted]")
                                event.data[key] = value
                        self._events.put_nowait(event)
        except (ValueError, OSError, asyncio.QueueFull):
            # Fail rather than silently pretend a transcript with missing messages is complete.
            with suppress(ProcessLookupError):
                self.process.kill()
        finally:
            self._failed = True
            for reply in self._pending.values():
                if not reply.done():
                    reply.set_exception(HarnessError("DeepSeek Harness disconnected."))
