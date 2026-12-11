# Usage reference

## Global options

These go **before** the command, for example `llmopenfinance --provider ollama chat`.

| Option | Env var | Default | Meaning |
|---|---|---|---|
| `--provider`, `-p` | `LLMOPENFINANCE_PROVIDER` | `auto` | A [pyllmrouter provider](#llm-providers) (`anthropic`, `claude-agent-login`, `gemini`, `codex`, `ollama`, ...) or `auto` |
| `--model`, `-m` | — | the provider's default | Model id for the chosen provider |
| `--open-finance` | `LLMOPENFINANCE_OPEN_FINANCE` | `pluggy` (from `config.toml`) | Open Finance source: `pluggy` (Brazil) or `teller` (North America) |
| `--db` | `LLMOPENFINANCE_DB` | `~/.llmopenfinance/finance.duckdb` | Local DuckDB file |
| `--verbose`, `-v` | — | off | INFO logs |
| `--version` | — | — | Print the version |

## Configuration files

Secrets live in `.env`, everything else in `config.toml`; the precedence is option > environment > `config.toml` >
default. See [configuration.md](configuration.md). `llmopenfinance config` shows the active values (`--path`, `--init`).

## Environment variables

| Variable | Used for |
|---|---|
| `LLMOPENFINANCE_OPEN_FINANCE`, `LLMOPENFINANCE_HOME`, `LLMOPENFINANCE_CONFIG`, `LLMOPENFINANCE_LOAD_ENV` | Open Finance source, data directory, config file, `0` = do not load `.env`. See [configuration.md](configuration.md) |
| `TELLER_APPLICATION_ID`, `TELLER_ENVIRONMENT`, `TELLER_CERT_PATH`, `TELLER_KEY_PATH` | Teller application id, environment (`sandbox` / `development` / `production`) and mTLS certificate + key. See [teller-setup.md](teller-setup.md) |
| `PLUGGY_USERNAME` | Pluggy application **clientId** |
| `PLUGGY_PASSWORD` | Pluggy application **clientSecret** |
| `PLUGGY_ITEM_IDS` | Optional comma-separated item ids, registered automatically |
| `LLMROUTER_PROVIDER` | Provider used when neither `--provider` nor `LLMOPENFINANCE_PROVIDER` names one (otherwise pyllmrouter auto-detects). Read by pyllmrouter itself |
| Provider variables | `ANTHROPIC_API_KEY` (or `CLAUDE_TOKEN`), `CLAUDE_CODE_OAUTH_TOKEN`, `GEMINI_API_KEY`, `OLLAMA_SERVER` / `OLLAMA_HOST`, `LLAMACPP_SERVER`, the per-provider model variables (`OLLAMA_MODEL`, `CLAUDE_MODEL`, ...). Read by pyllmrouter; see [LLM providers](#llm-providers) |
| `LLMOPENFINANCE_LANG` | Language of the whole application: `pt-BR` (default) or `en`. See [Language](#language) |
| `NO_COLOR` | Any non-empty value turns off colours, panels and tables, even on a terminal. See [Look and feel](#look-and-feel) |

`llmopenfinance --help` lists the commands in three groups (Chat: `chat`, `server`, `ask`, `models`; Data: `sync`, `status`,
`config`, `describe`; Connections: `connect`, `items`) and ends with a list of the main variables: `LLMOPENFINANCE_PROVIDER`, `LLMOPENFINANCE_DB`,
`LLMOPENFINANCE_LANG`, `PLUGGY_USERNAME`, `PLUGGY_PASSWORD` and `PLUGGY_ITEM_IDS`.

## Look and feel

The terminal front end is styled with [Rich](https://rich.readthedocs.io), but only where styling helps:

| | On an interactive terminal | Piped, redirected or `NO_COLOR` set |
|---|---|---|
| Messages | Coloured by meaning: green for success, yellow for warnings, red for errors, dim for side notes | Plain text, no escape codes |
| `chat` start | A banner panel with the app version, provider, model and language | Two plain lines: `llmopenfinance <version>` and `Provider: …, Model: …, Language: …` |
| Answers | Markdown in a titled panel that grows while it streams, with a spinner line for each tool call | The answer streamed as plain text, one status line per tool call |
| `status` | A table of the local data counts (`transactions=…`) and a table of the connections (ID, connector, status, consent) | Lines: `Dados: k=v, …` and `- id  connector  status=…  consentimento até …` |
| `items list` | A table (ID, connector, status) | Lines: `id  connector  status` |
| `--help` | Grouped panels and the environment-variable epilog | The same text, without colours |

- The plain output is the wording and the bytes `llmopenfinance` always printed, so `llmopenfinance ask "…" > out.txt` and
  `llmopenfinance status | grep …` keep working. The banner is shown only by `chat`: `ask`, `sync`, `status`, `items` and
  `connect` print nothing extra.
- Tables never cut a cell. The ID column folds onto several lines when the terminal is narrow; if the other columns leave
  it fewer than 12 columns (a terminal narrower than roughly 70 columns for `status`), each item is printed as one plain
  line instead.
- Text that comes from outside (model answers, merchant names, item ids) is shown as it is: it is never read as Rich
  markup, and terminal escape sequences inside it are removed.
- Model answers are Markdown, but links are shown as text only, never as clickable terminal hyperlinks.
- The prompt label (`Você` / `You`) is bold cyan on a terminal.

## Language

`LLMOPENFINANCE_LANG` (or `language` in `config.toml`; Teller defaults to `en`) picks the language of the command help, every message, the chat commands' output, the
system prompt (so the model answers in that language) and the tool descriptions. There is no `--lang` option.

| Value | Language | Money | Dates |
|---|---|---|---|
| unset, empty, `pt`, `pt-BR`, `pt_br` | Brazilian Portuguese (default) | `1.234,56` | `DD/MM/AAAA` |
| `en`, `en-US`, `en_GB` | English | `1,234.56` | `YYYY-MM-DD` |

The currency symbol follows the Open Finance source, not the language: `R$` (BRL) for Pluggy, `$` (USD) for Teller.

- Case and surrounding spaces are ignored, and `_` counts as `-`. Only the first part (`pt` or `en`) matters.
- Any other value is an error: `llmopenfinance` prints a one-line message that names the supported values on stderr and exits
  with status 2.
- The language is fixed for the whole run. Stored data is never translated: category labels such as `Alimentação`,
  Pluggy values and transaction descriptions stay as they are.
- The chat commands of both languages work in either language (for example `/help` and `/ajuda`). Only the in-chat help
  names the forms of the current language.

```powershell
$env:LLMOPENFINANCE_LANG = "en"
uv run llmopenfinance --help
```

## Commands

### `chat` (default)

```text
llmopenfinance [GLOBAL OPTIONS] chat [--sync/--no-sync] [--sql/--no-sql]
```

- `--no-sync` skips the Pluggy sync at start-up. It is skipped automatically when the Pluggy credentials are missing.
- `--sql/--no-sql` exposes the guarded `run_sql` tool, where the model writes one `SELECT` itself. It is off by default
  for every provider. Without it the model answers uncommon questions with `ask_data`, which works from extracted
  entities and never from model-written SQL (see [architecture](architecture.md#how-ask_data-works)).

When the chat starts it shows the banner (version, provider, model and language), then the usual ready line. See
[Look and feel](#look-and-feel).

In-chat commands:

| Command | Effect |
|---|---|
| `/ajuda` or `/help` | Help |
| `/resumo` or `/summary` | Prints the financial snapshot that goes into the system prompt |
| `/sync` | Syncs, reloads the data and starts a new conversation |
| `/reset` | Starts a new conversation |
| `/historico` or `/history` | Shows the conversation history |
| `sair` / `exit` / `quit` / `bye` / `q` (also `/sair`, `/exit`, `/quit`) | Exit. Ctrl+C at the prompt also exits, as does end of input (Ctrl+Z then Enter on Windows, Ctrl+D elsewhere). Ctrl+C while an answer is streaming only interrupts that answer. |

### `server`

```text
llmopenfinance [GLOBAL OPTIONS] server [--host HOST] [--port PORT] [--threads N] [--browser/--no-browser]
                                  [--sync/--no-sync] [--sql/--no-sql]
```

Serves the chat as a local web page. It needs the optional `web` extra (Flask and Waitress), installed with:

```powershell
uv sync --extra web
```

Without it, `server` prints the install line and exits with status 1 before doing anything else. The global
`--provider`, `--model` and `--db` options apply as in `chat`.

| Option | Default | Meaning |
|---|---|---|
| `--host` | `127.0.0.1` | Address to listen on (an IPv6 literal may be written with or without brackets). Anything that is not `localhost` or a loopback address (`127.0.0.0/8`, `::1`) prints a warning |
| `--port` | `8000` | TCP port, 1 to 65535 |
| `--threads` | `4` | Waitress worker threads, at least 2, so the page can read its state while an answer or a sync is streaming |
| `--browser/--no-browser` | on | Open the page in the default browser after the address has been checked (see below) |
| `--sync/--no-sync` | on | Sync Pluggy data first; skipped automatically when the credentials are missing (as in `chat`) |
| `--sql/--no-sql` | off | Expose the guarded `run_sql` tool (as in `chat`) |

Start-up goes from the cheapest check to the most expensive: the `web` extra (Flask **and** Waitress), the optional sync,
the LLM connection check (the same messages as `chat`), and a check that the address can be bound. Only then does it
print the address and, once, the secret token inside it, and open the browser, so a port that is already in use never
sends the browser to another server's page:

```text
Abra no navegador: http://127.0.0.1:8000/?token=<random token>  (Ctrl+C encerra o servidor)
```

For a wildcard host the printed URL uses the loopback address of the same family: `0.0.0.0` shows `127.0.0.1` and `::`
shows `[::1]` (Waitress binds `::` for IPv6 only). IPv6 literals are shown in brackets. There is no banner (that belongs
to `chat`). Ctrl+C stops the server and exits with status 0. A port that is already in use, a host that cannot be
resolved or any other bind error prints one line naming the host and port, without a URL, and exits with status 1.
The check covers every address the host resolves to and, on Windows, a wildcard bind next to a server that holds the
same port on a specific address.

The page has the same commands as the chat as buttons (`/help`, `/summary`, `/sync`, `/reset`, `/history`), a sync that
shows per-item progress, and a status line. Slash commands typed in the box work too; `exit` only explains how to leave.

**Security**

- **Loopback by default.** The server is reachable only from this computer. A `--host` outside loopback serves your
  financial data over **plain HTTP**, unencrypted, and `server` prints a prominent warning. For a wildcard bind
  (`0.0.0.0` or `::`), the client's `Host` header cannot be predicted, so the check below is skipped and the token alone
  protects access; the warning says so. Use such a bind only on a network you trust.
- **Per-launch token.** A random secret is created on every start and printed once, in the URL. It is never written to
  a log. Opening the URL sets an `HttpOnly`, `SameSite=Strict` cookie and redirects to `/`, so the token leaves the
  address bar; every other route needs the cookie. Restarting the server invalidates old links.
- **`Host` check.** Requests whose `Host` header is not `localhost`, `127.0.0.1`, `[::1]` or the bound `--host` (with the
  port) are refused, which blocks DNS-rebinding attacks. `POST` routes accept only `application/json` bodies of up to
  64 KiB.
- **Nothing external.** The page loads no external script, style or font. Answers and data are HTML-escaped, and every
  response has `Cache-Control: no-store` and a restrictive `Content-Security-Policy`. Waitress access logging is off.
- **One conversation per server process.** Every tab shows and shares the same conversation, which is kept in memory
  only (a reload shows its text turns again; restarting the server starts over). Requests are **not queued**: while an
  answer or a sync is running, another chat, command or sync gets a "busy" error instead of waiting. The page's status
  line keeps working.

### `ask`

```text
llmopenfinance ask "Quanto gastei com delivery em outubro?" [--sync] [--sql/--no-sql]
```

Answers one question and exits. Useful in scripts.

### `sync`

```text
llmopenfinance sync [--force]
```

For every registered item, `sync` checks `GET /items/{id}`. It skips the item when `lastUpdatedAt` hasn't changed,
unless you pass `--force`. Otherwise it replaces the item's local data:

- accounts and their **full** transaction history;
- credit-card bills;
- investments and loans.

Failures are reported per item or product, and the sync never stops part-way. If a product fails with a temporary
error (network, 429 or 5xx), the item is not marked as synced, so the next `sync` downloads it again without
needing `--force`.

`sync`, `connect` and `items add/remove` need write access to the database. If another `llmopenfinance` session has
it open, `sync` prints a warning and the chat continues with the local data. `status` and `items list` open the
database read-only.

### `status`

Shows the database path, the last sync, row counts and every connection with its status and consent expiry date. On a
terminal the counts and the connections are tables; piped, they are plain lines (see [Look and feel](#look-and-feel)).

### `connect`

```text
llmopenfinance connect [--sandbox] [--sync/--no-sync]
```

Opens the Pluggy Connect widget (or **Teller Connect**, when `open_finance = "teller"`) on a loopback page. For Teller
the access token of each bank is saved to `<data_dir>/teller_tokens.json`; `--sandbox` applies to Pluggy only. See
[pluggy-setup.md](pluggy-setup.md) and [teller-setup.md](teller-setup.md).

### `items`

```text
llmopenfinance items add <id>... [--verify/--no-verify]
llmopenfinance items list
llmopenfinance items remove <id>
```

`add` validates each id with Pluggy when the credentials are available (it is refused for Teller: use `connect`). `remove` also deletes that item's local data.
`list` prints a table on a terminal and one plain line per connection otherwise.

### `config`, `models`, `describe`

```text
llmopenfinance config [--path] [--init]       # active configuration; --init writes ./config.toml with the defaults
llmopenfinance models [PROVIDER] [--json]     # models each LLM provider offers (no tokens spent)
llmopenfinance describe                       # machine-readable JSON: sources, commands, tools, config
```

## LLM providers

The assistant talks to the LLM only through [pyllmrouter](https://github.com/fortalbrz/pyllmrouter). `--provider` takes any
pyllmrouter provider name or alias (case-insensitive; `_` and spaces count as `-`):

| Provider | Backend | Needs | Data leaves the machine |
|---|---|---|---|
| `claude-agent-token` | Claude Agent SDK, long-lived token | `CLAUDE_CODE_OAUTH_TOKEN` | yes |
| `claude-agent-login` | Claude Agent SDK, Claude CLI login | `claude auth login` | yes |
| `anthropic` (alias `claude`) | Anthropic Messages API | `ANTHROPIC_API_KEY` | yes |
| `gemini` | Gemini API | `GEMINI_API_KEY` | yes |
| `antigravity` | Gemini through the Antigravity CLI (`agy`) | `agy` signed in | yes |
| `codex` | OpenAI Codex (ChatGPT plan or API key) | `codex login` | yes |
| `ollama` | Local Ollama server | a running server | no |
| `llamacpp` | Local llama.cpp `llama-server` | a running server | no |

How the provider is chosen:

1. `--provider`, or else `LLMOPENFINANCE_PROVIDER`. The option wins. An unknown name is rejected before anything else
   runs, with exit status 2 and the list of valid names. A known provider that cannot be used (no key, SDK missing,
   server down) is reported when the chat starts and the program exits with status 1.
2. With no provider, or `auto`, pyllmrouter looks at `LLMROUTER_PROVIDER` and otherwise probes the providers in the order
   of the table, using the first one that works. The banner shows which one it picked.

After the provider is created, the chat sends one small request to check it answers (the "Checking connection to ..."
line). `uv run pyllmrouter providers` explains why a provider is not available, and `uv run pyllmrouter describe` prints the
catalogue with every alias and variable.

The model comes from `--model`, then the provider's own variable (`OLLAMA_MODEL`, `CLAUDE_MODEL`, ...), then the
provider's default. When the backend picks its own model, the banner shows `default`.

pyllmrouter cannot pass Ollama's `num_ctx` (context size) or `think` options. The system prompt (instructions, tool
catalogue and snapshot) takes a few thousand tokens, so if a local model seems to forget the data or the tools, start the
Ollama server with a larger context, for example `OLLAMA_CONTEXT_LENGTH=16384`.

For a remote provider the chat prints a privacy notice (the snapshot and the tool rows go to that provider), and
`run_sql` is off unless you pass `--sql`. Prefer a local provider for private data.

Tools are called through a text protocol on top of pyllmrouter's plain chat, so every provider works the same way (see
[architecture](architecture.md#how-tools-are-called)). Large hosted models follow it reliably. Small local models
sometimes answer from the snapshot instead of calling tools, or write malformed calls. The system prompt forbids the
first, and a malformed call comes back to the model as an error so it can retry. If you still see invented numbers,
try a larger model.

## Example questions

- *Quais serviços eu assino? Quanto isso custa por ano?* (what do I subscribe to, and what does it cost per year?)
- *Quanto gasto por mês com compras online nos últimos 6 meses?* (monthly online shopping over the last 6 months?)
- *Quais foram as maiores despesas da semana passada?* (what were last week's largest expenses?)
- *Minha taxa de poupança está melhorando?* (is my savings rate improving?)
- *Como posso melhorar minhas finanças?* (how can I improve my finances?)
- *Quanto pago de juros e tarifas bancárias por mês?* (how much do I pay in interest and bank fees each month?)
- *Qual o total investido e onde?* (how much do I have invested, and where?)
