from __future__ import annotations

import hmac
import os
import re
from typing import Literal
from uuid import UUID

from fastapi import Request, APIRouter, Body, Header, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import AwareDatetime, Field, field_validator, model_validator
from tortoise.exceptions import IntegrityError
from tortoise.transactions import in_transaction

from quantagent.models import (
    AgentGroup,
    AgentGroupAction,
    AgentGroupBinding,
    AgentGroupConversationEvent,
    AgentGroupLesson,
    AgentGroupResearch,
    AgentGroupRun,
    AgentGroupWorkspaceRevision,
    BotInstance,
    BotMode,
    BotStatus,
    BotStrategyVersion,
)
from quantagent.services.agent_group_commands import Command, run_command
from quantagent.services.agent_group_contract import (
    Contract,
    GroupConfig,
    GroupError,
    digest,
    resolve_roles,
)
from quantagent.services.agent_group_conversations import FRAMEWORKS, latest_conversation, role_timeline
from quantagent.services.agent_group_chat import send_message
from quantagent.services.agent_group_work import enqueue
from quantagent.services.agent_group_workspace import revision_data
from quantagent.services.deepseek_harness import Role
from quantagent.services.agent_group_paper import assert_flat
from quantagent.services.agent_group_service import normalize_symbol
from quantagent.services import agent_group_research as research
from quantagent.services import dsh_sandbox
from quantagent.services.dsh_live_reply import stream_reply
from quantagent.services.data_sources import resolve_data_source, source_to_market_config
from quantagent.services.python_strategy_runtime import validate_python_strategy
from quantagent.services.research_markets import (
    PAIR_PATTERN, MarketCatalogUnavailable, ResearchTimeframe, market_catalog,
)
from quantagent.services.strategy_engine import create_strategy_from_python_source

router = APIRouter()


def ok(data):
    return {"status": "success", "data": data}


def serialize(group):
    return {
        "id": group.id,
        "name": group.name,
        "manifest": group.manifest,
        "roles": group.roles,
        "architecture_id": group.architecture_id,
        "meeting_config": group.meeting_config,
        "watch": {key: group.watch_state[key] for key in ("bootstrap", "reason", "rules", "updated_at") if key in group.watch_state},
        "updated_at": group.updated_at,
    }


def run_data(run, *, detail=False):
    # Internal routing snapshots are not returned to the browser.
    context = run.context
    data = {
        "id": run.id,
        "bot_id": run.bot_ref,
        "status": run.status,
        "reason": run.reason,
        "source": context["source"],
        "strategy_version_id": run.strategy_version_id,
        "bar_time": run.bar_time,
        "trade_id": run.trade_id,
        "created_at": run.created_at,
        "recap_status": run.recap_status,
    }
    if detail:
        data.update(
            stages=run.stages,
            settlement=run.settlement,
            recap=run.recap,
            evidence=context.get("evidence"),
            news=context.get("news", []),
            market=context.get("market", []),
            lessons_used=context.get("lessons", {}),
            manifest=context["manifest"],
            risk=context["risk"],
            account=context.get("account"),
            role_config=context["roles"],
        )
    return data


def lesson_data(lesson):
    return {
        "id": lesson.id,
        "status": lesson.status,
        "candidate_version_id": lesson.candidate_version_id,
        "hypothesis": lesson.hypothesis,
        "freeze_at": lesson.freeze_at,
        "window_end": lesson.window_end,
        "metrics": lesson.metrics,
        "created_at": lesson.created_at,
    }


async def get_group(group_id):
    group = await AgentGroup.get_or_none(id=group_id)
    if not group:
        raise HTTPException(404, "Agent group not found.")
    return group


async def get_run(group_id, run_id):
    run = await AgentGroupRun.get_or_none(id=run_id, group_id=group_id)
    if not run:
        raise HTTPException(404, "Agent group run not found.")
    return run


@router.get("")
async def list_groups():
    groups = await AgentGroup.all().order_by("name")
    bindings = await AgentGroupBinding.all()
    return ok(
        [
            {**serialize(group), "bot_ids": [row.bot_id for row in bindings if row.group_id == group.id]}
            for group in groups
        ]
    )


