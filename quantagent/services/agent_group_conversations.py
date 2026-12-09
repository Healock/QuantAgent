from __future__ import annotations

import json
import re
from uuid import UUID

from tortoise.expressions import Subquery

from quantagent.models import AgentGroupConversationEvent, AgentGroupResearch
from quantagent.services.agent_group_chat import active_role_chat, chat_states
from quantagent.services.agent_group_commands import CONTEXT_BOUNDARY
from quantagent.services.agent_group_contract import utc
from quantagent.services.agent_tool_mcp import logical_tool_name
from quantagent.services.dsh_live_reply import clear_reply, finish_message, live_reply
from quantagent.services.deepseek_harness import DeepSeekHarness, HarnessEvent, Role, role_session_id

FRAMEWORKS = ({"id": "dsh", "name": "DeepSeek Harness (DSH)", "status": "pending_worker"},)


def evidence_target(name, raw):
    # Persist only an allowlisted evidence identifier, never arbitrary tool arguments.
    try:
        args = json.loads(raw or "")
    except (ValueError, RecursionError):
        return None
    if not isinstance(args, dict):
        return None
    if name == "read" and args.get("file_path") in ("evidence.json", "/workspace/evidence.json"):
        return "/workspace/evidence.json"
    if name in {"qa_market", "qa_news", "qa_macro", "qa_factor_compute"} and args.get("operation") == "read":
        key = args.get("key")
        if isinstance(key, str) and re.fullmatch(r"[A-Za-z0-9:_./-]{1,160}", key):
            return key
    return None


def public_conversation_event(group_id: UUID, event: HarnessEvent) -> tuple[Role, str, dict] | None:
    roles = {role_session_id(group_id, role): role for role in Role}
    role = roles.get(event.session_id)
    if role is None:
        return None
    if event.method == "assistant/message" and isinstance(event.data.get("text"), str):
        return role, "message", {"text": event.data["text"][:16_000]}
    if event.method == "tool/call" and isinstance(event.data.get("name"), str):
        data = {"name": logical_tool_name(event.data["name"])[:200]}
        if isinstance(call_id := event.data.get("callId"), str) and call_id:
            data["call_id"] = call_id[:200]
            if (target := evidence_target(data["name"], event.data.get("arguments"))) is not None:
                data["evidence_target"] = target
        return role, "tool_call", data
    if event.method == "tool/result" and isinstance(event.data.get("text"), str):
        data = {"text": event.data["text"][:8_000], "failed": event.data.get("failed") is True}
        if isinstance(call_id := event.data.get("toolCallId"), str) and call_id:
            data["call_id"] = call_id[:200]
        return role, "tool_result", data
    if event.method == "session.status" and event.data.get("status") in {"running", "idle"}:
        return role, "status", {"status": event.data["status"]}
    # Harness user/message can include a platform task/prompt; those events are not browser-visible.
    return None


async def record_conversation_event(group_id: UUID, meeting_id: UUID, event: HarnessEvent) -> None:
    public = public_conversation_event(group_id, event)
    if public:
        role, kind, data = public
        await AgentGroupConversationEvent.create(
            group_id=group_id, meeting_id=meeting_id, role=role.value, kind=kind, data=data
        )
        if kind == "message":
            finish_message((group_id, meeting_id, role), data["text"])
        elif kind == "status" and data["status"] == "idle":
            clear_reply((group_id, meeting_id, role))


async def collect_conversation_events(harness: DeepSeekHarness, meeting_id: UUID) -> None:
    """Run alongside one trusted meeting's harness; cancel after its final event is drained."""
    while True:
        event = await harness.next_event()
        await record_conversation_event(harness.group_id, meeting_id, event)


