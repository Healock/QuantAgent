from __future__ import annotations

import ast
import math
import operator
from dataclasses import dataclass, field
from functools import lru_cache
from types import MappingProxyType
from typing import Any


OHLCV = ("open", "high", "low", "close", "volume")
MAX_WINDOW = 512
MAX_BARS = 10_000
BINARY = {
    "add": operator.add, "sub": operator.sub, "mul": operator.mul, "div": operator.truediv,
    "gt": operator.gt, "gte": operator.ge, "lt": operator.lt, "lte": operator.le, "eq": operator.eq,
}
ROLLING = {"rolling_mean": lambda v: sum(v) / len(v), "rolling_sum": sum, "rolling_min": min, "rolling_max": max}
INDICATORS = {"sma", "ema", "rsi"}
PARAM_TYPES = {"number", "integer", "boolean"}
OUTPUT_TYPES = {"number", "boolean"}


class FactorError(ValueError):
    pass


@dataclass(frozen=True)
class FactorMeta:
    inputs: list[str]
    outputs: dict[str, str]
    parameters: dict[str, Any] = field(default_factory=dict)
    dependencies: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class FactorContext:
    history: tuple
    parameters: Any
    dependencies: Any

    @property
    def current(self):
        return self.history[-1]

    def factor(self, alias, output):
        return self.dependencies[alias][output]


def matches(value, kind):
    if kind == "boolean":
        return type(value) is bool
    if kind == "integer":
        return type(value) is int and abs(value) <= 2**53
    return type(value) in (int, float) and abs(value) <= 1e100 and math.isfinite(value)


def effective_parameters(schema, overrides):
    if not isinstance(overrides, dict) or set(overrides) - set(schema):
        raise FactorError("Unknown factor parameters or invalid parameter object.")
    values = {}
    for name, spec in schema.items():
        value = overrides.get(name, spec["default"])
        if not matches(value, spec["type"]):
            raise FactorError(f"Invalid type for parameter {name}.")
        if ("min" in spec and value < spec["min"]) or ("max" in spec and value > spec["max"]):
            raise FactorError(f"Parameter {name} is outside its bounds.")
        values[name] = value
    return values


def as_output(result, outputs):
    if not isinstance(result, dict) or set(result) != set(outputs):
        raise FactorError("Compute must return exactly the declared output fields.")
    for name, value in result.items():
        if value is not None and not matches(value, outputs[name]):
            raise FactorError(f"Invalid value for output {name}.")
    return result


def load_python(definition):
    source = definition["source_code"]
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            if not (isinstance(node, ast.ImportFrom) and node.level == 0 and node.module == "quantagent_strategy"
                    and all(item.name in {"FactorMeta", "FactorContext"} for item in node.names)):
                raise FactorError("Factor Python imports are limited to FactorMeta and FactorContext.")
        if isinstance(node, (ast.ClassDef, ast.Global, ast.Nonlocal)) or (
            isinstance(node, ast.Attribute) and node.attr.startswith("_")
        ) or (isinstance(node, ast.Name) and node.id.startswith("_")):
            raise FactorError("Factor Python uses an unsupported construct.")

    def factor_import(name, globals_=None, locals_=None, fromlist=(), level=0):
        if name == "quantagent_strategy" and not level and set(fromlist) <= {"FactorMeta", "FactorContext"}:
            return __import__(name, globals_, locals_, fromlist)
        raise ImportError("Unsupported factor import.")

    allowed = (abs, all, any, bool, dict, enumerate, float, int, len, list, max, min, range, round, sum, tuple, zip)
    code = compile(tree, "<quantagent_factor>", "exec")
    builtins = {**{fn.__name__: fn for fn in allowed}, "__import__": factor_import}

    def instantiate():
        namespace = {"__builtins__": dict(builtins), "FactorMeta": FactorMeta, "FactorContext": FactorContext}
        exec(code, namespace)
        meta = namespace.get("FACTOR")
        compute = namespace.get("compute")
        if not isinstance(meta, FactorMeta) or not callable(compute):
            raise FactorError("Python source must declare FACTOR = FactorMeta(...) and compute(ctx).")
        for name in ("inputs", "outputs", "parameters", "dependencies"):
            if getattr(meta, name) != definition[name]:
                raise FactorError(f"FACTOR.{name} must match the registry declaration.")
        return compute

    return lambda ctx: instantiate()(ctx)