@router.get("/architecture-options")
def architecture_options():
    return ok([{**item, "status": "available" if dsh_sandbox.enabled() else item["status"]} for item in FRAMEWORKS])


def validate_architecture(architecture_id: str | None):
    if architecture_id is not None and architecture_id not in {item["id"] for item in FRAMEWORKS}:
        raise HTTPException(422, "该 Agent 架构未提供小组适配，不能设为小组目标架构。")


@router.get("/{group_id}/conversation")
async def group_conversation(group_id: UUID, work: UUID | None = None, role: Role | None = None, summary_only: bool = False):
    await get_group(group_id)
    data = await latest_conversation(group_id, work, role, summary_only=summary_only)
    if work and not data["meeting_id"]:
        raise HTTPException(404, "Conversation not found.")
    return ok(data)


@router.get("/{group_id}/timeline/{role}")
async def group_role_timeline(group_id: UUID, role: Role, work: UUID | None = None,
                              before: int | None = Query(None, ge=1, le=2**63 - 1)):
    await get_group(group_id)
    return ok(await role_timeline(group_id, role, work_id=work, before=before))


@router.get("/{group_id}/timeline/{role}/live")
async def group_live_reply(group_id: UUID, role: Role, work: UUID | None = None):
    await get_group(group_id)
    return StreamingResponse(stream_reply(group_id, role, work), media_type="text/event-stream", headers={
        "Cache-Control": "private, no-store, no-transform", "X-Accel-Buffering": "no",
    })


class ConversationMessage(Contract):
    text: str = Field(min_length=1, max_length=2000)

    @field_validator("text", mode="before")
    @classmethod
    def trim_text(cls, value):
        return value.strip() if isinstance(value, str) else value


def require_chat_message(text):
    if re.fullmatch(r"/[A-Za-z][A-Za-z0-9_-]*|/", text):
        raise HTTPException(422, "请从对话输入框的命令菜单执行斜杠命令。")


@router.post("/{group_id}/conversation/{meeting_id}/{role}/messages", status_code=202)
async def group_conversation_message(group_id: UUID, meeting_id: UUID, role: Role, payload: ConversationMessage):
    await get_group(group_id)
    require_chat_message(payload.text)
    try:
        event_id = await send_message(group_id, meeting_id, role, payload.text)
    except GroupError as exc:
        raise HTTPException(409, str(exc)) from None
    return ok({"id": str(event_id)})


async def queue_work(group_id, kind, **kwargs):
    group = await get_group(group_id)
    try:
        row = await enqueue(group, kind, **kwargs)
    except GroupError as exc:
        raise HTTPException(409, str(exc)) from None
    return ok({"id": str(row.id)})


class RoleMessage(ConversationMessage):
    reply_to: UUID | None = None


@router.post("/{group_id}/roles/{role}/messages", status_code=202)
async def role_message(group_id: UUID, role: Role, payload: RoleMessage):
    require_chat_message(payload.text)
    return await queue_work(group_id, "chat", role=role, text=payload.text, reply_to=payload.reply_to)


class RoleCommand(Contract):
    command: Command
    work_id: UUID | None = None


@router.post("/{group_id}/roles/{role}/commands")
async def group_role_command(group_id: UUID, role: Role, payload: RoleCommand):
    await get_group(group_id)
    try:
        data = await run_command(group_id, role, payload.command, payload.work_id)
        return ok({"command": payload.command, "data": data})
    except GroupError as exc:
        raise HTTPException(409, str(exc)) from None


class ResearchTopic(ConversationMessage):
    replay_from_work_id: UUID | None = None
    cutoff_at: AwareDatetime | None = None

    @model_validator(mode="after")
    def replay_pair(self):
        if (self.replay_from_work_id is None) != (self.cutoff_at is None):
            raise ValueError("replay_from_work_id and cutoff_at must be supplied together")
        return self


