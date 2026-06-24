# QuantAgent Complete Rename Design

## Goal

Rename the active project to QuantAgent across source code, package namespaces, runtime identifiers, configuration, documentation, tests, and visual labels without changing trading, risk-control, market-data, strategy, or agent behavior.

The archived branch preserves the final legacy-branded source snapshot. The active branch intentionally provides no compatibility aliases for legacy names.

## Naming Contract

- Product display name: `QuantAgent`
- Python application package: `quantagent`
- Python strategy SDK package: `quantagent_strategy`
- Environment prefix: `QUANTAGENT_`
- Docker Compose project and resource prefix: `quantagent`
- Bot container prefix: `qa-bot-`
- Frontend persistence prefix: `quantagent.`
- Frontend CSS prefix: `qa-`
- Global configuration file: `data/quantagent.json`
- Administrator header: `X-QuantAgent-Admin-Token`

OpenClaw keeps its existing name and role. QuantAgent remains the execution, risk-control, persistence, and feedback platform.

## Scope

The rename covers Python packages and imports, strategy SDK contracts, environment variables, Docker resources, database defaults, frontend state and styles, documentation, tests, and repository paths.

## Non-Goals

- No trading logic, API route, database table, model field, risk gate, or business workflow redesign.
- No remote-server deployment or live database rename in this change.
- No compatibility support for legacy environment variables, imports, storage keys, Docker names, or configuration filenames.

## Verification

The archived baseline establishes 130 passing backend tests, 82 passing frontend tests, and a successful frontend production build.

The renamed branch must meet the same checks, build the documentation site, pass import smoke tests for both renamed Python packages, and pass a repository residue guard that rejects legacy brand and abbreviation markers in active text paths or contents.
