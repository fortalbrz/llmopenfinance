# `ask_data`: entity-based questions without LLM-written SQL — design

## Intent
When none of the fixed analytics tools (`spending_by_category`, `query_transactions`, `cashflow`, ...) fits a user
question, the model extracts the entities from the question (merchant, category, account, period, amount,
metric, grouping) into a closed JSON schema. Code grounds each entity against real values in the local DB and
runs a parameterised query built from whitelists. The LLM never writes, sees or edits SQL.

## Goals / non-goals / anti-goals
- Goals: answer "how much did I spend at X per month", "average Uber ride this year", "biggest expense by weekday",
  "compare groceries vs restaurants" and similar slices the fixed tools cannot.
- Non-goals: free-form joins, bills/investments/loans slicing (their fixed tools stay), writes of any kind.
- Anti-goal: any path where model text is concatenated into SQL, or where a wrong entity silently returns a plausible
  but wrong number (unresolved entities are reported, never dropped).

## Decisions (yours)
- `ask_data` is a new tool called by the chat LLM (no extra LLM call, no separate pre-pass).
- `run_sql` stays but becomes opt-in: **off by default for every provider** (today: on for remote ones);
  `--sql` turns it on, `--no-sql` is the default.

## Approaches considered
1. New tool `ask_data` with an entity schema (chosen). 2. Separate extraction pre-pass (extra LLM call per fallback;
   rejected for cost and latency). Removing `run_sql` entirely was offered and not chosen.

## Design (my calls)
- New module `semantic.py`; handler registered in `tools.py`.
- Closed schema, all enums/columns fixed in code:
  `metric` sum | count | average | max | min; `measure` spend | flow (income/outflow);
  `group_by` none | month | year | weekday | category | merchant | account | account_type | kind;
  `kind` (existing `KINDS`); `account_type`; `period` as `months` or `date_from`/`date_to`;
  `min_amount`/`max_amount`; `order` value_desc | value_asc | label; `limit` (capped at `TOOL_ROW_LIMIT`).
- Entity slots (free text from the user's words): `merchants[]`, `categories[]`, `accounts[]`.
  Resolution against the DB (accent/case-insensitive): exact value, then substring, then fuzzy (`difflib`).
  Resolved values are bound as parameters. A slot with no match returns `unresolved` plus the closest real values so
  the model can retry or ask the user. Several matches for one slot are returned as `resolved` (all used) so the answer
  states what was matched.
- Identifiers (columns, aggregates, group expressions) come only from an enum→SQL-fragment map; unknown enum values
  are a validation error (`tool.error.invalid_arguments`), like every other tool.
- Result: `{interpreted, resolved, unresolved, groups: [{label, value, transactions}], total, row_count, truncated}`;
  `interpreted` echoes the final filters so the answer can state its assumptions.
- Prompt (en + pt-BR): the model is told to try the dedicated tools first and use `ask_data` only when they do not fit.
- Currency stays per the home currency; no cross-currency summing (a mixed-currency result is reported, not summed).
- Read-only connection as today; `semantic.py` uses the same `_records` helper and `v_transactions` view.

## Tests (TDD)
Enum validation; each metric × group_by on a fixture DB; entity resolution (exact, accent, substring, fuzzy,
ambiguous, unresolved); injection strings in every slot are bound as data (`'; DROP TABLE x; --`); row cap;
`run_sql` absent by default and present with `--sql`; golden prompt strings for en and pt-BR; coverage gate stays ≥ 90%.

## Docs
`docs/architecture.md`, `docs/usage.md`, `README.md`/`README.pt-BR.md` (tool list, `--sql` default change),
`llms.txt`, `llms-full.txt`, `AGENTS.md` if it lists tools.

## Left to the builder
Exact fuzzy threshold (start at difflib ratio 0.75), weekday labels per language, naming of the message keys.
