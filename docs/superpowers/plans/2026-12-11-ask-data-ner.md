# `ask_data` entity-based tool Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:executing-plans (inline). Steps use checkbox syntax.

**Goal:** Let the chat LLM answer questions the fixed analytics tools cannot, by extracting entities into a closed schema that code grounds and runs as parameterised queries; `run_sql` becomes opt-in.

**Architecture:** New `semantic.py` (validate → resolve entities against DB values → build query from enum→fragment maps → run). `tools.py` registers `ask_data` and gains JSON-Schema `array` support. `session.py` defaults `run_sql` off.

**Tech Stack:** Python 3.12, DuckDB, difflib, pytest.

**Spec:** `docs/superpowers/specs/2026-12-11-ask-data-ner-design.md`

## Global Constraints
- Model text is never concatenated into SQL: values are bound parameters; identifiers come from fixed maps.
- Messages in `messages_en.py` and `messages_pt.py` with identical key sets; English has no accents; existing pt-BR strings stay unchanged.
- CI order: `uv run ruff format .` → `uv run ruff check . --fix` → `uv run pyrefly check` → `uv run pytest -x`; coverage ≥ 90%.
- Work on branch `feat/teller-config-env`; commit locally, do not push without asking.

## Review Focus
- Injection strings in `merchants`/`categories`/`accounts` are matched as data (no error, no effect).
- A name that matches nothing is reported in `unresolved` with suggestions, never dropped silently.
- A merchant matching several DB values uses all of them and lists them in `resolved`.
- Mixed currencies in the result are reported, not summed together.
- `run_sql` is absent by default for cloud and local providers; present only with `--sql`.

### Task 1: array arguments in `validate_arguments`
**Files:** Modify `src/llmopenfinance/tools.py` (`_coerce`); Test `tests/test_tools.py`
**Produces:** schema `{"type": "array", "items": {"type": "string"}, "maxItems": N}` accepted; a bare string is wrapped into a one-item list; items are validated as strings; more than `maxItems` is an error (`tool.error.out_of_range` with bound `maxItems`).
- [ ] Test `test_validate_arguments_arrays`: list kept, bare `"x"` → `["x"]`, non-string item → ValueError, too many items → ValueError.
- [ ] Implement in `_coerce`; run test.

### Task 2: `semantic.py`
**Files:** Create `src/llmopenfinance/semantic.py`; Test `tests/test_semantic.py`
**Produces:**
- constants `METRICS`, `MEASURES`, `GROUPS`, `ORDERS`, `MAX_ENTITIES`.
- `resolve_entities(con, slot, values) -> Resolution` (`slot` in merchants|categories|accounts; `Resolution(matched: list[str], unresolved: list[dict])`, unresolved item `{"requested": str, "suggestions": list[str]}`). Source columns: `merchant`, `category` (local) and `category_pluggy`, `account_name` of `v_transactions`. Match order: exact (accent/case-folded) → substring → `difflib` ratio ≥ 0.75; at most 5 suggestions.
- `ask_data(con, args, *, today=None) -> dict` returning `{interpreted, resolved, unresolved, groups, total, row_count, truncated, currencies}`; if `unresolved` is non-empty for a slot with no match, no query runs for that slot's filter and `groups` is `[]` (answering would be wrong).
- Metric → SQL: sum/count/average/max/min over `spend` (measure `spend`) or `abs(flow)` (measure `flow`); group_by → fixed expression (`month`, `year`, `weekday` via `dayname(date)`, `category`, `merchant`, `account_name`, `account_type`, `kind`); `order` → fixed fragment; `limit` capped at `TOOL_ROW_LIMIT`.
- [ ] Tests (fixture DB from `tests/conftest.py`): each metric × group_by returns the hand-computed value; entity exact/accent/substring/fuzzy/ambiguous/unresolved; injection payloads (`'; DROP TABLE transactions; --`, `%`, `_`, `\`) as every slot leave tables intact and yield `unresolved`; row cap/`truncated`; mixed currencies listed in `currencies` and not summed (`total` is `None` then).
- [ ] Implement; run tests.

### Task 3: tool wiring, prompts, `run_sql` default
**Files:** Modify `tools.py` (`_ask_data`, spec in `build_base_tools`), `messages_en.py`, `messages_pt.py`, `session.py:267`, CLI help keys (`cli.chat.sql`, `cli.server.sql`, `cli.ask.sql`); Tests `test_tools.py`, `test_session.py`, `test_cli.py`, `test_agent.py`
**Produces:** tool `ask_data` with properties `metric`, `measure`, `group_by`, `kind`, `account_type`, `months`, `date_from`, `date_to`, `min_amount`, `max_amount`, `merchants`, `categories`, `accounts`, `order`, `limit` (descriptions via `t("tool.ask_data.*")`); system-prompt rule 2 says to try the dedicated tools first, then `ask_data`, and mentions `run_sql` only when enabled is unnecessary → remove that sentence; `sql = bool(options.enable_sql)`; help texts say "default: off".
- [ ] Update the existing session tests (`remote` default now has no `run_sql`); keep explicit `--sql` tests.
- [ ] Add: registry lists `ask_data` with and without SQL; en/pt key parity test already covers new keys; pt-BR strings for the new tool written in Portuguese.
- [ ] Run the full suite.

### Task 4: docs and commit
**Files:** `docs/architecture.md`, `docs/usage.md`, `README.md`, `README.pt-BR.md`, `llms.txt`, `llms-full.txt`, `AGENTS.md` (if it lists tools)
- [ ] Describe `ask_data`, its closed schema, the `--sql` opt-in; run CI-order checks; commit locally.
