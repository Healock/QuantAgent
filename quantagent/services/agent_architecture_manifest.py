from __future__ import annotations

import re
from typing import Annotated, Literal
from urllib.parse import urlsplit

import yaml
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError, model_validator
from yaml.events import AliasEvent, CollectionEndEvent, CollectionStartEvent
from yaml.nodes import MappingNode

MAX_MANIFEST_BYTES = 32 * 1024
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1024)]
AgentId = Annotated[str, StringConstraints(max_length=120, pattern=r"^[a-z0-9]+(?:[.-][a-z0-9]+)*$")]
Version = Annotated[str, StringConstraints(max_length=40, pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.+-]*$")]
Positive = Annotated[int, Field(gt=0)]
Names = Annotated[list[Text], Field(max_length=64)]


class ContractModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class Resources(ContractModel):
    cpu: Annotated[str, StringConstraints(max_length=12, pattern=r"^\d+(?:\.\d+)?$")]
    mem: Annotated[str, StringConstraints(pattern=r"^[1-9][0-9]{0,8}(?:Ki|Mi|Gi)$")]
    timeout_s: Positive = 120
    max_output_bytes: Positive


class Runtime(ContractModel):
    type: Literal["container", "process", "remote_http", "cli_agent"]
    image: Text | None = None
    command: Annotated[list[Text], Field(min_length=1, max_length=32)] | None = None
    env_allow: Annotated[
        list[Annotated[str, StringConstraints(pattern=r"^[A-Za-z_][A-Za-z0-9_]{0,127}$")]], Field(max_length=64)
    ] = Field(default_factory=list)
    resources: Resources


class Capabilities(ContractModel):
    market_data: Names = Field(default_factory=list)
    timeframes: Names = Field(default_factory=list)
    news: Literal["read", "none"] = "none"
    memory: Literal["read", "read_write", "none"] = "none"
    tools: Names = Field(default_factory=list)
    egress: Annotated[
        list[
            Annotated[
                str,
                StringConstraints(
                    max_length=253,
                    pattern=r"^[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?)+$",
                ),
            ]
        ],
        Field(max_length=64),
    ] = Field(default_factory=list)


class IOContract(ContractModel):
    input_schema: Literal["quantagent.task/v1"]
    output_schema: Literal["quantagent.signal/v1"]
    streaming: bool = False


class Limits(ContractModel):
    max_tokens_per_run: Positive
    max_cost_usd_per_day: Annotated[float, Field(ge=0)]
    max_signals_per_hour: Positive
    max_concurrent_tasks: Positive = 2


class Review(ContractModel):
    contract_test: Literal["required"]
    shadow_days: Positive
    min_resolved_signals: Positive
    max_drawdown_pct: Annotated[float, Field(gt=0, le=100)]


class Integrity(ContractModel):
    sha256: Annotated[str, StringConstraints(pattern=r"^[a-fA-F0-9]{64}$")] | None = None
    signature: Text | None = None
    author: Text | None = None


class AgentManifest(ContractModel):
    schema_version: Annotated[int, Field(ge=1, le=1)]
    id: AgentId
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
    version: Version
    kind: Literal["signal_agent", "research_agent"]
    description: Annotated[str, StringConstraints(max_length=1024)] | None = None
    entry: Text | None = None
    runtime: Runtime
    capabilities: Capabilities = Field(default_factory=Capabilities)
    io: IOContract
    limits: Limits
    review: Review
    integrity: Integrity = Field(default_factory=Integrity)

    @model_validator(mode="after")
    def validate_runtime(self):
        if float(self.runtime.resources.cpu) <= 0:
            raise ValueError("runtime.resources.cpu 必须大于零")
        if self.runtime.type == "container" and not self.runtime.image:
            raise ValueError("container 必须声明 runtime.image")
        if self.runtime.type != "container" and self.runtime.image:
            raise ValueError("runtime.image 只适用于 container")
        if self.runtime.type in {"process", "cli_agent"} and not (self.runtime.command or self.entry):
            raise ValueError("process / cli_agent 必须声明 entry 或 runtime.command")
        if self.runtime.type == "remote_http":
            try:
                endpoint = urlsplit(self.entry or "")
                is_valid = (
                    endpoint.scheme in {"http", "https"}
                    and endpoint.hostname
                    and endpoint.username is None
                    and endpoint.password is None
                    and not endpoint.query
                    and not endpoint.fragment
                    and not re.search(r"[\s\\]", self.entry or "")
                )
                _ = endpoint.port
            except ValueError:
                is_valid = False
            if not is_valid or self.runtime.command:
                raise ValueError("remote_http 需在 entry 声明不含凭据、查询串或片段的 HTTP(S) 地址，不能声明命令")
        return self


class ManifestError(ValueError):
    pass


class ManifestLoader(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        if isinstance(node, MappingNode):
            keys = set()
            for key, _ in node.value:
                if key.tag != "tag:yaml.org,2002:str" or key.value in keys or key.value == "<<":
                    raise ManifestError("agent.yaml 的字段名必须是唯一的文本，且不能使用合并键。")
                keys.add(key.value)
        return super().construct_mapping(node, deep=deep)


def parse_manifest(source: str) -> AgentManifest:
    try:
        # Inspect the stream before constructing YAML objects: no aliases, explicit tags or deep nesting.
        depth = 0
        for index, event in enumerate(yaml.parse(source, Loader=ManifestLoader)):
            if isinstance(event, AliasEvent) or getattr(event, "anchor", None) or getattr(event, "tag", None):
                raise ManifestError("agent.yaml 不支持 YAML 标签、锚点或别名。")
            depth += int(isinstance(event, CollectionStartEvent)) - int(isinstance(event, CollectionEndEvent))
            if index >= 4096 or depth > 12:
                raise ManifestError("agent.yaml 结构过于复杂。")
        return AgentManifest.model_validate(yaml.load(source, Loader=ManifestLoader))
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        where = f"（第 {mark.line + 1} 行）" if mark else ""
        raise ManifestError(f"agent.yaml 不是有效的单文档 YAML{where}。") from exc
    except ValidationError as exc:
        errors = []
        for error in exc.errors(include_input=False, include_url=False)[:5]:
            loc = error["loc"]
            if error["type"] == "extra_forbidden":
                loc = loc[:-1]
            path = ".".join(map(str, loc)) or "agent.yaml"
            message = {"missing": "缺少必填字段", "extra_forbidden": "含有契约未定义的字段"}.get(
                error["type"], error["msg"]
            )
            errors.append(f"{path}：{message}")
        raise ManifestError("；".join(errors)) from exc
    except ManifestError:
        raise
    except (ValueError, OverflowError) as exc:
        # YAML scalar constructors can reject malformed implicit numbers or timestamps.
        raise ManifestError("agent.yaml 存在无法读取的值。") from exc
