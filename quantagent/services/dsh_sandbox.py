from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import shutil
from collections.abc import Callable
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
from uuid import UUID, uuid4

import httpx
from aiohttp import web

from quantagent.models import AgentGroupConversationEvent, ModelProvider
from quantagent.services.agent_group_contract import GroupError, digest
from quantagent.services.agent_group_tool_errors import ToolRejection, invalid_arguments
from quantagent.services.agent_tool_mcp import DSH_MCP_TOOLS, mount_mcp
from quantagent.services.deepseek_harness import DeepSeekHarness, Role
from quantagent.services.dsh_live_reply import clear_reply, start_reply
from quantagent.services.dsh_model_metrics import ModelRequestMetrics, ModelSSEMetrics
from quantagent.services.secret_box import decrypt_secret

log = logging.getLogger(__name__)

IMAGE = "quantagent-dsh:0.2.2-rc.5-qa-0.0.2-beta.1"
WORK_TOOLS = frozenset({"qa_workspace", "qa_watch", "qa_strategy", "qa_backtest"})
EVIDENCE = "/workspace/evidence.json"
REVIEW_HANDOFF = "/workspace/review.json"
DEFAULT_DEEPSEEK_BUDGET = 32768
MAX_DEEPSEEK_BUDGET = 32768
DEFAULT_COMPAT_BUDGET = 4096
MODEL_REQUEST_MAX_BYTES = 16 * 1024 * 1024


def output_budget(protocol):
    if protocol != "deepseek-official":
        return DEFAULT_COMPAT_BUDGET
    raw = os.getenv("QUANTAGENT_DSH_DEEPSEEK_MAX_OUTPUT_TOKENS", str(DEFAULT_DEEPSEEK_BUDGET))
    if not re.fullmatch(r"[0-9]{4,5}", raw) or not 1024 <= int(raw) <= MAX_DEEPSEEK_BUDGET:
        raise GroupError("DSH_OUTPUT_BUDGET_INVALID")
    return int(raw)


def enabled():
    return os.getenv("QUANTAGENT_DSH_MEETINGS", "false").lower() == "true"


@dataclass(frozen=True)
class Destination:
    protocol: str
    model: str
    url: str
    path: str
    query: str = ""


def destination(base: str, model: str) -> Destination:
    unsupported = GroupError("DSH_MODEL_ENDPOINT_UNSUPPORTED")
    try:
        url = httpx.URL(base.rstrip("/"))
    except (httpx.InvalidURL, ValueError):
        raise unsupported from None
    if (url.scheme != "https" or not url.host or url.userinfo or url.query or url.fragment
            or not re.fullmatch(r"[A-Za-z0-9._:/-]{1,160}", model)):
        raise unsupported
    origin = str(url.copy_with(path="")).rstrip("/")
    if origin == "https://generativelanguage.googleapis.com" and url.path in {"/v1", "/v1beta"}:
        model = model.removeprefix("models/")
        if not re.fullmatch(r"[a-zA-Z0-9._-]{1,120}", model):
            raise unsupported
        path = f"/models/{model}:streamGenerateContent"
        return Destination("google", model, f"{url}{path}", path, "alt=sse")
    if origin == "https://api.deepseek.com" and url.path in {"/", "/v1", "/anthropic", "/anthropic/v1"}:
        return Destination("deepseek-official", model, f"{origin}/anthropic/v1/messages", "/v1/messages")
    approved = {"https://api.openai.com", "https://openrouter.ai"}
    approved.update(item.strip().rstrip("/") for item in os.getenv("QUANTAGENT_DSH_MODEL_ORIGINS", "").split(","))
    if origin not in approved:
        raise unsupported
    return Destination("qa-compatible", model, f"{url}/chat/completions", "/chat/completions")


async def load_destination(route):
    provider = await ModelProvider.get_or_none(id=route["provider_id"])
    if not provider or digest(provider.base_url.rstrip("/")) != route["endpoint_hash"]:
        raise GroupError("DSH_MODEL_ROUTE_CHANGED")
    target = destination(provider.base_url, route["model"])
    key = decrypt_secret(provider.api_key_encrypted or "")
    if not key:
        raise GroupError("DSH_MODEL_KEY_UNAVAILABLE")
    return target, key


