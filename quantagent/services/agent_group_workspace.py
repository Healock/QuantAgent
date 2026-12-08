from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone
from uuid import uuid4

from pydantic import Field, ValidationError
from tortoise.expressions import Q, Subquery
from tortoise.transactions import in_transaction

from quantagent.models import AgentGroup, AgentGroupResearch, AgentGroupWorkspaceRevision as Revision
from quantagent.services import agent_group_research as research, research_evidence as ledger
from quantagent.services.agent_activity import Activity
from quantagent.services.agent_group_contract import Contract, digest, utc
from quantagent.services.agent_group_tool_errors import ToolRejection
from quantagent.services.agent_group_watch import WatchList
from quantagent.services.macro_research import MacroQuery, MacroRead, SOURCES as MACRO_SOURCES, query_macro
from quantagent.services.market_research_query import MarketQuery, MarketRead, market_exchanges, query_market
from quantagent.services.gate_market_research import OPERATIONS as GATE_RESEARCH_OPERATIONS, ResearchQuery as GateQuery, query_gate_research, validate_window as validate_gate_window
from quantagent.services.news_search import NewsQuery, search_news
from quantagent.services.python_strategy_runtime import resolve_strategy_factors, run_strategy_subprocess, source_hash
from quantagent.services.strategy_sdk_contract import strategy_sdk_contract


class Publish(Contract):
    title: str = Field(min_length=1, max_length=150)
    body: str = Field(min_length=1, max_length=24_000)


def revision_data(row, *, body=False):
    return {"id": row.id, "document_id": str(row.document_id), "revision": row.revision,
            "kind": row.kind, "author": row.author, "title": row.title, "work_id": str(row.work_id),
            "created_at": utc(row.created_at).isoformat(), "provenance": row.provenance,
            **({"body": row.body} if body else {})}


async def newest_id(group_id, *, db=None):
    row = await Revision.filter(group_id=group_id).using_db(db).order_by("-id").first()
    return row.id if row else 0


_backtest_slot = asyncio.Lock()
BACKTEST_RISK = {"max_leverage": 1, "default_leverage": 1, "default_position_pct": 0.1,
                 "max_position_pct": 0.1, "fee_rate": 0.001, "allowed_directions": ["LONG", "SHORT"]}


def safe_errors(result):
    if result.get("status") == "ERROR":
        return ["STRATEGY_RUNNER_FAILED"]
    return [str(item)[:400] for item in (result.get("validation_errors") or [])[:5]]


def requested_revision(args):
    value = args.get("id")
    if type(value) is not int or not 0 < value <= 2**53 - 1:
        raise ToolRejection("WORKSPACE_INVALID_ARGUMENTS", "id must be a positive integer workspace revision ID from a tool result.")
    return value


