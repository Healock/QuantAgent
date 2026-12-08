from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any, Optional
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from quantagent.models.bot_instance import BotInstance
from quantagent.models.bot_strategy import BacktestRun, BacktestTrade, BotStrategy, BotStrategyVersion, StrategyStatus
from quantagent.models.market_candle import MarketCandle
from quantagent_strategy.factors import FactorError
from quantagent.services.factor_registry import FactorNotFound, require_research_group
from quantagent.services.strategy_engine import (
    BacktestOptions,
    activate_exact_strategy_version,
    can_hard_delete_strategy,
    create_strategy_from_python_source,
    latest_backtest_for_version,
    latest_backtests_by_dataset,
    latest_strategy_version,
    promote_research_strategy_draft,
    record_strategy_event,
    run_backtest_for_strategy,
    serialize_backtest,
    serialize_strategy,
    serialize_strategy_version,
)

router = APIRouter()


def strategy_owner_bot(strategy: Any) -> Any:
    return SimpleNamespace(
        id=strategy.bot_id or strategy.id,
        name="Strategy Workbench",
        mode="SIMULATION",
        allowed_symbols=[],
        risk_config={"max_position_pct": 0.1, "max_daily_loss_pct": 0.2, "max_consecutive_losses": 3, "max_leverage": 5},
        data_source_id=None,
        market_config={"inherit_global": True},
    )


async def strategy_runtime_context(strategy: BotStrategy) -> Any:
    if strategy.bot_id:
        return await strategy.bot
    return strategy_owner_bot(strategy)


async def record_strategy_event_if_attached(strategy: BotStrategy, event_type: str, payload: dict[str, Any]) -> None:
    if strategy.bot_id:
        await record_strategy_event(await strategy.bot, event_type, payload)


class StrategySourcePayload(BaseModel):
    bot_id: Optional[str] = None
    source_code: str = Field(min_length=1)
    change_note: Optional[str] = None


class StrategyVersionPayload(BaseModel):
    source_code: str = Field(min_length=1)
    change_note: Optional[str] = None


class StrategyBacktestPayload(BaseModel):
    version_id: Optional[str] = None
    data_source_id: Optional[str] = None
    symbol: Optional[str] = None
    timeframe: Optional[str] = None
    limit: int = Field(default=5000, ge=220, le=10000)
    min_candles: Optional[int] = Field(default=None, ge=220, le=10000)
    start_at: Optional[datetime] = None
    end_at: Optional[datetime] = None
    force_refresh: bool = False
    walk_forward: bool = True


class StrategyRestorePayload(BaseModel):
    change_note: Optional[str] = None
    data_source_id: Optional[str] = None
    symbol: Optional[str] = None
    timeframe: Optional[str] = None
    limit: int = Field(default=5000, ge=220, le=10000)
    min_candles: Optional[int] = Field(default=None, ge=220, le=10000)
    start_at: Optional[datetime] = None
    end_at: Optional[datetime] = None
    force_refresh: bool = False
    walk_forward: bool = True