@router.post("/{group_id}/topics", status_code=202)
async def research_topic(group_id: UUID, payload: ResearchTopic):
    return await queue_work(group_id, "study", text=payload.text, replay_from=payload.replay_from_work_id,
                            cutoff_at=payload.cutoff_at)


@router.post("/{group_id}/research/{research_id}/supplements", status_code=202)
async def supplement_review(group_id: UUID, research_id: UUID, payload: ConversationMessage):
    return await queue_work(group_id, "review", review_id=research_id, text=payload.text)


@router.get("/{group_id}/workspace")
async def group_workspace(group_id: UUID, document: UUID | None = None, revision: int | None = Query(None, ge=1),
                          offset: int = Query(0, ge=0)):
    await get_group(group_id)
    rows = AgentGroupWorkspaceRevision.filter(group_id=group_id)
    if document:
        rows = rows.filter(document_id=document)
        selected = await (rows.filter(revision=revision) if revision else rows).order_by("-revision").first()
        if not selected:
            raise HTTPException(404, "Workspace document not found.")
        return ok({"document": revision_data(selected, body=True),
                   "items": [revision_data(row) for row in await rows.order_by("-revision").offset(offset).limit(50)]})
    return ok({"items": [revision_data(row) for row in await rows.order_by("-id").offset(offset).limit(50)]})


@router.post("")
async def create_group(payload: GroupConfig):
    data = payload.model_dump(mode="json")
    validate_architecture(data["architecture_id"])
    try:
        await resolve_roles(data["roles"])
        group = await AgentGroup.create(**data)
    except GroupError as exc:
        raise HTTPException(422, str(exc)) from None
    except IntegrityError:
        raise HTTPException(409, "Agent group name is already in use.") from None
    return ok(serialize(group))


@router.put("/{group_id}")
async def update_group(group_id: UUID, payload: GroupConfig):
    data = payload.model_dump(mode="json")
    if "architecture_id" not in payload.model_fields_set:
        data.pop("architecture_id")
    else:
        validate_architecture(data["architecture_id"])
    try:
        await resolve_roles(data["roles"])
        async with in_transaction():
            group = await AgentGroup.select_for_update().get_or_none(id=group_id)
            if not group:
                raise HTTPException(404, "Agent group not found.")
            if "architecture_id" in data and data["architecture_id"] != "dsh" and group.meeting_config.get("enabled"):
                data["meeting_config"] = {**group.meeting_config, "enabled": False}
            group.update_from_dict(data)
            await group.save(update_fields=(*data, "updated_at"))
    except GroupError as exc:
        raise HTTPException(422, str(exc)) from None
    except IntegrityError:
        raise HTTPException(409, "Agent group name is already in use.") from None
    return ok(serialize(group))


@router.delete("/{group_id}")
async def delete_group(group_id: UUID):
    group = await get_group(group_id)
    if (
        await AgentGroupRun.filter(group_id=group_id).exists()
        or await AgentGroupBinding.filter(group_id=group_id).exists()
        or await AgentGroupConversationEvent.filter(group_id=group_id).exists()
        or await AgentGroupResearch.filter(group_id=group_id).exists()
    ):
        raise HTTPException(409, "Groups with bindings or audit history cannot be deleted.")
    try:
        await group.delete()
    except IntegrityError:
        raise HTTPException(409, "Group is still in use.") from None
    return ok({"deleted": group_id})


class BindingInput(Contract):
    group_id: UUID | None


@router.put("/bots/{bot_id}/binding")
async def bind_group(bot_id: UUID, payload: BindingInput):
    async with in_transaction():
        bot = await BotInstance.select_for_update().get_or_none(id=bot_id)
        if not bot:
            raise HTTPException(404, "Bot not found.")
        if bot.mode != BotMode.SIMULATION or bot.status != BotStatus.STOPPED:
            raise HTTPException(409, "Stop the simulation Bot before changing its group.")
        try:
            await assert_flat(bot_id)
            if payload.group_id:
                group = await AgentGroup.select_for_update().get_or_none(id=payload.group_id)
                if not group:
                    raise HTTPException(404, "Agent group not found.")
                if group.meeting_config.get("enabled"):
                    raise GroupError("Disable DSH meetings before binding a legacy Bot.")
                await AgentGroupBinding.update_or_create(bot_id=bot_id, defaults={"group_id": payload.group_id})
            else:
                await AgentGroupBinding.filter(bot_id=bot_id).delete()
        except GroupError as exc:
            raise HTTPException(409, str(exc)) from None
    return ok({"bot_id": bot_id, "group_id": payload.group_id})


