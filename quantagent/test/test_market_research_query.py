from datetime import datetime, timezone

import pytest

from quantagent.services import market_research_query as market
from quantagent.services.agent_group_tool_errors import ToolRejection

CUTOFF = datetime(2026, 11, 8, 22, tzinfo=timezone.utc)
ARGS = {"symbol": "ETH/USDT", "timeframe": "1h", "start_at": "2026-11-08T20:00:00Z", "end_at": CUTOFF.isoformat()}


async def test_gate_market_query_preserves_quote_volume_and_marks_missing_bars(monkeypatch):
    class Exchange:
        timeframes = {"1h": "1h"}

        async def publicSpotGetCandlesticks(self, args):
            assert args["currency_pair"] == "ETH_USDT" and args["to"] == int(CUTOFF.timestamp()) - 1
            start = args["from"]
            return [[str(start), "324", "10", "11", "8", "9", "32", "true"],
                    [str(start + 3600), "10", "10", "11", "8", "9", "1", "false"],
                    [str(start + 7200), "10", "10", "11", "8", "9", "1", "true"]]

        async def close(self):
            self.closed = True

    exchange = Exchange()
    monkeypatch.setattr(market, "public_spot_exchange", lambda *args, **kwargs: exchange)
    source = {"provider": "ccxt", "exchange": "gate"}
    result = await market.query_market(source, ARGS, CUTOFF)
    assert exchange.closed and result["status"] == "partial" and result["missing_bars"] == 1
    assert result["key"].startswith("market:") and result["bars"][0][-2:] == [32.0, 324.0]
    with pytest.raises(ToolRejection, match="MARKET_INVALID_WINDOW"):
        await market.query_market(source, {**ARGS, "end_at": "2026-11-08T23:00:00Z"}, CUTOFF)


async def test_mock_query_reuses_task_candles_and_keeps_source_closed():
    source = {"provider": "mock", "symbol": "ETH_USDT", "timeframe": "1h",
              "frozen_rows": [["2026-11-08T21:00:00+00:00", 10, 11, 8, 9, 5]]}
    result = await market.query_market(source, ARGS, CUTOFF)
    assert result["bars"] == [["2026-11-08T21:00:00+00:00", 10, 11, 8, 9, 5, None]]
    with pytest.raises(ToolRejection, match="MARKET_MOCK_SCOPE"):
        await market.query_market(source, {**ARGS, "symbol": "BTC/USDT"}, CUTOFF)
