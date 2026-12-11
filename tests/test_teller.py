"""Tests for the Teller client, its normalisation and the provider factory (no network)."""

from __future__ import annotations

import base64
import json
import sys
from pathlib import Path

import httpx
import pytest

from llmopenfinance.constants import TELLER_PAGE_SIZE
from llmopenfinance.providers import (
    ProviderError,
    UnsupportedProductError,
    has_credentials,
    make_client,
    provider_currency,
)
from llmopenfinance.settings import Settings, TellerSettings, load_settings
from llmopenfinance.store import FinanceStore
from llmopenfinance.sync import sync_all
from llmopenfinance.teller import TellerClient, TellerError, TellerTokenStore, normalise_account, normalise_transaction

ACC = {
    "id": "acc_1",
    "enrollment_id": "enr_1",
    "institution": {"id": "chase", "name": "Chase"},
    "last_four": "1234",
    "name": "Everyday Checking",
    "type": "depository",
    "subtype": "checking",
    "currency": "USD",
}
CARD = {**ACC, "id": "acc_2", "name": "Sapphire", "type": "credit", "subtype": "credit_card"}


def tx(i: int, amount: str = "-12.30", **extra: object) -> dict:
    return {
        "id": f"txn_{i}",
        "account_id": "acc_1",
        "date": "2026-11-20",
        "description": "BLUE BOTTLE COFFEE",
        "amount": amount,
        "status": "posted",
        "type": "card_payment",
        "running_balance": None,
        "details": {"category": "dining", "counterparty": {"name": "Blue Bottle", "type": "organization"}},
        **extra,
    }