class ResearchInput(Contract):
    symbol: str = Field(pattern=PAIR_PATTERN, max_length=25)
    timeframe: ResearchTimeframe = "1h"
    data_source_id: UUID
    objective: str = Field(default="", max_length=1000)

    @field_validator("symbol")
    @classmethod
    def normalize_pair(cls, value: str) -> str:
        return normalize_symbol(value)


class MeetingSettings(ResearchInput):
    mode: Literal["event", "scheduled_research"] = "event"
    enabled: bool = True


def research_data(row, *, detail=False):
    data = {"id": row.id, "status": row.status, "as_of": row.as_of, "source": row.context["source"],
            "verdict": row.result.get("verdict"), "runtime": row.runtime,
            "kind": row.context.get("kind", "meeting")}
    if detail:
        data.update(reason=row.reason, objective=row.context["objective"], result=row.result, stages=row.stages,
                    preparation=row.context.get("preparation"), evidence=row.context.get("evidence_manifest"),
                    market=row.context.get("market", []), news=row.context.get("news", []))
        evidence = data["evidence"]
        if (row.runtime == "dsh" and row.status == "COMPLETED" and data["kind"] in {"study", "bootstrap"}
                and evidence and evidence.get("manifest_hash") and evidence.get("mode") != "replay"):
            from quantagent.services.research_evidence import timestamp

            entries = evidence.get("entries", [])
            observations = [timestamp(entry.get("observed_at")) for entry in entries]
            if any(entry["key"] == "market" and observed for entry, observed in zip(entries, observations)):
                data["replay_cutoff_at"] = max([research.utc(row.as_of), *(value for value in observations if value)])
    return data


async def validated_source(payload: ResearchInput):
    data_source = await resolve_data_source(payload.data_source_id)
    if not data_source:
        raise HTTPException(422, "所选行情源不存在或已停用。")
    config = source_to_market_config(data_source)
    try:
        catalog = await market_catalog(config)
    except MarketCatalogUnavailable as exc:
        raise HTTPException(503, str(exc)) from None
    if payload.symbol.replace("_", "/") not in catalog.symbols:
        raise HTTPException(422, "所选行情源不提供该交易对。")
    if payload.timeframe not in catalog.timeframes:
        raise HTTPException(422, "所选行情源不支持该周期。")
    source = {key: config[key] for key in ("data_source_id", "data_source_name", "provider", "scenario", "seed", "exchange") if key in config}
    source.update(symbol=payload.symbol, timeframe=payload.timeframe)
    return source


@router.put("/{group_id}/meeting-settings")
async def update_meeting_settings(group_id: UUID, payload: MeetingSettings | None = Body(default=None)):
    if payload is not None:
        if payload.enabled and not dsh_sandbox.enabled():
            raise HTTPException(409, "DSH 小组 Worker 尚未启用。")
        await validated_source(payload)
    async with in_transaction():
        group = await AgentGroup.select_for_update().get_or_none(id=group_id)
        if not group:
            raise HTTPException(404, "Agent group not found.")
        if payload is None:
            settings = {**group.meeting_config, "enabled": False}
        else:
            if group.architecture_id != "dsh":
                raise HTTPException(409, "请先为小组选择 DSH。")
            if await AgentGroupBinding.filter(group_id=group.id).exists():
                raise HTTPException(409, "请先解除旧版 Bot 绑定，再启用 DSH 自动会议。")
            try:
                for route in (await resolve_roles(group.roles, ("researcher",))).values() if payload.enabled else ():
                    await dsh_sandbox.load_destination(route)
            except GroupError as exc:
                raise HTTPException(422, f"角色模型未就绪：{exc}") from None
            options = payload.model_dump(mode="json")
            settings = (group.meeting_config if all(group.meeting_config.get(k) == v for k, v in options.items())
                        else {**options, "starts_at": research.now().isoformat()})
        if settings != group.meeting_config:
            group.watch_state = {}
        group.meeting_config = settings
        await group.save(update_fields=("meeting_config", "watch_state", "updated_at"))
    return ok(serialize(group))


