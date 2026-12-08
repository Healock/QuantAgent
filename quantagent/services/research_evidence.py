from __future__ import annotations

from datetime import datetime, timezone

from quantagent.models.agent_research_evidence import AgentResearchEvidence
from quantagent.services.agent_group_contract import GroupError, digest, utc
from quantagent.services.mock_market import timeframe_to_delta

EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)


def micros(stamp):
    delta = utc(stamp) - EPOCH
    return (delta.days * 86400 + delta.seconds) * 1_000_000 + delta.microseconds


def timestamp(value):
    if not isinstance(value, str):
        return None
    try:
        stamp = datetime.fromisoformat(value)
    except ValueError:
        return None
    return utc(stamp) if stamp.tzinfo else None


def envelope(key, kind, scope, source, payload, observed, cutoff):
    items = payload.get("items", []) if isinstance(payload, dict) else []
    times = [item.get("data_time") for item in items if isinstance(item, dict)]
    data_time = None
    data_window = None
    summary = None
    if isinstance(payload, dict):
        data_time = payload.get("published_at") or payload.get("data_time") or max(filter(None, times), default=None)
        if payload.get("start_at") and payload.get("end_at"):
            data_window = {"start_at": payload["start_at"], "end_at": payload["end_at"]}
        summary = payload.get("title") or {name: payload[name] for name in ("status", "operation", "symbol", "coverage", "limitations") if name in payload}
    elif kind == "market" and payload:
        last = timestamp(payload[-1][0])
        if last and source.get("timeframe"):
            data_window = {"start_at": payload[0][0], "end_at": (last + timeframe_to_delta(source["timeframe"])).isoformat()}
    end = timestamp(data_window["end_at"] if data_window else data_time)
    return {"key": key, "kind": kind, "scope": scope, "source": source,
            "observed_at": observed.isoformat(), "task_cutoff": cutoff.isoformat(),
            "data_time": data_time, "data_window": data_window,
            "is_after_cutoff": observed > cutoff or bool(end and end > cutoff),
            "summary": summary, "content_hash": digest(payload)}


async def save(row, key, kind, scope, payload, *, signature="", source=None, observed=None):
    observed = observed or datetime.now(timezone.utc)
    record, _ = await AgentResearchEvidence.get_or_create(work_id=row.id, key=key, defaults={
        "group_id": row.group_id, "query_signature": signature, "observed_us": micros(observed),
        "metadata": envelope(key, kind, scope, source or row.context.get("source") or {}, payload, observed, utc(row.as_of)),
        "payload": payload,
    })
    return record


async def archive(row, signature):
    rows = await AgentResearchEvidence.filter(group_id=row.group_id, query_signature=signature,
        observed_us__lte=micros(row.as_of)).exclude(work_id=row.id).order_by("-observed_us", "-id").limit(10)
    return next((record for record in rows if visible(record, row.as_of)), None)


def visible(record, cutoff):
    meta = record.metadata
    end = timestamp((meta.get("data_window") or {}).get("end_at") or meta.get("data_time"))
    return (record.observed_us <= micros(cutoff) and meta.get("content_hash") == digest(record.payload)
            and (end is None or end <= utc(cutoff)))


async def manifest(row, keys):
    records = await AgentResearchEvidence.filter(work_id=row.id, key__in=sorted(keys)).order_by("key")
    entries = [item.metadata for item in records]
    if {item["key"] for item in entries} != set(keys):
        raise GroupError("FROZEN_EVIDENCE_UNAVAILABLE")
    header = {"mode": row.context["evidence_mode"], "cutoff_at": row.context["evidence_at"], "entries": entries}
    return {**header, "manifest_hash": digest(header)}


def verify(document):
    manifest_data = document.get("evidence_manifest")
    if manifest_data is None:
        return
    unsigned = {key: value for key, value in manifest_data.items() if key != "manifest_hash"}
    payloads = {"market": document.get("frozen_market"),
                **{f"news:{item['id']}": item for item in document.get("frozen_news", [])},
                **document.get("cited_news", {}), **document.get("cited_market", {}), **document.get("cited_macro", {}),
                **document.get("cited_assets", {})}
    if (digest(unsigned) != manifest_data["manifest_hash"] or any(
            entry["key"] not in payloads or digest(payloads[entry["key"]]) != entry["content_hash"]
            for entry in manifest_data["entries"])):
        raise GroupError("FROZEN_EVIDENCE_UNAVAILABLE")
