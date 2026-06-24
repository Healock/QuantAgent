from __future__ import annotations

from pathlib import Path

from quantagent.services.openclaw_workspace import (
    append_workspace_dream,
    append_workspace_memory,
    compose_system_prompt,
    normalize_persona_config,
    render_workspace_documents,
    sync_openclaw_workspace,
)


def test_persona_config_composes_fixed_base_preset_and_custom_text() -> None:
    config = normalize_persona_config({"preset_id": "pragmatic", "custom_text": "用户希望回答要短，并明确说明证据来源。"})

    prompt = compose_system_prompt(config)

    assert "你是 QuantAgent 下属的交易员" in prompt
    assert "最终执行权属于 QuantAgent" in prompt
    assert "务实" in prompt
    assert "用户希望回答要短" in prompt


def test_render_workspace_documents_contains_contract_tools_and_user_profile() -> None:
    config = {
        "bot_id": "bot-1",
        "name": "多因子Bot",
        "system_prompt": "合成提示词",
        "persona_config": {"preset_id": "calm", "custom_text": "保持冷静。"},
        "runtime_config": {"openclaw_enabled": True, "openclaw_command": "openclaw"},
        "market_config": {"provider": "ccxt", "exchange": "gate", "symbol": "BTC_USDT", "timeframe": "1h"},
        "news_config": {"profile_id": "real"},
        "risk_config": {"max_leverage": 5, "allowed_directions": ["LONG", "SHORT"]},
        "allowed_symbols": ["BTC_USDT"],
        "user_preferences": {"timezone": "Asia/Shanghai", "default_timeframe": "1h"},
    }

    docs = render_workspace_documents(config)

    assert set(["AGENTS.md", "SOUL.md", "USER.md", "TOOLS.md", "HEARTBEAT.md"]).issubset(docs)
    assert "不能直接下单" in docs["AGENTS.md"]
    assert "保持冷静" in docs["SOUL.md"]
    assert "Asia/Shanghai" in docs["USER.md"]
    assert "from quantagent.agent import market, news, portfolio, report" in docs["TOOLS.md"]


def test_sync_openclaw_workspace_preserves_agent_writable_memory_and_dreams(tmp_path: Path) -> None:
    state_dir = tmp_path / "openclaw" / "bots" / "bot-1"
    state_dir.mkdir(parents=True)
    (state_dir / "MEMORY.md").write_text("# Existing Memory\n- keep this\n", encoding="utf-8")
    (state_dir / "DREAMS.md").write_text("# Existing Dreams\n- keep this too\n", encoding="utf-8")

    status = sync_openclaw_workspace(
        "bot-1",
        {
            "bot_id": "bot-1",
            "name": "测试Bot",
            "persona_config": {"preset_id": "pragmatic", "custom_text": "自定义人格"},
            "runtime_config": {},
            "market_config": {},
            "news_config": {},
            "risk_config": {},
        },
        state_dir=state_dir,
    )

    assert (state_dir / "AGENTS.md").exists()
    assert "自定义人格" in (state_dir / "SOUL.md").read_text(encoding="utf-8")
    assert (state_dir / "MEMORY.md").read_text(encoding="utf-8") == "# Existing Memory\n- keep this\n"
    assert (state_dir / "DREAMS.md").read_text(encoding="utf-8") == "# Existing Dreams\n- keep this too\n"
    memory_status = next(item for item in status["documents"] if item["file_name"] == "MEMORY.md")
    assert memory_status["owner"] == "openclaw"
    assert memory_status["writable"] is True


def test_memory_append_is_structured_and_redacts_sensitive_payload(tmp_path: Path) -> None:
    state_dir = tmp_path / "openclaw" / "bots" / "bot-1"

    result = append_workspace_memory(
        "bot-1",
        category="user_preference",
        text="用户偏好：行情回答先给证据。",
        source="conversation_summary",
        metadata={"api_key": "secret", "stable": True},
        state_dir=state_dir,
    )

    content = (state_dir / "MEMORY.md").read_text(encoding="utf-8")
    assert result["file_name"] == "MEMORY.md"
    assert "user_preference" in content
    assert "用户偏好" in content
    assert "api_key" not in content
    assert "secret" not in content


def test_dream_append_is_kept_separate_from_memory(tmp_path: Path) -> None:
    state_dir = tmp_path / "openclaw" / "bots" / "bot-1"

    append_workspace_dream(
        "bot-1",
        title="盘后复盘",
        text="候选记忆：趋势问题应优先调用 analyze_trend。",
        metadata={"order": "temporary inference"},
        state_dir=state_dir,
    )

    assert "盘后复盘" in (state_dir / "DREAMS.md").read_text(encoding="utf-8")
    assert not (state_dir / "MEMORY.md").exists()
