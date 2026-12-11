"""CLI behaviour tied to the Open Finance source (Pluggy / Teller), ``config`` and ``models``."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from llmopenfinance import __main__ as cli
from llmopenfinance.analytics import home_currency
from llmopenfinance.settings import Settings, TellerSettings, current, set_current
from llmopenfinance.teller import TellerTokenStore

runner = CliRunner()


@pytest.fixture
def teller(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """A Teller user in sandbox with an isolated data directory."""
    settings = Settings(
        open_finance="teller",
        data_dir=tmp_path,
        db_path=tmp_path / "t.duckdb",
        language="en",
        teller=TellerSettings(application_id="app_test"),
    )
    cli._apply_settings(settings)
    monkeypatch.chdir(tmp_path)
    return {"settings": settings, "tmp": tmp_path}


def invoke(*args: str, input: str | None = None):  # ruff: ignore[builtin-argument-shadowing]
    return runner.invoke(cli.app, list(args), input=input)


def test_apply_settings_sets_currency() -> None:
    cli._apply_settings(Settings(open_finance="teller"))
    assert home_currency() == "USD"
    assert current().open_finance == "teller"
    cli._apply_settings(Settings(open_finance="pluggy"))
    assert home_currency() == "BRL"


def test_open_finance_option_switches_source_and_rejects_unknown(tmp_path: Path) -> None:
    result = invoke("--db", str(tmp_path / "x.duckdb"), "--open-finance", "teller", "items", "list")
    assert result.exit_code == 0
    assert current().open_finance == "teller"
    assert home_currency() == "USD"
    bad = invoke("--open-finance", "plaid", "items", "list")
    assert bad.exit_code == 2
    assert "plaid" in bad.output


def test_teller_sync_without_credentials_names_the_variables(tmp_path: Path) -> None:
    cli._apply_settings(Settings(open_finance="teller", db_path=tmp_path / "x.duckdb"))
    out = invoke("sync").output
    assert "TELLER_APPLICATION_ID" in out
    assert "PLUGGY" not in out


def test_teller_items_add_is_refused(teller: dict[str, Any]) -> None:
    result = invoke("items", "add", "enr_1")
    assert result.exit_code == 1
    assert "connect" in result.output


def test_teller_connect_requires_credentials(tmp_path: Path) -> None:
    cli._apply_settings(Settings(open_finance="teller", db_path=tmp_path / "x.duckdb"))
    result = invoke("connect", "--no-sync")
    assert result.exit_code == 1
    assert "TELLER_APPLICATION_ID" in result.output


def test_teller_connect_saves_token_and_registers_enrollment(
    teller: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: dict[str, Any] = {}

    def fake_flow(application_id, environment, on_token, on_item, **_kw):
        seen.update(app=application_id, env=environment)
        on_token("enr_1", "tok_secret")
        on_item("enr_1")
        return ["enr_1"]

    monkeypatch.setattr("llmopenfinance.connect.run_teller_connect_flow", fake_flow)
    result = invoke("connect", "--no-sync")
    assert result.exit_code == 0, result.output
    assert seen == {"app": "app_test", "env": "sandbox"}
    assert TellerTokenStore(teller["settings"].teller_tokens_path).get("enr_1") == "tok_secret"
    assert "tok_secret" not in result.output
    assert "enr_1" in invoke("items", "list").output


def test_teller_connect_with_nothing_created_fails(teller: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("llmopenfinance.connect.run_teller_connect_flow", lambda *_a, **_k: [])
    assert invoke("connect", "--no-sync").exit_code == 1


def test_config_shows_values_and_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    set_current(Settings(open_finance="pluggy", db_path=tmp_path / "x.duckdb"))
    shown = invoke("config").output
    assert "open_finance" in shown
    assert "pluggy" in shown
    assert "llm.failover" in shown
    assert invoke("config", "--path").output.strip().endswith("config.toml")


def test_config_init_creates_a_loadable_file_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from llmopenfinance.settings import load_settings

    monkeypatch.chdir(tmp_path)
    set_current(Settings(source=None))
    first = invoke("config", "--init")
    assert first.exit_code == 0
    assert (tmp_path / "config.toml").is_file()
    assert load_settings(tmp_path / "config.toml", env={}).open_finance == "pluggy"
    (tmp_path / "config.toml").write_text("# mine\n", encoding="utf-8")
    invoke("config", "--init")
    assert (tmp_path / "config.toml").read_text(encoding="utf-8") == "# mine\n"


def test_models_lists_all_and_one_and_json(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("pyllmrouter.list_all_models", lambda: {"ollama": ["qwen3:8b"]})
    monkeypatch.setattr("pyllmrouter.list_models", lambda name: {name: ["m1"]})
    assert "qwen3:8b" in invoke("models").output
    assert "m1" in invoke("models", "gemini").output
    assert json.loads(invoke("models", "--json").output) == {"ollama": ["qwen3:8b"]}


def test_models_failure_is_reported(monkeypatch: pytest.MonkeyPatch) -> None:
    from pyllmrouter import LLMError

    def boom() -> dict:
        raise LLMError("no listing")

    monkeypatch.setattr("pyllmrouter.list_all_models", boom)
    result = invoke("models")
    assert result.exit_code == 1
    assert "no listing" in result.output


def test_describe_is_valid_json_with_sources_tools_and_commands() -> None:
    info = json.loads(invoke("describe").output)
    assert set(info["open_finance"]["sources"]) == {"pluggy", "teller"}
    assert "detect_subscriptions" in {tool["name"] for tool in info["tools"]}
    assert {"sync", "connect", "config", "models", "describe", "items add"} <= set(info["commands"])
