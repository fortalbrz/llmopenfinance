# Teller, `.env` + `config.toml`, pyllmrouter upgrade, AI docs: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans (inline) to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax.

**Goal:** Make llmopenfinance work with Teller (US) next to Pluggy (BR), configured by `.env` + `config.toml`, using the newer pyllmrouter, with updated human and AI docs.

**Architecture:** A `Provider` protocol (`providers.py`) hides Pluggy vs Teller. `TellerClient` (`teller.py`) normalises Teller JSON to the Pluggy-shaped dicts `store.py` already maps. `settings.py` loads `.env` then `config.toml` and exposes one frozen `Settings`. Currency/timezone come from the provider.

**Tech Stack:** Python 3.12, httpx (mTLS via `cert=`), tomllib, duckdb, typer, pyllmrouter, pytest + `httpx.MockTransport`.

**Spec:** `docs/superpowers/specs/2026-12-11-teller-config-env-design.md`

## Global Constraints

- `uv` only; tests offline; coverage gate `--cov-fail-under=90`; CI fix order `ruff format` → `ruff check --fix` → `pyrefly check` → `pytest -x`.
- Precedence: CLI argument > environment variable > config file > built-in default; unknown config keys are an error.
- Pluggy stays the default and its behaviour must not change.
- Never log/echo tokens or secrets; `teller_tokens.json` is mode `0600`.
- Teller env vars: `TELLER_APPLICATION_ID`, `TELLER_CERT_PATH`, `TELLER_KEY_PATH`, `TELLER_ENVIRONMENT` (`sandbox|development|production`).
- The Open Finance source option is `--open-finance` / config key `open_finance` (`--provider` is already the LLM provider).
- No pyllmrouter image generation or web search.
- New user-facing strings in both `messages_en.py` and `messages_pt.py`.

## Review Focus

- Teller 403 (revoked token) on one enrollment must not abort the sync of the others (test in Task 4).
- Teller `amount` strings with sign, `"0.00"`, and `null` `running_balance` must normalise without raising (Task 4).
- `config.toml` with an unknown key or bad TOML gives a clear error naming the key/file (Task 1).
- `.env` value never overrides an already-set environment variable; missing `.env` is fine (Task 1).
- USD amounts must not render with `R$` (Task 6).

---

### Task 1: Settings (`.env` + `config.toml`)

**Files:** Create `src/llmopenfinance/settings.py`, `tests/test_settings.py`; modify `constants.py` (env names `ENV_CONFIG="LLMOPENFINANCE_CONFIG"`, `ENV_HOME="LLMOPENFINANCE_HOME"`, Teller names).

**Interfaces:** Produces `load_dotenv(paths: Sequence[Path] | None = None) -> list[Path]`; `@dataclass(frozen=True) Settings(open_finance: str, data_dir: Path, db_path: Path, language: str, web: WebSettings, llm: LlmSettings, pluggy: PluggySettings, teller: TellerSettings)`; `load_settings(path: Path | None = None, env: Mapping[str,str] | None = None) -> Settings`; `class ConfigError(ValueError)`; `default_config_text() -> str`.

- [ ] Write failing tests: dotenv does not override existing env; missing file ok; config overrides default; env overrides config; unknown key raises `ConfigError` naming the key; bad TOML raises `ConfigError` naming the file.
- [ ] Implement with `tomllib`; search `LLMOPENFINANCE_CONFIG`, `./config.toml`, `<home>/config.toml`; a tiny own dotenv parser (`KEY=VALUE`, quotes, `#` comments, inline ` # comment`).
- [ ] Run `uv run pytest tests/test_settings.py -x --no-cov`; expect PASS. Commit.

### Task 2: pyllmrouter upgrade and LLM settings

**Files:** Modify `pyproject.toml` (floor), `chat.py::create_llm`, `__main__.py` (`models` command); tests `tests/test_chat.py`, `tests/test_cli.py`.

**Interfaces:** Consumes `Settings.llm` (`provider`, `model`, `failover: bool`, `switch_on_quota: bool`). Produces `create_llm(provider=None, model="", *, settings: LlmSettings | None = None)`; CLI `llmopenfinance models [PROVIDER] [--json]` using `pyllmrouter.list_models/list_all_models`.

- [ ] Check PyPI for latest `pyllmrouter`; `uv add "pyllmrouter[all]>=<latest>"`; `uv sync`.
- [ ] Tests: settings `switch_on_quota` sets `LLMROUTER_SWITCH_ON_QUOTA` for the call; explicit provider is never wrapped; `models` prints rows with a fake lister.
- [ ] Implement; run tests; commit.

### Task 3: Provider interface; refactor Pluggy behind it

**Files:** Create `src/llmopenfinance/providers.py`, `tests/test_providers.py`; modify `sync.py`, `session.py`, `connect.py`, `__main__.py` to take a `Provider`/`OpenFinanceClient`.

