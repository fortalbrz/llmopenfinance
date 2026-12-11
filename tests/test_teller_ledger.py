"""Teller data through the real store: what counts as spending, source guard, token and certificate handling."""

from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from llmopenfinance import __main__ as cli
from llmopenfinance.analytics import set_home_currency
from llmopenfinance.session import source_mismatch
from llmopenfinance.settings import Settings, TellerSettings, set_current
from llmopenfinance.store import FinanceStore, transaction_row
from llmopenfinance.teller import TellerClient, TellerTokenStore, normalise_transaction

runner = CliRunner()


def tx(i: int, amount: str, tx_type: str, description: str, category: str = "general", who: str | None = None) -> dict:
    return {
        "id": f"txn_{i}",
        "date": "2026-11-20",
        "description": description,
        "amount": amount,
        "status": "posted",
        "type": tx_type,
        "details": {"category": category, "counterparty": {"name": who}},
    }


def load(store: FinanceStore, account_id: str, account_type: str, rows: list[dict]) -> None:
    normalised = [normalise_transaction(r, account_type) for r in rows]
    store.replace_transactions(
        account_id,
        [transaction_row(t, account_id, "enr_1", "CREDIT" if account_type == "credit" else "BANK") for t in normalised],
    )


def test_transfers_and_card_payments_are_not_spending(tmp_path: Path) -> None:
    """Checking, card, card payment (both sides) and own-account transfer: only real purchases are spending."""
    store = FinanceStore(tmp_path / "t.duckdb")
    load(
        store,
        "acc_checking",
        "depository",
        [
            tx(1, "-12.30", "card_payment", "BLUE BOTTLE COFFEE", "dining"),
            tx(2, "2000.00", "ach", "ACME PAYROLL", "income"),
            tx(3, "-500.00", "transfer", "Transfer to Savings", who="YOURSELF"),
            tx(4, "-200.00", "ach", "CHASE CREDIT CRD AUTOPAY"),
            tx(5, "-75.00", "transfer", "Zelle to Bob", who="Bob"),
        ],
    )
    load(
        store,
        "acc_card",
        "credit",
        [
            tx(10, "45.10", "card_payment", "WHOLE FOODS", "groceries"),
            tx(11, "-200.00", "payment", "PAYMENT THANK YOU"),
            tx(12, "-9.99", "refund", "AMAZON REFUND", "shopping"),
        ],
    )
    kinds = {
        row[0]: (row[1], row[2])
        for row in store.con.execute("SELECT description, kind, flow FROM transactions").fetchall()
    }
    assert kinds["BLUE BOTTLE COFFEE"] == ("expense", pytest.approx(-12.30))
    assert kinds["WHOLE FOODS"] == ("expense", pytest.approx(-45.10))
    assert kinds["ACME PAYROLL"][0] == "income"
    assert kinds["Transfer to Savings"][0] == "transfer"  # own account
    assert kinds["CHASE CREDIT CRD AUTOPAY"][0] == "transfer"  # card payment, checking side
    assert kinds["PAYMENT THANK YOU"][0] == "transfer"  # card payment, card side
    assert kinds["AMAZON REFUND"][0] == "refund"
    assert kinds["Zelle to Bob"][0] == "expense"  # paying another person IS spending
    row = store.con.execute("SELECT -SUM(flow) FROM transactions WHERE kind = 'expense'").fetchone()
    assert row is not None
    assert row[0] == pytest.approx(12.30 + 45.10 + 75.00)
    store.close()


def test_transaction_type_decides_the_category() -> None:
    fee = normalise_transaction(tx(1, "-3.00", "fee", "MONTHLY FEE"), "depository")
    interest = normalise_transaction(tx(2, "-1.00", "interest", "INTEREST CHARGE"), "credit")
    assert fee["category"] == "Bank fees"
    assert interest["category"] == "Interests charged"


def test_token_remove(tmp_path: Path) -> None:
    tokens = TellerTokenStore(tmp_path / "t.json")
    tokens.add("a", "ta")
    tokens.add("b", "tb")
    assert tokens.remove("a") is True
    assert tokens.remove("a") is False
    assert tokens.ids() == ["b"]


def _selfsigned(tmp_path: Path) -> tuple[Path, Path]:
    pytest.importorskip("cryptography")
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "test")])
    now = dt.datetime.now(dt.UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now)
        .not_valid_after(now + dt.timedelta(days=1))
        .sign(key, hashes.SHA256())
    )
    cert_path, key_path = tmp_path / "cert.pem", tmp_path / "key.pem"
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL, serialization.NoEncryption()
        )
    )
    return cert_path, key_path


