# QuantAgent Complete Rename Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace every active-project legacy identifier with the QuantAgent naming contract while preserving application behavior.

**Architecture:** Perform a case-aware namespace migration across Python, TypeScript, CSS, Docker, environment configuration, documentation, and assets. A repository-wide regression test rejects legacy markers, while the existing backend and frontend suites prove that behavior remains unchanged.

**Tech Stack:** Python 3.11, pytest, FastAPI, Tortoise ORM, React 18, TypeScript, Vitest, Vite, VitePress, Docker Compose

---

### Task 1: Add the rename regression guard

- [ ] Add `quantagent/test/test_brand_residue.py`.
- [ ] Run it before the rename and verify that it fails on current paths and contents.

### Task 2: Rename Python packages and runtime contracts

- [ ] Rename `quantagent/` to `quantagent/`.
- [ ] Rename `quantagent_strategy/` to `quantagent_strategy/`.
- [ ] Replace package imports, generated SDK examples, logger namespaces, subprocess module commands, setuptools metadata, Aerich configuration, and pytest paths.
- [ ] Reinstall with `.\.venv\Scripts\python.exe -m pip install -e ".[test]"`.
- [ ] Smoke-test imports for `quantagent`, `quantagent_strategy`, and `quantagent.api.core`.

### Task 3: Rename infrastructure and configuration identifiers

- [ ] Rename project environment variables to `QUANTAGENT_*`.
- [ ] Rename the administrator header to `X-QuantAgent-Admin-Token`.
- [ ] Rename global configuration storage to `data/quantagent.json`.
- [ ] Rename Compose, image, container, network, database, host-root, and Bot-container defaults.
- [ ] Validate with `docker compose config` or a static YAML parse when Docker is unavailable.

### Task 4: Rename frontend state, styles, labels, and tests

- [ ] Update visible product labels and translations.
- [ ] Move browser persistence to the `quantagent.` namespace.
- [ ] Rename the theme preset identifier to `quantagent`.
- [ ] Rename project CSS and runtime abbreviations to `qa-` and `qa_`.
- [ ] Run `npm.cmd run test` and `npm.cmd run build` in `frontend/`.

### Task 5: Rename documentation and non-runtime assets

- [ ] Rename documentation text and paths.
- [ ] Remove stale bitmap report diagrams that still contain the legacy brand; the archive branch preserves them.
- [ ] Install dependencies and run `npm.cmd run build` in `docs/`.

### Task 6: Prove behavioral equivalence and zero residue

- [ ] Run the full backend suite.
- [ ] Run the residue guard independently.
- [ ] Run `git diff --check`.
- [ ] Review every changed path for naming-only changes.
- [ ] Commit as `refactor: rename project to QuantAgent`.
- [ ] Push `codex/rename-to-quantagent`.
