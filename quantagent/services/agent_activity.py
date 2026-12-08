from __future__ import annotations

import re
from collections import OrderedDict
from datetime import datetime, timedelta, timezone
from uuid import uuid4

TERMINAL = {"completed", "failed", "interrupted", "cancelled", "unknown"}
_activities: OrderedDict[str, dict] = OrderedDict()


def now():
    return datetime.now(timezone.utc)


def snapshot():
    current = now()
    for key, item in list(_activities.items()):
        ttl = 2 if item["phase"] == "completed" else 30
        if item["phase"] in TERMINAL and current - item["updated_at"] >= timedelta(seconds=ttl):
            _activities.pop(key, None)
    return {"items": list(_activities.values())}


class Activity:
    def __init__(self, kind, group_id, group_name, target_id, *, role=None, parent=None):
        self.id = str(uuid4())
        self.item = {"run_id": self.id, "revision": 0, "kind": kind, "group_id": str(group_id),
                     "group_name": group_name, "target_id": str(target_id), "role": role,
                     "parent_run_id": parent, "started_at": now()}
        self.update("preparing")

    def update(self, phase, *, error=None, tool=None, prompt_budget=None):
        if self.item.get("phase") in TERMINAL:
            return
        item = {**self.item, "revision": self.item["revision"] + 1, "phase": phase, "updated_at": now()}
        if isinstance(error, str) and re.fullmatch(r"[A-Z][A-Z0-9_]{2,79}", error):
            item["error"] = error
        if prompt_budget is not None and phase == "failed":
            item["prompt_budget"] = {key: prompt_budget[key] for key in ("stage", "prompt_chars", "limit_chars")}
        if phase != "tool_running":
            item.pop("tool", None)
        if tool in {"read", "qa_workspace", "qa_watch", "qa_strategy", "qa_backtest", "qa_news", "qa_market", "qa_macro"}:
            item["tool"] = tool
        self.item = item
        if self.id not in _activities and len(_activities) >= 256:
            snapshot()
            if len(_activities) >= 256:
                victim = next((key for key, old in _activities.items() if old["phase"] in TERMINAL), None)
                if victim is not None:
                    _activities.pop(victim)
                else:
                    return
        _activities[self.id] = item