class WorkTools:
    def __init__(self, row, role, activity):
        self.row, self.role, self.activity = row, role, activity
        self.phase = "normal"
        self.calls = 0
        self.backtests = 0
        self.backtest_revision = None
        self.backtest_status = None
        self.confirmed_calls = {}
        self.watch_update = None
        self.news_calls = 0
        self.news_evidence = {}
        self.market_calls = 0
        self.research_market_calls = 0
        self.market_evidence = {}
        self.macro_calls = 0
        self.macro_evidence = {}
        self.asset_evidence = {}
        self.factor_computations = 0
        self.asset_writes = 0
        self.query_cache = {}
        self.lock = asyncio.Lock()
        self.signal_submission = None
        self.signal_refs = None

    def mcp_operations(self, name):
        if self.phase == "blind":
            return []
        ctx = self.row.context
        if name == "qa_signal":
            return ["submit"] if self.signal_refs is not None else []
        if ctx["kind"] == "review":
            return ["read"]
        if ctx.get("replay") and name not in {"qa_market", "qa_news", "qa_macro"}:
            return []
        if self.role == "researcher" and ctx["kind"] in {"study", "bootstrap", "chat"}:
            if name == "qa_market":
                return ["sources", "query", "order_book", "funding_rate", "open_interest", "liquidations", "read"]
            if name == "qa_news":
                return ["query", "read"]
            if name == "qa_macro":
                return ["sources", "query", "read"]
            if name == "qa_factor_compute" and not ctx.get("replay"):
                return ["submit", "status", "read"]
            if ctx["kind"] == "study" and name in {"qa_factor", "qa_strategy_library"}:
                return ["list", "describe", "read", "register", *(["backtest"] if name == "qa_strategy_library" else [])]
        if name == "qa_account" and ctx.get("evidence_mode", "live") == "live":
            return ["snapshot", "read"]
        if name in {"qa_strategy_library", "qa_factor"}:
            return ["list", "describe", "read"]
        return []

    def prepare_signal(self, args):
        from quantagent.services.agent_group_contract import ResearchDecision

        if self.signal_refs is None or self.role != "judge" or self.row.context.get("replay"):
            raise ToolRejection("SIGNAL_TOOL_NOT_ALLOWED", "Only a cleared signal at final judgment may be submitted.")
        if set(args) != {"operation", "reason", "evidence"}:
            raise ToolRejection("SIGNAL_INVALID_ARGUMENTS", "Supply operation=submit, reason and the exact evidence keys.")
        decision = ResearchDecision(verdict="SUBMIT", reason=args["reason"], evidence=args["evidence"]).model_dump()
        if "market" not in decision["evidence"] or set(decision["evidence"]) - self.signal_refs:
            raise ToolRejection("SIGNAL_INVALID_EVIDENCE", "Include market and cite only exact keys visible in this judgment.")
        self.signal_submission = decision
        return {"status": "prepared", "decision": decision}

    def readable(self):
        query = Revision.filter(group_id=self.row.group_id)
        if self.row.context.get("replay"):
            return query.filter(id__lte=self.row.context["workspace_cutoff"])
        if self.phase == "blind":
            candidate = self.row.context.get("candidate", {})
            hidden = [value["document_id"] for key in ("artifact", "backtest") if (value := candidate.get(key))]
            scope = query.filter(id__lte=self.row.context["workspace_cutoff"])
            return scope.exclude(document_id__in=hidden) if hidden else scope
        if self.row.context["kind"] == "review":
            return query.filter(Q(id__lte=self.row.context["workspace_cutoff"]) |
                                Q(work_id=self.row.id) | Q(work_id=self.row.context["parent_id"]))
        return query

    async def publish(self, payload, kind, *, provenance=None, document=None, new_document=False):
        if self.phase == "blind":
            raise ToolRejection("WORKSPACE_BLIND_READ_ONLY",
                "Independent review is read-only. Use the supplied evidence and visible workspace records; do not publish in this phase.")
        data = Publish.model_validate(payload)
        # Preserve exact SDK source bytes; title normalization must not change its provenance hash.
        body = payload["body"] if kind == "strategy" else data.body
        async with in_transaction() as db:
            await AgentGroup.filter(id=self.row.group_id).using_db(db).select_for_update().get()
            total = await Revision.filter(group_id=self.row.group_id).using_db(db).count()
            if total + (2 if new_document and kind == "backtest" else 1) > 1000:
                raise ToolRejection("WORKSPACE_LIMIT",
                    "This group's workspace cannot fit another revision within its 1000-revision limit. Do not retry the write in this task.")
            revision = 1
            if document and not new_document:
                old = await self.readable().filter(document_id=document, kind=kind).using_db(db).order_by("-revision").first()
                if not old:
                    raise ToolRejection("WORKSPACE_NOT_FOUND",
                        "The requested item does not exist or is not visible in this task. Search for an accessible item; do not assume hidden records exist.")
                latest = await Revision.filter(group_id=self.row.group_id, document_id=document).using_db(db).order_by("-revision").first()
                if latest.id != old.id:
                    raise ToolRejection("WORKSPACE_REVISION_CONFLICT",
                        "This document changed after the task's workspace snapshot. Do not overwrite it; use a new document or a new task.")
                revision = latest.revision + 1
            item = await Revision.create(group_id=self.row.group_id, document_id=document or uuid4(), revision=revision,
                kind=kind, work_id=self.row.id, title=data.title, body=body, author=self.role,
                provenance={"evidence_at": self.row.context.get("evidence_at"), **(provenance or {})}, using_db=db)
        return revision_data(item)

    async def call(self, tool, args):
        if tool == "qa_signal":
            return self.prepare_signal(args)
        if self.row.context.get("replay") and (tool == "qa_watch" or args.get("operation") in {"publish", "compute"} or tool == "qa_backtest"):
            raise ToolRejection("REPLAY_READ_ONLY", "Use the evidence already archived. A replay cannot publish or change the watch plan.")
        self.calls += 1
        if self.calls > 20:
            raise ToolRejection("WORKSPACE_TOOL_LIMIT",
                "This role has reached the 20-call workspace tool limit for this task. Stop calling workspace tools and use the evidence already collected.")
        durable = tool == "qa_backtest" or (tool in {"qa_workspace", "qa_strategy"} and args.get("operation") == "publish")
        if not durable:
            return await self._call(tool, args)
        # A corrective turn may repeat a write whose tool response was lost. Reuse acknowledged results.
        key = (self.phase, tool, digest(args))
        if key not in self.confirmed_calls:
            result = await self._call(tool, args)
            if tool != "qa_backtest" or result["status"] != "ERROR":
                self.confirmed_calls[key] = result
            return result
        return self.confirmed_calls[key]

    async def collect(self, kind, operation, payload, counter, fetch, *, local_replay=False):
        signature = digest([kind, operation, self.row.context.get("source", {}), payload])
        if signature in self.query_cache:
            return self.query_cache[signature]
        if getattr(self, counter) >= 4:
            raise ToolRejection(f"{kind.upper()}_TOOL_LIMIT", "Use the evidence already collected. This task allows four distinct queries of this type.")
        archived = None
        if self.row.context.get("replay") and not local_replay:
            archived = await ledger.archive(self.row, signature)
            if archived is None:
                result = {"status": "archive_unavailable", "operation": operation, "items": [],
                          "guidance": "No matching archived query was visible at the replay cutoff. Use the supplied evidence file."}
                self.query_cache[signature] = result
                setattr(self, counter, getattr(self, counter) + 1)
                return result
            result = archived.payload
        else:
            result = await fetch()
        setattr(self, counter, getattr(self, counter) + 1)
        evidence = getattr(self, kind + "_evidence")
        entries = result.get("items", []) if kind == "news" else [result]
        if self.row.context.get("evidence_version") == 2:
            observed = (ledger.timestamp(archived.metadata["observed_at"]) if archived else
                        utc(self.row.as_of) if local_replay else datetime.now(timezone.utc))
            source = {name: result[name] for name in ("provider", "exchange", "symbol", "timeframe", "sources") if name in result}
            if archived is None and not local_replay:
                await ledger.save(self.row, "query:" + signature, kind, "query_result", result,
                                  signature=signature, observed=observed, source=source)
            for item in entries:
                if "key" in item:
                    record = await ledger.save(self.row, item["key"], kind, "supplemental", item,
                        observed=ledger.timestamp(item.get("first_observed_at")) or observed, source=source)
                    evidence[item["key"]] = record.payload
        else:
            for item in entries:
                if "key" in item:
                    evidence.setdefault(item["key"], item)
        if kind == "news":
            result = {**result, "items": [evidence[item["key"]] for item in entries]}
        elif result.get("key") in evidence:
            result = evidence[result["key"]]
        if result.get("status") not in {"unavailable", "error", "rate_limited"}:
            self.query_cache[signature] = result
        return result

    async def market(self, args):
        context = self.row.context
        operation = args.get("operation")
        payload = {key: value for key, value in args.items() if key != "operation"}
        if self.phase == "blind":
            raise ToolRejection("MARKET_TOOL_NOT_ALLOWED", "Read the market snapshot in evidence.json during independent review.")
        if operation == "read":
            try:
                key = MarketRead.model_validate(payload).key
            except ValidationError as exc:
                guidance = ("Copy the complete key from a previous qa_market result or from the keys supplied for this task: "
                            "market: followed by 64 lowercase hexadecimal characters. 'market' is only a citation label. "
                            "For the task's built-in snapshot use read on /workspace/evidence.json; for new data query first.")
                if "key" not in payload:
                    raise ToolRejection("MARKET_EVIDENCE_KEY_REQUIRED", guidance) from None
                if any(issue["loc"] == ("key",) for issue in exc.errors(include_input=False)):
                    raise ToolRejection("MARKET_EVIDENCE_KEY_INVALID", guidance) from None
                raise ToolRejection("MARKET_INVALID_ARGUMENTS", "Use only operation=read and key. " + guidance) from None
            if context["kind"] == "review" and self.role in {"reviewer", "judge"}:
                snapshots = context.get("cited_market", {})
            else:
                snapshots = self.market_evidence
            if key not in snapshots:
                raise ToolRejection("MARKET_EVIDENCE_NOT_FOUND", "That key is not visible in this task. Copy a key from this task’s tool result or supplied evidence; do not guess or reuse another task’s key.")
            return snapshots[key]
        if self.role != "researcher" or context["kind"] not in {"study", "bootstrap", "chat"}:
            raise ToolRejection("MARKET_TOOL_NOT_ALLOWED", "Read the frozen market keys supplied for formal review.")
        source = context.get("source") or {}
        if "key" in payload:
            raise ToolRejection("MARKET_INVALID_ARGUMENTS", "Omit key for this operation. Only read accepts a returned evidence key.")
        if operation == "sources":
            if payload:
                raise ToolRejection("MARKET_INVALID_ARGUMENTS", "Use sources without any other fields.")
            exchanges = ([source["exchange"]] if source.get("exchange") and source.get("provider") != "mock" else []
                         ) if context.get("replay") else [] if source.get("provider") == "mock" else await market_exchanges(source)
            return {"default": source.get("exchange"), "cutoff": utc(self.row.as_of).isoformat(), "exchanges": exchanges,
                    "gate_research": sorted(GATE_RESEARCH_OPERATIONS) if "gate" in exchanges else []}
        if isinstance(operation, str) and operation in GATE_RESEARCH_OPERATIONS:
            query = GateQuery.model_validate(payload)
            validate_gate_window(operation, query, utc(self.row.as_of))
            if query.mode == "snapshot" and context.get("evidence_mode", "live") != "live":
                raise ToolRejection("MARKET_SNAPSHOT_NOT_ALLOWED", "A current order book is available only for immediate research. Use closed historical data.")
            exchange = query.exchange or source.get("exchange")
            if (source.get("provider") == "mock" or exchange != "gate"
                    or (not context.get("replay") and source.get("exchange") != "gate"
                        and "gate" not in await market_exchanges(source))):
                return {"operation": operation, "status": "unsupported", "items": [],
                        "guidance": "This data requires an enabled Gate public source; no live data is mixed into mock research."}
            return await self.collect("market", operation, payload, "research_market_calls",
                lambda: query_gate_research(operation, payload, utc(self.row.as_of)))
        if operation != "query":
            raise ToolRejection("MARKET_INVALID_ARGUMENTS", "Use sources, query, order_book, funding_rate, open_interest, liquidations, or read.")
        MarketQuery.model_validate(payload)
        if source.get("provider") == "mock":
            source = {**source, "frozen_rows": context.get("market", [])}
        return await self.collect("market", operation, payload, "market_calls",
            lambda: query_market(source, payload, utc(self.row.as_of)))

    async def macro(self, args):
        context = self.row.context
        operation = args.get("operation")
        payload = {name: value for name, value in args.items() if name != "operation"}
        if self.phase == "blind":
            raise ToolRejection("MACRO_TOOL_NOT_ALLOWED", "Macro tool evidence is not visible before independent judgment is locked.")
        if operation == "read":
            try:
                key = MacroRead.model_validate(payload).key
            except ValidationError:
                raise ToolRejection("MACRO_EVIDENCE_KEY_INVALID", "Use only operation=read and key. Copy the exact macro: key from the task or query result.") from None
            snapshots = context.get("cited_macro", {}) if context["kind"] == "review" else self.macro_evidence
            if key not in snapshots:
                raise ToolRejection("MACRO_EVIDENCE_NOT_FOUND", "That snapshot is not visible in this task. Use only supplied or returned keys.")
            return snapshots[key]
        if self.role != "researcher" or self.phase != "normal" or context["kind"] not in {"study", "bootstrap", "chat"}:
            raise ToolRejection("MACRO_TOOL_NOT_ALLOWED", "Only the researcher can query. Read the frozen macro keys supplied for formal review.")
        replay = bool(context.get("replay"))
        archived_only = (replay or (context.get("source") or {}).get("provider") == "mock"
                         or context.get("evidence_mode", "live") != "live")
        if operation == "sources" and not payload:
            return {"sources": MACRO_SOURCES, "modes": ["as_of"] if archived_only else ["as_of", "research"]}
        if operation != "query" or "key" in payload:
            raise ToolRejection("MACRO_INVALID_ARGUMENTS", "Use sources with no other fields, query with mode and dates but no key, or read with key only.")
        query = MacroQuery.model_validate(payload)
        if archived_only and query.mode != "as_of":
            raise ToolRejection("MACRO_REPLAY_ONLY", "Use mode=as_of for tasks limited to observations at the evidence cutoff.")
        # The macro archive enforces first observation time on each record.
        return await self.collect("macro", operation, payload, "macro_calls",
            lambda: query_macro(payload, utc(self.row.as_of), archived_only=archived_only), local_replay=replay)

    async def news(self, args):
        context = self.row.context
        operation = args.get("operation", "query")
        payload = {name: value for name, value in args.items() if name != "operation"}
        if self.phase == "blind":
            raise ToolRejection("NEWS_TOOL_NOT_ALLOWED", "Read the supplied evidence file during independent review.")
        if operation == "read":
            key = payload.get("key")
            if set(payload) != {"key"} or not isinstance(key, str):
                raise ToolRejection("NEWS_INVALID_ARGUMENTS", "Use read with only the exact news key returned by a query.")
            snapshots = context.get("cited_news", {}) if context["kind"] == "review" else self.news_evidence
            if key not in snapshots:
                raise ToolRejection("NEWS_EVIDENCE_NOT_FOUND", "Use a key already visible to the role in this task.")
            return snapshots[key]
        if self.role != "researcher" or self.phase != "normal" or context["kind"] not in {"study", "bootstrap", "chat"}:
            raise ToolRejection("NEWS_TOOL_NOT_ALLOWED", "Only the researcher can query. Read frozen citations during formal review.")
        if operation != "query":
            raise ToolRejection("NEWS_INVALID_ARGUMENTS", "Use query with kind and dates, or read with key only.")
        NewsQuery.model_validate(payload)
        source = context.get("source") or {}
        archived_only = source.get("provider") == "mock" or context.get("evidence_mode", "live") != "live"
        return await self.collect("news", operation, payload, "news_calls", lambda: search_news(
            source, payload, evidence_at=utc(self.row.as_of), archived_only=archived_only, snapshots=self.news_evidence))

    async def asset(self, tool, args):
        ctx = self.row.context
        operation = args.get("operation")
        payload = {key: value for key, value in args.items() if key != "operation"}
        if self.phase == "blind":
            raise ToolRejection("ASSET_TOOL_NOT_ALLOWED", "Use supplied evidence and visible workspace during independent review.")
        if operation == "read" and (tool != "qa_factor_compute" or "calculation_id" not in payload):
            key = payload.get("key")
            if set(payload) != {"key"} or not isinstance(key, str) or not key.startswith(tool[3:] + ":"):
                raise ToolRejection("ASSET_INVALID_ARGUMENTS", "Copy the exact key for this tool. Use operation=read and key only.")
            results = ctx.get("cited_assets", {}) if ctx["kind"] == "review" else self.asset_evidence
            if key not in results:
                raise ToolRejection("ASSET_EVIDENCE_NOT_FOUND", "Use an exact key visible to this task and role.")
            return results[key]
        if ctx["kind"] == "review" or ctx.get("replay"):
            raise ToolRejection("ASSET_TOOL_NOT_ALLOWED", "Use frozen evidence. Current account and asset state is outside this task.")
        if operation in {"register", "backtest", "submit", "status"} and operation not in self.mcp_operations(tool):
            raise ToolRejection("ASSET_TOOL_NOT_ALLOWED", "This operation requires an active research task and its assigned role.")
        signature = digest([tool, operation, payload])
        if signature in self.query_cache:
            return self.query_cache[signature]
        if tool == "qa_account" and operation == "snapshot" and not payload:
            if ctx.get("evidence_mode") != "live":
                raise ToolRejection("ACCOUNT_SNAPSHOT_NOT_ALLOWED", "A current account snapshot is available only for immediate research.")
            from quantagent.services.execution_signals import account_snapshot_for_group

            result = await account_snapshot_for_group(self.row.group_id)
        elif tool == "qa_strategy_library":
            visible = self.readable().filter(kind="strategy")
            if operation == "list" and not payload:
                result = {"items": [revision_data(row) for row in await visible.order_by("-id").limit(20)]}
            elif operation == "describe" and set(payload) == {"id"}:
                row = await visible.filter(id=requested_revision(payload)).first()
                if not row:
                    raise ToolRejection("STRATEGY_NOT_FOUND", "Use an exact strategy revision visible in the workspace.")
                result = revision_data(row, body=True)
            else:
                result = await self.strategy_asset(operation, payload, visible)
        elif tool in {"qa_factor", "qa_factor_compute"}:
            result = await self.factor("compute" if operation == "submit" else operation, payload)
        else:
            raise ToolRejection("ASSET_INVALID_ARGUMENTS", "Use snapshot with no other fields or read an exact key.")
        key = tool[3:] + ":" + digest(result)
        result = {**result, "key": key}
        if ctx.get("evidence_version") == 2:
            record = await ledger.save(self.row, key, tool[3:], "supplemental", result, source={"tool": tool})
            result = record.payload
        self.asset_evidence[key] = self.query_cache[signature] = result
        return result

    def use_asset_write(self):
        if self.asset_writes >= 4:
            raise ToolRejection("ASSET_WRITE_LIMIT", "This task allows four asset registrations or formal backtests.")
        self.asset_writes += 1

    async def strategy_asset(self, operation, args, visible):
        from quantagent.services import strategy_engine as engine
        from quantagent_strategy.factors import FactorError

        try:
            if operation == "register" and set(args) <= {"id", "factor_versions"}:
                item = await visible.filter(id=requested_revision(args)).first()
                if not item:
                    raise ToolRejection("STRATEGY_NOT_FOUND", "Use an exact strategy revision visible in the workspace.")
                pins = args.get("factor_versions", [])
                if (not isinstance(pins, list) or len(pins) > 32 or any(
                        not isinstance(pin, dict) or set(pin) != {"factor_id", "version"} for pin in pins)):
                    raise ToolRejection("ASSET_INVALID_ARGUMENTS", "Provide up to 32 exact factor_id/version pairs.")
                self.use_asset_write()
                draft, version, errors = await engine.register_research_strategy_draft(self.row.group_id, item.body,
                    allowed_factor_versions=[(pin["factor_id"], pin["version"]) for pin in pins])
                return {"strategy_id": str(draft.id), "version_id": str(version.id), "status": draft.status,
                        "workspace_revision": item.id, "validation_errors": errors}
            if operation == "backtest" and set(args) == {"strategy_id", "version_id", "evidence_key"}:
                market = self.row.context.get("market")
                source = self.row.context["source"]
                if args["evidence_key"] != "market" or not market:
                    raise ToolRejection("BACKTEST_NOT_AVAILABLE", "Use evidence_key=market from this research task.")
                _, version = await engine.get_research_strategy_draft(self.row.group_id, args["strategy_id"], args["version_id"])
                if version.timeframe != source["timeframe"] or (version.symbols and source["symbol"] not in
                        [str(symbol).upper().replace("/", "_") for symbol in version.symbols]):
                    raise ToolRejection("STRATEGY_MARKET_MISMATCH", "Use a strategy version matching the frozen market's symbol and timeframe.")
                self.use_asset_write()
                candles = [dict(zip(("time", "open", "high", "low", "close", "volume"), bar)) for bar in market]
                return await engine.run_frozen_strategy_backtest(version, candles, BACKTEST_RISK, evidence_key="market", paper_group=True)
        except FactorError as exc:
            raise ToolRejection("STRATEGY_REQUEST_REJECTED", str(exc)[:400]) from None
        raise ToolRejection("ASSET_INVALID_ARGUMENTS", "Use list, describe, register, or backtest with the fields from the tool schema.")

    async def factor(self, operation, args):
        from quantagent.services import factor_registry as registry
        from quantagent_strategy.factors import FactorError

        factor_id, version = args.get("factor_id"), args.get("version")
        try:
            if operation == "register" and "definition" in args and set(args) <= {"definition", "name", "description", "factor_id"}:
                if not isinstance(args["definition"], dict):
                    raise ToolRejection("ASSET_INVALID_ARGUMENTS", "definition must be a JSON object with the factor version and program.")
                self.use_asset_write()
                return await registry.register_research_factor_draft(self.row.group_id, payload=args["definition"],
                    name=args.get("name"), description=args.get("description", ""), factor_id=factor_id)
            if operation == "list" and not args:
                return {"items": (await registry.list_factors(published_only=True))[:30]}
            if operation == "describe" and factor_id and set(args) <= {"factor_id", "version"}:
                if version:
                    return await registry.get_factor_version(factor_id, version)
                return await registry.get_factor(factor_id, published_only=True)
            if operation in {"status", "read"} and set(args) == {"calculation_id"}:
                calculation = await registry.get_factor_computation(args["calculation_id"], scope=str(self.row.id))
                if operation == "status":
                    return {key: calculation[key] for key in ("id", "status", "errors")}
                return calculation
            if operation == "compute" and set(args) <= {"factor_id", "version", "parameters", "evidence_key"}:
                market = self.row.context.get("market")
                if self.role != "researcher" or args.get("evidence_key") != "market" or not market:
                    raise ToolRejection("FACTOR_EVIDENCE_NOT_AVAILABLE", "Use evidence_key=market from the supplied closed candles in a research task.")
                if not factor_id or not version:
                    raise ToolRejection("ASSET_INVALID_ARGUMENTS", "Supply the factor UUID and its exact published version.")
                if self.factor_computations >= 4:
                    raise ToolRejection("FACTOR_TOOL_LIMIT", "Use already computed factor values for this task.")
                candles = [dict(zip(("time", "open", "high", "low", "close", "volume"), bar)) for bar in market]
                self.factor_computations += 1
                return await registry.compute_factor(factor_id, version, candles, args.get("parameters"),
                    scope=str(self.row.id), evidence_key="market")
        except FactorError as exc:
            raise ToolRejection("FACTOR_REQUEST_REJECTED", str(exc)[:400]) from None
        raise ToolRejection("ASSET_INVALID_ARGUMENTS", "Use list, describe an exact factor, or compute a pinned version on evidence_key=market.")

    async def _call(self, tool, args):
        if tool in {"qa_account", "qa_factor", "qa_strategy_library", "qa_factor_compute"}:
            return await self.asset(tool, args)
        if tool == "qa_macro":
            return await self.macro(args)
        if tool == "qa_market":
            return await self.market(args)
        if tool == "qa_news":
            return await self.news(args)
        if tool == "qa_workspace":
            op = args.get("operation")
            if op == "search":
                query = self.readable()
                text = args.get("query", "").strip()[:100]
                if text:
                    query = query.filter(Q(title__icontains=text) | Q(body__icontains=text))
                return [revision_data(row) for row in await query.order_by("-id").limit(15)]
            if op == "read":
                item = await self.readable().filter(id=requested_revision(args)).first()
                if not item:
                    raise ToolRejection("WORKSPACE_NOT_FOUND",
                        "The requested item does not exist or is not visible in this task. Search for an accessible item; do not assume hidden records exist.")
                return revision_data(item, body=True)
            if op == "publish":
                return await self.publish({"title": args["title"], "body": args["body"]}, "note", document=args.get("document_id"))
            raise ToolRejection("WORKSPACE_INVALID_ARGUMENTS", "qa_workspace.operation must be search, read, or publish.")
        if tool == "qa_watch":
            if (self.role != "researcher" or self.row.context["kind"] not in {"bootstrap", "study"}
                    or self.row.context.get("schedule", {}).get("mode") != "event"):
                raise ToolRejection("WORKSPACE_TOOL_NOT_ALLOWED",
                    "Only the researcher can register watch rules during event-driven research or watch initialization. Do not retry in this task.")
            rules = WatchList.validate_python(args["rules"])
            value = [rule.model_dump() for rule in rules]
            group = await AgentGroup.get(id=self.row.group_id)
            if group.meeting_config != self.row.context.get("schedule") or not group.meeting_config.get("enabled"):
                raise ToolRejection("DSH_SCHEDULE_CHANGED",
                    "The research schedule changed or was disabled after this task started. Do not submit these watch rules again in this task.")
            # A complete replacement is committed only after the research reply is accepted.
            self.watch_update = [rule for i, rule in enumerate(value) if rule not in value[:i]]
            return {"pending": self.watch_update}
        if tool in {"qa_strategy", "qa_backtest"} and self.phase == "blind":
            raise ToolRejection("WORKSPACE_TOOL_NOT_ALLOWED",
                "Strategy tools and backtests are unavailable in independent review. Use the supplied evidence and visible workspace records.")
        if tool == "qa_strategy":
            if args.get("operation") == "contract":
                return strategy_sdk_contract(BACKTEST_RISK)
            if args.get("operation") == "publish":
                code = args["code"]
                if not isinstance(code, str):
                    raise ToolRejection("WORKSPACE_INVALID_ARGUMENTS", "qa_strategy.code must be text containing Python source.")
                if len(code.encode()) > 24_000:
                    raise ToolRejection("STRATEGY_ARTIFACT_TOO_LARGE", "Shorten the Python source to at most 24000 UTF-8 bytes before publishing.")
                return await self.publish({"title": args["title"], "body": code}, "strategy",
                                          document=args.get("document_id"), provenance={"code_hash": source_hash(code)})
            raise ToolRejection("WORKSPACE_INVALID_ARGUMENTS", "qa_strategy.operation must be contract or publish.")
        if tool == "qa_backtest":
            strategy_id = requested_revision(args)
            if not self.row.context.get("source") or not self.row.context.get("evidence_at"):
                raise ToolRejection("BACKTEST_NOT_AVAILABLE",
                    "This task has no frozen market source or evidence time. Run a research task with configured market data; do not retry here.")
            if self.backtests and self.backtest_revision != strategy_id:
                available = self.backtests == 1 and self.backtest_status == "ERROR"
                guidance = (f"Only the same revision #{self.backtest_revision} may be retried once after its execution error."
                            if available else "No different revision can be run in this task. Use the existing result if it succeeded.")
                raise ToolRejection("BACKTEST_NOT_AVAILABLE",
                    f"This role already used its one strategy revision for this task (#{self.backtest_revision}); "
                    f"requested revision #{strategy_id} was not run. {guidance} A different revision requires a new research task.")
            if self.backtests >= 2:
                raise ToolRejection("BACKTEST_NOT_AVAILABLE",
                    f"The one retry for revision #{strategy_id} has already been used. Do not retry in this task or claim an unverified result.")
            if self.backtests and self.backtest_status != "ERROR":
                raise ToolRejection("BACKTEST_NOT_AVAILABLE",
                    f"Revision #{strategy_id} has already been handled for this task. Only an execution error allows a repeat. Use the existing result.")
            strategy = await self.readable().filter(id=strategy_id, kind="strategy").first()
            if not strategy:
                raise ToolRejection("WORKSPACE_NOT_FOUND",
                    "That strategy revision does not exist or is not visible in this task. Use an accessible strategy revision ID.")
            self.backtests += 1
            self.backtest_revision = strategy.id
            target = uuid4()
            job = Activity("backtest", self.row.group_id, self.activity.item["group_name"], target, parent=self.activity.id)
            record_id = None
            provenance = {"strategy_revision_id": strategy.id, "code_hash": source_hash(strategy.body)}
            try:
                await self.publish({"title": ("回测 · " + strategy.title)[:150], "body": '{"status":"RUNNING"}'},
                                   "backtest", document=target, new_document=True, provenance=provenance)
            except Exception:
                job.update("failed", error="BACKTEST_FAILED")
                raise
            try:
                async with _backtest_slot:
                    result, provenance = await self.backtest(strategy, job)
            except asyncio.CancelledError:
                try:
                    await self.publish({"title": ("回测 · " + strategy.title)[:150], "body": '{"status":"INTERRUPTED"}'},
                                       "backtest", document=target, provenance=provenance)
                finally:
                    job.update("interrupted", error="WORKER_INTERRUPTED")
                raise
            except Exception:
                result = {"status": "ERROR", "code": "BACKTEST_FAILED"}
            try:
                record_id = (await self.publish({"title": ("回测 · " + strategy.title)[:150],
                    "body": json.dumps(result, ensure_ascii=False, allow_nan=False)},
                    "backtest", document=target, provenance=provenance))["id"]
            finally:
                job.update("completed" if record_id and result["status"] == "COMPLETED" else "failed",
                           error=None if record_id and result["status"] == "COMPLETED" else "BACKTEST_FAILED")
            self.backtest_status = result["status"]
            return {**result, "id": record_id}
        raise ToolRejection("WORKSPACE_TOOL_NOT_ALLOWED", "This tool is not available to the current role or phase. Do not repeat the call.")

    async def backtest(self, strategy, job):
        source = self.row.context["source"]
        as_of = utc(datetime.fromisoformat(self.row.context["evidence_at"]))
        job.update("validating")
        validation = await run_strategy_subprocess({"mode": "validate", "source_code": strategy.body})
        provenance = {"strategy_revision_id": strategy.id, "code_hash": source_hash(strategy.body),
                      "data_source_id": source["data_source_id"], "symbol": source["symbol"], "timeframe": source["timeframe"],
                      "fee_rate": BACKTEST_RISK["fee_rate"], "data_source": source["provider"]}
        meta = validation.get("meta") or {}
        errors = safe_errors(validation)
        if validation.get("status") == "ERROR":
            return {"status": "ERROR", "code": "BACKTEST_FAILED"}, provenance
        if validation.get("status") != "VALIDATED" or errors:
            return {"status": "REJECTED", "validation_errors": errors or ["STRATEGY_VALIDATION_FAILED"]}, provenance
        if meta.get("timeframe") != source["timeframe"] or (meta.get("symbols") and source["symbol"] not in
                [str(x).upper().replace("/", "_") for x in meta["symbols"]]):
            return {"status": "REJECTED", "validation_errors": ["STRATEGY_MARKET_MISMATCH"]}, provenance
        job.update("backtesting")
        market, _ = await asyncio.wait_for(research.snapshot(source, as_of, window=300), timeout=25)
        if len(market) <= max(1, int(meta.get("warmup_bars") or 80)) + 1:
            return {"status": "INSUFFICIENT_DATA"}, provenance
        provenance.update(start=market[0][0], end=market[-1][0], candle_hash=digest(market))
        from quantagent.services.factor_registry import factor_provenance

        validation, factor_specs = await resolve_strategy_factors(strategy.body)
        if validation and validation.get("status") != "VALIDATED":
            return {"status": validation.get("status", "FAILED"), "metrics": {},
                    "validation_errors": safe_errors(validation)}, provenance
        provenance["factor_dependencies"] = factor_provenance(factor_specs)
        result = await run_strategy_subprocess({"mode": "backtest", "source_code": strategy.body, "factor_specs": factor_specs,
            "candles": [dict(zip(("time", "open", "high", "low", "close", "volume"), bar)) for bar in market],
            "risk_config": BACKTEST_RISK, "data_source": source["provider"], "symbols": [source["symbol"]], "paper_group": True})
        provenance["runner_image"] = result.get("runner_image")
        metrics = result.get("metrics") or {}
        return {"status": result["status"], "metrics": {key: metrics[key] for key in
                ("net_return", "max_drawdown", "trade_count", "gross_return", "candles", "risk_violations") if key in metrics},
                "validation_errors": safe_errors(result)}, provenance


async def recover_backtests():
    """Append an interrupted result for jobs whose owning DSH worker disappeared."""
    failed = AgentGroupResearch.filter(runtime="dsh", status="FAILED", reason="WORKER_INTERRUPTED").values("id")
    finished = Revision.filter(kind="backtest", revision__gt=1).values("document_id")
    pending = await Revision.filter(kind="backtest", revision=1, work_id__in=Subquery(failed)).exclude(
        document_id__in=Subquery(finished)).order_by("id").limit(50)
    for job in pending:
        async with in_transaction() as db:
            await AgentGroup.filter(id=job.group_id).using_db(db).select_for_update().get()
            if await Revision.filter(group_id=job.group_id, document_id=job.document_id, revision__gt=1).using_db(db).exists():
                continue
            await Revision.create(group_id=job.group_id, document_id=job.document_id, revision=2, work_id=job.work_id,
                author=job.author, kind=job.kind, title=job.title, body='{"status":"INTERRUPTED"}',
                provenance=job.provenance, using_db=db)
