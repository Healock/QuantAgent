from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from uuid import UUID

from tortoise.exceptions import IntegrityError
from tortoise.transactions import in_transaction

from quantagent.models.agent_group import AgentGroup

from quantagent.models.factor import Factor, FactorComputation, FactorVersion
from quantagent.services.python_strategy_runtime import run_strategy_subprocess
from quantagent_strategy.factors import MAX_BARS, OHLCV, OUTPUT_TYPES, PARAM_TYPES, FactorError, effective_parameters, matches


class FactorNotFound(FactorError):
    pass


class FactorConflict(FactorError):
    pass


def canonical_hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def _name(value):
    return isinstance(value, str) and re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,59}", value)


def _version(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,39}", value):
        raise FactorError("Invalid factor version label.")
    return value


def _uuid(value):
    try:
        return UUID(str(value))
    except (ValueError, TypeError) as exc:
        raise FactorNotFound("Invalid factor identifier.") from exc


def _refs(value):
    if not isinstance(value, dict) or len(value) > 8:
        raise FactorError("Dependencies must map at most eight aliases to pinned references.")
    result = {}
    for alias, reference in value.items():
        if (not _name(alias) or not isinstance(reference, dict) or not {"factor_id", "version"} <= set(reference)
                or set(reference) - {"factor_id", "version", "parameters"}):
            raise FactorError("Each dependency requires an alias, factor_id and exact version.")
        params = reference.get("parameters", {})
        if not isinstance(params, dict):
            raise FactorError("Dependency parameters must be an object.")
        result[alias] = {"factor_id": str(_uuid(reference["factor_id"])), "version": _version(reference["version"]),
                         **({"parameters": params} if params else {})}
    return result


def _definition(payload):
    allowed = {"version", "language", "source_code", "expression", "parameters", "inputs", "outputs", "dependencies"}
    if not isinstance(payload, dict) or set(payload) - allowed:
        raise FactorError("Unknown factor definition fields.")
    language = payload.get("language")
    if language not in ("python", "dsl"):
        raise FactorError("Factor language must be python or dsl.")
    source_code, expression = payload.get("source_code"), payload.get("expression")
    if language == "python" and (not isinstance(source_code, str) or not 0 < len(source_code) <= 32_000 or expression is not None):
        raise FactorError("Python factors require source_code of up to 32,000 characters.")
    if language == "dsl" and (not isinstance(expression, dict) or source_code is not None):
        raise FactorError("DSL factors require an expression object.")
    inputs = payload.get("inputs", list(OHLCV))
    if (not isinstance(inputs, list) or len(inputs) > len(OHLCV)
            or any(field not in OHLCV for field in inputs) or len(set(inputs)) != len(inputs)):
        raise FactorError("Factor inputs must be distinct OHLCV field names.")
    outputs = payload.get("outputs", {"value": "number"})
    if (not isinstance(outputs, dict) or not 1 <= len(outputs) <= 8
            or any(not _name(name) or kind not in ("number", "boolean") for name, kind in outputs.items())):
        raise FactorError("Declare one to eight named numeric or boolean outputs.")
    parameters = payload.get("parameters", {})
    if not isinstance(parameters, dict) or len(parameters) > 16:
        raise FactorError("Factor parameters must be an object with at most 16 fields.")
    for name, spec in parameters.items():
        if (not _name(name) or not isinstance(spec, dict) or not {"type", "default"} <= set(spec)
                or set(spec) - {"type", "default", "min", "max"} or spec["type"] not in tuple(PARAM_TYPES)):
            raise FactorError("Expected a typed parameter with a default and optional bounds.")
        for bound in ("min", "max"):
            if bound in spec and (spec["type"] == "boolean" or not matches(spec[bound], spec["type"])):
                raise FactorError(f"Invalid bounds for parameter {name}.")
    effective_parameters(parameters, {})
    definition = {"language": language, "source_code": source_code, "expression": expression,
                  "inputs": inputs, "outputs": outputs, "parameters": parameters,
                  "dependencies": _refs(payload.get("dependencies", {}))}
    try:
        encoded = json.dumps(definition, allow_nan=False)
    except (ValueError, TypeError, RecursionError) as exc:
        raise FactorError("Factor definition must contain finite JSON values.") from exc
    if len(encoded) > 80_000:
        raise FactorError("Factor definition exceeds the size limit.")
    return definition


