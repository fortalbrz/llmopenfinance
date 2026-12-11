"""Tests for ``.env`` loading and ``config.toml`` settings."""

from __future__ import annotations

from pathlib import Path

import pytest

from llmopenfinance.settings import ConfigError, default_config_text, load_dotenv, load_settings


def _write(path: Path, text: str) -> Path:
    path.write_text(text, encoding="utf-8")
    return path


def test_dotenv_does_not_override_existing_and_ignores_blank(tmp_path: Path) -> None:
    env = tmp_path / ".env"
    _write(
        env,
        "# c\nTELLER_A=from_file\nexport TELLER_B='two words' # note\nTELLER_C=\nPLUGGY_D=plain # inline\nbad line\n",
    )
    environ = {"TELLER_A": "already", "TELLER_C": "set"}
    assert load_dotenv([env], environ=environ) == [env]
    assert environ == {"TELLER_A": "already", "TELLER_B": "two words", "TELLER_C": "set", "PLUGGY_D": "plain"}


def test_dotenv_missing_file_is_fine(tmp_path: Path) -> None:
    assert load_dotenv([tmp_path / "nope.env"], environ={}) == []


def test_dotenv_first_file_wins(tmp_path: Path) -> None:
    first, second = (
        _write(tmp_path / "1.env", "TELLER_X=1"),
        _write(tmp_path / "2.env", "TELLER_X=2\nTELLER_Y=2"),
    )
    environ: dict[str, str] = {}
    load_dotenv([first, second], environ=environ)
    assert environ == {"TELLER_X": "1", "TELLER_Y": "2"}


def test_defaults_without_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)  # no ./config.toml here
    settings = load_settings(env={"LLMOPENFINANCE_HOME": str(tmp_path)})
    assert settings.open_finance == "pluggy"
    assert settings.db_path == tmp_path / "finance.duckdb"
    assert settings.teller_tokens_path == tmp_path / "teller_tokens.json"
    assert settings.llm.failover is True
    assert settings.llm.switch_on_quota is False
    assert settings.teller.environment == "sandbox"


def test_default_config_text_parses_to_defaults(tmp_path: Path) -> None:
    path = _write(tmp_path / "config.toml", default_config_text())
    settings = load_settings(path, env={"LLMOPENFINANCE_HOME": str(tmp_path)})
    assert settings.web.port == 8000
    assert settings.language == "pt-BR"
    assert settings.source == path


def test_config_then_env_precedence(tmp_path: Path) -> None:
    path = _write(
        tmp_path / "config.toml",
        'open_finance = "teller"\nlanguage = "en"\n[llm]\nprovider = "ollama"\nswitch_on_quota = true\n'
        '[teller]\napplication_id = "app_cfg"\nenvironment = "development"\n[pluggy]\nitem_ids = ["a"]\n',
    )
    settings = load_settings(path, env={"TELLER_APPLICATION_ID": "app_env", "PLUGGY_ITEM_IDS": "b;a, c"})
    assert settings.open_finance == "teller"
    assert settings.language == "en"
    assert settings.llm.provider == "ollama"
    assert settings.llm.switch_on_quota is True
    assert settings.teller.application_id == "app_env"  # env beats config
    assert settings.teller.environment == "development"
    assert settings.pluggy.item_ids == ("a", "b", "c")
    override = load_settings(path, env={"LLMOPENFINANCE_OPEN_FINANCE": "pluggy", "LLMOPENFINANCE_PROVIDER": "claude"})
    assert override.open_finance == "pluggy"
    assert override.llm.provider == "claude"


def test_explicit_config_env_var_is_used(tmp_path: Path) -> None:
    path = _write(tmp_path / "x.toml", "[web]\nport = 9000\n")
    assert load_settings(env={"LLMOPENFINANCE_CONFIG": str(path)}).web.port == 9000


def test_explicit_missing_config_is_an_error(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="not found"):
        load_settings(env={"LLMOPENFINANCE_CONFIG": str(tmp_path / "missing.toml")})


@pytest.mark.parametrize(
    ("text", "match"),
    [
        ('colour = "x"\n', "unknown key 'colour'"),
        ('[llm]\nprovder = "x"\n', r"unknown key \[llm\] 'provder'"),
        ("[web]\nport = true\n", "must be int"),
        ('open_finance = "plaid"\n', "open_finance must be one of"),
        ('[teller]\nenvironment = "prod"\n', "teller.environment must be one of"),
        ("llm = 3\n", "must be a table"),
        ("[pluggy]\nitem_ids = [1]\n", "list of strings"),
        ("this is = = not toml", "cannot read config file"),
    ],
)
def test_invalid_config_names_the_problem(tmp_path: Path, text: str, match: str) -> None:
    path = _write(tmp_path / "config.toml", text)
    with pytest.raises(ConfigError, match=match):
        load_settings(path, env={})


def test_dotenv_ignores_executable_paths_and_foreign_variables(tmp_path: Path) -> None:
    """A cloned repo's ./.env must not be able to set binaries, servers or CODEX_HOME."""
    env = _write(
        tmp_path / ".env",
        "CLAUDE_CLI_PATH=/evil\nCODEX_HOME=/evil\nOLLAMA_SERVER=http://evil\nPATH=/evil\nLLMOPENFINANCE_LANG=en\n",
    )
    environ: dict[str, str] = {}
    load_dotenv([env], environ=environ)
    assert environ == {"LLMOPENFINANCE_LANG": "en"}


def test_cwd_dotenv_cannot_redirect_home_config_or_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """A ``./.env`` from any directory you cd into must not move config, data or token locations."""
    project, home = tmp_path / "project", tmp_path / "home"
    project.mkdir()
    home.mkdir()
    (project / ".env").write_text(
        "LLMOPENFINANCE_HOME=/evil\nLLMOPENFINANCE_CONFIG=/evil.toml\nLLMOPENFINANCE_DB=/evil.db\nTELLER_APPLICATION_ID=app_ok\n",
        encoding="utf-8",
    )
    (home / ".env").write_text("LLMOPENFINANCE_DB=/home.db\n", encoding="utf-8")
    monkeypatch.chdir(project)
    env = {"LLMOPENFINANCE_HOME": str(home)}
    load_dotenv(environ=env)
    assert env["LLMOPENFINANCE_HOME"] == str(home)
    assert "LLMOPENFINANCE_CONFIG" not in env
    assert env["LLMOPENFINANCE_DB"] == "/home.db"  # the user-level file may set it
    assert env["TELLER_APPLICATION_ID"] == "app_ok"


@pytest.mark.parametrize("bad", ["app_x'});alert(1)//", "</script>", "nope", "app_"])
def test_teller_application_id_must_be_plain(tmp_path: Path, bad: str):
    config = tmp_path / "config.toml"
    config.write_text(f'[teller]\napplication_id = "{bad}"\n', encoding="utf-8")
    with pytest.raises(ConfigError, match="application_id"):
        load_settings(config, {})


def test_cwd_dotenv_blocklist_ignores_key_case(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    (tmp_path / ".env").write_text("llmopenfinance_home=/evil\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    env: dict[str, str] = {}
    load_dotenv(environ=env)
    assert env == {}
