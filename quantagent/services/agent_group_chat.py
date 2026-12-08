from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from uuid import UUID

from quantagent.models import AgentGroupConversationEvent
from quantagent.services.agent_group_contract import GroupError
from quantagent.services.deepseek_harness import HarnessError, Role

CHAT_WINDOW = 45
REPLY_TIMEOUT = 40
MAX_MESSAGES = 3


class RoleChat:
    def __init__(self, group_id: UUID, meeting_id: UUID, role: Role):
        self.group_id = group_id
        self.meeting_id = meeting_id
        self.role = role
        self.lock = asyncio.Lock()
        self.wake = asyncio.Event()
        self.pending = None
        self.count = 0
        self.phase = "waiting"

    @property
    def state(self):
        if self.phase == "closed":
            return "closed"
        if self.pending:
            return "busy"
        return self.phase if self.count < MAX_MESSAGES else "closed"

    async def send(self, text):
        async with self.lock:
            if self.state not in {"waiting", "ready"}:
                raise GroupError("该角色暂时不能接收消息。")
            self.pending = await AgentGroupConversationEvent.create(
                group_id=self.group_id, meeting_id=self.meeting_id, role=self.role.value,
                kind="user_message", data={"text": text, "status": "queued"},
            )
            self.count += 1
            self.wake.set()
            return self.pending.id

    async def finish(self, status):
        if self.pending:
            row = self.pending
            row.data = {**row.data, "status": status}
            await row.save(update_fields=("data",))
            self.pending = None
            self.wake.clear()

    async def drain(self, answer):
        self.phase = "ready"
        loop = asyncio.get_running_loop()
        deadline = loop.time() + CHAT_WINDOW
        while self.count < MAX_MESSAGES or self.pending:
            if not self.pending:
                remaining = deadline - loop.time()
                if remaining <= 0:
                    return
                try:
                    await asyncio.wait_for(self.wake.wait(), remaining)
                except TimeoutError:
                    return
            row = self.pending
            try:
                async with asyncio.timeout(REPLY_TIMEOUT):
                    await answer(row.data["text"])
            except (GroupError, HarnessError, TimeoutError, OSError):
                async with self.lock:
                    self.phase = "closed"
                    await self.finish("failed")
                return
            async with self.lock:
                await self.finish("answered")

    async def close(self):
        async with self.lock:
            self.phase = "closed"
            await self.finish("failed")


# The worker and HTTP routes share one engine process; only transcript events are durable.
_live: dict[tuple[UUID, UUID, Role], RoleChat] = {}


@asynccontextmanager
async def live_chat(group_id: UUID, meeting_id: UUID, role: Role):
    key = group_id, meeting_id, role
    chat = RoleChat(*key)
    _live[key] = chat
    try:
        yield chat
    finally:
        _live.pop(key, None)
        await chat.close()


def chat_states(group_id: UUID, meeting_id: UUID):
    return {role.value: chat.state for role in Role if (chat := _live.get((group_id, meeting_id, role)))}


def active_role_chat(group_id: UUID, role: Role, work_id: UUID | None = None):
    for (group, work, member), chat in _live.items():
        if group == group_id and member == role and (work_id is None or work == work_id) and chat.state != "closed":
            return {"work_id": str(work), "state": chat.state}
    return None


async def send_message(group_id: UUID, meeting_id: UUID, role: Role, text: str):
    chat = _live.get((group_id, meeting_id, role))
    if not chat:
        raise GroupError("该角色的沙盒当前不在线，消息未发送。")
    return await chat.send(text)