def serialize_factor(row):
    return {"id": str(row.id), "name": row.name, "description": row.description, "created_at": row.created_at.isoformat(),
            "owner_group_id": str(row.owner_group_id) if row.owner_group_id else None}


def serialize_factor_version(row):
    return {"id": str(row.id), "factor_id": str(row.factor_id), "version": row.version, **row.definition,
            "source_hash": row.source_hash, "status": row.status, "validation_errors": row.validation_errors,
            "created_at": row.created_at.isoformat()}


def _validate_factor_identity(name, description):
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 120 or not isinstance(description, str) or len(description) > 4000:
        raise FactorError("Invalid factor name or description.")
    return name.strip()


async def create_factor(name, description=""):
    name = _validate_factor_identity(name, description)
    try:
        return serialize_factor(await Factor.create(name=name, description=description))
    except IntegrityError as exc:
        raise FactorConflict("Factor name already exists.") from exc


async def list_factors(*, published_only=False):
    query = Factor.all()
    if published_only:
        query = query.filter(versions__status="PUBLISHED").distinct()
    return [serialize_factor(row) for row in await query.order_by("name").limit(500)]


async def get_factor(factor_id, *, published_only=False):
    factor = await Factor.get_or_none(id=_uuid(factor_id))
    if factor is None:
        raise FactorNotFound("Factor not found.")
    query = FactorVersion.filter(factor_id=factor.id)
    if published_only:
        query = query.filter(status="PUBLISHED")
    rows = await query.order_by("-created_at").limit(100)
    return {**serialize_factor(factor), "versions": [serialize_factor_version(row) for row in rows]}


async def _get_version(factor_id, version, *, published_only=True):
    query = FactorVersion.filter(factor_id=_uuid(factor_id), version=_version(version))
    if published_only:
        query = query.filter(status="PUBLISHED")
    row = await query.first()
    if row is None:
        raise FactorNotFound("Factor version not found.")
    return row


async def get_factor_version(factor_id, version, published_only=True):
    return serialize_factor_version(await _get_version(factor_id, version, published_only=published_only))


def _allowed_factor_pins(versions):
    if not isinstance(versions, (list, tuple, set, frozenset)):
        raise FactorError("Supply an explicit collection of allowed (factor_id, version) pairs.")
    pins = set()
    for pin in versions:
        if not isinstance(pin, (list, tuple)) or len(pin) != 2:
            raise FactorError("Each allowed factor pin requires a factor ID and exact version.")
        pins.add((str(_uuid(pin[0])), _version(pin[1])))
    return pins


async def resolve_factor_specs(references, *, allowed_factor_versions=None):
    allowed = None if allowed_factor_versions is None else _allowed_factor_pins(allowed_factor_versions)
    if references == {}:
        return {}
    count = 0

    async def pin(reference, depth):
        nonlocal count
        count += 1
        if depth > 6 or count > 32:
            raise FactorError("Factor dependency graph exceeds the supported size.")
        pin_key = (str(_uuid(reference["factor_id"])), _version(reference["version"]))
        if allowed is not None and pin_key not in allowed:
            raise FactorError(f"Factor {pin_key[0]} version {pin_key[1]} is outside the authorized factor scope.")
        row = await _get_version(*pin_key)
        definition = row.definition
        return {"factor_id": str(row.factor_id), "version": row.version, "source_hash": row.source_hash,
                "definition": definition, "parameters": effective_parameters(definition["parameters"], reference.get("parameters", {})),
                "dependencies": {alias: await pin(child, depth + 1) for alias, child in definition["dependencies"].items()}}

    return {alias: await pin(ref, 1) for alias, ref in _refs(references).items()}


def factor_provenance(specs):
    return {alias: {"factor_id": pin["factor_id"], "version": pin["version"], "source_hash": pin["source_hash"],
                    "parameters": pin["parameters"], "dependencies": factor_provenance(pin["dependencies"])}
            for alias, pin in specs.items()}


