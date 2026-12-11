# AGENTS.md

Guidelines for any agent, human or AI, working on this codebase.

> **Operating model.** Treat sync and chat as a **non-stop process**. One failing Pluggy item, product, tool call
> or LLM request must **never** abort the run. Recoverable failures are **logged and returned as a sentinel or
> error result**, not raised.

The configs own the tool-enforced conventions, so do not restate them here:

- [`ruff.toml`](ruff.toml) owns style, naming, Google docstrings, lazy `%`-logging and the security rules.
- [`pyproject.toml`](pyproject.toml) owns pytest, the 90% coverage gate and pyrefly.

## 1. Principles

| Principle | Meaning here |
|---|---|
| Correct numbers | Every figure the assistant states must come from SQL (snapshot or tool), never from the model. Add a tool rather than trusting the model's arithmetic. |
| Resilience | Two tiers. Configuration errors (missing credentials, unknown provider) are raised early. Everything else is logged and handled with a sentinel. |
| Privacy | Keep raw transactions local. Send only aggregates and capped tool rows to remote LLMs. Never log credentials or API keys. |
| Safety | The LLM only ever gets the **read-only, sandboxed** DuckDB connection. Tools have no network or filesystem access. |
| Simplicity | Few files, plain dicts at API boundaries, no frameworks the task doesn't need. |

## 2. Package management

Use **`uv` only**: `uv add pkg`, `uv add --dev pkg`, `uv run tool`. Commit `uv.lock`. Never use bare `pip`.

## 3. Error handling

- **Fatal (raise):** contract or configuration violations detected before work starts.
- **Recoverable (log + sentinel):**
  - one item failing in `sync_item` produces an `ItemResult(ok=False)`;
  - an unavailable product becomes a warning;
  - a tool failure produces a `ToolResult(is_error=True)`;
  - an LLM failure produces an `AssistantError` plus a history rollback.
- One logger per module (`logging.getLogger(__name__)`). Call `logging.basicConfig` only in `__main__._configure`.

## 4. Concurrency

- Functions are pure where possible. Results are frozen dataclasses (`ItemResult`, `SyncReport`, `ToolCall`, `ToolResult`).
- `PluggyClient` is thread-safe: its API-key cache sits behind a lock.
- DuckDB allows **one read-write or many read-only** handles per file. Sync opens, writes and closes; chat then
  reopens read-only. Never hold both in one process.

## 5. External APIs (verified facts; re-verify before changing)

**Teller** (North America; https://teller.io/docs/api)

- Auth is HTTP Basic with the **access token as the username**; outside `sandbox` every request also needs the mTLS
  client certificate (`httpx.Client(cert=(cert, key))`). One token per enrollment; **there is no endpoint to list
  tokens or enrollments**, so `TellerTokenStore` (`teller_tokens.json`, owner-only) is the only record. Never log tokens.
- Transactions page backwards with `count` + `from_id`; `amount` is a signed string. The credit-card sign convention is
  an assumption verified only against documentation and mocks (see `docs/teller-setup.md`).
- Teller has no bills, investments, loans or category tree: those raise `UnsupportedProductError`, which the sync
  skips silently. `TellerClient` returns **Pluggy-shaped dicts** so the store and analytics never branch on the provider.
- 401/403 on one enrollment fails that item only (`ItemResult(ok=False)`); the sync continues.

**Pluggy**

- Use `/v2/transactions` (cursor). The legacy `/transactions` returns 410 for new apps.
- Card purchases are `type=DEBIT` with a positive `amount`.
- There is no list-items endpoint for MeuPluggy accounts.
- The API key lasts 2 h.

**LLM (pyllmrouter)**

- `pyllmrouter` (https://github.com/fortalbrz/pyllmrouter) is the **only** LLM service. Do not add provider SDKs, HTTP or
  SSE code to this project; fix or extend pyllmrouter instead.
- It is plain text chat: tools are called through the text protocol in `chat.py` (`<fn_call>` / `<fn_result>`), and
  `FinanceAssistant` owns the loop. Do not rename the tags to `<tool_call>`: Ollama's server-side parser for Qwen
  models intercepts it and fails with HTTP 500.
- An explicit provider is never probed or replaced; `auto` (or none) defers to pyllmrouter's detection.
- `create_llm` always passes `web_search=False` (privacy) and maps `auto` to `None` so `LLMROUTER_PROVIDER` is honoured.
  A failover router ignores `model`, so an explicit `--model` resolves one provider with `detect_provider()` first.
- Every failure is a `pyllmrouter.LLMError`. The system message is the first history entry, and pyllmrouter rolls back its
  own failed turns; `FinanceAssistant` rolls back the tool rounds on top.
- Send no `temperature` of your own beyond `LLM_TEMPERATURE`; pyllmrouter drops it where the backend rejects it.
- pyllmrouter cannot pass `think` or `num_ctx` to Ollama. Set `OLLAMA_CONTEXT_LENGTH` on the Ollama server when the
  prompt (system text, tool catalogue, snapshot and tool rows, several thousand tokens) does not fit its default context.

## 5b. Configuration

- Secrets in `.env`, everything else in `config.toml`; precedence option > environment > config > default
  (`settings.py`, documented in `docs/configuration.md`). Unknown config keys are an error: add a key to the
  dataclasses and `default_config_text()` together, and to `config.example.toml` and the docs.
- Read configuration through `settings.current()`; never `os.environ` directly, except for secrets in the clients.
- Never let the model write SQL by default: uncommon questions go through `ask_data` (`semantic.py`: closed schema, names grounded
  against DB values, bound parameters). `run_sql` is opt-in (`--sql`).
- Currency and time zone come from the provider (`analytics.set_home_currency`): never hard-code `R$`.

## 6. Testing

- Run `uv run pytest`. Coverage must stay at or above 90%.
- `tests/conftest.py` makes configuration hermetic (`LLMOPENFINANCE_LOAD_ENV=0`, empty config file, `LLMROUTER_*`
  variables removed, provider state reset). Keep new tests independent of the developer's `.env` and shell.
- Tests never hit the network:
  - use `httpx.MockTransport` for Pluggy and Teller;
  - use `tests/fakes.py::ScriptedChat` (a real pyllmrouter `BaseChat` with a scripted backend) for the LLM;
  - use the synthetic dataset in `tests/conftest.py`.
- Every bug fix needs a regression test, for example the "aggregates only" rule in the system prompt.
- Manual live smoke tests (synthetic DB, real LLM) are described in `docs/development.md`.

## 7. Git workflow

- Never commit directly to `main`. Branch as `feat/`, `fix/` or `chore/`. Use conventional commits.
- CI failure fix order: `uv run ruff format .` → `uv run ruff check . --fix` → `uv run pyrefly check` → `uv run pytest -x`.