def validate_dsl(definition, dependencies):
    document = definition.get("expression")
    if not isinstance(document, dict) or set(document) != {"version", "outputs"} or type(document["version"]) is not int or document["version"] != 1:
        raise FactorError("Expected a DSL v1 document with version and outputs.")
    outputs = document["outputs"]
    if not isinstance(outputs, dict) or set(outputs) != set(definition["outputs"]):
        raise FactorError("DSL output names must match the registry declaration.")
    nodes = 0

    def visit(node, depth=0):
        nonlocal nodes
        nodes += 1
        if nodes > 128 or depth > 16 or not isinstance(node, dict):
            raise FactorError("Invalid or oversized DSL expression tree.")
        op = node.get("op")
        if not isinstance(op, str):
            raise FactorError("Expected a DSL operator.")
        keys = set(node) - {"op"}
        if op == "literal" and keys == {"value"} and any(matches(node["value"], kind) for kind in OUTPUT_TYPES):
            return
        if op == "field" and keys == {"name"} and node["name"] in definition["inputs"]:
            return
        if op == "parameter" and keys == {"name"} and isinstance(node["name"], str) and node["name"] in definition["parameters"]:
            return
        if (op == "factor" and keys == {"alias", "output"} and isinstance(node["alias"], str)
                and isinstance(node["output"], str) and node["alias"] in dependencies
                and node["output"] in dependencies[node["alias"]].definition["outputs"]):
            return
        if op in BINARY and keys == {"left", "right"}:
            visit(node["left"], depth + 1)
            visit(node["right"], depth + 1)
            return
        if op == "lag" or op in ROLLING or op in INDICATORS:
            if keys == {"value", "window"}:
                window = node["window"]
                if isinstance(window, str):
                    spec = definition["parameters"].get(window, {})
                    if spec.get("type") != "integer" or not (1 <= spec.get("min", 0) <= spec.get("max", MAX_WINDOW + 1) <= MAX_WINDOW):
                        raise FactorError("Window parameters require integer min and max within 1..512.")
                elif type(window) is not int or not 1 <= window <= MAX_WINDOW:
                    raise FactorError("DSL windows must be within 1..512.")
                visit(node["value"], depth + 1)
                return
        raise FactorError(f"Invalid or undeclared DSL operator reference {op!r}.")

    for node in outputs.values():
        visit(node)


def _indicator(op, values):
    if op == "sma":
        return sum(values) / len(values)
    if op == "ema":
        # Bounded EMA seeded with the first sample of the declared window.
        result = values[0]
        alpha = 2 / (len(values) + 1)
        for value in values[1:]:
            result += alpha * (value - result)
        return result
    gains = sum(max(0, right - left) for left, right in zip(values, values[1:]))
    losses = sum(max(0, left - right) for left, right in zip(values, values[1:]))
    return 100 * gains / (gains + losses) if gains + losses else 50.0


class FactorEvaluator:
    def __init__(self, pin, rows):
        self.definition = pin["definition"]
        self.parameters = MappingProxyType(pin["parameters"])
        self.rows = tuple(MappingProxyType({name: row[name] for name in self.definition["inputs"]}) for row in rows)
        self.dependencies = {alias: FactorEvaluator(child, rows) for alias, child in pin["dependencies"].items()}
        self.python = load_python(self.definition) if self.definition["language"] == "python" else None
        if self.python is None:
            validate_dsl(self.definition, self.dependencies)
        self.at = lru_cache(maxsize=MAX_BARS)(self.at)
        self._expression = lru_cache(maxsize=MAX_WINDOW * 8)(self._expression)
        self.nodes = {}
        if self.python is None:
            def register(node):
                self.nodes[id(node)] = node
                for child in node.values():
                    if isinstance(child, dict):
                        register(child)
            for node in self.definition["expression"]["outputs"].values():
                register(node)

    def at(self, index):
        if self.python:
            deps = MappingProxyType({alias: MappingProxyType(child.at(index)) for alias, child in self.dependencies.items()})
            result = self.python(FactorContext(self.rows[:index + 1], self.parameters, deps))
        else:
            result = {name: self._expression(id(node), index) for name, node in self.definition["expression"]["outputs"].items()}
        return as_output(result, self.definition["outputs"])

    def _expression(self, node_id, index):
        node = self.nodes[node_id]
        op = node["op"]
        if op == "literal":
            return node["value"]
        if op == "field":
            return self.rows[index][node["name"]]
        if op == "parameter":
            return self.parameters[node["name"]]
        if op == "factor":
            return self.dependencies[node["alias"]].at(index)[node["output"]]
        if op in BINARY:
            left = self._expression(id(node["left"]), index)
            right = self._expression(id(node["right"]), index)
            if left is None or right is None or (op == "div" and right == 0):
                return None
            return BINARY[op](left, right)
        window = node["window"]
        window = self.parameters[window] if isinstance(window, str) else window
        child = id(node["value"])
        if op == "lag":
            return self._expression(child, index - window) if index >= window else None
        start = index - window + (0 if op == "rsi" else 1)
        if start < 0:
            return None
        values = [self._expression(child, i) for i in range(start, index + 1)]
        if any(value is None for value in values):
            return None
        return ROLLING[op](values) if op in ROLLING else _indicator(op, values)


def run_factor_job(payload):
    rows = payload["candles"]
    try:
        factors = {alias: FactorEvaluator(pin, rows) for alias, pin in payload["factor_specs"].items()}
        output = [{"time": row["time"], "values": {alias: factor.at(i) for alias, factor in factors.items()}}
                  for i, row in enumerate(rows)]
    except Exception as exc:
        return {"status": "ERROR", "validation_errors": [f"{type(exc).__name__}: {exc}"[:800]]}
    return {"status": "COMPLETED", "output": output}
