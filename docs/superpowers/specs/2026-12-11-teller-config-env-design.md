# Teller support, `.env` + `config.toml`, pyllmrouter upgrade, AI-friendly docs: design

Date: 2026-12-11. Status: awaiting approval.

## Intent

`llmopenfinance` is a console/web chat with an LLM assistant over the user's Open Finance data (Pluggy, Brazil).
The user wants the same tool to work for the North American market through **Teller** (teller.io, real banks), to be
configured from `.env` + `config.toml`, to use the newer `pyllmrouter` features, and to be documented for humans and AI
agents.

## Goals

1. **Providers.** A small provider interface (`PluggyProvider`, `TellerProvider`). Teller JSON is normalised to the
   Pluggy-shaped dicts the store already consumes (approach A, chosen by the user), so store, analytics and tools keep
   their schema.
2. **Teller real banks.** HTTP Basic (access token as username) over mTLS (client cert + key), environments
   `sandbox | development | production`. Enrollment via Teller Connect on the existing loopback page (`connect.py`
   pattern); one access token per enrollment, stored in a `0600` file `teller_tokens.json` in the data dir because
   Teller has no list endpoint. Products: accounts, balances, transactions only (no bills, investments, loans: those
   sync as "not offered", not as errors).
3. **`.env` loading.** Load `./.env` then `<home>/.env` at start-up; real environment wins; `.env` is never overwritten.
   `.env.example` is the template (secrets only).
4. **`config.toml`.** All non-secret settings: `./config.toml`, else `~/.llmopenfinance/config.toml` (override with
   `LLMOPENFINANCE_CONFIG`). Precedence: CLI argument > environment variable > config file > built-in default. Unknown
   keys are an error. Created from defaults on request (`config` command); `config.example.toml` is the template.
5. **pyllmrouter.** Raise the dependency floor to the latest release; expose in `config.toml` the router failover,
   `switch_on_quota`, heuristics and per-provider capabilities; add a `models` listing command; rely on its `.env` and
   config handling where it already does the job (`LLMROUTER_*` variables stay pyllmrouter's).
6. **Currency and locale.** Money formatting and the "today" timezone become per-provider/per-account (BRL/`R$`/BRT for
   Pluggy; USD/`$`/US time zone for Teller) instead of hard-coded BRL.
7. **Docs.** README (+ pt-BR) revised with provider setup, config, and links to the `.md` docs of advanced features
   ("superpowers": the specs/plans under `docs/superpowers`, `docs/teller-setup.md`, `docs/configuration.md`);
   `llms.txt` and `llms-full.txt` updated; AGENTS.md and `docs/*` updated; en + pt-BR messages for new strings.
8. **Tests.** Tests for each new module; coverage gate stays at 90%; the CI fix order (ruff format, ruff check, pyrefly,
   pytest) is run until green.

## Non-goals

- No neutral-schema redesign of the store (approach B) and no separate Teller tables (approach C).
- No Teller identity/verify products, no payments, no webhooks.
- No pyllmrouter image generation or web search (privacy rule: financial data stays local or aggregated).
- No multi-user or hosted mode.

## Anti-goals

- Never log or echo tokens, secrets, certificate paths' contents or Teller access tokens.
- The assistant's numbers must still come from SQL; no change to that rule.
- Pluggy behaviour for existing users must not change (default provider stays Pluggy, tests keep passing).

## Constraints

- AGENTS.md rules: `uv` only, non-stop batch with sentinels, thread-safe clients, tests offline (`httpx.MockTransport`),
  Google docstrings, lazy logging.
- Teller needs a real application id and certificate; live tests are marked `live` and skipped by default. Teller
  behaviour is verified only against its documentation and the mock transport in this work.

## Approaches considered

| | Approach | Outcome |
|---|---|---|
| A | Provider interface, Teller normalised to Pluggy-shaped dicts | **Chosen** (smallest change; keeps the numbers path untouched) |
| B | Neutral store schema | Rejected: rewrites store/analytics/tools, regression risk |
| C | Separate Teller pipeline/tables | Rejected: every view and tool would need a union |

## Decisions made by the assistant (not by the user; correct them freely)

- Provider selected by `config.toml` `provider = "pluggy" | "teller"` and `--provider`-style CLI option; default Pluggy.
- Teller variables: `TELLER_APPLICATION_ID`, `TELLER_CERT_PATH`, `TELLER_KEY_PATH`, `TELLER_ENVIRONMENT`
  (replacing `TELLER_USERNAME`/`TELLER_PASSWORD` in `.env.example`, which do not match Teller's model).
- Data dir default stays `~/.llmopenfinance`; the `~/.llmrouter` and mediaguru leftovers in the templates are replaced.
- Teller amount sign: Teller reports signed strings; the adapter maps them to the Pluggy convention
  (credit-card purchases `DEBIT`/positive) and records the mapping in `docs/teller-setup.md`.
- Teller categories are coarse; they are mapped to the existing local categoriser input, not to Pluggy's tree.

## Left to the builder

Module layout (`providers/` package vs flat modules), exact config keys beyond those above, Teller type→category and
account-type mappings, the precise pyllmrouter version floor after checking PyPI, wording of docs and messages.