class Api:
    """Scriptable fake Teller API keyed by access token."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.revoked: set[str] = set()
        self.transactions: list[dict] = [tx(1), tx(2, "1500.00")]

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        token = base64.b64decode(request.headers["Authorization"].split()[1]).decode().split(":")[0]
        if token in self.revoked:
            return httpx.Response(403, json={"error": {"code": "enrollment.disconnected", "message": "gone"}})
        path = request.url.path
        if path == "/accounts":
            return httpx.Response(200, json=[ACC, CARD] if token == "tok_1" else [{**ACC, "id": "acc_9"}])
        if path.endswith("/balances"):
            return httpx.Response(200, json={"ledger": "100.50", "available": "90.00"})
        if path.endswith("/transactions"):
            from_id = request.url.params.get("from_id")
            rows = self.transactions
            if from_id:
                rows = rows[[f"{path.split('/')[2]}_{r['id']}" for r in rows].index(from_id) + 1 :]
            account = path.split("/")[2]
            page = [{**r, "id": f"{account}_{r['id']}"} for r in rows[: int(request.url.params.get("count", 250))]]
            return httpx.Response(200, json=page)
        return httpx.Response(404, json={"error": {"code": "not_found", "message": "nope"}})


def make(api: Api, tmp_path: Path, **kwargs) -> TellerClient:
    tokens = TellerTokenStore(tmp_path / "tokens.json")
    tokens.add("enr_1", "tok_1")
    tokens.add("enr_2", "tok_2")
    http = httpx.Client(transport=httpx.MockTransport(api), base_url="https://api.teller.io")
    return TellerClient("app_x", tokens, http=http, sleep=lambda _s: None, **kwargs)


def test_basic_auth_carries_token_and_accounts_are_normalised(tmp_path: Path) -> None:
    api = Api()
    with make(api, tmp_path) as client:
        accounts = client.list_accounts("enr_1")
    assert base64.b64decode(api.requests[0].headers["Authorization"].split()[1]) == b"tok_1:"
    bank, card = accounts
    assert (bank["type"], bank["subtype"], bank["balance"], bank["currencyCode"]) == (
        "BANK",
        "CHECKING_ACCOUNT",
        100.5,
        "USD",
    )
    assert bank["itemId"] == "enr_1"
    assert bank["marketingName"] == "Chase Everyday Checking"
    assert card["type"] == "CREDIT"
    assert card["creditData"] == {"availableCreditLimit": 90.0, "creditLimit": 190.5}


def test_transactions_paginate_and_normalise(tmp_path: Path) -> None:
    api = Api()
    api.transactions = [tx(i) for i in range(TELLER_PAGE_SIZE)] + [tx(999, "1500.00")]
    with make(api, tmp_path) as client:
        client.list_accounts("enr_1")
        rows = list(client.iter_transactions("acc_1"))
    assert len(rows) == TELLER_PAGE_SIZE + 1
    assert rows[0]["type"] == "DEBIT"
    assert rows[0]["category"] == "Eating out"
    assert rows[-1]["type"] == "CREDIT"
    assert rows[-1]["amount"] == pytest.approx(1500.0)
    assert [r.url.params.get("from_id") for r in api.requests if r.url.path.endswith("/transactions")] == [
        None,
        f"acc_1_txn_{TELLER_PAGE_SIZE - 1}",
    ]


@pytest.mark.parametrize(
    ("amount", "account_type", "expected"),
    [
        ("-12.30", "depository", "DEBIT"),
        ("2000.00", "depository", "CREDIT"),
        ("0.00", "depository", "CREDIT"),
        ("45.10", "credit", "DEBIT"),
        ("-45.10", "credit", "CREDIT"),
        (None, "depository", "CREDIT"),
        ("garbage", "depository", "CREDIT"),
    ],
)
def test_amount_sign_mapping_never_raises(amount: str | None, account_type: str, expected: str) -> None:
    out = normalise_transaction(tx(1, amount, running_balance=None), account_type)  # type: ignore[arg-type]
    assert out["type"] == expected
    assert isinstance(out["amount"], float)


def test_transaction_without_details_and_pending() -> None:
    out = normalise_transaction({"id": "t", "amount": "-1", "status": "pending", "details": None}, "depository")
    assert out["status"] == "PENDING"
    assert out["category"] is None
    assert "merchant" not in out
    assert not out["description"]


def test_normalise_account_without_balances() -> None:
    account = normalise_account({"id": "a", "type": "credit", "subtype": "credit_card"})
    assert account["balance"] is None
    assert "creditData" not in account
    assert account["currencyCode"] == "USD"


def test_balance_failure_only_empties_that_balance(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/balances"):
            return httpx.Response(500, json={})
        return httpx.Response(200, json=[ACC])

    tokens = TellerTokenStore(tmp_path / "t.json")
    tokens.add("enr_1", "tok_1")
    http = httpx.Client(transport=httpx.MockTransport(handler), base_url="https://api.teller.io")
    client = TellerClient("app", tokens, http=http, sleep=lambda _s: None, max_retries=0)
    assert client.list_accounts("enr_1")[0]["balance"] is None


def test_unsupported_products(tmp_path: Path) -> None:
    client = make(Api(), tmp_path)
    for call in (lambda: client.list_bills("a"), lambda: client.list_investments("i"), lambda: client.list_loans("i")):
        with pytest.raises(UnsupportedProductError):
            call()
    assert client.list_categories() == []


def test_retries_rate_limit_then_gives_up(tmp_path: Path) -> None:
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(429, headers={"Retry-After": "0"}, json={"error": {"code": "rate", "message": "slow"}})

    tokens = TellerTokenStore(tmp_path / "t.json")
    tokens.add("enr_1", "tok_1")
    http = httpx.Client(transport=httpx.MockTransport(handler), base_url="https://api.teller.io")
    client = TellerClient("app", tokens, http=http, sleep=lambda _s: None, max_retries=2)
    with pytest.raises(TellerError) as err:
        client.get_item("enr_1")
    assert len(calls) == 3
    assert err.value.status_code == 429
    assert err.value.code == "rate"


def test_transport_error_is_wrapped(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("boom tok_1")

    tokens = TellerTokenStore(tmp_path / "t.json")
    tokens.add("enr_1", "tok_1")
    http = httpx.Client(transport=httpx.MockTransport(handler), base_url="https://api.teller.io")
    client = TellerClient("app", tokens, http=http, sleep=lambda _s: None, max_retries=1)
    with pytest.raises(TellerError) as err:
        client.get_item("enr_1")
    assert "tok_1" not in str(err.value)


def test_missing_token_and_unlisted_account(tmp_path: Path) -> None:
    client = make(Api(), tmp_path)
    with pytest.raises(TellerError, match="connect the bank again"):
        client.get_item("enr_unknown")
    with pytest.raises(TellerError, match="unknown Teller account"):
        list(client.iter_transactions("acc_1"))


def test_revoked_enrollment_does_not_stop_the_others(tmp_path: Path) -> None:
    api = Api()
    api.revoked.add("tok_2")
    store = FinanceStore(tmp_path / "f.duckdb")
    store.add_item("enr_1")
    store.add_item("enr_2")
    with make(api, tmp_path) as client:
        report = sync_all(client, store)
    by_id = {r.item_id: r for r in report.results}
    assert by_id["enr_1"].ok
    assert by_id["enr_1"].counts["accounts"] == 2
    assert by_id["enr_1"].counts["transactions"] == 4  # two accounts x two rows
    assert not by_id["enr_2"].ok
    assert "403" in str(by_id["enr_2"].error)
    assert "tok_2" not in str(by_id["enr_2"].error)
    assert not by_id["enr_1"].warnings  # unsupported products are silent
    rows = store.con.execute("SELECT type, flow, currency_code FROM transactions WHERE account_id='acc_1'").fetchall()
    assert sorted(rows) == [("CREDIT", 1500.0, "USD"), ("DEBIT", -12.3, "USD")]
    store.close()


def test_token_store_roundtrip_and_permissions(tmp_path: Path) -> None:
    path = tmp_path / "sub" / "tokens.json"
    store = TellerTokenStore(path)
    assert store.ids() == []
    assert store.get("x") is None
    store.add("a", "ta")
    store.add("b", "tb")
    store.add("a", "ta2")
    assert store.ids() == ["a", "b"]
    assert store.get("a") == "ta2"
    if sys.platform != "win32":
        assert path.stat().st_mode & 0o777 == 0o600
    assert list(path.parent.glob(".teller-*")) == []  # no temp files left behind
    path.write_text("not json", encoding="utf-8")
    assert store.ids() == []
    path.write_text("[1]", encoding="utf-8")
    assert store.ids() == []


def _settings(tmp_path: Path, **teller: str) -> Settings:
    return Settings(open_finance="teller", data_dir=tmp_path, teller=TellerSettings(**teller))


def test_from_settings_requires_app_id_and_cert_outside_sandbox(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="TELLER_APPLICATION_ID"):
        TellerClient.from_settings(_settings(tmp_path))
    with pytest.raises(ValueError, match="TELLER_CERT_PATH"):
        TellerClient.from_settings(_settings(tmp_path, application_id="app_x", environment="production"))
    client = TellerClient.from_settings(_settings(tmp_path, application_id="app_x"))
    assert client.application_id == "app_x"
    client.close()


def test_has_credentials_and_factory(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)  # no ./config.toml
    assert not has_credentials(_settings(tmp_path), {})
    assert has_credentials(_settings(tmp_path, application_id="app_x"), {})
    cert, key = tmp_path / "c.pem", tmp_path / "k.pem"
    prod = _settings(tmp_path, application_id="app_x", environment="production", cert_path=str(cert), key_path=str(key))
    assert not has_credentials(prod, {})
    cert.write_text("c")
    key.write_text("k")
    assert has_credentials(prod, {})
    pluggy = load_settings(env={"LLMOPENFINANCE_HOME": str(tmp_path)})
    assert not has_credentials(pluggy, {})
    assert has_credentials(pluggy, {"PLUGGY_USERNAME": "a", "PLUGGY_PASSWORD": "b"})
    assert provider_currency("teller") == "USD"
    assert provider_currency("pluggy") == "BRL"
    teller_client = make_client(_settings(tmp_path, application_id="app_x"))
    assert isinstance(teller_client, TellerClient)
    teller_client.close()


def test_error_types() -> None:
    assert issubclass(TellerError, ProviderError)
    assert issubclass(UnsupportedProductError, ProviderError)
    from llmopenfinance.pluggy import PluggyError

    assert issubclass(PluggyError, ProviderError)
    assert json.dumps(PluggyError("x", 5).status_code) == "5"
