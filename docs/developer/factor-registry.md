# Factor API and integration

Mount `quantagent.api.routers.factors.router` with prefix `/api/factors`. Export `Factor`, `FactorVersion`, `FactorComputation` from `quantagent.models.factor` in the central model module. Migration 10 creates their tables and adds `owner_group_id` to factor identities and formal strategies.

| Method and path | Result |
| --- | --- |
| GET `/api/factors` | `{items:[{id,name,description,created_at,owner_group_id}]}` |
| POST `/api/factors` | Create `{name,description?}` |
| GET `/api/factors/contract` | Python/DSL declaration and examples |
| GET `/api/factors/{factor_id}` | Factor with `versions` |
| POST `/api/factors/{factor_id}/versions` | Validate and register a draft version |
| GET `/api/factors/{factor_id}/versions/{version}` | Exact version |
| POST `/api/factors/{factor_id}/versions/{version}/publish` | Publish a validated version |
| GET `/api/factors/{factor_id}/computations?version=...` | Latest calculation records, without series |
| GET `/api/factors/computations/{computation_id}` | Completed or failed record, including result rows |

A draft accepts `{version,language,source_code?,expression?,parameters?,inputs?,outputs?,dependencies?}`. `language` is `python` or `dsl`. A response adds `factor_id`, `status` (`DRAFT`, `REJECTED`, `PUBLISHED`), `source_hash`, `validation_errors`, and `created_at`. Parameters map names to `{type,default,min?,max?}`. Inputs are OHLCV field names, outputs map names to `number` or `boolean`, and dependencies map aliases to `{factor_id,version,parameters?}`. Strategy version responses expose `factor_dependencies`; backtest `metrics.provenance` carries the dataset hash, resolved factors, parameters and runner identity.

Workspace researchers use `await register_research_factor_draft(group_id, *, payload, name=None, description='', factor_id=None)` from `quantagent.services.factor_registry`. Supply a name to create a group-owned identity or a `factor_id` to append an immutable version to an identity owned by the same group. The function returns `{factor, version}`. Runner validation stores the version as `DRAFT` or `REJECTED` with `validation_errors`. The operator API publishes a validated version. WorkTools obtains the group ID from the authenticated task and enforces researcher permissions.

`await compute_factor(factor_id, version, ohlcv, parameters=None, *, scope=None, evidence_key=None)` takes authorized, chronological, closed OHLCV rows `[{time,open,high,low,close,volume}]` and returns a persisted record `{id,factor_id,version,status,parameters,input_hash,evidence_key,runner_image,dependencies,output,errors,created_at}`. `output` is `[{time,values:{...}}]`, with warmup represented by `null`. Use `await get_factor_computation(id, scope=...)` for status and result reads. Pass a stable group/task authorization scope and the evidence key. HTTP exposes operator inspection only. Frozen input submission belongs to WorkTools.

## Strategy drafts and frozen backtests

Use `await register_research_strategy_draft(group_id, source_code, *, allowed_factor_versions)` from `quantagent.services.strategy_engine` to register a formal Python or JSON DSL version. Resolve the allowlist from trusted workspace authorization. It is a collection of `(factor_id, version)` pairs. Use an empty collection for factor-free Python strategies. Every direct and transitive pin must be present and published. The function returns `(strategy, version, errors)`. The strategy is group-owned, detached from bots, inactive, and hidden from the general strategy API. It is `DRAFT` when validation passes and `REJECTED` when validation fails. The exact version independently records `validation_status` and resolved factor provenance.

Use `await get_research_strategy_draft(group_id, strategy_id, version_id)` to authorize an exact version read. It returns `(strategy, version)` or raises `FactorNotFound`. Use `run_frozen_strategy_backtest(version, ohlcv, risk_config, evidence_key=..., paper_group=True)` after checking the version and evidence scope. The returned `execution_status` describes the runner outcome. Group-owned drafts cannot be activated.

Operators can list the group's formal drafts with `GET /api/strategies/group-drafts?group_id=<uuid>`. Each row includes `owner_group_id` and `latest_version`. Use `include_source=true` to inspect the registered source. Call `POST /api/strategies/group-drafts/{strategy_id}/versions/{version_id}/promote` with `{"account_id":"<uuid>"}` to copy a validated exact version to the group's configured paper account while the group's execution mode is `paper`. The response contains the bot-owned strategy under `data`, with `bot_id`, `current_version_id`, and `latest_version`. The promotion saves the original group, strategy, version and account IDs under `latest_version.strategy_json.promotion`. Retrying the same promotion returns the existing copy. The copy starts inactive and requires its own platform backtest.

The operator can activate a bot-attached exact version with `POST /api/strategies/{strategy_id}/versions/{version_id}/activate` and `{backtest_id}`. Select a passing, compatible backtest recorded under the frozen OHLCV contract. The runner serves Python and factor DSL strategies through the same execution path.

```json
{
  "dsl_version": 1,
  "meta": {
    "name": "Threshold strategy",
    "symbols": ["BTC_USDT"],
    "warmup_bars": 3,
    "factor_dependencies": {"price": {"factor_id": "<factor UUID>", "version": "1"}},
    "parameters": {"threshold": 105}
  },
  "entry": {"lt": [{"factor": "price", "output": "value"}, {"parameter": "threshold"}]},
  "exit": {"gte": [{"factor": "price", "output": "value"}, {"parameter": "threshold"}]}
}
```

Python strategies use `StrategyMeta(factor_dependencies={...})` and `ctx.factor("price", "value")`. In either language, a `null` output represents warmup or an undefined value such as division by zero. Factor Python receives an immutable prefix in `ctx.history`, the last visible bar in `ctx.current`, the effective `ctx.parameters`, and dependency outputs via `ctx.factor(alias, output)`.
