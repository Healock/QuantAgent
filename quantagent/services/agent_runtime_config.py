from __future__ import annotations

import json
from dataclasses import dataclass, field
from time import monotonic
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from quantagent.services.config_files import read_quantagent_config


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class StageBudget(Settings):
    calls: int = Field(ge=1, le=250)
    token_budget: int = Field(ge=4096, le=100_000_000)
    seconds: int = Field(ge=30, le=3600)
    final_seconds: int = Field(default=30, ge=5, le=300)

    @model_validator(mode="after")
    def validate_reserve(self):
        if self.final_seconds >= self.seconds:
            raise ValueError("收尾预留时间必须小于运行时限。")
        return self


class ContextPolicy(Settings):
    model_window: int | None = Field(default=None, ge=4096, le=10_000_000)
    context_window: int = Field(default=65_536, ge=4096, le=10_000_000)
    output_tokens: int = Field(default=4096, ge=256, le=131_072)
    auto_compact: bool = True
    compact_at_percent: int = Field(default=80, ge=20, le=95)
    retain_percent: int = Field(default=16, ge=1, le=80)
    headroom_tokens: int = Field(default=8192, ge=512, le=1_000_000)
    summary_tokens: int = Field(default=2048, ge=128, le=131_072)
    overflow_retries: int = Field(default=1, ge=0, le=3)
    compaction_retries: int = Field(default=1, ge=0, le=3)

    @model_validator(mode="after")
    def validate_window(self):
        if self.model_window is not None and self.context_window > self.model_window:
            raise ValueError("平台使用窗口不能超过模型实际窗口。")
        available = self.context_window - self.output_tokens
        threshold = min(self.context_window * self.compact_at_percent // 100, available - self.headroom_tokens)
        if (self.summary_tokens > self.output_tokens or self.summary_tokens > self.headroom_tokens
                or threshold <= self.summary_tokens + available * self.retain_percent // 100):
            raise ValueError("压缩阈值必须容纳近期原文和摘要；摘要预算不能超过输出上限或预留空间。")
        return self


class ModelPolicy(ContextPolicy):
    provider_id: Annotated[str, StringConstraints(pattern=r"^[0-9a-f-]{36}$")]
    model: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9._:/-]{1,160}$")]

    @model_validator(mode="after")
    def validate_provider_id(self):
        if str(UUID(self.provider_id)) != self.provider_id:
            raise ValueError("请选择模型供应商。")
        return self


class MemoryPolicy(Settings):
    recent_messages: int = Field(default=12, ge=0, le=50)
    prior_research: int = Field(default=3, ge=0, le=20)
    estimated_tokens: int = Field(default=3000, ge=0, le=10_000)


class AgentRuntimeConfig(Settings):
    chat: StageBudget = StageBudget(calls=20, token_budget=1_000_000, seconds=240)
    research: StageBudget = StageBudget(calls=60, token_budget=6_000_000, seconds=900, final_seconds=60)
    fallback: ContextPolicy = ContextPolicy()
    models: list[ModelPolicy] = Field(default_factory=list, max_length=100)
    memory: MemoryPolicy = MemoryPolicy()

    @model_validator(mode="after")
    def validate_models(self):
        keys = {(item.provider_id, item.model.removeprefix("models/")) for item in self.models}
        if len(keys) != len(self.models):
            raise ValueError("同一供应商和模型只能有一份配置。")
        if min(self.chat.token_budget, self.research.token_budget) <= max(
                [self.fallback.output_tokens, *(item.output_tokens for item in self.models)]):
            raise ValueError("总 token 预算必须大于单次最大输出，为收尾留出额度。")
        return self

    def for_model(self, provider_id, model, protocol, default_output):
        for item in self.models:
            if item.provider_id == provider_id and item.model.removeprefix("models/") == model.removeprefix("models/"):
                return item
        if protocol == "deepseek-official" and model in {"deepseek-flash", "deepseek-v4-pro"}:
            return ContextPolicy(model_window=1_048_576, context_window=1_048_576, output_tokens=default_output)
        return self.fallback


def load_runtime_config():
    return AgentRuntimeConfig.model_validate(read_quantagent_config().get("agent_runtime", {}))


def bounded_memory(records, policy: MemoryPolicy, *, char_limit: int):
    """Newest first in, bounded by wire size; one UTF-8 byte per estimated token is deliberately conservative."""
    result = []
    for record in records:
        candidate = [*result, record]
        wire = json.dumps(candidate, ensure_ascii=False)
        if len(wire) <= char_limit and len(wire.encode()) <= policy.estimated_tokens:
            result = candidate
    return result


@dataclass
class ModelRunBudget:
    limits: StageBudget
    output_tokens: int
    started: float = field(default_factory=monotonic)
    regular_calls: int = 0
    accounted_tokens: int = 0
    final_used: bool = False
    compaction_calls: int = 0

    def time_left(self):
        return self.started + self.limits.seconds - monotonic()

    def reserve_reason(self, estimated_input=0):
        if self.regular_calls >= self.limits.calls:
            return "calls"
        if self.accounted_tokens + estimated_input + self.output_tokens >= self.limits.token_budget - self.output_tokens:
            return "tokens"
        if self.time_left() <= self.limits.final_seconds:
            return "time"
        return None

    def account(self, metrics):
        self.accounted_tokens += (metrics.input_tokens if metrics.input_tokens is not None else (metrics.request_bytes or 0) // 3)
        self.accounted_tokens += (metrics.output_tokens if metrics.output_tokens is not None else metrics.requested_max_tokens or 0)
