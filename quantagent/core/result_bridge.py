import asyncio
import json
import logging
import os
import uuid
from decimal import Decimal
from typing import Any, Dict

import redis.asyncio as redis

from quantagent.models.bot_event_log import BotEventLog
from quantagent.models.bot_instance import BotInstance, BotStatus
from quantagent.models.bot_token_usage import BotTokenUsage
from quantagent.models.trade_log import TradeLog, TradeResult
from quantagent.services.agent_tools import run_agent_code_with_audit
from quantagent.services.paper_account import record_paper_trade
from quantagent.models.bot_strategy import BacktestStatus, BotStrategy, BotStrategyVersion
from quantagent.services.python_strategy_runtime import read_strategy_artifact, source_hash
from quantagent.services.strategy_sdk_contract import strategy_sdk_contract
from quantagent.services.strategy_engine import (
    activate_strategy,
    create_strategy_from_candidate,
    create_strategy_from_python_source,
    latest_strategy_version,
    run_backtest_for_strategy,
    serialize_backtest,
    serialize_strategy,
)

logger = logging.getLogger(__name__)


def strategy_source_from_artifact_payload(payload: Dict[str, Any]) -> str | None:
    """Inline source in sandbox payloads is intentionally ignored.

    Strategy artifacts must be loaded from the sandbox state directory so the
    platform can audit the actual file that OpenClaw wrote.
    """
    return None


