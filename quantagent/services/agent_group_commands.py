from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from tortoise.expressions import Q
from tortoise.transactions import in_transaction

from quantagent.models import AgentGroup, AgentGroupConversationEvent as Event, AgentGroupResearch
from quantagent.services import dsh_sandbox
from quantagent.services.agent_group_contract import GroupError, resolve_roles, utc
from quantagent.services.agent_group_research import ACTIVE
from quantagent.services.agent_runtime_config import load_runtime_config
from quantagent.services.deepseek_harness import Role

Command = Literal["context", "reset", "compact", "status", "evidence"]
CONTEXT_BOUNDARY = "context_boundary"
CHAT_MEMORY_CHARS = 6000
_compacting: set[tuple[UUID, Role]] = set()


@dataclass
class ChatMemory:
    boundary: Event | None
    summary: str
    records: list[tuple[int, dict[str, str]]]

    @property
    def payload(self):
        return {**({"summary": self.summary} if self.summary else {}),
                "recent": [record for _, record in self.records]}

    @property
    def estimated_tokens(self):
        return len(memory_wire(self.payload).encode()) if self.summary or self.records else 0


def memory_wire(payload):
    return json.dumps(payload, ensure_ascii=False)[1:-1]  # Fields embedded inside the operator prompt's JSON object.


async def chat_memory(group_id, role, policy, *, before=None, reply_to=None, char_limit=CHAT_MEMORY_CHARS, db=None):
    events = Event.filter(group_id=group_id, role=role.value).using_db(db)
    boundary = await events.filter(kind=CONTEXT_BOUNDARY).order_by("-id").first()
    if not policy.recent_messages or not policy.estimated_tokens or char_limit <= 0:
        return ChatMemory(boundary, "", [])
    history = events.filter(kind__in=("message", "user_message"))
    if before:
        scope = Q(created_at__lt=before)
        if reply_to:
            scope |= Q(meeting_id=reply_to)
        history = history.filter(scope)
    if boundary:
        history = history.filter(id__gt=boundary.data.get("through_id", boundary.id))
    rows = await history.order_by("-id").limit(policy.recent_messages)

    memory = ChatMemory(boundary, "", [])

    def fits(candidate):
        wire = memory_wire(candidate.payload)
        return len(wire) <= min(CHAT_MEMORY_CHARS, char_limit) and len(wire.encode()) <= policy.estimated_tokens

    for event in rows:
        record = {"speaker": "user" if event.kind == "user_message" else "agent", "text": event.data.get("text", "")[:1500]}
        if record["text"]:
            candidate = ChatMemory(boundary, "", [(event.id, record), *memory.records])
            if fits(candidate):
                memory = candidate
    summary = boundary.data.get("summary", "") if boundary else ""
    if summary and fits(ChatMemory(boundary, summary, memory.records)):
        memory.summary = summary
    return memory


def role_works(group_id, role):
    return AgentGroupResearch.filter(group_id=group_id, runtime="dsh").filter(
        Q(chat_role=role.value) | ~Q(work_kind="chat"))


async def locked_idle_group(group_id, role, db):
    group = await AgentGroup.filter(id=group_id).using_db(db).select_for_update().get_or_none()
    if not group or group.architecture_id != "dsh":
        raise GroupError("CHAT_CONTEXT_UNAVAILABLE")
    if await role_works(group_id, role).using_db(db).filter(status__in=ACTIVE).exists():
        raise GroupError("CHAT_CONTEXT_BUSY")
    return group