async def create_factor_version(factor_id, payload):
    factor = await Factor.get_or_none(id=_uuid(factor_id))
    if factor is None:
        raise FactorNotFound("Factor not found.")
    return await _create_factor_version(factor, payload)


async def _create_factor_version(factor, payload):
    definition = _definition(payload)
    version = _version(payload.get("version"))
    if await FactorVersion.filter(factor_id=factor.id, version=version).exists():
        raise FactorConflict("Factor versions are immutable. Use a new version label.")
    errors = await _validate_factor_program(definition)
    return await _store_factor_version(factor.id, version, definition, errors)


async def _validate_factor_program(definition):
    deps = await resolve_factor_specs(definition["dependencies"])
    sample = [{"time": str(i), **dict.fromkeys(OHLCV, float(100 + i % 20))} for i in range(514)]
    result = await run_strategy_subprocess({"mode": "factor", "candles": sample, "factor_specs": {"self": {
        "definition": definition, "parameters": effective_parameters(definition["parameters"], {}), "dependencies": deps,
    }}})
    return result.get("validation_errors") or ([] if result.get("status") == "COMPLETED" else ["Factor runner did not complete validation."])


async def _store_factor_version(factor_id, version, definition, errors):
    try:
        row = await FactorVersion.create(factor_id=factor_id, version=version, language=definition["language"], definition=definition,
                                         source_hash=canonical_hash(definition), status="REJECTED" if errors else "DRAFT",
                                         validation_errors=errors)
    except IntegrityError as exc:
        raise FactorConflict("Factor version already exists.") from exc
    return serialize_factor_version(row)


async def require_research_group(group_id):
    group_id = _uuid(group_id)
    if not await AgentGroup.filter(id=group_id).exists():
        raise FactorNotFound("Research group not found.")
    return group_id


async def register_research_factor_draft(group_id, *, payload, name=None, description="", factor_id=None):
    """Validate and persist an unpublished version for the caller's authorized group."""
    group_id = await require_research_group(group_id)
    if factor_id is not None:
        if name is not None or description != "":
            raise FactorError("Supply either a new factor name or an existing factor ID.")
        factor = await Factor.get_or_none(id=_uuid(factor_id), owner_group_id=group_id)
        if factor is None:
            raise FactorNotFound("Factor not found in the research group.")
        version = await _create_factor_version(factor, payload)
    else:
        name = _validate_factor_identity(name, description)
        definition = _definition(payload)
        version_label = _version(payload.get("version"))
        errors = await _validate_factor_program(definition)
        async with in_transaction():
            try:
                factor = await Factor.create(name=name, description=description, owner_group_id=group_id)
            except IntegrityError as exc:
                raise FactorConflict("Factor name already exists.") from exc
            version = await _store_factor_version(factor.id, version_label, definition, errors)
    return {"factor": serialize_factor(factor), "version": version}


async def publish_factor_version(factor_id, version):
    row = await _get_version(factor_id, version, published_only=False)
    if row.status == "PUBLISHED":
        return serialize_factor_version(row)
    if row.status != "DRAFT":
        raise FactorConflict("Only a validated draft can be published.")
    await FactorVersion.filter(id=row.id, status="DRAFT").update(status="PUBLISHED")
    row.status = "PUBLISHED"
    return serialize_factor_version(row)


def _time(value):
    try:
        if type(value) is int:
            timestamp = datetime.fromtimestamp(value / 1000, tz=timezone.utc)
        else:
            timestamp = value if isinstance(value, datetime) else datetime.fromisoformat(value)
        return timestamp.replace(tzinfo=timestamp.tzinfo or timezone.utc).astimezone(timezone.utc)
    except (TypeError, ValueError, OverflowError, OSError) as exc:
        raise FactorError("OHLCV time must be an ISO timestamp or epoch milliseconds.") from exc


