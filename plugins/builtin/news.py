import httpx
from pydantic import Field

from quantagent.api.plugin import ConfigBase, QuantAgentPlugin


plugin = QuantAgentPlugin(
    name="News Context",
    module_name="news",
    description="Provides configurable real or deterministic mock news inputs for Bot research context.",
    version="1.1.0",
    author="QuantAgent Core",
    is_builtin=True,
)


class NewsConfig(ConfigBase):
    mode: str = Field(default="mock", title="News source mode: real or mock")
    provider: str = Field(default="mock", title="Provider identifier")
    poll_interval_seconds: int = Field(default=60, title="Polling interval")
    endpoint: str = Field(default="", title="Real provider endpoint or RSS URL")
    symbols: list[str] = Field(default=["BTC_USDT", "ETH_USDT"], title="Tracked symbols")
    trigger_keywords: list[str] = Field(
        default=["CPI", "liquidation", "exploit", "ETF", "rate cut"],
        title="Major-event keywords",
    )


@plugin.mount_config()
def get_config() -> type[ConfigBase]:
    return NewsConfig


_http_client: httpx.AsyncClient | None = None


@plugin.on_start()
async def start_news_provider():
    global _http_client
    _http_client = httpx.AsyncClient(timeout=10.0)
    plugin.logger.info("News plugin initialized; stored profiles determine real or mock news delivery.")


@plugin.mount_cleanup_method()
async def cleanup_plugin():
    global _http_client
    if _http_client and not _http_client.is_closed:
        await _http_client.aclose()
    plugin.logger.info("News plugin resources released.")
