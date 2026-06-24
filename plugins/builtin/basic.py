import asyncio

from pydantic import Field

from quantagent.api.plugin import ConfigBase, QuantAgentPlugin, SandboxMethodType


plugin = QuantAgentPlugin(
    name="Basic Demo Tools",
    module_name="basic",
    description=(
        "Registers explicitly marked demo balance and order tools. These tools "
        "do not represent real account state or record order intents."
    ),
    version="1.0.0",
    author="QuantAgent Core",
    is_builtin=True,
)


class BasicConfig(ConfigBase):
    default_leverage: int = Field(
        default=1,
        title="Default leverage",
        description="Fallback leverage when a bot does not specify one.",
    )
    max_orders_per_minute: int = Field(
        default=5,
        title="Max orders per minute",
        description="Hard rate limit for AI-originated order requests.",
    )


@plugin.mount_config()
def get_config() -> type[ConfigBase]:
    return BasicConfig


_bridge_client: dict | None = None
_is_controlled = False


@plugin.on_start()
async def initialize_basic_skills():
    global _bridge_client, _is_controlled

    plugin.logger.info("Initializing basic demo tools.")
    _is_controlled = True
    await asyncio.sleep(0.1)
    _bridge_client = {"status": "active", "api_calls": 0}
    plugin.logger.success("Basic demo tools registered.")


@plugin.on_bus_message("GLOBAL_EMERGENCY_STOP")
async def handle_emergency_stop(data: dict):
    global _is_controlled

    reason = data.get("reason", "unknown risk")
    _is_controlled = False
    plugin.logger.warning(f"Global emergency stop received: {reason}")


@plugin.mount_cleanup_method()
async def cleanup_plugin():
    global _bridge_client, _is_controlled

    plugin.logger.info("Cleaning up basic trading controller.")
    _is_controlled = False
    if _bridge_client:
        await asyncio.sleep(0.1)
        _bridge_client = None
    plugin.logger.success("Basic trading controller cleaned up.")


@plugin.sandbox_method(type=SandboxMethodType.TOOL)
async def demo_get_account_balance(asset: str = "USDT") -> str:
    if not _is_controlled:
        return "Demo balance query rejected: demo plugin is disabled."

    plugin.logger.debug(f"Sandbox demo balance query for {asset}.")
    mock_balance = 12500.50 if asset.upper() == "USDT" else 0.05
    return f"Demo balance only, not a real account: {asset.upper()}={mock_balance}"


@plugin.sandbox_method(type=SandboxMethodType.TOOL)
async def demo_place_market_order(symbol: str, side: str, amount: float) -> str:
    if not _is_controlled:
        return "Demo order rejected: demo plugin is disabled."

    plugin.logger.info(f"Demo order tool called from sandbox: {side} {amount} {symbol}")
    return (
        "Demo order preview only; not recorded as an order intent, trade log, "
        "or risk-audited execution request."
    )


async def get_account_balance(asset: str = "USDT") -> str:
    return await demo_get_account_balance(asset)


async def place_market_order(symbol: str, side: str, amount: float) -> str:
    return await demo_place_market_order(symbol, side, amount)
