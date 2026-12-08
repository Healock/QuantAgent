from __future__ import annotations

import re

from pydantic import ValidationError

from quantagent.services.agent_group_contract import GroupError


class ToolRejection(GroupError):
    """An expected denial with bounded feedback safe to show to the role and operator."""

    marker = "[QA_TOOL_REJECTED]"

    def __init__(self, code: str, guidance: str):
        super().__init__(code)
        self.guidance = guidance

    def response(self) -> dict:
        # The pinned DSH adapter passes the string in `error` to the model as a tool result.
        return {"code": str(self), "error": f"{self.marker} {self}: {self.guidance}"}

    @classmethod
    def matches(cls, text: str) -> bool:
        return cls.marker in text[:200]


def invalid_arguments(exc: Exception) -> ToolRejection:
    if isinstance(exc, ValidationError):
        issues = []
        bounds = {"greater_than": "gt", "greater_than_equal": "ge", "less_than": "lt", "less_than_equal": "le",
                  "string_too_long": "max_length", "string_too_short": "min_length", "too_long": "max_length", "too_short": "min_length"}
        for issue in exc.errors(include_input=False, include_url=False)[:4]:
            field = re.sub(r"[^a-zA-Z0-9_.-]", "?", ".".join(map(str, issue["loc"]))[:80]) or "arguments"
            kind = issue["type"]
            bound = bounds.get(kind)
            value = issue.get("ctx", {}).get(bound) if bound else None
            detail = f", {bound}={value}" if type(value) in {int, float} else ""
            issues.append(f"{field} ({kind}{detail})")
        detail = "Invalid fields: " + "; ".join(issues) + ". "
    else:
        detail = "The tool call is missing required arguments or uses the wrong value types. "
    return ToolRejection("WORKSPACE_INVALID_ARGUMENTS", detail +
                         "Check the tool schema and correct the arguments before calling it again.")
