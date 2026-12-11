# Configuration: `.env` and `config.toml`

Two files, one rule: **secrets in `.env`, everything else in `config.toml`**. Templates: [`.env.example`](../.env.example)
and [`config.example.toml`](../config.example.toml). Both real files are git-ignored.

**Precedence** (highest first): command-line option > environment variable > `config.toml` > built-in default.

## `.env`

- `./.env` is loaded at start-up, then `$LLMOPENFINANCE_HOME/.env` (default `~/.llmopenfinance/.env`).
- A variable that is already set in the environment **always wins**; an empty value in the file is ignored.
- `LLMOPENFINANCE_LOAD_ENV=0` turns loading off. Lines are `KEY=VALUE` (optional `export`, quotes, `# comments`).
- Only `LLMOPENFINANCE_*`, `PLUGGY_*` and `TELLER_*` are read from it, so a `.env` of a cloned repository cannot set
  executable paths or servers. pyllmrouter loads the same file itself for its own variables (`LLMROUTER_*`,
  `ANTHROPIC_API_KEY`, ...) with its own protections.

## `config.toml`

Found in this order: `LLMOPENFINANCE_CONFIG`, `./config.toml`, `$LLMOPENFINANCE_HOME/config.toml`. Create one with
`llmopenfinance config --init`; show the active values with `llmopenfinance config` (`--path` prints the location).
A broken file, a wrong type or an **unknown key** stops the program with exit status 2 and a message naming the key.

```toml
open_finance = "pluggy"          # "pluggy" (Brazil) or "teller" (North America)
language = "pt-BR"               # "pt-BR" or "en" (Teller defaults to "en")
# data_dir = "~/.llmopenfinance" # database and Teller tokens
# db = ""                        # DuckDB file (default: <data_dir>/finance.duckdb; finance-teller.duckdb for Teller)

[llm]
provider = "auto"                # pyllmrouter provider or alias; "auto" = LLMROUTER_PROVIDER, then detection
model = ""                       # "" = the provider's default
failover = true                  # automatic selection fails over to the next provider (before the first chunk)
switch_on_quota = false          # move the conversation when credits / quota run out (the next provider bills you)

[web]
host = "127.0.0.1"
port = 8000
threads = 4

[pluggy]
item_ids = []
sandbox = false

[teller]
application_id = ""              # or TELLER_APPLICATION_ID
environment = "sandbox"          # sandbox | development | production
cert_path = ""                   # mTLS certificate (PEM); required outside sandbox
key_path = ""
```

## Setting to variable map

| `config.toml` | Environment variable | Notes |
|---|---|---|
| `open_finance` | `LLMOPENFINANCE_OPEN_FINANCE` | option `--open-finance` |
| `language` | `LLMOPENFINANCE_LANG` | |
| `data_dir` | `LLMOPENFINANCE_HOME` | |
| `db` | `LLMOPENFINANCE_DB` | option `--db` |
| `llm.provider` | `LLMOPENFINANCE_PROVIDER` | option `--provider`; pyllmrouter also reads `LLMROUTER_PROVIDER` |
| `llm.model` | provider's own (`OLLAMA_MODEL`, ...) | option `--model` |
| `llm.switch_on_quota` | `LLMROUTER_SWITCH_ON_QUOTA` | forwarded to pyllmrouter |
| `pluggy.item_ids` | `PLUGGY_ITEM_IDS` | merged, duplicates removed |
| `teller.application_id` | `TELLER_APPLICATION_ID` | |
| `teller.environment` | `TELLER_ENVIRONMENT` | |
| `teller.cert_path`, `teller.key_path` | `TELLER_CERT_PATH`, `TELLER_KEY_PATH` | |
| *(secret, env only)* | `PLUGGY_USERNAME`, `PLUGGY_PASSWORD` | Pluggy clientId / clientSecret |

## pyllmrouter features used

[pyllmrouter](https://github.com/fortalbrz/pyllmrouter) (>= 0.4.7) is the only LLM layer.

- **Failover** (`llm.failover`): with no provider chosen, the first working provider answers and a failure *before the
  first chunk* moves on to the next. `failover = false`, or an explicit `--model`, resolves to the single detected
  provider instead (a failover router cannot honour a model).
- **Switch on quota** (`llm.switch_on_quota`): continue the same conversation on the next provider when credits run out.
- **`llmopenfinance models [PROVIDER] [--json]`**: the models each provider offers (no tokens spent).
- pyllmrouter's own `~/.llmrouter/config.toml` (provider priority list, heuristics, per-provider capabilities) still
  applies underneath; `llmopenfinance` does not duplicate it.
- **Deliberately not used:** web search and image generation. `create_llm` always passes `web_search=False`, even if
  `LLMROUTER_WEB_SEARCH=1` is exported, because your financial data must not reach a search engine.
