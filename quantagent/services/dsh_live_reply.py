"""Bounded public reply previews for active DSH model requests."""
from __future__ import annotations

import asyncio
import itertools
import json
from dataclasses import dataclass
from datetime import datetime, timezone

from quantagent.services.dsh_model_metrics import obj

MAX_REPLY_CHARS = 16_000
_ids = itertools.count(1)
_previews = {}


def public_text(protocol, event):
    if protocol == "deepseek-official":
        delta = obj(event.get("delta"))
        block = obj(event.get("content_block"))
        if event.get("type") == "content_block_delta" and delta.get("type") == "text_delta":
            yield delta.get("text")
        elif event.get("type") == "content_block_start" and block.get("type") == "text":
            yield block.get("text")
    elif protocol == "google":
        candidates = event.get("candidates")
        content = obj(obj(candidates[0]).get("content")) if isinstance(candidates, list) and candidates else {}
        parts = content.get("parts")
        if isinstance(parts, list):
            for part in map(obj, parts):
                if part.get("thought", False) is False:
                    yield part.get("text")
    else:
        choices = event.get("choices")
        if isinstance(choices, list) and choices:
            yield obj(obj(choices[0]).get("delta")).get("content")


def reasoning_text(protocol, event):
    if protocol == "deepseek-official":
        delta = obj(event.get("delta"))
        block = obj(event.get("content_block"))
        if event.get("type") == "content_block_delta" and delta.get("type") == "thinking_delta":
            yield delta.get("thinking")
        elif event.get("type") == "content_block_start" and block.get("type") == "thinking":
            yield block.get("thinking")
    elif protocol == "google":
        candidates = event.get("candidates")
        content = obj(obj(candidates[0]).get("content")) if isinstance(candidates, list) and candidates else {}
        parts = content.get("parts")
        if isinstance(parts, list):
            for part in map(obj, parts):
                if part.get("thought") is True:
                    yield part.get("text")
    else:
        choices = event.get("choices")
        if isinstance(choices, list) and choices:
            delta = obj(obj(choices[0]).get("delta"))
            yield delta.get("reasoning_content") or delta.get("reasoning")


def redact(text, secret):
    if not secret:
        return text
    text = text.replace(secret, "[redacted]")
    # Hold back a suffix that might be the start of a split credential.
    for length in range(min(len(text), len(secret) - 1), 0, -1):
        if text.endswith(secret[:length]):
            return text[:-length]
    return text


@dataclass
class LiveReply:
    id: int
    at: datetime
    text: str = ""
    done: bool = False
    reasoning: str = ""

    def feed(self, protocol, event):
        for text in reasoning_text(protocol, event):
            if isinstance(text, str):
                self.reasoning += text[:MAX_REPLY_CHARS - len(self.reasoning)]
        for text in public_text(protocol, event):
            if isinstance(text, str):
                self.text += text[:MAX_REPLY_CHARS - len(self.text)]

    def visible_reasoning(self, secret):
        return redact(self.reasoning, secret).lstrip()

    def visible_text(self, secret):
        text = redact(self.text, secret).lstrip()
        if text.startswith("{"):
            return ""
        # Keep structured conclusions for the existing field-by-field renderer.
        lines = text.splitlines(keepends=True)
        for index, line in enumerate(lines):
            marker = line.lstrip().lower().rstrip()
            if marker and (marker.startswith("```json") or (index == len(lines) - 1 and "```json".startswith(marker))):
                return "".join(lines[:index])
        return text


def start_reply(scope, secret):
    reply = LiveReply(next(_ids), datetime.now(timezone.utc))
    _previews[scope] = (reply, secret)
    return reply


def clear_reply(scope, reply=None):
    current = _previews.get(scope)
    if current and (reply is None or current[0] is reply):
        _previews.pop(scope, None)


def finish_message(scope, text):
    current = _previews.get(scope)
    if current:
        reply, secret = current
        visible = reply.visible_text(secret).strip()
        if reply.done or (visible and text.lstrip().startswith(visible)):
            clear_reply(scope, reply)


def live_reply(group_id, role, work_id):
    matches = ((scope, entry) for scope, entry in _previews.items()
               if scope[0] == group_id and scope[2] == role and (work_id is None or scope[1] == work_id))
    latest = max(matches, key=lambda item: item[1][0].id, default=None)
    if latest is None:
        return None
    scope, (reply, secret) = latest
    return {"id": str(reply.id), "work_id": str(scope[1]), "at": reply.at.isoformat(),
            "text": reply.visible_text(secret), "thinking": bool(reply.reasoning and not reply.text and not reply.done),
            "reasoning": reply.visible_reasoning(secret)}, reply.at


async def stream_reply(group_id, role, work_id):
    """Send changed previews only. Reconnect periodically to recheck the session."""
    previous = object()
    for tick in range(600):
        current = live_reply(group_id, role, work_id)
        snapshot = current[0] if current else None
        if snapshot != previous:
            previous = snapshot
            yield f"data: {json.dumps(snapshot, ensure_ascii=False)}\n\n"
        elif tick % 100 == 0:
            yield ": keepalive\n\n"
        await asyncio.sleep(0.1)
