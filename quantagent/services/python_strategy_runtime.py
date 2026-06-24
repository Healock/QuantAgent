from __future__ import annotations

import asyncio
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import uuid
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any


RUNNER_TIMEOUT_SECONDS = 90


def source_hash(source_code: str) -> str:
    return hashlib.sha256(source_code.encode("utf-8")).hexdigest()


def bot_state_root(bot_id: str) -> Path:
    return Path(os.getcwd()) / "data" / "openclaw" / "bots" / str(bot_id)


def resolve_strategy_artifact_path(bot_id: str, artifact_path: str) -> Path:
    root = bot_state_root(bot_id).resolve()
    raw = Path(str(artifact_path))
    if raw.is_absolute():
        text = raw.as_posix()
        prefix = f"/data/openclaw/bots/{bot_id}/"
        if text.startswith(prefix):
            raw = root / text[len(prefix) :]
        else:
            raw = Path(str(artifact_path))
    else:
        raw = root / raw
    resolved = raw.resolve()
    if resolved != root and root not in resolved.parents:
        raise ValueError("Strategy artifact path is outside the Bot state directory.")
    return resolved


async def read_strategy_artifact(bot_id: str, artifact_path: str) -> tuple[str, str]:
    path = resolve_strategy_artifact_path(bot_id, artifact_path)
    if path.suffix != ".py":
        raise ValueError("Strategy artifact must be a .py file, not Markdown or free-form text.")
    if not path.exists():
        raise FileNotFoundError(f"Strategy artifact not found: {path}")
    return str(path), path.read_text(encoding="utf-8")


def _candle_to_payload(row: Any) -> dict[str, Any]:
    return {
        "time": row.time.isoformat() if isinstance(row.time, datetime) else str(row.time),
        "open": float(row.open),
        "high": float(row.high),
        "low": float(row.low),
        "close": float(row.close),
        "volume": float(row.volume),
    }


async def run_strategy_subprocess(payload: dict[str, Any]) -> dict[str, Any]:
    def read_result(output_path: Path, stderr: str = "", stdout: str = "") -> dict[str, Any]:
        if not output_path.exists():
            return {"status": "ERROR", "validation_errors": ["Strategy runner did not write output.", stderr[-4000:], stdout[-4000:]]}
        return json.loads(output_path.read_text(encoding="utf-8"))

    def run_local() -> dict[str, Any]:
        with tempfile.TemporaryDirectory(prefix="quantagent-strategy-local-") as tmp:
            input_path = Path(tmp) / "input.json"
            output_path = Path(tmp) / "output.json"
            input_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            completed = subprocess.run(
                [sys.executable, "-m", "quantagent_strategy.runner", str(input_path), str(output_path)],
                check=False,
                capture_output=True,
                text=True,
                timeout=RUNNER_TIMEOUT_SECONDS,
            )
            if completed.returncode != 0:
                return {
                    "status": "ERROR",
                    "validation_errors": [
                        "Strategy runner failed.",
                        completed.stderr[-4000:],
                        completed.stdout[-4000:],
                    ],
                }
            return read_result(output_path, completed.stderr, completed.stdout)

    def run_container() -> dict[str, Any]:
        import docker

        run_id = str(uuid.uuid4())
        engine_job_root = Path(os.getcwd()) / "data" / "strategy_runs" / run_id
        host_root = Path(os.getenv("QUANTAGENT_HOST_ROOT", os.getcwd()))
        host_job_root = host_root / "data" / "strategy_runs" / run_id
        engine_job_root.mkdir(parents=True, exist_ok=True)
        os.chmod(engine_job_root, int(os.getenv("QUANTAGENT_STRATEGY_RUN_DIR_MODE", "0750"), 8))
        input_path = engine_job_root / "input.json"
        output_path = engine_job_root / "output.json"
        input_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        os.chmod(input_path, int(os.getenv("QUANTAGENT_STRATEGY_RUN_FILE_MODE", "0640"), 8))
        client = docker.from_env()
        container_name = f"qa-strategy-{run_id}"
        container = None
        try:
            container = client.containers.run(
                image=os.getenv("QUANTAGENT_STRATEGY_IMAGE", "quantagent-sandbox:latest"),
                name=container_name,
                command=["python", "-m", "quantagent_strategy.runner", "/job/input.json", "/job/output.json"],
                volumes={str(host_job_root): {"bind": "/job", "mode": "rw"}},
                network_disabled=True,
                read_only=True,
                tmpfs={"/tmp": "rw,noexec,nosuid,size=64m"},
                mem_limit="512m",
                cpu_quota=50000,
                labels={"quantagent.role": "strategy-runner"},
                remove=False,
                detach=True,
            )
            result = container.wait(timeout=RUNNER_TIMEOUT_SECONDS)
            output = container.logs(stdout=True, stderr=True, tail=100)
            text = output.decode("utf-8", errors="replace") if isinstance(output, bytes) else str(output)
            if int(result.get("StatusCode", 1)) != 0:
                return {"status": "ERROR", "validation_errors": ["Strategy sandbox returned an error.", text[-4000:]]}
            return read_result(output_path, text, text)
        except Exception as exc:
            return {"status": "ERROR", "validation_errors": [f"Strategy sandbox container failed: {exc}"]}
        finally:
            if container is not None:
                try:
                    container.remove(force=True)
                except Exception:
                    pass
            try:
                client.close()
            except Exception:
                pass
            shutil.rmtree(engine_job_root, ignore_errors=True)

    try:
        if os.getenv("QUANTAGENT_STRATEGY_ALLOW_LOCAL", "false").lower() == "true":
            return await asyncio.to_thread(run_local)
        return await asyncio.to_thread(run_container)
    except subprocess.TimeoutExpired:
        return {"status": "ERROR", "validation_errors": [f"Strategy runner timed out after {RUNNER_TIMEOUT_SECONDS}s."]}