def _model_request(body: dict, target: Destination, budget: int, tool_names=frozenset({"read"})) -> int:
    if not isinstance(body, dict):
        raise ValueError
    tools = body.get("tools", [])
    if not isinstance(tools, list) or not all(isinstance(tool, dict) for tool in tools):
        raise ValueError
    if target.protocol == "google":
        for tool in tools:
            if (set(tool) != {"functionDeclarations"} or not isinstance(tool["functionDeclarations"], list)
                    or any(not isinstance(item, dict) or item.get("name") not in tool_names for item in tool["functionDeclarations"])):
                raise ValueError
        count = body.get("generationConfig", {}).get("maxOutputTokens")
    else:
        if body.get("model") != target.model or body.get("stream") is not True:
            raise ValueError
        for tool in tools:
            if target.protocol == "qa-compatible":
                if tool.get("type") != "function" or not isinstance(tool.get("function"), dict) or tool["function"].get("name") not in tool_names:
                    raise ValueError
            elif tool.get("name") not in tool_names or "type" in tool:
                raise ValueError
        token_fields = [body[name] for name in ("max_tokens", "max_completion_tokens") if name in body]
        if len(token_fields) != 1 or (target.protocol == "deepseek-official" and "max_tokens" not in body):
            raise ValueError
        count = token_fields[0]
        if "n" in body and body["n"] != 1:
            raise ValueError
    if type(count) is not int or not 0 < count <= budget:
        raise ValueError
    return count


def broker_app(target: Destination, key: str, client: httpx.AsyncClient,
               on_diagnostic: Callable[[str | None], None] = lambda _code: None, *, tools=None, budget=None,
               on_request=lambda _metrics: None, on_stream=lambda: None,
               on_finished=lambda _metrics, _elapsed, _outcome: None, persist_metrics=None,
               reply_scope=lambda: None):
    budget = output_budget(target.protocol) if budget is None else budget
    app = web.Application(client_max_size=256 * 1024)  # Workspace and MCP tools keep their existing limit.
    lock = asyncio.Lock()
    remaining = 10

    async def record_request(metrics, started, outcome, reasoning=""):
        elapsed = round((monotonic() - started) * 1000)
        on_finished(metrics, elapsed, outcome)
        if persist_metrics:
            await persist_metrics(metrics, elapsed, outcome, reasoning)

    async def forward(request):
        if request.query_string != target.query or request.path != target.path:
            raise web.HTTPNotFound()
        if lock.locked() or remaining <= 0:
            on_diagnostic("DSH_MODEL_REQUEST_LIMIT")
            raise web.HTTPTooManyRequests()
        async with lock:
            return await forward_model(request)

    async def forward_model(request):
        nonlocal remaining
        started = monotonic()
        raw = bytearray()
        async for chunk in request.content.iter_chunked(64 * 1024):
            size = len(raw) + len(chunk)
            if size > MODEL_REQUEST_MAX_BYTES:
                remaining -= 1
                outcome = "DSH_MODEL_REQUEST_TOO_LARGE"
                on_diagnostic(outcome)
                metrics = ModelRequestMetrics(10 - remaining, None, request_bytes=size,
                                              request_limit_bytes=MODEL_REQUEST_MAX_BYTES,
                                              request_bytes_incomplete=True if not request.content.at_eof() else None)
                await record_request(metrics, started, outcome)
                response = web.json_response({"error": {"message": "Model request body exceeds the QA gateway limit"}},
                                             status=413)
                response.force_close()
                return response
            raw.extend(chunk)
        try:
            body = json.loads(raw)
            requested = _model_request(body, target, budget, {"read"} | DSH_MCP_TOOLS | WORK_TOOLS if tools else {"read"})
        except (ValueError, AttributeError, TypeError, RecursionError):
            on_diagnostic("DSH_MODEL_REQUEST_INVALID")
            raise web.HTTPBadRequest(text="Invalid sandbox model request") from None
        remaining -= 1
        metrics = ModelRequestMetrics(10 - remaining, requested, request_bytes=len(raw))
        del raw
        scope = reply_scope()
        preview = None

        def update_preview(event):
            if preview:
                preview.feed(target.protocol, event)

        meter = ModelSSEMetrics(target.protocol, metrics, update_preview)
        outcome = "DSH_MODEL_STREAM_INTERRUPTED"
        on_request(metrics)
        try:
            if target.protocol == "google":
                headers = {"x-goog-api-key": key}
            elif target.protocol == "deepseek-official":
                headers = {"x-api-key": key, "anthropic-version": "2023-06-01"}
            else:
                headers = {"Authorization": f"Bearer {key}"}
            try:
                async with client.stream("POST", target.url, params={"alt": "sse"} if target.query else None,
                                         json=body, headers=headers) as res:
                    if not res.is_success or "text/event-stream" not in res.headers.get("content-type", ""):
                        code = {
                            401: "DSH_MODEL_AUTH_REJECTED", 403: "DSH_MODEL_AUTH_REJECTED",
                            429: "DSH_MODEL_RATE_LIMITED", 408: "DSH_MODEL_TIMEOUT", 504: "DSH_MODEL_TIMEOUT",
                        }.get(res.status_code)
                        outcome = code or ("DSH_MODEL_STREAM_INVALID" if res.is_success else
                                           "DSH_MODEL_HTTP_ERROR" if res.status_code >= 500 else "DSH_MODEL_REQUEST_REJECTED")
                        on_diagnostic(outcome)
                        # Never relay upstream error bodies, request headers, or redirects.
                        return web.json_response({"error": {"message": "Model request failed"}},
                                                 status=res.status_code if 400 <= res.status_code < 500 else 502)
                    on_stream()
                    if scope:
                        preview = start_reply(scope, key)
                    output = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
                    await output.prepare(request)
                    size = 0
                    async for chunk in res.aiter_bytes():
                        size += len(chunk)
                        if size > 4 * 1024 * 1024:
                            outcome = "DSH_MODEL_STREAM_LIMIT"
                            on_diagnostic(outcome)
                            if request.transport:
                                request.transport.close()
                            return output
                        meter.feed(chunk)
                        await output.write(chunk)
                    meter.finish()
                    if preview:
                        preview.done = True
                    await output.write_eof()
                    on_diagnostic(None)
                    outcome = "forwarded"
                    return output
            except (httpx.HTTPError, OSError) as exc:
                if isinstance(exc, httpx.HTTPError):  # A downstream write failure is not an upstream diagnostic.
                    outcome = "DSH_MODEL_TIMEOUT" if isinstance(exc, httpx.TimeoutException) else "DSH_MODEL_CONNECTION_FAILED"
                    on_diagnostic(outcome)
                if "output" in locals():
                    if request.transport:
                        request.transport.close()
                    return output
                return web.json_response({"error": {"message": "Model endpoint unavailable"}}, status=502)
        finally:
            reasoning = preview.visible_reasoning(key) if preview else ""
            try:
                await record_request(metrics, started, outcome, reasoning)
            finally:
                if preview and (outcome != "forwarded" or not preview.text):
                    clear_reply(scope, preview)

    if tools:
        async def workspace(request):
            if request.query_string:
                raise web.HTTPNotFound()
            try:
                body = await request.json()
                tool, args = body["tool"], body["args"]
                if not isinstance(tool, str) or tool not in WORK_TOOLS or not isinstance(args, dict):
                    raise ValueError
                async with tools.lock:
                    result = await tools.call(tool, args)
                return web.json_response({"data": result})
            except ToolRejection as exc:
                return web.json_response(exc.response(), status=422)
            except (ValueError, TypeError, KeyError, AttributeError) as exc:
                return web.json_response(invalid_arguments(exc).response(), status=422)
            except Exception:
                return web.json_response({"error": "WORKSPACE_TOOL_FAILED: The platform could not finish the tool call. "
                                          "If needed, check for an existing result before retrying."}, status=500)

        app.router.add_post("/qa/workspace", workspace)
        mount_mcp(app, tools)
    app.router.add_post(target.path, forward)
    return app


