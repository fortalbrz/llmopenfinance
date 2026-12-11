# Connecting US banks with Teller

[Teller](https://teller.io/) is the Open Finance source for the **North American market** (`open_finance = "teller"`).
Pluggy remains the source for Brazil: see [pluggy-setup.md](pluggy-setup.md). Both feed the same local DuckDB store,
so the assistant, its tools and its numbers work the same way.

## What Teller gives you (and what it does not)

| Data | Teller | Notes |
|---|---|---|
| Accounts | yes | checking, savings, credit cards; balances come from a second call per account |
| Transactions | yes | full history, newest first; `amount` is a signed string; `pending` and `posted` |
| Card bills (statements) | no | synced as "not offered" (silent, not an error) |
| Investments, loans | no | same |
| Category tree | no | categories arrive on each transaction and are mapped to the local categoriser |

Currency is USD; money is shown as `$1,234.56` and "today" follows US Eastern time.

## Step 1: create a Teller application

1. Sign up at [teller.io](https://teller.io/) and create an application in the dashboard.
2. Copy the **application id** (`app_...`).
3. For **real banks** (`development` or `production` environment) download the application's **mTLS client
   certificate and private key** (two PEM files). Teller requires mTLS for every API request that touches end-user
   data outside `sandbox`.

## Step 2: configure

Secrets and paths go in `.env`; everything else in `config.toml` (see [configuration.md](configuration.md)).

```dotenv
# .env
TELLER_APPLICATION_ID=app_xxxxxxxx
TELLER_ENVIRONMENT=development          # sandbox | development | production
TELLER_CERT_PATH=~/.teller/certificate.pem
TELLER_KEY_PATH=~/.teller/private_key.pem
```

```toml
# config.toml
open_finance = "teller"
language = "en"
```

`sandbox` needs only the application id and uses Teller's test banks. Check what is active with
`llmopenfinance config`; it reports whether the credentials are complete.

## Step 3: connect your bank

```powershell
uv run llmopenfinance connect
```

This opens **Teller Connect** in your browser on a loopback page (`http://127.0.0.1:<port>/<secret>`). Sign in to your
bank in the widget. When it succeeds:

- the **access token** of that bank connection (an *enrollment*) is saved to `<data_dir>/teller_tokens.json` (mode 0600
  on Linux/macOS; on Windows the file inherits your user profile's permissions, so keep the profile private). Teller has **no endpoint to list tokens**, so losing this file means connecting again;
- the enrollment id is registered as an item and the first sync runs (skip it with `--no-sync`).

Tokens are never printed, logged or placed in the page text. `llmopenfinance items add` is not available for Teller (an
enrollment id alone cannot read data).

## Step 4: sync and chat

```powershell
uv run llmopenfinance sync        # accounts, balances, full transaction history
uv run llmopenfinance             # chat
```

A revoked or expired enrollment (HTTP 401/403) fails **that item only**; the sync continues with the others and tells you
to connect the bank again. Reconnecting creates a **new** enrollment next to the dead one: remove the old one with
`llmopenfinance items remove <enrollment id>` (this also deletes its stored token).

Teller data lives in its own database file, `<data_dir>/finance-teller.duckdb` (Pluggy keeps `finance.duckdb`), so BRL and
USD are never mixed. If you point both at the same file with `--db`, the sync refuses to run.

## How Teller data is mapped

The client (`teller.py`) converts Teller JSON to the Pluggy-shaped dicts the store already reads.

| Teller | Local |
|---|---|
| `type` `depository` / `credit` | account `BANK` / `CREDIT`; subtype `CHECKING_ACCOUNT`, `SAVINGS_ACCOUNT`, `CREDIT_CARD` |
| `/balances` `ledger` (else `available`) | account balance |
| credit `available` | `availableCreditLimit`; `creditLimit = ledger + available` |
| `amount` (depository) negative / positive | money out `DEBIT` / money in `CREDIT` |
| `amount` (credit card) positive / negative | charge `DEBIT` / payment or refund `CREDIT` |
| `details.category` (`dining`, `groceries`, ...) | the equivalent English Pluggy category, then the usual pt-BR local category |
| `details.counterparty.name` | merchant |
| `status` `pending` / `posted` | `PENDING` / `POSTED` |

> **Verify against your data.** The credit-card sign convention above follows Teller's documentation and has only been
> tested with mocked responses. If spending on your card shows up as income, the sign mapping in
> `teller.normalise_transaction` is the one place to change.

## Limits and notes

- Rate limits (429) and 5xx answers are retried with backoff; every transaction page is 250 rows.
- Teller returns no `lastUpdatedAt`, so every sync downloads the full history (cheap at personal volumes).
- Keep `teller_tokens.json`, the certificate and the key private; none of them belongs in git.