def test_mtls_client_builds_with_a_real_certificate(tmp_path: Path) -> None:
    cert, key = _selfsigned(tmp_path)
    settings = Settings(
        open_finance="teller",
        data_dir=tmp_path,
        teller=TellerSettings(application_id="app_x", environment="production", cert_path=str(cert), key_path=str(key)),
    )
    client = TellerClient.from_settings(settings)
    client.close()


def test_bad_certificate_is_a_configuration_error(tmp_path: Path) -> None:
    cert, key = tmp_path / "c.pem", tmp_path / "k.pem"
    cert.write_text("not a certificate")
    key.write_text("not a key")
    settings = Settings(
        open_finance="teller",
        data_dir=tmp_path,
        teller=TellerSettings(application_id="app_x", environment="production", cert_path=str(cert), key_path=str(key)),
    )
    with pytest.raises(ValueError, match="mTLS certificate"):
        TellerClient.from_settings(settings)
    missing = Settings(
        open_finance="teller",
        data_dir=tmp_path,
        teller=TellerSettings(
            application_id="app_x", environment="production", cert_path=str(tmp_path / "no.pem"), key_path=str(key)
        ),
    )
    with pytest.raises(ValueError, match="mTLS certificate"):
        TellerClient.from_settings(missing)


def test_connect_reports_a_bad_certificate_instead_of_crashing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cert, key = tmp_path / "c.pem", tmp_path / "k.pem"
    cert.write_text("x")
    key.write_text("x")
    cli._apply_settings(
        Settings(
            open_finance="teller",
            data_dir=tmp_path,
            db_path=tmp_path / "x.duckdb",
            teller=TellerSettings(
                application_id="app_x", environment="production", cert_path=str(cert), key_path=str(key)
            ),
        )
    )
    monkeypatch.undo()  # keep the autouse fixtures' isolation, but use the real client factory
    result = runner.invoke(cli.app, ["connect", "--no-sync"])
    assert result.exit_code == 1
    assert "mTLS certificate" in result.output


def test_each_source_gets_its_own_database_file(tmp_path: Path) -> None:
    base = Settings(data_dir=tmp_path, db_path=tmp_path / "finance.duckdb")
    assert base.with_open_finance("teller").db_path == tmp_path / "finance-teller.duckdb"
    explicit = Settings(data_dir=tmp_path, db_path=tmp_path / "mine.duckdb", db_explicit=True)
    assert explicit.with_open_finance("teller").db_path == tmp_path / "mine.duckdb"


def test_source_guard_refuses_a_database_of_the_other_source(tmp_path: Path) -> None:
    set_home_currency("BRL")
    set_current(Settings(open_finance="pluggy"))
    legacy = FinanceStore(tmp_path / "legacy.duckdb")
    legacy.add_item("item-1")  # a database that predates the guard: items but no record = Pluggy
    assert source_mismatch(legacy) is None
    assert legacy.get_meta("open_finance") == "pluggy"
    set_current(Settings(open_finance="teller"))
    message = source_mismatch(legacy)
    assert message is not None
    assert "pluggy" in message
    assert "teller" in message
    legacy.close()
    fresh = FinanceStore(tmp_path / "fresh.duckdb")
    assert source_mismatch(fresh) is None
    assert fresh.get_meta("open_finance") == "teller"
    fresh.close()


def test_sync_refuses_a_mismatched_database(tmp_path: Path) -> None:
    db = tmp_path / "shared.duckdb"
    with FinanceStore(db) as store:
        store.add_item("item-1")
    cli._apply_settings(Settings(open_finance="teller", db_path=db, teller=TellerSettings(application_id="app_x")))
    result = runner.invoke(cli.app, ["--db", str(db), "sync"])
    assert result.exit_code == 1
    assert "USD" in result.output


def test_items_remove_deletes_the_teller_token(tmp_path: Path) -> None:
    settings = Settings(
        open_finance="teller",
        data_dir=tmp_path,
        db_path=tmp_path / "t.duckdb",
        teller=TellerSettings(application_id="app_x"),
    )
    cli._apply_settings(settings)
    tokens = TellerTokenStore(settings.teller_tokens_path)
    tokens.add("enr_1", "tok")
    with FinanceStore(settings.db_path) as store:
        store.add_item("enr_1")
    result: Any = runner.invoke(cli.app, ["items", "remove", "enr_1"])
    assert result.exit_code == 0
    assert tokens.get("enr_1") is None
