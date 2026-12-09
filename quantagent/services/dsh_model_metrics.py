"""Read allowlisted diagnostic metadata from model SSE without changing the stream."""
from __future__ import annotations

import json
from dataclasses import dataclass


MAX_EVENT_BYTES = 256 * 1024
MAX_COUNT = 2**31 - 1
STOP_REASONS = {
    "end_turn": "stop", "stop_sequence": "stop", "stop": "stop", "STOP": "stop",
    "max_tokens": "max_tokens", "length": "max_tokens", "MAX_TOKENS": "max_tokens",
    "tool_use": "tool_call", "tool_calls": "tool_call", "function_call": "tool_call",
    "refusal": "filtered", "content_filter": "filtered", "SAFETY": "filtered", "RECITATION": "filtered",
}


def obj(value):
    return value if isinstance(value, dict) else {}


def token_count(value):
    return value if type(value) is int and 0 <= value <= MAX_COUNT else None


@dataclass
class ModelRequestMetrics:
    index: int
    requested_max_tokens: int | None
    input_tokens: int | None = None
    output_tokens: int | None = None
    reasoning_tokens: int | None = None
    stop_reason: str | None = None
    request_bytes: int | None = None
    request_limit_bytes: int | None = None
    request_bytes_incomplete: bool | None = None
    request_kind: str | None = None
    regular_calls: int | None = None
    regular_limit: int | None = None
    accounted_tokens_before: int | None = None
    token_budget: int | None = None

    def fields(self):
        return {key: value for key, value in vars(self).items() if value is not None}

    def update_usage(self, input_tokens, output_tokens, reasoning_tokens):
        for name, value in (("input_tokens", input_tokens), ("output_tokens", output_tokens),
                            ("reasoning_tokens", reasoning_tokens)):
            count = token_count(value)
            if count is not None:
                setattr(self, name, count)


class ModelSSEMetrics:
    def __init__(self, protocol, metrics, on_event=None):
        self.protocol = protocol
        self.metrics = metrics
        self.on_event = on_event
        self.line = bytearray()
        self.event = bytearray()
        self.skip = False

    def feed(self, chunk: bytes):
        lines = chunk.split(b"\n")
        for line in lines[:-1]:
            self._append(line)
            self._finish_line()
        self._append(lines[-1])

    def finish(self):
        self._finish_line()
        self._finish_event()

    def _append(self, line):
        if len(self.line) + len(line) > MAX_EVENT_BYTES:
            self.skip = True
            self.event.clear()
            self.line[:] = b"!"
        elif not self.skip:
            self.line.extend(line)
        elif line.strip(b"\r"):
            self.line[:] = b"!"

    def _finish_line(self):
        if not self.line.rstrip(b"\r"):
            self._finish_event()
        elif not self.skip and self.line.startswith(b"data:"):
            data = self.line[5:].lstrip(b" ").rstrip(b"\r")
            if len(self.event) + len(data) + 1 <= MAX_EVENT_BYTES:
                self.event.extend(data)
                self.event.append(10)
            else:
                self.skip = True
                self.event.clear()
        self.line.clear()

    def _finish_event(self):
        if self.event:
            try:
                value = json.loads(self.event)
            except (ValueError, RecursionError):
                pass  # Invalid telemetry must not prevent the original response from reaching DSH.
            else:
                if isinstance(value, dict):
                    self._record(value)
                    if self.on_event:
                        self.on_event(value)
        self.event.clear()
        self.skip = False

    def _record(self, value):
        metrics = self.metrics
        if self.protocol == "deepseek-official":
            kind = value.get("type")
            if kind == "message_start":
                usage = obj(obj(value.get("message")).get("usage"))
                stop = None
            elif kind == "message_delta":
                usage = obj(value.get("usage"))
                stop = obj(value.get("delta")).get("stop_reason")
            else:
                return
            # Anthropic-format input_tokens excludes cached input. Record the combined input when available.
            base = token_count(usage.get("input_tokens"))
            input_tokens = None if base is None else base + sum(
                token_count(usage.get(key)) or 0 for key in ("cache_read_input_tokens", "cache_creation_input_tokens")
            )
            output = usage.get("output_tokens") if kind == "message_delta" else None
            reasoning = obj(usage.get("output_tokens_details")).get("thinking_tokens")
        elif self.protocol == "google":
            usage = obj(value.get("usageMetadata"))
            candidates = value.get("candidates")
            stop = obj(candidates[0]).get("finishReason") if isinstance(candidates, list) and candidates else None
            input_tokens = usage.get("promptTokenCount")
            reasoning = token_count(usage.get("thoughtsTokenCount"))
            visible = token_count(usage.get("candidatesTokenCount"))
            output = visible + (reasoning or 0) if visible is not None else None
        else:
            usage = obj(value.get("usage"))
            choices = value.get("choices")
            stop = obj(choices[0]).get("finish_reason") if isinstance(choices, list) and choices else None
            input_tokens, output = usage.get("prompt_tokens"), usage.get("completion_tokens")
            reasoning = obj(usage.get("completion_tokens_details")).get("reasoning_tokens")
        metrics.update_usage(input_tokens, output, reasoning)
        if isinstance(stop, str):
            metrics.stop_reason = STOP_REASONS.get(stop, "other")