def readable_review_handoff(value):
    if isinstance(value, str) and len(json.dumps(value)) > 1_500:
        # DSH read truncates individual lines at 2,000 UTF-16 code units.
        return {"text_chunks": [value[start:start + 128] for start in range(0, len(value), 128)]}
    if isinstance(value, dict):
        return {key: readable_review_handoff(item) for key, item in value.items()}
    if isinstance(value, list):
        return [readable_review_handoff(item) for item in value]
    return value


@asynccontextmanager
async def role_sandbox(group_id: UUID, role: Role, route: dict, system: str, evidence: dict, *, tools=None, activity=None,
                       review_handoff=None):
    target, key = await load_destination(route)
    budget = output_budget(target.protocol)
    cli = shutil.which("docker")
    if not cli or os.name != "posix":
        raise GroupError("DSH_DOCKER_UNAVAILABLE")
    env = {"PATH": os.defpath, "HOME": "/tmp", "DOCKER_HOST": "unix:///var/run/docker.sock"}
    host_data = Path(os.environ.get("QUANTAGENT_HOST_ROOT", "/root/QuantAgent")) / "data"
    local_data = Path("/app/data")
    parent = local_data / "dsh-inputs"
    parent.mkdir(mode=0o700, exist_ok=True)
    name = f"qa-dsh-{role.value}-{uuid4().hex}"
    with TemporaryDirectory(prefix=f"{role.value[0]}-", dir=parent) as tmp:
        directory = Path(tmp)
        path = directory / "evidence.json"
        path.write_text(json.dumps(evidence, ensure_ascii=False, allow_nan=False, indent=1), encoding="utf-8")
        path.chmod(0o444)
        if review_handoff is not None:
            path = directory / Path(REVIEW_HANDOFF).name
            path.write_text(json.dumps(readable_review_handoff(review_handoff), ensure_ascii=False,
                                       allow_nan=False, indent=1), encoding="utf-8")
            path.chmod(0o444)
        directory.chmod(0o755)
        broker = directory / "model.sock"
        host_input = host_data / directory.relative_to(local_data)
        async with httpx.AsyncClient(timeout=httpx.Timeout(40, connect=10), follow_redirects=False, trust_env=False) as client:
            harness = None

            def capture_diagnostic(code: str | None):
                if harness:
                    harness.model_failure = code

            def requested(metrics):
                if harness:
                    harness.last_model_request = metrics
                if activity:
                    retried = harness and harness.model_failure in {"DSH_MODEL_RATE_LIMITED", "DSH_MODEL_TIMEOUT",
                        "DSH_MODEL_CONNECTION_FAILED", "DSH_MODEL_HTTP_ERROR", "DSH_MODEL_STREAM_INVALID"}
                    activity.update("retrying" if retried else "generating")

            def streaming():
                if activity and activity.item.get("phase") != "generating":
                    activity.update("generating")

            def finished(metrics, elapsed, outcome):
                log.info("DSH model request group=%s work=%s role=%s route=%s outcome=%s elapsed_ms=%d metrics=%s",
                         group_id, harness.model_work_id if harness else None, role.value, target.protocol,
                         outcome, elapsed, json.dumps(metrics.fields(), separators=(",", ":")))

            async def persist(metrics, elapsed, outcome, reasoning):
                work_id = harness.model_work_id if harness else None
                if work_id is None:
                    return
                data = {**metrics.fields(), "elapsed_ms": elapsed, "outcome": outcome}
                if reasoning:
                    data["reasoning"] = reasoning
                try:
                    await AgentGroupConversationEvent.create(group_id=group_id, meeting_id=work_id, role=role.value,
                        kind="model_request", data=data)
                except Exception:
                    log.warning("Could not save DSH model request group=%s work=%s role=%s", group_id, work_id, role.value)

            runner = web.AppRunner(broker_app(target, key, client, capture_diagnostic, tools=tools, budget=budget,
                on_request=requested, on_stream=streaming, on_finished=finished, persist_metrics=persist,
                reply_scope=lambda: (group_id, harness.model_work_id, role) if harness and harness.model_work_id else None),
                access_log=None,
                                   handler_cancellation=True, shutdown_timeout=3)
            await runner.setup()
            try:
                await web.UnixSite(runner, str(broker)).start()
                broker.chmod(0o666)  # Role sees only this mount; the host-side parent is mode 0700.
                args = (cli, "run", "--rm", "-i", "--name", name, "--pull=never", "--network=none", "--read-only",
                        "--cap-drop=ALL", "--security-opt=no-new-privileges", "--pids-limit=64", "--cpus=0.7",
                        "--memory=384m", "--memory-swap=384m", "--log-driver=none", "--user=1000:1000",
                        "--tmpfs=/tmp:rw,nosuid,nodev,noexec,mode=1777,size=32m",
                        "--tmpfs=/state:rw,nosuid,nodev,noexec,uid=1000,gid=1000,mode=0700,size=32m",
                        "--mount", f"type=bind,source={host_input},target=/workspace,readonly",
                        "-e", "QA_MODEL_ID", "-e", "DSH_SYSTEM_PROMPT", "-e", "QA_WORK_TOOLS",
                        "-e", "QA_DSH_MAX_OUTPUT_TOKENS", IMAGE)
                # The actual key lives only in the platform bridge, never in Docker env or the prompt.
                harness = await DeepSeekHarness.start(args, group_id, cwd=Path("/app"), workspace="/workspace",
                    env={**env, "QA_MODEL_ID": target.model, "DSH_SYSTEM_PROMPT": system,
                         "QA_WORK_TOOLS": "1" if tools else "", "QA_DSH_MAX_OUTPUT_TOKENS": str(budget)},
                    provider=target.protocol,
                    model=target.model, excluded_values=(key,))
                yield harness
            finally:
                try:
                    if harness:
                        clear_reply((group_id, harness.model_work_id, role))
                        await harness.close()
                finally:
                    # Clean up this exact role even if its attached client was interrupted.
                    try:
                        with suppress(OSError):
                            cleanup = await asyncio.create_subprocess_exec(cli, "rm", "-f", name, env=env,
                                stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
                            try:
                                await asyncio.wait_for(cleanup.wait(), 6)
                            except TimeoutError:
                                with suppress(ProcessLookupError):
                                    cleanup.kill()
                                await cleanup.wait()
                    finally:
                        await runner.cleanup()
