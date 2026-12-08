from __future__ import annotations

import json
import operator

from .context import Signal, StrategyMeta
from .factors import FactorError, matches


COMPARE = {"gt": operator.gt, "gte": operator.ge, "lt": operator.lt, "lte": operator.le, "eq": operator.eq}


def load_dsl_strategy(source):
    document = json.loads(source)
    if not isinstance(document, dict) or set(document) != {"dsl_version", "meta", "entry", "exit"}:
        raise FactorError("Expected a strategy DSL document with dsl_version, meta, entry and exit.")
    if type(document["dsl_version"]) is not int or document["dsl_version"] != 1:
        raise FactorError("Unsupported strategy DSL version.")
    meta = StrategyMeta(**document["meta"])
    if not isinstance(meta.factor_dependencies, dict) or not meta.factor_dependencies:
        raise FactorError("DSL strategy meta must declare pinned factor_dependencies.")
    references = set()

    def operand(value):
        if matches(value, "number") or type(value) is bool:
            return lambda ctx: value
        if isinstance(value, dict) and set(value) == {"parameter"} and isinstance(value["parameter"], str):
            name = value["parameter"]
            if name in meta.parameters and (matches(meta.parameters[name], "number") or type(meta.parameters[name]) is bool):
                return lambda ctx: ctx.parameters[name]
        if isinstance(value, dict) and set(value) == {"factor", "output"}:
            alias, output = value["factor"], value["output"]
            if isinstance(alias, str) and alias in meta.factor_dependencies and isinstance(output, str):
                references.add((alias, output))
                return lambda ctx: ctx.factor(alias, output)
        raise FactorError("DSL operands require a literal, declared parameter or declared factor output.")

    def rule(node, depth=0):
        if depth > 8 or not isinstance(node, dict) or len(node) != 1:
            raise FactorError("Invalid or oversized strategy DSL rule.")
        op, args = next(iter(node.items()))
        if op in {"all", "any"} and isinstance(args, list) and 1 <= len(args) <= 8:
            rules = [rule(child, depth + 1) for child in args]
            reducer = all if op == "all" else any
            return lambda ctx: reducer(test(ctx) for test in rules)
        if op in COMPARE and isinstance(args, list) and len(args) == 2:
            left, right = (operand(arg) for arg in args)

            def compare(ctx):
                a, b = left(ctx), right(ctx)
                return a is not None and b is not None and COMPARE[op](a, b)

            return compare
        raise FactorError(f"Unsupported strategy DSL rule {op!r}.")

    enter, exit_ = rule(document["entry"]), rule(document["exit"])

    def generate_signal(ctx):
        if exit_(ctx):
            return Signal(action="SELL", direction="LONG", reason="DSL exit rule")
        if enter(ctx):
            return Signal(action="BUY", direction="LONG", reason="DSL entry rule")
        return Signal()

    return {"meta": meta, "generate_signal": generate_signal, "factor_outputs": sorted(references), "source_language": "factor_dsl"}