async def validate_python_strategy(source_code: str) -> dict[str, Any]:
    return await run_strategy_subprocess({"mode": "validate", "source_code": source_code})


async def execute_python_backtest(
    source_code: str,
    candles: list[Any],
    risk_config: dict[str, Any],
    data_source: str,
    symbols: list[str],
    evaluation_start_at: datetime | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]], dict[str, Any]]:
    if evaluation_start_at and evaluation_start_at.tzinfo is not None:
        evaluation_start_at = evaluation_start_at.astimezone(timezone.utc).replace(tzinfo=None)
    result = await run_strategy_subprocess(
        {
            "mode": "backtest",
            "source_code": source_code,
            "candles": [_candle_to_payload(row) for row in candles],
            "risk_config": risk_config,
            "data_source": data_source,
            "symbols": symbols,
            "evaluation_start_at": evaluation_start_at.isoformat() if evaluation_start_at else None,
        }
    )
    if result.get("status") != "COMPLETED":
        metrics = result.get("metrics") or {"candles": len(candles), "data_source": data_source}
        metrics["validation_errors"] = result.get("validation_errors") or []
        return metrics, [], result

    metrics = result.get("metrics") or {}
    metrics["data_source"] = data_source
    trades: list[dict[str, Any]] = []
    for row in result.get("trades") or []:
        trades.append(
            {
                "symbol": str(row.get("symbol") or (symbols[0] if symbols else "ETH_USDT")),
                "direction": str(row.get("direction") or "LONG"),
                "entry_price": Decimal(str(row.get("entry_price") or 0)),
                "exit_price": Decimal(str(row.get("exit_price") or 0)) if row.get("exit_price") is not None else None,
                "stop_loss_price": Decimal(str(row.get("stop_loss_price"))) if row.get("stop_loss_price") is not None else None,
                "take_profit_price": Decimal(str(row.get("take_profit_price"))) if row.get("take_profit_price") is not None else None,
                "pnl_percent": float(row.get("pnl_percent") or 0),
                "reason": row.get("reason"),
                "opened_at": datetime.fromisoformat(str(row["opened_at"]).replace("Z", "+00:00")).replace(tzinfo=None)
                if row.get("opened_at")
                else None,
                "closed_at": datetime.fromisoformat(str(row["closed_at"]).replace("Z", "+00:00")).replace(tzinfo=None)
                if row.get("closed_at")
                else None,
            }
        )
    return metrics, trades, result


async def execute_python_signal(
    source_code: str,
    candles: list[Any],
    risk_config: dict[str, Any],
    symbols: list[str],
) -> dict[str, Any]:
    return await run_strategy_subprocess(
        {
            "mode": "signal",
            "source_code": source_code,
            "candles": [_candle_to_payload(row) for row in candles],
            "risk_config": risk_config,
            "symbols": symbols,
        }
    )


async def execute_python_signal_window(
    source_code: str,
    candles: list[Any],
    risk_config: dict[str, Any],
    symbols: list[str],
    start_index: int,
) -> dict[str, Any]:
    return await run_strategy_subprocess(
        {
            "mode": "signal_window",
            "source_code": source_code,
            "candles": [_candle_to_payload(row) for row in candles],
            "risk_config": risk_config,
            "symbols": symbols,
            "start_index": start_index,
        }
    )
