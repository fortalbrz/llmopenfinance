# Architecture

```text
src/llmopenfinance/
├── __main__.py    Typer CLI. _state callback, _handle_* logic, thin commands (pattern from apexmusicmachine); prints only through ui.py
├── ui.py          Rich console helpers: themed notices, banner, tables, live Markdown answer; plain text off a terminal
├── session.py     Chat/sync core shared by every front end, with no printing: ChatSession, build_assistant, chat commands, run_sync
├── web.py         Optional local web chat (Flask app + Waitress serve): Host check, token cookie, JSON/NDJSON routes, one lock
├── web_stream.py  NDJSON streaming helpers: lock held for the whole stream, released exactly once, on disconnect too
├── web_page.py    The chat page: one inline HTML/CSS/JS string, nonce'd for the Content-Security-Policy
├── i18n.py        Process language (LLMOPENFINANCE_LANG), t(key, **vars), language-aware money and dates
├── messages_pt.py pt-BR message catalog (default; fallback for a key missing elsewhere)
├── messages_en.py English message catalog (same keys and placeholders as pt-BR)
├── constants.py   Defaults: provider, limits, Pluggy / Teller URLs, environment variable names
├── settings.py    .env loading + config.toml -> one frozen Settings (precedence: option > env > config > default)
├── providers.py   Open Finance provider seam: ProviderError, UnsupportedProductError, make_client, has_credentials
├── pluggy.py      Pluggy (Brazil): thin httpx client: API-key cache, 429/5xx retries, page/cursor pagination
├── teller.py      Teller (North America): mTLS + token-per-enrollment client, token store, Teller -> Pluggy-shape mapping
├── connect.py     Pluggy Connect / Teller Connect widget on a loopback page (Pluggy: polls items until they settle)
├── store.py       DuckDB schema, pure row mappers, bulk UNNEST inserts, sandboxed read-only connection
├── categorize.py  Local pt-BR taxonomy, keyword rules, sign and kind classification
├── sync.py        Resilient per-item sync with an immutable SyncReport
├── analytics.py   Deterministic SQL analytics, recurring-charge detection, guarded SELECT, snapshot
├── semantic.py    `ask_data`: entity grounding + parameterised query builder (no model-written SQL)
├── tools.py       Tool registry: validation, memoization, output caps, text rendering for the prompt
├── chat.py        The pyllmrouter integration: create_llm and the text tool-call protocol over its plain chat
└── agent.py       System prompt (pt-BR or en, by language) and the tool loop (FinanceAssistant)
```

## Data flow