**Interfaces:** Produces `class OpenFinanceClient(Protocol)`: `name: str`, `currency: str`, `timezone: tzinfo`, `get_item(item_id)`, `list_accounts(item_id)`, `iter_transactions(account_id)`, `list_bills`, `list_investments`, `list_loans`, `list_categories` (unsupported products raise `UnsupportedProduct(ProviderError)`); `make_client(settings: Settings, **kw) -> OpenFinanceClient`; `has_credentials(settings) -> bool`; `ProviderError` base of `PluggyError`.

- [ ] Tests: `make_client` picks Pluggy by default; `UnsupportedProduct` in sync becomes a non-transient "not offered" warning (not failure); existing sync/session tests still pass.
- [ ] Refactor sync/session to catch `ProviderError`; replace `has_pluggy_credentials` usage with `has_credentials`; keep old names as aliases.
- [ ] Run full `uv run pytest -x`; commit.

### Task 4: Teller client + normalisation

**Files:** Create `src/llmopenfinance/teller.py`, `tests/test_teller.py`; modify `constants.py`.

**Interfaces:** Produces `TellerClient(application_id, *, environment="sandbox", cert=None, token_store: TellerTokenStore, base_url=..., http=None, max_retries=3, sleep, clock)` implementing `OpenFinanceClient` (`currency="USD"`); `TellerTokenStore(path)` with `add(enrollment_id, token)`, `get(enrollment_id)`, `ids()`; `TellerError(ProviderError)`.
Normalisation (pure): `normalise_account(raw) -> dict` (`id,name,type` CHECKING/SAVINGS→`BANK`, credit→`CREDIT`, `currencyCode="USD"`, `balance` from `/balances` ledger/available, `marketingName`, institution), `normalise_transaction(raw) -> dict` (`amount` float; credit-card purchases `DEBIT`+positive per AGENTS.md; `date` ISO; `description`; `category` from `details.category`; `status` posted/pending → Pluggy `status`; null `running_balance` ok).
Auth: Basic `(access_token, "")`; mTLS `cert=(cert_path, key_path)`; pagination `from_id` + `count=250` until a short page; retries 429/5xx; 403 ⇒ `TellerError(status_code=403)`.

- [ ] Failing tests with `httpx.MockTransport`: basic-auth header carries token; pagination across 2 pages; signed amounts `"-12.30"`, `"0.00"`, null running balance; 403 for one enrollment doesn't affect another via `sync_all`; token file mode `0600` (skip mode assert on Windows); tokens never appear in `repr(error)`.
- [ ] Implement; run; commit.

### Task 5: Teller Connect enrollment flow

**Files:** Modify `connect.py` (generalise: `build_teller_page`, `run_teller_connect_flow`), `__main__.py` (`connect`, `items add` branch on provider), messages; tests `tests/test_connect.py`.

**Interfaces:** Consumes `TellerTokenStore`. Page loads `https://cdn.teller.io/connect/connect.js`, `TellerConnect.setup({applicationId, environment, products:["transactions","balance"], onSuccess})`, posts `{enrollmentId, accessToken}` to the loopback nonce path; handler stores token, queues enrollment id.

- [ ] Tests: page contains applicationId/environment and no token; POST stores token in the store and queues the id; bad JSON ignored.
- [ ] Implement; run; commit.

### Task 6: Currency and timezone per provider

**Files:** Modify `analytics.py` (`format_money(value, currency)`, `today(tz)`), `store.py` (`BRT` conversions use provider tz; default `currency_code`), `tools.py`; tests `tests/test_analytics.py`.

**Interfaces:** Produces `format_money(value: float, currency: str = "BRL") -> str` (`R$`/`$`/`€`/code fallback; pt-BR vs en separators).

- [ ] Tests: `format_money(-1234.5, "USD")` → `-$1,234.50` in en; BRL output unchanged; transaction date for Teller is taken as calendar date (no tz shift).
- [ ] Implement; run full suite; commit.

### Task 7: Wire settings into CLI/web; templates

**Files:** Modify `__main__.py` (`--open-finance`, `config` command, load `.env` + settings at start-up), `web.py`; rewrite `.env.example` and `config.example.toml`; tests `tests/test_cli.py`.

- [ ] Tests: `config --path` prints path; `config` creates the file with defaults; `--open-finance teller` without Teller vars gives the configuration error early.
- [ ] Rewrite templates (secrets only in `.env.example`; every non-secret key in `config.example.toml`); run; commit.

### Task 8: Docs and AI files

**Files:** Modify `README.md`, `README.pt-BR.md`, `AGENTS.md`, `docs/{architecture,usage,development}.md`, `llms.txt`, `llms-full.txt`; create `docs/teller-setup.md`, `docs/configuration.md`; `.gitignore` (`config.toml`, `.env`, `teller_tokens.json`).

- [ ] README: both providers, config/env, links to `docs/*.md` and to the specs/plans (superpowers) with one line each; update `llms.txt` (index) and `llms-full.txt` (full) following their current layout.
- [ ] Commit.

### Task 9: Verify

- [ ] `uv run ruff format .`; `uv run ruff check . --fix`; `uv run pyrefly check`; `uv run pytest -x` (coverage ≥ 90%). Fix until green; report honestly.