def normalize_ohlcv(ohlcv):
    if not isinstance(ohlcv, (list, tuple)) or not 1 <= len(ohlcv) <= MAX_BARS:
        raise FactorError(f"Expected 1 to {MAX_BARS:,} authorized OHLCV rows.")
    normalized = []
    previous = None
    for row in ohlcv:
        if not isinstance(row, dict) or not {"time", *OHLCV} <= set(row):
            raise FactorError("Each OHLCV row requires time, open, high, low, close and volume.")
        timestamp = _time(row["time"])
        if previous is not None and timestamp <= previous:
            raise FactorError("OHLCV timestamps must be unique and strictly increasing.")
        try:
            if any(type(row[field]) is bool for field in OHLCV):
                raise ValueError("boolean price")
            values = {field: float(row[field]) for field in OHLCV}
        except (TypeError, ValueError, OverflowError) as exc:
            raise FactorError("OHLCV values must be numeric.") from exc
        if not all(matches(value, "number") for value in values.values()):
            raise FactorError("OHLCV values must be finite.")
        normalized.append({"time": timestamp.isoformat(), **values})
        previous = timestamp
    return normalized


def _serialize_computation(row, version, *, include_output=True):
    result = {"id": str(row.id), "factor_id": str(version.factor_id), "version": version.version,
              "status": row.status, "parameters": row.parameters, "input_hash": row.input_hash,
              "evidence_key": row.evidence_key, "runner_image": row.runner_image, "dependencies": row.dependencies,
              "errors": row.errors, "created_at": row.created_at.isoformat()}
    if include_output:
        result["output"] = row.output
    return result


async def compute_factor(factor_id, version, ohlcv, parameters=None, *, scope=None, evidence_key=None):
    if any(value is not None and (not isinstance(value, str) or not 1 <= len(value) <= 200) for value in (scope, evidence_key)):
        raise FactorError("Invalid calculation scope or evidence key.")
    if scope is not None and evidence_key is None:
        raise FactorError("Scoped calculations require an authorized evidence key.")
    candles = normalize_ohlcv(ohlcv)
    version_row = await _get_version(factor_id, version)
    specs = await resolve_factor_specs({"self": {"factor_id": factor_id, "version": version,
                                                  "parameters": {} if parameters is None else parameters}})
    pin = factor_provenance(specs)["self"]
    result = await run_strategy_subprocess({"mode": "factor", "candles": candles, "factor_specs": specs})
    completed = result.get("status") == "COMPLETED"
    row = await FactorComputation.create(
        factor_version_id=version_row.id, scope=scope, evidence_key=evidence_key, input_hash=canonical_hash(candles),
        input_ohlcv=candles, parameters=pin["parameters"], dependencies=pin["dependencies"],
        status="COMPLETED" if completed else "ERROR",
        runner_image=result.get("runner_image"), output=[{"time": item["time"], "values": item["values"]["self"]}
                                                         for item in result.get("output", [])] if completed else [],
        errors=result.get("validation_errors") or ([] if completed else ["Factor runner did not complete."]),
    )
    return _serialize_computation(row, version_row)


async def get_factor_computation(computation_id, *, scope=None, operator=False):
    query = FactorComputation.filter(id=_uuid(computation_id))
    if not operator:
        query = query.filter(scope=scope)
    row = await query.select_related("factor_version").first()
    if row is None:
        raise FactorNotFound("Factor computation not found.")
    return _serialize_computation(row, row.factor_version)


async def list_factor_computations(factor_id, version=None):
    query = FactorComputation.filter(factor_version__factor_id=_uuid(factor_id))
    if version is not None:
        query = query.filter(factor_version__version=_version(version))
    rows = await query.order_by("-created_at").limit(50).prefetch_related("factor_version")
    return [_serialize_computation(row, row.factor_version, include_output=False) for row in rows]


def factor_contract():
    return {"languages": ["python", "dsl"], "dsl_version": 1, "inputs": list(OHLCV), "max_bars": MAX_BARS,
            "parameter_types": sorted(PARAM_TYPES), "output_types": sorted(OUTPUT_TYPES),
            "python": {"example": 'from quantagent_strategy import FactorMeta\n\nFACTOR = FactorMeta(inputs=["close"], outputs={"value": "number"})\n\ndef compute(ctx):\n    return {"value": ctx.current["close"]}\n'},
            "dsl": {"example": {"version": 1, "outputs": {"value": {"op": "field", "name": "close"}}}}}