class ResultBridge:
    def __init__(self):
        self._stop = asyncio.Event()

    async def run(self):
        while not self._stop.is_set():
            try:
                await self._drain_once()
            except Exception as exc:
                logger.warning("Result bridge sweep failed: %s", exc)
            await asyncio.sleep(2)

    def stop(self):
        self._stop.set()

    async def _client(self) -> redis.Redis:
        redis_url = os.getenv("REDIS_URL", "redis://redis:6379/0")
        return redis.from_url(redis_url, decode_responses=True)

    async def _drain_once(self):
        bots = await BotInstance.filter(status=BotStatus.RUNNING)
        if not bots:
            return

        client = await self._client()
        try:
            for bot in bots:
                await self._drain_bot(client, bot)
        finally:
            await client.aclose()

    async def _drain_bot(self, client: redis.Redis, bot: BotInstance):
        queue_name = f"qc:results:{bot.id}"
        while True:
            raw = await client.lpop(queue_name)
            if raw is None:
                return
            event = self._parse_event(raw)
            event_type = event.get("type", "unknown")
            await BotEventLog.create(id=uuid.uuid4(), bot=bot, event_type=event_type, payload=event)
            logger.info("Bot %s emitted %s event.", bot.id, event_type)
            if event_type == "signal":
                await self._record_simulated_trade(bot, event)
            if event_type == "token_usage":
                await self._record_token_usage(bot, event)
            if event_type == "strategy_revision_proposal":
                await self._record_strategy_revision(bot, event)
            if event_type == "strategy_candidate_proposal":
                await self._record_strategy_candidate(bot, event)
            if event_type == "strategy_artifact_written":
                await self._record_strategy_artifact(client, bot, event)
            if event_type == "strategy_backtest_tool_request":
                await self._handle_strategy_backtest_tool_request(client, bot, event)
            if event_type == "agent_tool_code_request":
                await self._handle_agent_tool_code_request(client, bot, event)
            if event_type == "error":
                bot.status = BotStatus.ERROR
                await bot.save()

    def _parse_event(self, raw: str) -> Dict[str, Any]:
        try:
            event = json.loads(raw)
            if isinstance(event, dict):
                return event
        except json.JSONDecodeError:
            pass
        return {"type": "unknown", "payload": {"raw": raw}}

    async def _record_simulated_trade(self, bot: BotInstance, event: Dict[str, Any]):
        mode = bot.mode.value if hasattr(bot.mode, "value") else bot.mode
        if mode != "SIMULATION":
            return

        payload = event.get("payload") or {}
        action = str(payload.get("action", "")).upper()
        if action not in {"BUY", "SELL"}:
            return

        price = payload.get("price")
        if price is None:
            logger.warning("Signal for bot %s has no price; trade log skipped.", bot.id)
            return

        symbol = str(payload.get("symbol") or "UNKNOWN").replace("/", "_")
        direction = "LONG" if action == "BUY" else "SHORT"
        try:
            entry_price = Decimal(str(price))
        except Exception:
            logger.warning("Signal for bot %s has invalid price %s; trade log skipped.", bot.id, price)
            return

        trade = await TradeLog.create(
            id=uuid.uuid4(),
            bot=bot,
            symbol=symbol,
            direction=direction,
            entry_price=entry_price,
            exit_price=None,
            pnl_percent=None,
            result=TradeResult.PENDING,
            reasoning=str(payload.get("reasoning") or ""),
            market_context={
                "source": "signal",
                "event_id": event.get("id"),
                "action": action,
                "amount": payload.get("amount"),
                "confidence": payload.get("confidence"),
                "mode": mode,
            },
            indicators={
                "strategy": payload.get("strategy") or {},
            },
        )
        try:
            amount = Decimal(str(payload.get("amount") or 0))
        except Exception:
            amount = Decimal("0")
        if amount > 0:
            await record_paper_trade(
                bot=bot,
                trade=trade,
                side=action,
                symbol=symbol,
                quantity=amount,
                price=entry_price,
                metadata={"event_id": event.get("id"), "confidence": payload.get("confidence")},
            )
            await BotEventLog.create(
                id=uuid.uuid4(),
                bot=bot,
                event_type="paper_ledger_entry",
                payload={
                    "trade_id": str(trade.id),
                    "symbol": symbol,
                    "side": action,
                    "quantity": str(amount),
                    "price": str(entry_price),
                    "source_event_id": event.get("id"),
                },
            )
        await BotEventLog.create(
            id=uuid.uuid4(),
            bot=bot,
            event_type="trade_created",
            payload={
                "trade_id": str(trade.id),
                "symbol": symbol,
                "direction": direction,
                "entry_price": str(entry_price),
                "source_event_id": event.get("id"),
            },
        )
        await BotEventLog.create(
            id=uuid.uuid4(),
            bot=bot,
            event_type="pnl_updated",
            payload={"trade_id": str(trade.id), "status": "PENDING", "reason": "PnL will update from latest tick prices."},
        )
        logger.info("Recorded simulated %s trade for bot %s on %s at %s.", direction, bot.id, symbol, entry_price)

    async def _record_token_usage(self, bot: BotInstance, event: Dict[str, Any]):
        payload = event.get("payload") or {}

        def as_int(key: str) -> int:
            try:
                return int(payload.get(key) or 0)
            except (TypeError, ValueError):
                return 0

        cost_usd = payload.get("cost_usd")
        try:
            cost_value = Decimal(str(cost_usd)) if cost_usd is not None else None
        except Exception:
            cost_value = None

        total_tokens = as_int("total_tokens")
        if not total_tokens:
            total_tokens = (
                as_int("input_tokens")
                + as_int("output_tokens")
                + as_int("cache_read_tokens")
                + as_int("cache_write_tokens")
            )

        await BotTokenUsage.create(
            id=uuid.uuid4(),
            bot=bot,
            session_key=payload.get("session_key"),
            session_id=payload.get("session_id"),
            model=payload.get("model"),
            input_tokens=as_int("input_tokens"),
            output_tokens=as_int("output_tokens"),
            cache_read_tokens=as_int("cache_read_tokens"),
            cache_write_tokens=as_int("cache_write_tokens"),
            total_tokens=total_tokens,
            cost_usd=cost_value,
            source=str(payload.get("source") or "unknown"),
            raw_payload=payload,
        )
        logger.info("Recorded token usage for bot %s: %s tokens.", bot.id, total_tokens)

    async def _record_strategy_revision(self, bot: BotInstance, event: Dict[str, Any]):
        payload = event.get("payload") or {}
        await BotEventLog.create(
            id=uuid.uuid4(),
            bot=bot,
            event_type="strategy_revision_deferred",
            payload={
                "source_event_id": event.get("id"),
                "reflection": payload.get("reflection"),
                "reason": "Automatic revision creation from backtest feedback is disabled. OpenClaw must emit strategy_candidate_proposal or strategy_backtest_tool_request explicitly.",
                "raw": payload,
            },
        )
        logger.info("Deferred automatic strategy revision for bot %s.", bot.id)

    async def _record_strategy_candidate(self, bot: BotInstance, event: Dict[str, Any]):
        payload = event.get("payload") or {}
        candidate = payload.get("candidate")
        if not isinstance(candidate, dict):
            await BotEventLog.create(
                id=uuid.uuid4(),
                bot=bot,
                event_type="strategy_candidate_rejected",
                payload={"reason": "strategy_candidate_proposal payload has no candidate object.", "raw": payload},
            )
            return

        strategy, version, errors = await create_strategy_from_candidate(bot, candidate, source="openclaw_strategy_writer")
        if errors:
            await BotEventLog.create(
                id=uuid.uuid4(),
                bot=bot,
                event_type="strategy_candidate_rejected",
                payload={"strategy_id": str(strategy.id), "version_id": str(version.id), "errors": errors},
            )
            return

        backtest = await run_backtest_for_strategy(bot, strategy, version)
        status = backtest.status.value if hasattr(backtest.status, "value") else backtest.status
        if status == BacktestStatus.PASSED.value:
            await activate_strategy(bot, strategy)
        await BotEventLog.create(
            id=uuid.uuid4(),
            bot=bot,
            event_type="strategy_candidate_created",
            payload={
                "source_event_id": event.get("id"),
                "strategy": serialize_strategy(strategy, version, backtest),
                "backtest": serialize_backtest(backtest),
            },
        )

    async def _request_validation_revision(
        self,
        client: redis.Redis,
        bot: BotInstance,
        strategy_id: str,
        source_code: str,
        errors: list[str],
        payload: Dict[str, Any],
    ) -> None:
        attempt = int(payload.get("revision_attempt") or 0) + 1
        if attempt > 2:
            await BotEventLog.create(
                id=uuid.uuid4(),
                bot=bot,
                event_type="strategy_auto_revision_exhausted",
                payload={"strategy_id": strategy_id, "reason": "Validation correction retry limit reached.", "errors": errors},
            )
            return
        revision_payload = {
            "request_id": str(uuid.uuid4()),
            "user_request": payload.get("user_request") or "Correct the rejected QuantAgent Python strategy artifact.",
            "revision_attempt": attempt,
            "parent_strategy_id": strategy_id,
            "change_origin": "auto_revision",
            "validation_errors": errors,
            "rejected_source": source_code[:12000],
            "sdk_contract": strategy_sdk_contract(bot.risk_config or {}),
            "bot": {"id": str(bot.id), "name": bot.name, "allowed_symbols": bot.allowed_symbols, "risk_config": bot.risk_config or {}},
            "objective": "Write a corrected QuantAgent Python strategy artifact that conforms exactly to the SDK contract.",
        }
        task = {"id": revision_payload["request_id"], "type": "strategy_revision_request", "payload": revision_payload}
        await client.rpush(f"qc:tasks:{bot.id}", json.dumps(task, ensure_ascii=False))
        await BotEventLog.create(
            id=uuid.uuid4(),
            bot=bot,
            event_type="strategy_auto_revision_requested",
            payload={"strategy_id": strategy_id, "revision_attempt": attempt, "errors": errors},
        )

    async def _record_strategy_artifact(self, client: redis.Redis, bot: BotInstance, event: Dict[str, Any]):
        payload = event.get("payload") or {}
        artifact_path = payload.get("artifact_path") or payload.get("path")
        if not artifact_path:
            await BotEventLog.create(
                id=uuid.uuid4(),
                bot=bot,
                event_type="strategy_validation_failed",
                payload={"reason": "strategy_artifact_written event has no artifact_path.", "raw": payload},
            )
            return

        try:
            resolved_path, source_code = await read_strategy_artifact(str(bot.id), str(artifact_path))
        except Exception as exc:
            await BotEventLog.create(
                id=uuid.uuid4(),
                bot=bot,
                event_type="strategy_validation_failed",
                payload={"reason": str(exc), "artifact_path": artifact_path, "raw": payload},
            )
            return

        artifact_hash = source_hash(source_code)
        existing = await BotStrategyVersion.filter(strategy__bot=bot, artifact_hash=artifact_hash).first()
        if existing:
            await BotEventLog.create(
                id=uuid.uuid4(),
                bot=bot,
                event_type="strategy_artifact_duplicate_ignored",
                payload={"artifact_hash": artifact_hash, "artifact_path": artifact_path, "version_id": str(existing.id)},
            )
            return

        parent_strategy_id = payload.get("parent_strategy_id")
        parent_strategy = await BotStrategy.get_or_none(id=parent_strategy_id, bot=bot) if parent_strategy_id else None
        parent_version = await latest_strategy_version(parent_strategy) if parent_strategy else None
        strategy, version, errors = await create_strategy_from_python_source(
            bot,
            source_code,
            artifact_path=str(artifact_path),
            source=str(payload.get("source") or "openclaw_python_strategy_writer"),
            parent_strategy_id=parent_strategy_id,
            parent_version_id=str(parent_version.id) if parent_version else None,
            revision_reason=payload.get("revision_reason") or payload.get("user_request"),
            change_origin=str(payload.get("change_origin") or "openclaw"),
        )
        await BotEventLog.create(
            id=uuid.uuid4(),
            bot=bot,
            event_type="strategy_source_loaded",
            payload={
                "source_event_id": event.get("id"),
                "strategy_id": str(strategy.id),
                "version_id": str(version.id),
                "artifact_path": artifact_path,
                "resolved_path": resolved_path,
                "artifact_hash": version.artifact_hash,
            },
        )
        if errors:
            await BotEventLog.create(
                id=uuid.uuid4(),
                bot=bot,
                event_type="strategy_validation_failed",
                payload={"strategy_id": str(strategy.id), "version_id": str(version.id), "errors": errors},
            )
            await BotEventLog.create(
                id=uuid.uuid4(),
                bot=bot,
                event_type="strategy_validation_feedback_sent",
                payload={"strategy_id": str(strategy.id), "version_id": str(version.id), "errors": errors},
            )
            await self._request_validation_revision(client, bot, str(strategy.id), source_code, errors, payload)
            return

        backtest = await run_backtest_for_strategy(bot, strategy, version)
        status = backtest.status.value if hasattr(backtest.status, "value") else backtest.status
        if status == BacktestStatus.PASSED.value:
            await activate_strategy(bot, strategy)
        await BotEventLog.create(
            id=uuid.uuid4(),
            bot=bot,
            event_type="strategy_candidate_created",
            payload={
                "source_event_id": event.get("id"),
                "strategy": serialize_strategy(strategy, version, backtest),
                "backtest": serialize_backtest(backtest),
            },
        )

    async def _handle_strategy_backtest_tool_request(self, client: redis.Redis, bot: BotInstance, event: Dict[str, Any]):
        payload = event.get("payload") or {}
        candidate = payload.get("candidate")
        request_id = payload.get("request_id") or event.get("id")
        if not isinstance(candidate, dict):
            result = {"request_id": request_id, "status": "ERROR", "reason": "candidate object is required."}
        else:
            strategy, version, errors = await create_strategy_from_candidate(bot, candidate, source="openclaw_tool_backtest")
            if errors:
                result = {"request_id": request_id, "status": "REJECTED", "errors": errors}
            else:
                backtest = await run_backtest_for_strategy(bot, strategy, version)
                result = {
                    "request_id": request_id,
                    "status": "COMPLETED",
                    "strategy": serialize_strategy(strategy, version, backtest),
                    "backtest": serialize_backtest(backtest),
                }
        await BotEventLog.create(id=uuid.uuid4(), bot=bot, event_type="strategy_backtest_tool_completed", payload=result)
        await client.rpush(
            f"qc:tasks:{bot.id}",
            json.dumps(
                {
                    "id": str(uuid.uuid4()),
                    "type": "strategy_backtest_tool_result",
                    "payload": result,
                },
                ensure_ascii=False,
            ),
        )

    async def _handle_agent_tool_code_request(self, client: redis.Redis, bot: BotInstance, event: Dict[str, Any]):
        payload = event.get("payload") or {}
        code = str(payload.get("code") or "").strip()
        request_id = payload.get("request_id") or event.get("id") or str(uuid.uuid4())
        if not code:
            result = {
                "request_id": request_id,
                "status": "ERROR",
                "reason": "agent_tool_code_request requires non-empty code.",
            }
        else:
            await BotEventLog.create(
                id=uuid.uuid4(),
                bot=bot,
                event_type="tool_requested",
                payload={
                    "request_id": request_id,
                    "tool_name": "agent_code",
                    "reason": payload.get("reason"),
                    "source": "openclaw",
                },
            )
            result = await run_agent_code_with_audit(
                code=code,
                bot=bot,
                executor=str(payload.get("executor") or "docker"),
                timeout_seconds=int(payload.get("timeout_seconds") or 60),
                scene=str(payload.get("scene") or "conversation_agent_tool"),
                metadata={
                    "source_event_id": event.get("id"),
                    "request_id": request_id,
                    "reason": payload.get("reason"),
                },
            )
        await BotEventLog.create(
            id=uuid.uuid4(),
            bot=bot,
            event_type="agent_tool_code_result",
            payload={"request_id": request_id, **result},
        )
        feedback_payload = {
            "message": (
                "QuantAgent executed your Agent tool code. Use analysis_report, analysis_summary, and tool call summaries as evidence. "
                "Do not copy raw candle arrays or uncompressed stdout into the answer. Check analysis_status before drawing conclusions."
            ),
            "scene": payload.get("scene") or "real_time_analysis",
            "context": payload.get("context") or {},
            "evidence": payload.get("evidence") or {},
            "agent_tool_result": {"request_id": request_id, **result},
            "original_user_message": payload.get("original_user_message") or payload.get("message"),
            "honesty_guard": payload.get("honesty_guard"),
        }
        await client.rpush(
            f"qc:tasks:{bot.id}",
            json.dumps(
                {
                    "id": str(uuid.uuid4()),
                    "type": "chat",
                    "payload": feedback_payload,
                },
                ensure_ascii=False,
            ),
        )


result_bridge = ResultBridge()