@router.post("/{group_id}/research", status_code=202)
async def create_research(group_id: UUID, payload: ResearchInput):
    source = await validated_source(payload)
    async with in_transaction():
        group = await AgentGroup.select_for_update().get_or_none(id=group_id)
        if not group:
            raise HTTPException(404, "Agent group not found.")
        if group.meeting_config.get("enabled"):
            raise HTTPException(409, "已启用 DSH 自动会议，不运行旧版手动研究。")
        if await AgentGroupResearch.filter(group_id=group_id, status__in=research.ACTIVE).exists():
            raise HTTPException(409, "小组已有一轮研究在进行中。")
        try:
            routing = await resolve_roles(group.roles)
        except GroupError as exc:
            raise HTTPException(422, str(exc)) from None
        row = await AgentGroupResearch.create(group=group, as_of=research.now(), context={
            "source": source, "routing": routing, "manifest": group.manifest, "objective": payload.objective,
        })
    return ok(research_data(row))


@router.get("/{group_id}/research")
async def list_research(group_id: UUID, limit: int = Query(20, ge=1, le=100),
                        runtime: Literal["dsh", "model_api"] | None = None):
    await get_group(group_id)
    query = AgentGroupResearch.filter(group_id=group_id).exclude(work_kind="chat")
    if runtime:
        query = query.filter(runtime=runtime)
    rows = await query.order_by("-created_at").limit(limit)
    return ok([research_data(row) for row in rows])


@router.get("/{group_id}/research/{research_id}")
async def get_research_detail(group_id: UUID, research_id: UUID):
    row = await AgentGroupResearch.get_or_none(group_id=group_id, id=research_id)
    if not row:
        raise HTTPException(404, "Research not found.")
    return ok(research_data(row, detail=True))


@router.get("/{group_id}/runs")
async def list_runs(group_id: UUID, limit: int = Query(30, ge=1, le=100), offset: int = Query(0, ge=0)):
    await get_group(group_id)
    rows = await AgentGroupRun.filter(group_id=group_id).order_by("-created_at").offset(offset).limit(limit)
    return ok([run_data(run) for run in rows])


@router.get("/{group_id}/runs/{run_id}")
async def get_run_detail(group_id: UUID, run_id: UUID):
    run = await get_run(group_id, run_id)
    lessons = await AgentGroupLesson.filter(run_id=run_id).order_by("-created_at")
    actions = await AgentGroupAction.filter(run_id=run_id).values("role", "status", "result")
    return ok({**run_data(run, detail=True), "lessons": [lesson_data(row) for row in lessons], "action_runs": actions})


@router.post("/{group_id}/runs/{run_id}/recap/actions/{role}")
async def dispatch_action(group_id: UUID, run_id: UUID, role: Literal["researcher", "reviewer", "judge"]):
    run = await get_run(group_id, run_id)
    instruction = (run.recap.get("actions") or {}).get(role)
    if run.recap_status != "COMPLETE" or not instruction:
        raise HTTPException(409, "There is no assigned action for this role.")
    action, _ = await AgentGroupAction.get_or_create(run=run, role=role, defaults={"instruction": instruction})
    return ok({"id": action.id, "role": role, "status": action.status})


class LessonInput(Contract):
    hypothesis: str = Field(min_length=1, max_length=1000)
    candidate_version_id: UUID | None = None
    candidate_source: str | None = Field(default=None, min_length=1, max_length=20_000)