def parse_dt(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    return datetime.fromisoformat(str(value).replace("Z", "+00:00")).replace(tzinfo=None)


@router.get("/")
async def list_strategies(
    bot_id: Optional[str] = None,
    status: Optional[str] = None,
    symbol: Optional[str] = None,
    include_archived: bool = False,
    limit: int = Query(200, ge=1, le=1000),
):
    query = BotStrategy.filter(owner_group_id__isnull=True)
    if bot_id:
        query = query.filter(bot_id=bot_id)
    if status:
        query = query.filter(status=status)
    elif not include_archived:
        query = query.exclude(status=StrategyStatus.ARCHIVED)
    strategies = await query.order_by("-updated_at").limit(limit)

    rows = []
    normalized_symbol = symbol.upper().replace("/", "_") if symbol else None
    for strategy in strategies:
        version = await latest_strategy_version(strategy)
        if normalized_symbol and version:
            symbols = [str(item).upper().replace("/", "_") for item in (version.symbols or [])]
            if normalized_symbol not in symbols:
                continue
        backtest = await latest_backtest_for_version(version)
        bot = await strategy.bot if strategy.bot_id else None
        row = serialize_strategy(strategy, version, backtest)
        row["backtest_matrix"] = [serialize_backtest(run) for run in await latest_backtests_by_dataset(version)]
        row["bot"] = (
            {
                "id": str(bot.id),
                "name": bot.name,
                "mode": bot.mode.value if hasattr(bot.mode, "value") else bot.mode,
                "status": bot.status.value if hasattr(bot.status, "value") else bot.status,
            }
            if bot
            else None
        )
        rows.append(row)
    return {"status": "success", "data": rows}


async def _get_strategy(strategy_id: str) -> BotStrategy:
    strategy = await BotStrategy.get_or_none(id=strategy_id, owner_group_id__isnull=True)
    if not strategy:
        raise HTTPException(status_code=404, detail="Strategy not found.")
    return strategy


async def _serialize_strategy_detail(strategy: BotStrategy) -> dict[str, Any]:
    latest = await latest_strategy_version(strategy)
    backtest = await latest_backtest_for_version(latest)
    row = serialize_strategy(strategy, latest, backtest)
    row["backtest_matrix"] = [serialize_backtest(run) for run in await latest_backtests_by_dataset(latest)]
    versions = await BotStrategyVersion.filter(strategy=strategy).order_by("-created_at")
    row["versions"] = [serialize_strategy_version(version) for version in versions]
    row["bot"] = None
    if strategy.bot_id:
        bot = await strategy.bot
        row["bot"] = {"id": str(bot.id), "name": bot.name, "mode": bot.mode.value if hasattr(bot.mode, "value") else bot.mode}
    return row


@router.post("/")
async def create_manual_strategy(payload: StrategySourcePayload):
    bot = await BotInstance.get_or_none(id=payload.bot_id) if payload.bot_id else None
    if payload.bot_id and not bot:
        raise HTTPException(status_code=404, detail="Bot not found.")
    strategy, version, errors = await create_strategy_from_python_source(
        bot or strategy_owner_bot(SimpleNamespace(id="manual-strategy-draft", bot_id=None)),
        payload.source_code,
        source="manual_editor",
        revision_reason=payload.change_note or "Created in strategy editor.",
        change_origin="manual",
    )
    await record_strategy_event_if_attached(
        strategy,
        "strategy_manual_created",
        {"strategy_id": str(strategy.id), "version_id": str(version.id), "validation_errors": errors},
    )
    return {
        "status": "success",
        "data": {"strategy": await _serialize_strategy_detail(strategy), "backtest": None},
    }


@router.get("/group-drafts")
async def list_group_strategy_drafts(
    group_id: UUID, include_source: bool = False, limit: int = Query(50, ge=1, le=100),
):
    try:
        await require_research_group(group_id)
    except FactorNotFound as exc:
        raise HTTPException(404, str(exc)) from exc
    drafts = await BotStrategy.filter(owner_group_id=group_id).order_by("-created_at", "-id").limit(limit)
    versions = await BotStrategyVersion.in_bulk([row.current_version_id for row in drafts if row.current_version_id])
    rows = []
    for draft in drafts:
        row = serialize_strategy(draft)
        version = versions.get(draft.current_version_id)
        if version and version.strategy_id == draft.id:
            row["latest_version"] = serialize_strategy_version(version, include_source=include_source)
        rows.append(row)
    return {"status": "success", "data": rows}


class PromoteGroupDraftPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    account_id: UUID


@router.post("/group-drafts/{strategy_id}/versions/{version_id}/promote")
async def promote_group_strategy_draft(strategy_id: UUID, version_id: UUID, payload: PromoteGroupDraftPayload):
    try:
        strategy, version = await promote_research_strategy_draft(strategy_id, version_id, payload.account_id)
    except FactorNotFound as exc:
        raise HTTPException(404, str(exc)) from exc
    except FactorError as exc:
        raise HTTPException(409, str(exc)) from exc
    row = serialize_strategy(strategy, version)
    row["bot_id"] = str(strategy.bot_id)
    return {"status": "success", "data": row}


@router.get("/{strategy_id}")
async def get_strategy(strategy_id: str):
    return {"status": "success", "data": await _serialize_strategy_detail(await _get_strategy(strategy_id))}


@router.get("/{strategy_id}/source")
async def get_strategy_source(strategy_id: str, version_id: Optional[str] = None):
    strategy = await _get_strategy(strategy_id)
    version = (
        await BotStrategyVersion.get_or_none(id=version_id, strategy=strategy)
        if version_id
        else await latest_strategy_version(strategy)
    )
    if not version:
        raise HTTPException(status_code=404, detail="Strategy version not found.")
    return {"status": "success", "data": serialize_strategy_version(version, include_source=True)}


@router.post("/{strategy_id}/versions")
async def create_manual_strategy_version(strategy_id: str, payload: StrategyVersionPayload):
    strategy = await _get_strategy(strategy_id)
    bot = await strategy_runtime_context(strategy)
    parent_version = await latest_strategy_version(strategy)
    _, version, errors = await create_strategy_from_python_source(
        bot,
        payload.source_code,
        source="manual_editor",
        parent_strategy_id=str(strategy.id),
        parent_version_id=str(parent_version.id) if parent_version else None,
        revision_reason=payload.change_note or "Edited in strategy workbench.",
        change_origin="manual",
    )
    await record_strategy_event_if_attached(
        strategy,
        "strategy_manual_version_saved",
        {"strategy_id": str(strategy.id), "version_id": str(version.id), "parent_version_id": str(parent_version.id) if parent_version else None, "validation_errors": errors},
    )
    return {
        "status": "success",
        "data": {"strategy": await _serialize_strategy_detail(strategy), "backtest": None},
    }


@router.post("/{strategy_id}/versions/{version_id}/restore")
async def restore_strategy_version(strategy_id: str, version_id: str, payload: Optional[StrategyRestorePayload] = None):
    strategy = await _get_strategy(strategy_id)
    source_version = await BotStrategyVersion.get_or_none(id=version_id, strategy=strategy)
    if not source_version:
        raise HTTPException(status_code=404, detail="Strategy version not found.")
    if source_version.source_language not in {"python", "factor_dsl"} or not source_version.source_code:
        raise HTTPException(status_code=409, detail="Only Python versions with stored source code can be restored.")
    payload = payload or StrategyRestorePayload()
    bot = await strategy_runtime_context(strategy)
    current_version = await latest_strategy_version(strategy)
    _, restored_version, errors = await create_strategy_from_python_source(
        bot,
        source_version.source_code,
        artifact_path=source_version.artifact_path,
        source="timeline_restore",
        parent_strategy_id=str(strategy.id),
        parent_version_id=str(current_version.id) if current_version else None,
        revision_reason=payload.change_note or f"Restored from version {source_version.version}.",
        change_origin="restore",
    )
    backtest = None
    if not errors:
        backtest = await run_backtest_for_strategy(
            bot,
            strategy,
            restored_version,
            BacktestOptions(
                data_source_id=payload.data_source_id,
                symbol=payload.symbol,
                timeframe=payload.timeframe,
                limit=payload.min_candles or payload.limit,
                min_candles=payload.min_candles,
                start_at=payload.start_at,
                end_at=payload.end_at,
                force_refresh=payload.force_refresh,
                walk_forward=payload.walk_forward,
            ),
        )
    await record_strategy_event_if_attached(
        strategy,
        "strategy_version_restored",
        {
            "strategy_id": str(strategy.id),
            "restored_from_version_id": str(source_version.id),
            "version_id": str(restored_version.id),
            "validation_errors": errors,
        },
    )
    return {
        "status": "success",
        "data": {"strategy": await _serialize_strategy_detail(strategy), "backtest": serialize_backtest(backtest) if backtest else None},
    }


@router.post("/{strategy_id}/clone")
async def clone_strategy(strategy_id: str):
    strategy = await _get_strategy(strategy_id)
    source_version = await latest_strategy_version(strategy)
    if not source_version or source_version.source_language not in {"python", "factor_dsl"} or not source_version.source_code:
        raise HTTPException(status_code=400, detail="Only Python strategies with source code can be cloned.")
    bot = await strategy_runtime_context(strategy)
    clone, clone_version, errors = await create_strategy_from_python_source(
        bot,
        source_version.source_code,
        source="manual_clone",
        revision_reason=f"Copied from strategy {strategy.id}.",
        change_origin="clone",
        parent_version_id=str(source_version.id),
    )
    clone.name = f"{clone.name} Copy"
    clone.status = StrategyStatus.DRAFT
    clone.is_active = False
    await clone.save()
    await record_strategy_event_if_attached(strategy, "strategy_cloned", {"strategy_id": str(clone.id), "source_strategy_id": str(strategy.id), "version_id": str(clone_version.id)})
    return {"status": "success", "data": await _serialize_strategy_detail(clone), "validation_errors": errors}


@router.post("/{strategy_id}/archive")
async def archive_strategy(strategy_id: str):
    strategy = await _get_strategy(strategy_id)
    strategy.status = StrategyStatus.ARCHIVED
    strategy.is_active = False
    strategy.archived_at = datetime.now(timezone.utc).replace(tzinfo=None)
    await strategy.save()
    if strategy.bot_id:
        await record_strategy_event(await strategy.bot, "strategy_archived", {"strategy_id": str(strategy.id)})
    return {"status": "success", "data": await _serialize_strategy_detail(strategy)}


@router.delete("/{strategy_id}")
async def delete_strategy(strategy_id: str):
    strategy = await _get_strategy(strategy_id)
    has_backtests = await BacktestRun.filter(strategy=strategy).exists()
    status = strategy.status.value if hasattr(strategy.status, "value") else str(strategy.status)
    if not can_hard_delete_strategy(status, has_backtests, bool(strategy.is_active)):
        raise HTTPException(status_code=409, detail="Strategy has audit history; archive it instead of deleting it.")
    versions = await BotStrategyVersion.filter(strategy=strategy)
    for version in versions:
        await version.delete()
    await strategy.delete()
    return {"status": "success", "message": "Unused strategy draft deleted."}


@router.get("/{strategy_id}/backtests")
async def list_strategy_backtests(
    strategy_id: str,
    version_id: Optional[str] = None,
    data_source_id: Optional[str] = None,
    symbol: Optional[str] = None,
    timeframe: Optional[str] = None,
    limit: int = Query(200, ge=1, le=1000),
):
    strategy = await _get_strategy(strategy_id)
    query = BacktestRun.filter(strategy=strategy)
    if version_id:
        query = query.filter(strategy_version_id=version_id)
    has_dataset_filters = bool(data_source_id or symbol or timeframe)
    query_limit = 1000 if has_dataset_filters else limit
    runs = await query.order_by("-created_at").limit(query_limit)

    normalized_symbol = symbol.upper().replace("/", "_") if symbol else None
    rows = []
    for run in runs:
        dataset = (run.metrics or {}).get("dataset") or {}
        if data_source_id and str(dataset.get("data_source_id") or "") != data_source_id:
            continue
        if normalized_symbol and str(dataset.get("symbol") or "").upper().replace("/", "_") != normalized_symbol:
            continue
        if timeframe and str(dataset.get("timeframe") or "") != timeframe:
            continue
        rows.append(serialize_backtest(run))
        if len(rows) >= limit:
            break
    return {"status": "success", "data": rows}


@router.post("/{strategy_id}/backtests")
async def run_strategy_backtest(strategy_id: str, payload: Optional[StrategyBacktestPayload] = None):
    strategy = await _get_strategy(strategy_id)
    bot = await strategy_runtime_context(strategy)
    payload = payload or StrategyBacktestPayload()
    version = (
        await BotStrategyVersion.get_or_none(id=payload.version_id, strategy=strategy)
        if payload.version_id
        else await latest_strategy_version(strategy)
    )
    if not version:
        raise HTTPException(status_code=404, detail="Strategy version not found.")
    if getattr(version, "source_language", "json_dsl") in {"python", "factor_dsl"} and version.validation_errors:
        raise HTTPException(status_code=409, detail="Strategy version has validation errors; fix or restore a valid version before backtesting.")

    backtest = await run_backtest_for_strategy(
        bot,
        strategy,
        version,
        BacktestOptions(
            data_source_id=payload.data_source_id,
            symbol=payload.symbol,
            timeframe=payload.timeframe,
            limit=payload.min_candles or payload.limit,
            min_candles=payload.min_candles,
            start_at=payload.start_at,
            end_at=payload.end_at,
            force_refresh=payload.force_refresh,
            walk_forward=payload.walk_forward,
            update_strategy_state=False,
        ),
    )
    await record_strategy_event_if_attached(
        strategy,
        "strategy_backtest_run",
        {"strategy_id": str(strategy.id), "version_id": str(version.id), "backtest_id": str(backtest.id), "dataset": (backtest.metrics or {}).get("dataset") or {}},
    )
    return {"status": "success", "data": serialize_backtest(backtest)}


class ActivateVersionPayload(BaseModel):
    backtest_id: UUID


@router.post("/{strategy_id}/versions/{version_id}/activate")
async def activate_strategy_version(strategy_id: UUID, version_id: UUID, payload: ActivateVersionPayload):
    strategy = await _get_strategy(str(strategy_id))
    version = await BotStrategyVersion.get_or_none(id=version_id, strategy=strategy)
    backtest = await BacktestRun.get_or_none(id=payload.backtest_id, strategy=strategy, strategy_version_id=version_id)
    if not version or not backtest:
        raise HTTPException(404, "Strategy version or matching backtest not found.")
    try:
        await activate_exact_strategy_version(strategy, version, backtest)
    except FactorError as exc:
        raise HTTPException(409, str(exc)) from exc
    await strategy.refresh_from_db()
    return {"status": "success", "data": serialize_strategy(strategy, version, backtest)}


@router.get("/{strategy_id}/backtests/{backtest_id}/chart")
async def get_strategy_backtest_chart(strategy_id: str, backtest_id: str):
    strategy = await BotStrategy.get_or_none(id=strategy_id, owner_group_id__isnull=True)
    if not strategy:
        return {"status": "error", "data": None, "message": "Strategy not found."}
    backtest = await BacktestRun.get_or_none(id=backtest_id, strategy=strategy)
    version = await backtest.strategy_version if backtest and backtest.strategy_version_id else await latest_strategy_version(strategy)
    if not version or not backtest:
        return {"status": "error", "data": None, "message": "Backtest not found."}

    metrics = backtest.metrics or {}
    dataset = metrics.get("dataset") or {}
    symbols = [str(item).upper().replace("/", "_") for item in (version.symbols or [])]
    symbol = str(dataset.get("symbol") or (symbols[0] if symbols else "ETH_USDT")).upper().replace("/", "_")
    timeframe = str(dataset.get("timeframe") or version.timeframe or metrics.get("timeframe") or "1m")
    start = parse_dt(dataset.get("data_start") or metrics.get("data_start"))
    end = parse_dt(dataset.get("data_end") or metrics.get("data_end"))
    candle_limit = max(80, min(int(metrics.get("candles") or 5000), 5000))

    frozen = metrics.get("_frozen_ohlcv")
    if frozen is not None:
        chart_candles = [{**row, "exchange": dataset.get("exchange"), "source": metrics.get("data_source")}
                         for row in frozen]
    else:
        candle_query = MarketCandle.filter(symbol=symbol, timeframe=timeframe)
        dataset_exchange = dataset.get("exchange")
        candle_source = dataset.get("candle_source")
        if dataset_exchange:
            candle_query = candle_query.filter(exchange=dataset_exchange)
        elif metrics.get("data_provider") == "mock" or str(metrics.get("data_source") or "").startswith("market_candles_mock"):
            candle_query = candle_query.filter(exchange="mock")
        if candle_source:
            candle_query = candle_query.filter(source=candle_source)
        if start:
            candle_query = candle_query.filter(timestamp__gte=start)
        if end:
            candle_query = candle_query.filter(timestamp__lte=end)
        candles = await candle_query.order_by("-timestamp").limit(candle_limit)
        chart_candles = [
            {
                "time": row.timestamp.isoformat() if row.timestamp else None,
                "open": float(row.open), "high": float(row.high), "low": float(row.low),
                "close": float(row.close), "volume": float(row.volume),
                "exchange": row.exchange, "source": row.source,
            }
            for row in reversed(candles)
        ]

    trades = await BacktestTrade.filter(backtest=backtest).order_by("opened_at")
    signals = []
    for trade in trades:
        direction = str(trade.direction or "").upper()
        entry_side = "BUY" if direction == "LONG" else "SELL"
        exit_side = "SELL" if direction == "LONG" else "BUY"
        if trade.opened_at:
            signals.append(
                {
                    "id": f"{trade.id}:entry",
                    "trade_id": str(trade.id),
                    "time": trade.opened_at.isoformat(),
                    "price": float(trade.entry_price),
                    "stop_loss_price": float(trade.stop_loss_price) if trade.stop_loss_price is not None else None,
                    "take_profit_price": float(trade.take_profit_price) if trade.take_profit_price is not None else None,
                    "side": entry_side,
                    "phase": "ENTRY",
                    "direction": direction,
                    "label": f"{entry_side} {direction}",
                }
            )
        if trade.closed_at and trade.exit_price is not None:
            signals.append(
                {
                    "id": f"{trade.id}:exit",
                    "trade_id": str(trade.id),
                    "time": trade.closed_at.isoformat(),
                    "price": float(trade.exit_price),
                    "stop_loss_price": float(trade.stop_loss_price) if trade.stop_loss_price is not None else None,
                    "take_profit_price": float(trade.take_profit_price) if trade.take_profit_price is not None else None,
                    "side": exit_side,
                    "phase": "EXIT",
                    "direction": direction,
                    "label": f"{exit_side} exit",
                    "pnl_percent": trade.pnl_percent,
                }
            )

    return {
        "status": "success",
        "data": {
            "strategy": serialize_strategy(strategy, version, backtest),
            "symbol": symbol,
            "timeframe": timeframe,
            "candles": chart_candles,
            "signals": signals,
            "metrics": {key: value for key, value in metrics.items() if key != "_frozen_ohlcv"},
        },
    }
