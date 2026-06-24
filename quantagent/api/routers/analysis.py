from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from quantagent.api.routers.market import bot_color
from quantagent.models.bot_instance import BotInstance
from quantagent.models.bot_strategy import BotStrategy
from quantagent.models.market_candle import MarketCandle
from quantagent.models.paper_account import BotPaperAccount
from quantagent.models.trade_log import TradeLog, TradeResult
from quantagent.services.paper_account import paper_position_summary, serialize_paper_account
from quantagent.services.strategy_engine import latest_backtest, latest_strategy_version, serialize_strategy

router = APIRouter()


@router.get("/summary")
async def get_analysis_summary():
    bots = await BotInstance.all().order_by("created_at")
    bot_rankings: list[dict[str, Any]] = []
    total_initial_cash = 0.0
    total_current_cash = 0.0
    total_equity = 0.0
    total_unrealized_pnl = 0.0
    total_position_count = 0
    total_trades = 0
    wins = 0
    closed = 0

    for bot in bots:
        account = await BotPaperAccount.filter(bot=bot).order_by("created_at").first()
        if not account:
            account_data = None
            initial_cash = 0.0
            current_cash = 0.0
            positions = []
        else:
            positions = await paper_position_summary(account)
            account_data = serialize_paper_account(account, positions)
            initial_cash = float(account_data["initial_cash"])
            current_cash = float(account_data["current_cash"])
            total_initial_cash += initial_cash
            total_current_cash += current_cash
            total_equity += current_cash
            total_position_count += len([row for row in positions if row["side"] != "FLAT" and row["quantity"] > 0])

        trades = await TradeLog.filter(bot=bot)
        bot_trade_count = len(trades)
        bot_wins = len([trade for trade in trades if trade.result == TradeResult.WIN])
        bot_closed = len([trade for trade in trades if trade.result != TradeResult.PENDING])
        total_trades += bot_trade_count
        wins += bot_wins
        closed += bot_closed

        active_strategy = await BotStrategy.filter(bot=bot, is_active=True).order_by("-updated_at").first()
        strategy_data = None
        if active_strategy:
            version = await latest_strategy_version(active_strategy)
            backtest = await latest_backtest(active_strategy)
            strategy_data = serialize_strategy(active_strategy, version, backtest)

        pnl = current_cash - initial_cash
        bot_rankings.append(
            {
                "id": str(bot.id),
                "name": bot.name,
                "mode": _enum_value(bot.mode),
                "status": _enum_value(bot.status),
                "color": bot_color(str(bot.id)),
                "paper_account": account_data,
                "pnl": pnl,
                "pnl_percent": (pnl / initial_cash * 100) if initial_cash else 0,
                "trade_count": bot_trade_count,
                "win_rate": (bot_wins / bot_closed * 100) if bot_closed else None,
                "active_strategy": strategy_data,
            }
        )

    latest_candle = await MarketCandle.all().order_by("-timestamp").first()
    candle_count = await MarketCandle.all().count()
    portfolio_pnl = total_current_cash - total_initial_cash
    portfolio = {
        "total_initial_cash": total_initial_cash,
        "total_current_cash": total_current_cash,
        "equity": total_equity,
        "unrealized_pnl": total_unrealized_pnl,
        "position_count": total_position_count,
        "total_pnl": portfolio_pnl,
        "total_pnl_percent": (portfolio_pnl / total_initial_cash * 100) if total_initial_cash else 0,
        "total_bots": len(bots),
        "total_trades": total_trades,
        "win_rate": (wins / closed * 100) if closed else None,
        "max_drawdown": 0.0,
    }
    market_status = {
        "exchange": latest_candle.exchange if latest_candle else None,
        "latest_symbol": latest_candle.symbol if latest_candle else None,
        "latest_timeframe": latest_candle.timeframe if latest_candle else None,
        "latest_time": latest_candle.timestamp.isoformat() if latest_candle and latest_candle.timestamp else None,
        "latest_close": float(latest_candle.close) if latest_candle else None,
        "candle_count": candle_count,
    }

    bot_rankings.sort(key=lambda item: item["pnl"], reverse=True)
    return {
        "status": "success",
        "data": {
            "portfolio": portfolio,
            "bot_rankings": bot_rankings,
            "market_status": market_status,
        },
    }


def _enum_value(value: Any) -> str:
    return value.value if hasattr(value, "value") else str(value)
