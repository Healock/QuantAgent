from __future__ import annotations

import asyncio
import hashlib
import importlib.metadata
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
    if isinstance(row, dict):
        return row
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
            result = read_result(output_path, completed.stderr, completed.stdout)
            package = Path(__file__).resolve().parents[2] / "quantagent_strategy"
            source = b"".join(path.read_bytes() for path in sorted(package.glob("*.py")))
            for dependency in ("pandas", "numpy", "pandas-ta-classic"):
                source += importlib.metadata.version(dependency).encode()
            result["runner_image"] = "local:sha256:" + hashlib.sha256(source + sys.version.encode()).hexdigest()
            return result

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
            image = client.images.get(os.getenv("QUANTAGENT_STRATEGY_IMAGE", "quantagent-sandbox:latest")).id
            container = client.containers.run(
                image=image,
                name=container_name,
                command=["python", "-m", "quantagent_strategy.runner", "/job/input.json", "/job/output.json"],
                volumes={str(host_job_root): {"bind": "/job", "mode": "rw"}},
                network_disabled=True,
                cap_drop=["ALL"],
                security_opt=["no-new-privileges"],
                pids_limit=128,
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
            return {**read_result(output_path, text, text), "runner_image": image}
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
    except (OSError, ValueError, importlib.metadata.PackageNotFoundError) as exc:
        return {"status": "ERROR", "validation_errors": [f"Strategy runner transport failed: {type(exc).__name__}."]}


async def resolve_strategy_factors(source_code, validated=None, *, allowed_factor_versions=None):
    from quantagent.services.factor_registry import resolve_factor_specs

    if validated is None and "factor_dependencies" not in source_code and not source_code.lstrip().startswith("{"):
        return {}, {}
    validated = validated if validated is not None else await validate_python_strategy(source_code)
    if validated.get("status") != "VALIDATED":
        return validated, {}
    specs = await resolve_factor_specs(
        (validated.get("meta") or {}).get("factor_dependencies", {}), allowed_factor_versions=allowed_factor_versions,
    )
    for alias, output in validated.get("factor_outputs") or []:
        if alias not in specs or output not in specs[alias]["definition"]["outputs"]:
            from quantagent_strategy.factors import FactorError

            raise FactorError(f"Unknown output {alias}.{output} in strategy DSL.")
    return validated, specs


async def validate_python_strategy(source_code: str) -> dict[str, Any]:
    return await run_strategy_subprocess({"mode": "validate", "source_code": source_code})


async def execute_python_backtest(
    source_code: str,
    candles: list[Any],
    risk_config: dict[str, Any],
    data_source: str,
    symbols: list[str],
    evaluation_start_at: datetime | None = None,
    *,
    paper_group: bool = False,
    strategy_version_id: str | None = None,
    factor_specs: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]], dict[str, Any]]:
    if evaluation_start_at and evaluation_start_at.tzinfo is not None:
        evaluation_start_at = evaluation_start_at.astimezone(timezone.utc).replace(tzinfo=None)
    from quantagent.services.factor_registry import canonical_hash, factor_provenance, normalize_ohlcv
    from quantagent_strategy.factors import FactorError

    candles_payload = [_candle_to_payload(row) for row in candles]
    try:
        if factor_specs is None:
            _, factor_specs = await resolve_strategy_factors(source_code)
        if candles_payload:
            candles_payload = normalize_ohlcv(candles_payload)
    except FactorError as exc:
        error = {"status": "ERROR", "validation_errors": [str(exc)]}
        return {"candles": len(candles), "data_source": data_source, "validation_errors": [str(exc)]}, [], error
    result = await run_strategy_subprocess({
        "mode": "backtest",
        "paper_group": paper_group,
        "causal": True,
        "source_code": source_code,
        "candles": candles_payload,
        "risk_config": risk_config,
        "data_source": data_source,
        "symbols": symbols,
        "evaluation_start_at": evaluation_start_at.isoformat() if evaluation_start_at else None,
        "factor_specs": factor_specs,
    })
    metrics = result.get("metrics") or {"candles": len(candles)}
    if result.get("status") == "COMPLETED" and metrics.get("execution_contract") != "frozen_ohlcv_v1":
        result = {**result, "status": "ERROR", "validation_errors": ["Rebuild the strategy runner for the frozen OHLCV contract."]}
    metrics["data_source"] = data_source
    metrics["_frozen_ohlcv"] = candles_payload
    metrics["provenance"] = {
        "contract": "frozen_ohlcv_v1",
        "strategy_version_id": strategy_version_id,
        "strategy_source_hash": source_hash(source_code),
        "input_hash": canonical_hash(candles_payload),
        "runner_image": result.get("runner_image"),
        "factor_dependencies": factor_provenance(factor_specs),
        "parameters": (result.get("meta") or {}).get("parameters", {}),
        "risk_config": risk_config,
        "paper_group": paper_group,
        "evaluation_start_at": evaluation_start_at.isoformat() if evaluation_start_at else None,
        "symbols": symbols,
    }
    if result.get("status") != "COMPLETED":
        metrics["validation_errors"] = result.get("validation_errors") or []
        return metrics, [], result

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
    from quantagent_strategy.factors import FactorError

    try:
        _, factor_specs = await resolve_strategy_factors(source_code)
    except FactorError as exc:
        return {"status": "ERROR", "validation_errors": [str(exc)]}
    return await run_strategy_subprocess(
        {
            "mode": "signal",
            "source_code": source_code,
            "factor_specs": factor_specs,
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
    from quantagent_strategy.factors import FactorError

    try:
        _, factor_specs = await resolve_strategy_factors(source_code)
    except FactorError as exc:
        return {"status": "ERROR", "validation_errors": [str(exc)]}
    return await run_strategy_subprocess(
        {
            "mode": "signal_window",
            "source_code": source_code,
            "factor_specs": factor_specs,
            "candles": [_candle_to_payload(row) for row in candles],
            "risk_config": risk_config,
            "symbols": symbols,
            "start_index": start_index,
        }
    )