@router.post("/{group_id}/runs/{run_id}/lessons")
async def submit_lesson(
    group_id: UUID,
    run_id: UUID,
    payload: LessonInput,
    request: Request,
    x_quantagent_admin_token: str = Header(""),
    x_quantagent_code_admin_token: str = Header(""),
):
    run = await get_run(group_id, run_id)
    if payload.candidate_source and not getattr(request.state, "operator_authenticated", False):
        expected = os.getenv("QUANTAGENT_AGENT_CODE_ADMIN_TOKEN") or os.getenv("QUANTAGENT_ADMIN_TOKEN")
        provided = x_quantagent_code_admin_token or x_quantagent_admin_token
        if not expected or not hmac.compare_digest(provided.encode(), expected.encode()):
            raise HTTPException(401, "Submitting source requires a configured code administrator token.")
    if run.status != "CLOSED" or not run.recap.get("facts"):
        raise HTTPException(409, "A candidate lesson must refer to a completed loss recap.")
    if bool(payload.candidate_source) == bool(payload.candidate_version_id):
        raise HTTPException(422, "Supply either one candidate version or its Python strategy source.")
    base = await BotStrategyVersion.get_or_none(id=run.strategy_version_id)
    if not base or digest(base.source_code) != run.context["strategy_hash"]:
        raise HTTPException(409, "The original decision strategy is unavailable or has changed.")
    bot = await BotInstance.get_or_none(id=run.bot_id) if run.bot_id else None
    if not bot or not await AgentGroupBinding.filter(bot_id=bot.id, group_id=group_id).exists():
        raise HTTPException(409, "The original Bot is no longer bound to this group.")
    candidate = None
    if payload.candidate_version_id:
        candidate = await BotStrategyVersion.get_or_none(
            id=payload.candidate_version_id,
            strategy__bot_id=bot.id,
            strategy__is_active=False,
            source_language="python",
            validation_status="PASSED",
        )
        if not candidate:
            raise HTTPException(422, "Use a validated, inactive Python candidate from this Bot.")
    code = payload.candidate_source if candidate is None else candidate.source_code
    if not code or digest(code) == digest(base.source_code):
        raise HTTPException(422, "The candidate must implement a change from the baseline.")
    symbol = run.context["source"]["symbol"]
    result = None
    if candidate:
        meta = {"timeframe": candidate.timeframe, "symbols": candidate.symbols}
    else:
        result = await validate_python_strategy(code)
        if result.get("status") != "VALIDATED":
            raise HTTPException(422, "The candidate did not pass SDK validation in the strategy sandbox.")
        meta = result.get("meta") or {}
    if meta.get("timeframe") != "1h" or [normalize_symbol(s) for s in meta.get("symbols", [])] != [symbol]:
        raise HTTPException(422, "Candidate symbol and timeframe must match the recap.")
    candidate_hash, baseline_hash = digest(code), digest(base.source_code)
    experiment = digest([str(group_id), run.feed, baseline_hash, candidate_hash])
    async with in_transaction():
        await AgentGroup.select_for_update().get(id=group_id)
        if await AgentGroupLesson.filter(experiment=experiment).exists():
            raise HTTPException(409, "This baseline/candidate pair already has an experiment.")
        if await AgentGroupLesson.filter(
            run__group_id=group_id,
            run__feed=run.feed,
            status__in=["QUEUED", "SCREENING", "WAITING_WINDOW", "EVALUATING"],
        ).exists():
            raise HTTPException(409, "An experiment is already active on this group feed.")
        if candidate is None:
            _, candidate, errors = await create_strategy_from_python_source(
                bot,
                code,
                source="agent_group_lesson",
                revision_reason=payload.hypothesis,
                change_origin="group_lesson",
                parent_version_id=str(base.id),
                sandbox_validation=result,
            )
            if errors:
                raise HTTPException(422, "The candidate failed SDK validation.")
        lesson = await AgentGroupLesson.create(
            run=run,
            candidate_version_id=candidate.id,
            hypothesis=payload.hypothesis,
            experiment=experiment,
            snapshot={"baseline_hash": baseline_hash, "candidate_hash": candidate_hash, "risk": run.context["risk"]},
        )
    return ok(lesson_data(lesson))