1. **Sync** (the provider is `open_finance` in `config.toml`; `providers.make_client` builds it):
   - `PluggyClient` calls `GET /items/{id}`, then `/accounts`, `/v2/transactions` (full history),
     `/bills`, `/investments` and `/loans`.
   - `TellerClient` calls `GET /accounts` (which also validates the enrollment's token), `/accounts/{id}/balances` and
     `/accounts/{id}/transactions`, and **converts the JSON to the Pluggy shape** (`normalise_account`,
     `normalise_transaction`). Bills, investments and loans raise `UnsupportedProductError`, which the sync skips silently.
   - Both clients satisfy `providers.OpenFinanceClient`, and both raise `ProviderError` subclasses, so `sync.py`,
     `session.py` and the store never branch on the provider.
   - The `*_row` mappers turn the payloads into rows, and `FinanceStore.replace_*` writes them to DuckDB
     (opened read-write).
2. **Chat**:
   - DuckDB is reopened **read-only** with external access disabled and its configuration locked.
   - `build_snapshot` turns the aggregates into roughly 1–2k tokens of text (pt-BR or en), appended to the system prompt.
   - `FinanceAssistant.ask` runs a loop:
     1. send the question (or the tool results) to the pyllmrouter chat and stream the reply;
     2. if the reply asks for tools, `ToolRegistry.run` executes them and the results become the next message;
     3. repeat. After `MAX_TOOL_ROUNDS` (6) rounds the model is told to answer without tools.
   - When the answer is complete, the tool rounds are dropped from the history (see
     [How tools are called](#how-tools-are-called)).

## The LLM layer

[pyllmrouter](https://github.com/fortalbrz/pyllmrouter) is the only LLM service. It is a dependency installed from GitHub
(`pyllmrouter[all]` in `pyproject.toml`), and this project has no HTTP, SSE or SDK code for any model. pyllmrouter provides:

- the provider list, aliases and auto-detection (`create_chat(provider, model)`; `None`, blank or `auto` means "not
  chosen", which makes it read `LLMROUTER_PROVIDER` and then probe the providers in priority order);
- the chat object (`BaseChat`): history with the system message first, thread-safe turns, retries before the first
  chunk, timeouts, and rollback of a failed or abandoned turn;
- one error type: every failure derives from `pyllmrouter.LLMError`.

`chat.create_llm` is a thin wrapper, `__main__._llm` is the factory the CLI injects, and `--provider` is validated
against `pyllmrouter.normalize_provider` before any command runs. Everything provider specific (credentials, models,
servers) stays in pyllmrouter and its environment variables.

## How tools are called

pyllmrouter is plain text in, plain text out: it has no native tool calling, so `chat.py` adds a small text protocol
that behaves the same on every provider:

1. `build_system_prompt` appends the tool catalogue (`ToolSpec.describe`: name, description, JSON Schema) and the
   instructions to the system prompt.
2. The model calls tools by writing one block per call: `<fn_call>{"name": "...", "arguments": {...}}</fn_call>`.
3. `chat.stream_turn` streams the reply. Text up to the first block is shown; the block itself is withheld and parsed
   into `ToolCall` values. A reply that starts like bare JSON is also withheld and, if it is a valid call, recovered;
   otherwise it is shown as text.
4. The results go back as the next user message, one `<fn_result name="...">` block per call (`error="true"` when
   the tool failed), followed by a short note. A block that is not valid JSON becomes a call with an empty name, which
   the registry answers with an error that lists the valid tools, so the model can retry.
5. The last allowed round tells the model not to call tools and does not parse blocks.

Design notes:

- The tag is `fn_call`, not `tool_call`: `<tool_call>` is the native tag of Qwen and similar models, and Ollama's
  server-side parser intercepts it, cannot read the JSON as its own XML format and fails the request with HTTP 500.
  Found in a live test; pick a tag no model-native format uses.
- `<` inside a tool result is escaped as `\u003c` (the same character in JSON), so third-party text such as a merchant
  name can never close a `<fn_result>` or open a `<fn_call>`.
- pyllmrouter records every exchange in the history, tool rounds included. When a question is answered, `FinanceAssistant`
  keeps only the question and the final answer, which keeps context small (several providers re-send the whole
  transcript each turn). On any failure or interruption it truncates the history back to where the question started.
- pyllmrouter keeps the system message as the first history entry, so `/history` skips it (it holds the snapshot).
- The temperature is `LLM_TEMPERATURE` (0.2); backends without that knob ignore it, and pyllmrouter never sends it to
  Anthropic.
- pyllmrouter does not report why a reply ended, so there are no `max_tokens` / `refusal` notices any more. An empty reply
  is an `LLMError`, and so is shown as an error, never as an answer.

## Terminal front end and language

- **One language per process.** `i18n` resolves `LLMOPENFINANCE_LANG` once, on first use, and freezes it. Every
  application-generated text is a catalog key (`t("area.name", **vars)`) in `messages_pt` and `messages_en`; guard
  tests require the same keys and placeholders in both catalogs and every literal key used in the source to exist.
  Stored data (Pluggy values, category labels, descriptions) is never translated.
- **`session` renders nothing.** It returns `Notice(level, text)` values and calls per-item callbacks, so the CLI (and
  later other front ends) decide how to show them. The factories for the LLM, the store and the Pluggy client are
  injected, which keeps `__main__._llm`, `_open_store` and `_pluggy_client` the patch points of the tests.
- **`ui` is the only place that decides how output looks, and it decides per call.** Styled output (colours, panels,
  tables, the live Markdown answer) needs an interactive terminal and an unset `NO_COLOR`. Everywhere else (pipes,
  `CliRunner`) it prints the exact plain text the CLI always printed, written as raw segments so no byte changes.
  Dynamic text is wrapped in `rich.text.Text` (never parsed as markup) and stripped of terminal escape sequences.
- **Tables exist only on a terminal.** Scripts keep the one-line-per-item format. A table never crops a cell: the
  ID column folds, the others stay on one line, and `ui` falls back to plain lines when they would not fit.
- **Typer help** is built at import (`help=`, panel titles and epilog come from the catalog), which is why the language
  must be known before the app is created and why there is no `--lang` option.

## Web front end

`llmopenfinance server` (the `web` extra: Flask and Waitress) is a second front end over the same `session` core, so it adds
no chat or sync logic of its own.

- **Optional and lazy.** `__main__` imports `web` only inside `server`, after the language guard; when Flask or
  Waitress is missing, `server` prints the install line and returns 1 before any sync or LLM check.
  `web.serve` imports Waitress lazily too, and `llmopenfinance.web` is the only module that imports Flask.
- **One assistant, one read-only store, one lock.** `WebContext` bundles them with the token, host, port and a
  `threading.Lock`. Everything that touches the session, the assistant or DuckDB runs while holding the lock; a request
  that finds it held gets 409 and is never queued. `GET /api/state` serves cached status only, so it answers while busy
  (which is why `--threads` is at least 2).
- **Streaming as NDJSON.** `POST /api/chat` and `POST /api/sync` answer with one JSON object per line
  (`text`, `tool`, `notice`, `progress`, `error`, always ending in `done`). `web_stream` holds the lock for the whole
  stream and gives it back once, when the stream ends, fails, is aborted by a client that disconnects or is closed without
  being read. A sync cannot be cancelled, so a disconnected sync keeps the lock until it has finished and the read-only
  store is reopened; the history of an aborted answer is rolled back by the assistant.
- **Request guards, in order:** `Host` header (400), token cookie compared in constant time (401), JSON content type
  (415) and a 64 KiB body limit (413). Waitress is also capped just above that body limit, because it buffers a whole
  body before the app can answer. The token is printed once by `server`, never logged; access logging is off.
- **The page** (`web_page`) is a single inline string with no external resources. It takes its texts from the `web.ui.*`
  catalog keys (served in `/api/state`), escapes all model and data text before display, and re-reads `/api/state` after a
  sync to redraw the conversation.
- **The conversation is in memory only.** `WebContext.transcript` keeps the text turns so a reload or a second tab can show
  them; it is never written to disk or to logs.

## Providers, currency and configuration

- **Pluggy-shaped records are the internal format** (design approach A): the store, analytics and tools are unchanged
  for Teller. A neutral schema was rejected because it would rewrite the numbers path.
- **Currency and time zone follow the provider**: `analytics.set_home_currency` (called at start-up from
  `__main__._apply_settings`) selects `BRL`/BRT or `USD`/US Eastern for `money()`, `today_local()` and the system prompt.
  Rows keep their own `currency_code`.
- **One database per source**: `finance.duckdb` (Pluggy) and `finance-teller.duckdb` (Teller), because BRL and USD must
  not mix; `session.source_mismatch` also records the source in `meta` and refuses a shared file.
- **Teller categories** come from the transaction `type` first (`transfer`, `payment`, `interest`, `fee`), then
  `details.category`; transfers and card payments are therefore never spending. English card-payment keywords were added
  to `categorize.py` for the checking side of a card payment.
- **mTLS** uses an `ssl.SSLContext` with `load_cert_chain` (httpx deprecates `cert=`); a bad PEM is a `ValueError`.
- **Teller secrets**: one access token per enrollment in `<data_dir>/teller_tokens.json` (atomic write; 0600 on POSIX).
  Teller cannot list tokens, so the file is the only record. Tokens never reach logs, errors or the Connect page text.
- **Configuration** is loaded once in `__main__._bootstrap` (before the Typer app is built, because help texts are
  localised at import time) and read through `settings.current()`. Tests isolate it with `LLMOPENFINANCE_LOAD_ENV=0`
  and an empty `LLMOPENFINANCE_CONFIG` (see `tests/conftest.py`).
- **pyllmrouter privacy guard**: `chat.create_llm` always passes `web_search=False`.

## Key decisions

| Decision | Why |
|---|---|
| Hand-written Pluggy client instead of `pluggy-sdk` | Pluggy has no official Python SDK. The PyPI package is a community OpenAPI build with no `PluggyClient`, strict enums that break when Pluggy adds values, and no key refresh. We need about 10 endpoints. |
| DuckDB, no vector DB | The questions are analytical (sums, months, recurrence) over a few thousand structured rows. SQL is exact; embeddings would add nothing. |
| Full history re-pull on every changed item | Pluggy re-creates card installments and pending rows with new ids, and date-filtered queries can miss old installments. A full replace is correct and cheap at personal volume. |
| Midnight-UTC dates kept as calendar dates | Most connectors send dates as `T00:00:00Z`. Converting those to UTC-3 would move them to the previous day or month. Only real timestamps are converted. |
| `type` decides the sign | Pluggy normalizes `type`: purchases are always `DEBIT`, even on cards whose raw amounts are positive. `flow = -abs(amount)` for DEBIT. |
| Card bill payments and own-account transfers are kinds of `transfer` | Otherwise the bank-side bill payment and the card purchases would both count as spending. |
| Local categorization | Pluggy's categorization is paid after the trial. Local categories keep monthly aggregates consistent over time. |
| Snapshot + tools + `ask_data` (+ opt-in `run_sql`) | The snapshot answers broad questions in zero tool rounds. Curated tools give exact, testable numbers. `ask_data` covers the long tail through entities, not SQL. `run_sql` is opt-in (`--sql`), off for every provider. |
| Entity extraction instead of model-written SQL | The model fills a closed schema; code grounds each name against the values in the database and builds the query from fixed fragments with bound parameters. A wrong or unknown name is reported, never guessed. See [How `ask_data` works](#how-ask_data-works). |
| pyllmrouter only, no provider code in this project | One chat API over eight backends, with detection, retries, timeouts and rollback maintained in one place. The price is that it is plain text: no native tool calling, no `think` / `num_ctx` / token-limit knobs, no stop reasons. |
| Text tool protocol (`<fn_call>` / `<fn_result>`) | The only way to get tools on every pyllmrouter provider alike. See [How tools are called](#how-tools-are-called). |
| Tool rounds are compacted out of the history | Intermediate calls and rows are only needed to write the answer, and context is scarce on small local models. |
| `/sync` resets the conversation | The snapshot is part of the system prompt, so the conversation must restart when the data changes. |

## How `ask_data` works

`ask_data` (module `semantic.py`) answers questions the fixed tools cannot (another slice, grouping or metric) without
the model ever writing SQL:

1. **Extraction (the model)**: the model reads the question and fills a closed JSON schema: `metric`
   (`sum`, `count`, `average`, `max`, `min`), `measure` (`spend` or signed `flow`), `group_by` (month, year, weekday,
   category, merchant, account, account type, kind), `kind`, `account_type`, a period (`months` or
   `date_from`/`date_to`), `min_amount`/`max_amount`, `order`, `limit`, and the free-text entity lists `merchants`,
   `categories` and `accounts` (at most 10 names each). Unknown enum values are rejected like in any other tool.
2. **Grounding (the code)**: every name is matched to a value that exists in `v_transactions`, ignoring case and
   accents: exact value first, then substring, then a fuzzy match (difflib, ratio 0.75, also against single words, so
   `netfliks` reaches `NETFLIX.COM`). All matches are used and listed in `resolved`. A name with no match goes to
   `unresolved` with the closest real values; when a slot matches nothing at all, no query runs.
3. **Query (the code)**: one `SELECT` is assembled from fixed fragments chosen by the enums; the matched values and all
   other values are bound parameters. Results are grouped per currency (never summed across currencies), row-capped,
   and returned with `interpreted` (the filters actually applied), `groups` and per-currency `totals`.

The connection is the same read-only one used by every tool.

## Safety of `run_sql`

`run_sql` is opt-in (`--sql`) and off by default. When enabled, the tool has three layers of protection:

1. **Read-only connection**: `enable_external_access=false` and `lock_configuration=true` together block
   writes, file reads, `COPY` and `ATTACH`.
2. **Statement checks**: `duckdb.extract_statements` must return exactly one statement, and it must be a `SELECT`.
3. **Limits**: the query is wrapped in `LIMIT n+1` to detect truncation, and a `threading.Timer` calls
   `con.interrupt()` after 5 s.

Transaction descriptions are third-party text, so the system prompt tells the model to treat them as data, not
as instructions.

## Error handling

The project follows the non-stop batch policy from AGENTS.md:

- **Fatal, raised before work starts**: configuration errors such as missing credentials or an unknown provider.
- **Recoverable**: logged and returned as a sentinel or an error result. Examples:
  - a single Pluggy item failing during sync;
  - an optional product that is unavailable (for example, loans on MeuPluggy);
  - a tool error, which goes back to the model as `is_error` so it can correct itself;
  - an LLM or HTTP failure, which becomes an `AssistantError` and rolls the history back.
- **The chat loop never dies** on an exception. It logs the error and continues.

## Testing

| File | Covers |
|---|---|
| `tests/conftest.py` | Synthetic Pluggy dataset (11 months, two accounts, subscriptions, refunds, installments, card payments, investments, loans) and `FakePluggy` |
| `test_pluggy.py` | `httpx.MockTransport`: auth caching and refresh, 401 re-auth, 429 `RateLimit-Reset`, cursor pagination |
| `test_store.py`, `test_categorize.py` | Mappers, date and sign rules, sandbox enforcement |
| `test_semantic.py` | `ask_data`: every metric × grouping, entity matching (exact/accent/substring/fuzzy/unresolved), injection payloads as data, per-currency totals |
| `test_analytics.py`, `test_tools.py` | Exact aggregates, subscription detection, SQL guard and timeout, argument validation |
| `test_chat.py` | The pyllmrouter wrapper and the text protocol: parsing sloppy blocks, withholding calls while streaming, escaping, language |
| `tests/fakes.py` | `ScriptedChat`: a real pyllmrouter `BaseChat` whose backend replays scripted replies, so tests use pyllmrouter's own history and rollback |
| `test_agent.py`, `test_sync.py`, `test_connect.py`, `test_cli.py` | Tool loop and rollback, resilient sync, loopback server, CLI end to end (plain output off a terminal; tables, banner and styled prompt on a forced terminal) |
| `test_i18n.py`, `test_catalog.py` | Language resolution, `t()` fallbacks, date and money formats; catalog parity, placeholders and source-scan guards |
| `test_web.py` | The Flask app with a test client: Host, token and content-type guards, state, commands, streamed chat and sync, lock release on disconnect, `web.serve` limits |
| `test_session.py`, `test_ui.py` | Notices and commands without a terminal; `ui` in plain, styled and `NO_COLOR` modes, verbatim dynamic text, escape stripping, tables at 80 and 120 columns |