async def latest_conversation(group_id: UUID, work_id: UUID | None = None, role: Role | None = None, *,
                              summary_only: bool = False) -> dict:
    events = AgentGroupConversationEvent.filter(group_id=group_id).exclude(kind=CONTEXT_BOUNDARY)
    query = AgentGroupResearch.filter(group_id=group_id, runtime="dsh")
    if work_id is not None:
        query = query.filter(id=work_id)
        events = events.filter(meeting_id=work_id)
    elif role is not None:
        query = query.filter(chat_role=role.value, work_kind="chat")
    else:
        query = query.exclude(work_kind="chat")
    meeting = await query.order_by("-created_at").first()
    latest = None
    if not meeting and role is None:
        fallback = events if work_id is not None else events.exclude(meeting_id__in=Subquery(
            AgentGroupResearch.filter(group_id=group_id, work_kind="chat").values("id")
        ))
        latest = await fallback.order_by("-id").first()
    if not meeting and not latest:
        return {"meeting_id": None, "events": [], "truncated": False}
    meeting_id = meeting.id if meeting else latest.meeting_id
    if summary_only:
        rows = []
    elif role is not None and work_id is None:
        rows = await events.filter(role=role.value, meeting_id__in=Subquery(query.values("id"))).order_by("-id").limit(121)
    else:
        rows = await events.filter(meeting_id=meeting_id).order_by("-id").limit(121)
    states = chat_states(group_id, meeting_id)

    def data(row):
        if row.kind == "user_message" and row.data.get("status") == "accepted" and meeting and row.meeting_id == meeting.id:
            status = {"COMPLETED": "answered", "FAILED": "failed"}.get(meeting.status, "accepted")
            return {**row.data, "status": status}
        if row.kind == "user_message" and row.data.get("status") == "queued" and states.get(row.role) != "busy":
            return {**row.data, "status": "failed"}  # No active worker owns this message after an abrupt shutdown.
        return row.data

    return {
        "meeting_id": meeting_id,
        "events": [
            {"id": str(row.id), "role": row.role, "kind": row.kind, "data": data(row), "at": utc(row.created_at)}
            for row in reversed(rows[:120])
        ],
        **({"chat_states": states} if states else {}),
        "truncated": len(rows) > 120,
        **({"meeting": {"status": meeting.status, "reason": meeting.reason, "result": meeting.result,
                        "as_of": utc(meeting.as_of), "kind": meeting.context.get("kind", "meeting"),
                        "parent_id": meeting.context.get("parent_id"), "stages": {
                            role: {"status": stage.get("status"), "reason": stage.get("reason"),
                                   "initial_complete": "initial" in stage,
                                   **({"diagnostic": stage["diagnostic"]} if "diagnostic" in stage else {})}
                            for role, stage in meeting.stages.items()
                        }}} if meeting else {}),
    }


TIMELINE_PAGE_SIZE = 80


async def role_timeline(group_id: UUID, role: Role, *, work_id: UUID | None = None, before: int | None = None):
    """A member's durable public events and the current reply preview."""
    snapshot = live_reply(group_id, role, work_id) if before is None else None
    events = AgentGroupConversationEvent.filter(group_id=group_id, role=role.value).exclude(kind=CONTEXT_BOUNDARY)
    if work_id is not None:
        events = events.filter(meeting_id=work_id)
    if before is not None:
        events = events.filter(id__lt=before)
    page = await events.order_by("-id").limit(TIMELINE_PAGE_SIZE + 1)
    rows = page[:TIMELINE_PAGE_SIZE]
    work_ids = {row.meeting_id for row in rows}
    works = {}
    if work_ids:
        works = {row.id: row for row in await AgentGroupResearch.filter(
            group_id=group_id, runtime="dsh", id__in=work_ids).only("id", "work_kind", "status", "as_of", "stages")}
    active = active_role_chat(group_id, role, work_id)
    result = []
    for row in reversed(rows):
        work = works.get(row.meeting_id)
        data = row.data
        if row.kind == "user_message":
            if data.get("status") == "accepted" and work:
                data = {**data, "status": {"COMPLETED": "answered", "FAILED": "failed"}.get(work.status, "accepted")}
            elif data.get("status") == "queued" and chat_states(group_id, row.meeting_id).get(row.role) != "busy":
                data = {**data, "status": "failed"}
        if row.kind == "status" and data.get("status") == "failed" and work:
            stage = work.stages.get(role.value, {})
            if stage.get("reason") == data.get("reason") and stage.get("diagnostic"):
                data = {**data, "diagnostic": stage["diagnostic"], "initial_complete": "initial" in stage}
        result.append({"id": str(row.id), "role": row.role, "work_id": str(row.meeting_id), "kind": row.kind,
                       "at": utc(row.created_at), "data": data})
    preview = None
    if snapshot:
        draft, started_at = snapshot
        # A final message may have committed while this request was awaiting the database.
        if not any(event["kind"] == "message" and event["work_id"] == draft["work_id"]
                   and event["at"] >= started_at for event in result):
            preview = draft
    return {"events": result, **({"preview": preview} if preview else {}), "older_before": str(rows[-1].id) if len(page) > TIMELINE_PAGE_SIZE else None,
            "live": active, "works": {str(id): {"kind": row.work_kind, "status": row.status, "as_of": utc(row.as_of)}
                                     for id, row in works.items()}}