async def mutate_context(group_id, role, command):
    if command == "reset":
        async with in_transaction() as db:
            await locked_idle_group(group_id, role, db)
            history = Event.filter(group_id=group_id, role=role.value, kind__in=("message", "user_message")).using_db(db)
            if await history.exists():
                await Event.create(group_id=group_id, meeting_id=group_id, role=role.value,
                                   kind=CONTEXT_BOUNDARY, using_db=db)
        return {"changed": True}

    scope = (group_id, role)
    if scope in _compacting:
        raise GroupError("CHAT_COMPACTION_ACTIVE")
    _compacting.add(scope)
    try:
        policy = load_runtime_config().memory
        async with in_transaction() as db:
            group = await locked_idle_group(group_id, role, db)
            before = await chat_memory(group_id, role, policy, db=db)
        if len(before.records) < 3:
            return {"changed": False, "before": before.estimated_tokens, "after": before.estimated_tokens}
        # Keep up to four recent messages and always leave at least one older message to summarize.
        retain = max(2, min(4, len(before.records) - 2))
        older, recent = before.records[:-retain], before.records[-retain:]
        old = ChatMemory(before.boundary, before.summary, older)
        if old.estimated_tokens < 256:
            return {"changed": False, "before": before.estimated_tokens, "after": before.estimated_tokens}
        route = (await resolve_roles(group.roles, (role.value,)))[role.value]
        summary = await dsh_sandbox.summarize_chat(route, old.payload, max_bytes=old.estimated_tokens // 2)
        after = ChatMemory(before.boundary, summary, recent)
        if not summary or after.estimated_tokens >= before.estimated_tokens:
            raise GroupError("CHAT_COMPACTION_INVALID")
        async with in_transaction() as db:
            locked = await locked_idle_group(group_id, role, db)
            current = await chat_memory(group_id, role, policy, db=db)
            if (getattr(current.boundary, "id", None) != getattr(before.boundary, "id", None)
                    or current.records != before.records or locked.roles != group.roles
                    or policy != load_runtime_config().memory):
                raise GroupError("CHAT_CONTEXT_CHANGED")
            await Event.create(group_id=group_id, meeting_id=group_id, role=role.value, kind=CONTEXT_BOUNDARY,
                               data={"through_id": recent[0][0] - 1, "summary": summary}, using_db=db)
            after = await chat_memory(group_id, role, policy, db=db)
            if (after.summary != summary or after.estimated_tokens >= before.estimated_tokens
                    or not all(record in after.records for record in recent)):
                raise GroupError("CHAT_COMPACTION_INVALID")
        return {"changed": True, "before": before.estimated_tokens, "after": after.estimated_tokens}
    finally:
        _compacting.discard(scope)


async def metrics_for(events):
    event = await events.filter(kind="model_request").order_by("-id").first()
    if not event:
        return None
    data = event.data
    return {"input_tokens": data.get("input_tokens"), "output_tokens": data.get("output_tokens"),
            "window": (data.get("runtime_config") or {}).get("context", {}).get("context_window"),
            "remaining": max(0, data["regular_limit"] - data["regular_calls"])
            if "regular_limit" in data and "regular_calls" in data else None,
            "final_used": data.get("request_kind") == "final", "at": utc(event.created_at)}


async def evidence_for(work, role, events):
    manifest = work.context.get("evidence_manifest") or {}
    # Only a matched successful result proves a read. Reading the file may return a partial page.
    read_calls = await events.filter(kind="tool_call").values_list("data", flat=True)
    calls = {data["call_id"]: data["evidence_target"] for data in read_calls if data.get("evidence_target")}
    successful = (await events.filter(kind="tool_result").values_list("data", flat=True)) if calls else []
    reads = {calls[data["call_id"]] for data in successful if data.get("call_id") in calls
             and not data.get("failed") and data.get("text")}
    stage = work.stages.get(role.value, {})
    refs = sorted({ref for output in (stage.get("initial"), stage.get("output")) if isinstance(output, dict)
                   for ref in output.get("evidence", []) if isinstance(ref, str)})
    return {"file_read": "/workspace/evidence.json" in reads, "read_keys": sorted(reads - {"/workspace/evidence.json"}),
            "references": refs, "keys": [entry["key"] for entry in manifest.get("entries", []) if entry["scope"] == "supplied"],
            "has_manifest": bool(manifest)}


async def run_command(group_id, role, command: Command, work_id=None):
    if command in {"reset", "compact"}:
        return await mutate_context(group_id, role, command)
    all_works = AgentGroupResearch.filter(group_id=group_id, runtime="dsh")
    works = role_works(group_id, role)
    if work_id:
        work = await all_works.get_or_none(id=work_id)
        if work is None:
            raise GroupError("DSH_CONVERSATION_NOT_FOUND")
        if work.work_kind == "chat" and work.chat_role != role.value:
            work = None
    else:
        work = await works.filter(status__in=ACTIVE).order_by("-created_at").first()
        if not work and command in {"status", "evidence"}:
            work = await works.order_by("-created_at").first()
    events = Event.filter(group_id=group_id, meeting_id=work.id, role=role.value) if work else None
    if command == "context":
        policy = load_runtime_config().memory
        memory = await chat_memory(group_id, role, policy)
        return {"summary": memory.summary or None, "recent": memory.payload["recent"],
                "reset": bool(memory.boundary and not memory.boundary.data),
                "messages": len(memory.records), "message_limit": policy.recent_messages,
                "estimated_tokens": memory.estimated_tokens, "token_limit": policy.estimated_tokens,
                "metrics": await metrics_for(events) if work and work.status == "ANALYZING"
                and work.stages.get(role.value, {}).get("status") == "RUNNING" else None}
    if command == "status":
        if not work:
            return {"status": None}
        stage = work.stages.get(role.value, {})
        last = await events.filter(kind__in=("message", "tool_call", "tool_result", "model_request")).order_by("-id").first()
        phase = (await events.filter(kind="status").order_by("-id").first()) if stage.get("status") == "RUNNING" else None
        return {"status": work.status, "stage": stage.get("status"), "reason": stage.get("reason") or work.reason,
                "phase": phase.data.get("status") if phase else None, "last": last.kind if last else None,
                "tool": last.data.get("name") if last and last.kind == "tool_call" else None}
    return await evidence_for(work, role, events) if work else None
