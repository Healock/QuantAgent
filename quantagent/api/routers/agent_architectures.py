from __future__ import annotations

import sqlite3
from contextlib import closing, contextmanager

from fastapi import APIRouter, HTTPException, Request
from starlette.concurrency import run_in_threadpool

from quantagent.services.agent_architecture_manifest import MAX_MANIFEST_BYTES, ManifestError, parse_manifest
from quantagent.services.config_files import DATA_DIR
from quantagent.services.dsh_sandbox import enabled as dsh_meetings_enabled

router = APIRouter()
REGISTRY_PATH = DATA_DIR / "agent_architectures" / "registry.sqlite3"
MAX_VERSIONS = 200
BUILTINS = (
    {
        "id": "dsh",
        "name": "DeepSeek Harness (DSH)",
        "version": "0.2.2-rc.5",
        "runtime": "container",
        "status": "adapter_verified",
    },
    {"id": "claude-code", "name": "Claude Code", "version": None, "runtime": "cli_agent", "status": "not_integrated"},
    {"id": "openclaw", "name": "OpenClaw", "version": None, "runtime": None, "status": "legacy_only"},
)
RESERVED_IDS = frozenset(item["id"] for item in BUILTINS) | {"deepseek-harness"}


@contextmanager
def registry():
    REGISTRY_PATH.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(REGISTRY_PATH)) as db, db:
        db.row_factory = sqlite3.Row
        db.execute("""
            CREATE TABLE IF NOT EXISTS agent_architecture (
                id TEXT NOT NULL,
                version TEXT NOT NULL,
                name TEXT NOT NULL,
                runtime TEXT NOT NULL,
                manifest TEXT NOT NULL,
                PRIMARY KEY (id, version)
            )
        """)
        yield db


def success(data):
    return {"status": "success", "data": data}


@router.get("")
def list_architectures():
    with registry() as db:
        rows = db.execute("SELECT id, version, name, runtime FROM agent_architecture ORDER BY id, version").fetchall()
    builtins = [{**item, "status": "group_available"} if item["id"] == "dsh" and dsh_meetings_enabled()
                else item for item in BUILTINS]
    return success({"builtins": builtins, "custom": [{**row, "status": "registered"} for row in rows]})


def register(source: str):
    try:
        manifest = parse_manifest(source)
    except ManifestError as exc:
        raise HTTPException(422, str(exc)) from None
    if manifest.id in RESERVED_IDS:
        raise HTTPException(409, "该 ID 由内置架构保留，请为自定义架构使用其他 ID。")
    with registry() as db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute(
            "SELECT 1 FROM agent_architecture WHERE id=? AND version=?", (manifest.id, manifest.version)
        ).fetchone():
            raise HTTPException(409, "该 ID 和版本已登记。修改声明时请登记新版本。")
        if db.execute("SELECT COUNT(*) FROM agent_architecture").fetchone()[0] >= MAX_VERSIONS:
            raise HTTPException(409, "登记版本已达上限，请先移除不再使用的版本。")
        db.execute(
            "INSERT INTO agent_architecture VALUES (?, ?, ?, ?, ?)",
            (manifest.id, manifest.version, manifest.name, manifest.runtime.type, source),
        )
    return success(
        {
            "id": manifest.id,
            "version": manifest.version,
            "name": manifest.name,
            "runtime": manifest.runtime.type,
            "status": "registered",
        }
    )


@router.post("", status_code=201)
async def register_architecture(request: Request):
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > MAX_MANIFEST_BYTES:
            raise HTTPException(413, "agent.yaml 不能超过 32 KiB。")
        body.extend(chunk)
    try:
        source = body.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise HTTPException(422, "agent.yaml 必须使用 UTF-8 编码。") from None
    return await run_in_threadpool(register, source)


@router.get("/{agent_id}/{version}")
def get_custom_architecture(agent_id: str, version: str):
    with registry() as db:
        row = db.execute(
            "SELECT manifest FROM agent_architecture WHERE id=? AND version=?", (agent_id, version)
        ).fetchone()
    if row is None:
        raise HTTPException(404, "未找到该自定义架构版本。")
    return success({"manifest": row["manifest"]})


@router.delete("/{agent_id}/{version}")
def delete_custom_architecture(agent_id: str, version: str):
    with registry() as db:
        if db.execute("DELETE FROM agent_architecture WHERE id=? AND version=?", (agent_id, version)).rowcount == 0:
            raise HTTPException(404, "未找到该自定义架构版本。")
    return success(None)
