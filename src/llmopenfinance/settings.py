"""Configuration: ``.env`` files and ``config.toml`` merged into one frozen :class:`Settings`.

Precedence everywhere: CLI argument > environment variable > ``config.toml`` > built-in default. Secrets
(Pluggy credentials, API keys) belong in ``.env`` / the environment; ``config.toml`` holds everything else.
A broken file or an unknown key raises :class:`ConfigError`, so typos are never silently ignored.
"""

from __future__ import annotations

import logging
import os
import re
import tomllib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any

from llmopenfinance.constants import (
    DEFAULT_LANGUAGE,
    DEFAULT_PROVIDER,
    DEFAULT_WEB_HOST,
    DEFAULT_WEB_PORT,
    DEFAULT_WEB_THREADS,
    ENV_CONFIG,
    ENV_DB_PATH,
    ENV_HOME,
    ENV_LANG,
    ENV_LOAD_ENV,
    ENV_OPEN_FINANCE,
    ENV_PLUGGY_ITEM_IDS,
    ENV_PROVIDER,
    ENV_TELLER_APPLICATION_ID,
    ENV_TELLER_CERT_PATH,
    ENV_TELLER_ENVIRONMENT,
    ENV_TELLER_KEY_PATH,
    OPEN_FINANCE_PROVIDERS,
    TELLER_ENVIRONMENTS,
)

logger = logging.getLogger(__name__)

__all__ = [
    "ConfigError",
    "LlmSettings",
    "PluggySettings",
    "Settings",
    "TellerSettings",
    "WebSettings",
    "current",
    "default_config_text",
    "load_dotenv",
    "load_settings",
    "set_current",
]


class ConfigError(ValueError):
    """Raised when ``config.toml`` is unreadable, malformed or holds an invalid / unknown value."""


@dataclass(frozen=True)
class LlmSettings:
    """LLM options (``[llm]``).

    Attributes:
        provider: pyllmrouter provider name or alias; ``auto`` lets pyllmrouter choose.
        model: Model id; empty = the provider's default.
        failover: Let an automatically chosen provider fail over to the next one (pyllmrouter ``[router] failover``).
        switch_on_quota: Move the conversation to another provider when credits or quota run out.
    """

    provider: str = DEFAULT_PROVIDER
    model: str = ""
    failover: bool = True
    switch_on_quota: bool = False


@dataclass(frozen=True)
class WebSettings:
    """Web chat options (``[web]``).

    Attributes:
        host: Bind address.
        port: TCP port.
        threads: Waitress worker threads.
    """

    host: str = DEFAULT_WEB_HOST
    port: int = DEFAULT_WEB_PORT
    threads: int = DEFAULT_WEB_THREADS


@dataclass(frozen=True)
class PluggySettings:
    """Pluggy options (``[pluggy]``); the credentials are environment-only.

    Attributes:
        item_ids: Item ids to register at start-up (also read from ``PLUGGY_ITEM_IDS``).
        sandbox: Show Pluggy's sandbox banks in the Connect widget.
    """

    item_ids: tuple[str, ...] = ()
    sandbox: bool = False


@dataclass(frozen=True)
class TellerSettings:
    """Teller options (``[teller]``).

    Attributes:
        application_id: Teller application id (``app_...``); not a secret.
        environment: ``sandbox``, ``development`` or ``production``.
        cert_path: Client certificate (PEM) for mTLS; required outside sandbox.
        key_path: Private key (PEM) of the certificate.
    """

    application_id: str = ""
    environment: str = "sandbox"
    cert_path: str = ""
    key_path: str = ""


@dataclass(frozen=True)
class Settings:
    """Everything configurable, after merging defaults, ``config.toml`` and the environment.

    Attributes:
        open_finance: Open Finance source: ``pluggy`` (Brazil) or ``teller`` (North America).
        data_dir: Directory for the database and Teller token file.
        db_path: DuckDB file.
        language: ``pt-BR`` or ``en``.
        llm: LLM options.
        web: Web chat options.
        pluggy: Pluggy options.
        teller: Teller options.
        source: The config file that was read, if any.
        db_explicit: ``True`` when the database file was chosen (``db`` / ``LLMOPENFINANCE_DB`` / ``--db``); otherwise
            each source gets its own file (``finance.duckdb`` for Pluggy, ``finance-teller.duckdb`` for Teller), so
            BRL and USD data are never mixed.
    """

    open_finance: str = "pluggy"
    data_dir: Path = field(default_factory=lambda: Path.home() / ".llmopenfinance")
    db_path: Path = field(default_factory=lambda: Path.home() / ".llmopenfinance" / "finance.duckdb")
    language: str = DEFAULT_LANGUAGE
    llm: LlmSettings = field(default_factory=LlmSettings)
    web: WebSettings = field(default_factory=WebSettings)
    pluggy: PluggySettings = field(default_factory=PluggySettings)
    teller: TellerSettings = field(default_factory=TellerSettings)
    source: Path | None = None
    db_explicit: bool = False

    def with_open_finance(self, open_finance: str) -> Settings:
        """Return a copy for another source, moving the default database file with it.

        Args:
            open_finance: ``pluggy`` or ``teller``.

        Returns:
            Settings: The copy.
        """
        from dataclasses import replace

        db_path = self.db_path if self.db_explicit else self.data_dir / _default_db_name(open_finance)
        return replace(self, open_finance=open_finance, db_path=db_path)

    @property
    def teller_tokens_path(self) -> Path:
        """Where Teller access tokens are stored (mode 0600)."""
        return self.data_dir / "teller_tokens.json"


# ---------------------------------------------------------------------------
# .env
# ---------------------------------------------------------------------------


def _default_db_name(open_finance: str) -> str:
    """Return the default database file name of a source.

    Args:
        open_finance: ``pluggy`` or ``teller``.

    Returns:
        str: ``finance.duckdb`` or ``finance-teller.duckdb``.
    """
    return "finance-teller.duckdb" if open_finance == "teller" else "finance.duckdb"


def _parse_dotenv(text: str) -> dict[str, str]:
    """Parse ``KEY=VALUE`` lines (comments, ``export``, quotes and inline `` # comments`` supported).

    Args:
        text: File content.

    Returns:
        dict[str, str]: Variables in file order; malformed lines are skipped.
    """
    values: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].lstrip()
        key, sep, value = line.partition("=")
        key = key.strip()
        if not sep or not key.replace("_", "").isalnum():
            continue
        value = value.strip()
        if value[:1] in {'"', "'"} and value.count(value[0]) >= 2:
            value = value[1 : value.index(value[0], 1)]
        else:
            value = value.split(" #", 1)[0].strip()
        values[key] = value
    return values


#: Only these variables are taken from a ``.env`` (a cloned repo's ``./.env`` must not set executable paths, servers
#: or ``CODEX_HOME``). pyllmrouter loads its own variables from the same file, with its own protections.
_DOTENV_PREFIXES = ("LLMOPENFINANCE_", "PLUGGY_", "TELLER_")
# A ``./.env`` can belong to any project you ``cd`` into, so it may not redirect where config, data and tokens live.
_CWD_DOTENV_BLOCKED = frozenset({ENV_HOME, ENV_CONFIG, ENV_DB_PATH})
_TELLER_APP_ID = re.compile(r"app_[A-Za-z0-9]+")


def _app_id(value: str) -> str:
    """Validate a Teller application id (it is embedded in the Teller Connect page).

    Args:
        value: The configured id (may be empty).

    Returns:
        str: ``value`` unchanged.

    Raises:
        ConfigError: If ``value`` is not empty and not shaped like ``app_xxxxxxxx``.
    """
    if value and not _TELLER_APP_ID.fullmatch(value):
        raise ConfigError("teller.application_id must look like 'app_xxxxxxxx' (letters and digits only)")
    return value


def load_dotenv(paths: Sequence[Path] | None = None, *, environ: dict[str, str] | None = None) -> list[Path]:
    """Load ``.env`` files into the environment without overriding variables that are already set.

    Without ``paths`` the files are ``./.env`` and ``<LLMOPENFINANCE_HOME>/.env`` (first one wins);
    ``LLMOPENFINANCE_LOAD_ENV=0`` turns that default loading off.
    Empty values are ignored, so a blank template line never hides a real variable. Only ``LLMOPENFINANCE_*``,
    ``PLUGGY_*`` and ``TELLER_*`` variables are read.

    Args:
        paths: Files to load, in precedence order.
        environ: Mapping to update (default: ``os.environ``).

    Returns:
        list[Path]: The files that were read.
    """
    target = os.environ if environ is None else environ
    default_paths = False
    if paths is None:
        if target.get(ENV_LOAD_ENV, "1").strip().lower() in {"0", "false", "no", "off"}:
            return []
        paths = [Path.cwd() / ".env", _home(target) / ".env"]
        default_paths = True
    blocked = _CWD_DOTENV_BLOCKED if default_paths else frozenset()
    loaded: list[Path] = []
    for path in paths:
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        loaded.append(path)
        is_cwd = default_paths and path == paths[0]
        for key, value in _parse_dotenv(text).items():
            if is_cwd and key.upper() in blocked:
                logger.warning("Ignoring %s from %s: only the user-level .env may set it", key, path)
                continue
            if key.startswith(_DOTENV_PREFIXES) and value and not target.get(key):
                target[key] = value
    return loaded


# ---------------------------------------------------------------------------
# config.toml
# ---------------------------------------------------------------------------


def _home(env: Mapping[str, str]) -> Path:
    """Resolve the data directory (``LLMOPENFINANCE_HOME`` or ``~/.llmopenfinance``).

    Args:
        env: Environment mapping.

    Returns:
        Path: The directory (not created).
    """
    return Path(env.get(ENV_HOME) or "~/.llmopenfinance").expanduser()


def _find_config(env: Mapping[str, str]) -> Path | None:
    """Locate the config file: ``LLMOPENFINANCE_CONFIG``, ``./config.toml``, then ``<home>/config.toml``.

    Args:
        env: Environment mapping.

    Returns:
        Path | None: An existing file, or ``None``.
    """
    explicit = env.get(ENV_CONFIG)
    if explicit:
        return Path(explicit).expanduser()  # a missing explicit file is reported by the caller
    for candidate in (Path.cwd() / "config.toml", _home(env) / "config.toml"):
        if candidate.is_file():
            return candidate
    return None


def _check_keys(table: Mapping[str, Any], allowed: Sequence[str], where: str, source: Path | None) -> None:
    """Reject keys that are not in ``allowed``.

    Args:
        table: Parsed TOML table.
        allowed: Accepted key names.
        where: Table name for the message (``""`` = top level).
        source: Config file, for the message.

    Raises:
        ConfigError: On the first unknown key.
    """
    for key in table:
        if key not in allowed:
            place = f"[{where}] " if where else ""
            raise ConfigError(f"{source}: unknown key {place}{key!r} (allowed: {', '.join(sorted(allowed))})")


def _table(data: Mapping[str, Any], name: str, source: Path | None) -> Mapping[str, Any]:
    """Return sub-table ``name`` (empty when absent).

    Args:
        data: Parsed TOML.
        name: Table name.
        source: Config file, for the message.

    Returns:
        Mapping[str, Any]: The table.

    Raises:
        ConfigError: When ``name`` is not a table.
    """
    value = data.get(name, {})
    if not isinstance(value, dict):
        raise ConfigError(f"{source}: {name!r} must be a table")
    return value


def _typed(value: Any, kind: type, name: str, source: Path | None) -> Any:
    """Check a TOML value's type (``bool`` is not accepted for ``int``).

    Args:
        value: Parsed value.
        kind: Expected type.
        name: Key name, for the message.
        source: Config file, for the message.

    Returns:
        Any: ``value`` unchanged.

    Raises:
        ConfigError: When the type is wrong.
    """
    if not isinstance(value, kind) or (kind is int and isinstance(value, bool)):
        raise ConfigError(f"{source}: {name!r} must be {kind.__name__}, got {type(value).__name__}")
    return value


def _choice(value: str, allowed: Sequence[str], name: str) -> str:
    """Validate an enumerated value.

    Args:
        value: Value to check (case-insensitive).
        allowed: Accepted values.
        name: Setting name, for the message.

    Returns:
        str: The lower-cased value.

    Raises:
        ConfigError: When ``value`` is not allowed.
    """
    low = value.strip().lower()
    if low not in allowed:
        raise ConfigError(f"{name} must be one of {', '.join(allowed)} (got {value!r})")
    return low


def _read_config(path: Path | None) -> dict[str, Any]:
    """Read and parse a TOML file.

    Args:
        path: File to read (``None`` = nothing to read).

    Returns:
        dict[str, Any]: Parsed content (empty without a file).

    Raises:
        ConfigError: When the file is missing (explicit path), unreadable or not valid TOML.
    """
    if path is None:
        return {}
    try:
        with path.open("rb") as handle:
            return tomllib.load(handle)
    except FileNotFoundError as exc:
        raise ConfigError(f"config file not found: {path}") from exc
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise ConfigError(f"cannot read config file {path}: {exc}") from exc


def _pick(env: Mapping[str, str], env_name: str, config_value: Any, default: Any) -> Any:
    """Apply environment > config > default for one setting.

    Args:
        env: Environment mapping.
        env_name: Variable name (``""`` = none).
        config_value: Value from ``config.toml`` (``None`` = unset).
        default: Built-in default.

    Returns:
        Any: The winning value.
    """
    from_env = env.get(env_name, "").strip() if env_name else ""
    if from_env:
        return from_env
    return default if config_value is None else config_value


def load_settings(path: Path | None = None, env: Mapping[str, str] | None = None) -> Settings:
    """Build :class:`Settings` from ``config.toml`` and the environment.

    Args:
        path: Config file (default: ``LLMOPENFINANCE_CONFIG``, ``./config.toml`` or ``<home>/config.toml``).
        env: Environment mapping (default: ``os.environ``).

    Returns:
        Settings: Merged, validated settings.

    Raises:
        ConfigError: On a broken file, an unknown key or an invalid value.
    """
    environ: Mapping[str, str] = os.environ if env is None else env
    source = path if path is not None else _find_config(environ)
    data = _read_config(source)

    top = ("open_finance", "language", "data_dir", "db", "llm", "web", "pluggy", "teller")
    _check_keys(data, top, "", source)
    llm_t, web_t = _table(data, "llm", source), _table(data, "web", source)
    pluggy_t, teller_t = _table(data, "pluggy", source), _table(data, "teller", source)
    _check_keys(llm_t, [f.name for f in fields(LlmSettings)], "llm", source)
    _check_keys(web_t, [f.name for f in fields(WebSettings)], "web", source)
    _check_keys(pluggy_t, [f.name for f in fields(PluggySettings)], "pluggy", source)
    _check_keys(teller_t, [f.name for f in fields(TellerSettings)], "teller", source)

    def text(table: Mapping[str, Any], key: str) -> str | None:
        return None if key not in table else _typed(table[key], str, key, source)

    open_finance = _choice(
        str(_pick(environ, ENV_OPEN_FINANCE, text(data, "open_finance"), "pluggy")),
        OPEN_FINANCE_PROVIDERS,
        "open_finance",
    )
    home = _home(environ)
    data_dir = Path(str(_pick(environ, ENV_HOME, text(data, "data_dir"), str(home)))).expanduser()
    db_value = _pick(environ, ENV_DB_PATH, text(data, "db"), "")
    db_path = Path(str(db_value)).expanduser() if db_value else data_dir / _default_db_name(open_finance)

    def flag(table: Mapping[str, Any], key: str, default: bool) -> bool:
        return default if key not in table else bool(_typed(table[key], bool, key, source))

    def number(table: Mapping[str, Any], key: str, default: int) -> int:
        return default if key not in table else int(_typed(table[key], int, key, source))

    raw_items = pluggy_t.get("item_ids", [])
    if not isinstance(raw_items, list) or not all(isinstance(i, str) for i in raw_items):
        raise ConfigError(f"{source}: 'item_ids' must be a list of strings")
    env_items = environ.get(ENV_PLUGGY_ITEM_IDS, "").replace(";", ",").split(",")
    item_ids = tuple(dict.fromkeys(i.strip() for i in [*raw_items, *env_items] if i.strip()))

    return Settings(
        open_finance=open_finance,
        data_dir=data_dir,
        db_path=db_path,
        language=str(
            _pick(environ, ENV_LANG, text(data, "language"), "en" if open_finance == "teller" else DEFAULT_LANGUAGE)
        ),
        llm=LlmSettings(
            provider=str(_pick(environ, ENV_PROVIDER, text(llm_t, "provider"), DEFAULT_PROVIDER)) or DEFAULT_PROVIDER,
            model=text(llm_t, "model") or "",
            failover=flag(llm_t, "failover", True),
            switch_on_quota=flag(llm_t, "switch_on_quota", False),
        ),
        web=WebSettings(
            host=text(web_t, "host") or DEFAULT_WEB_HOST,
            port=number(web_t, "port", DEFAULT_WEB_PORT),
            threads=number(web_t, "threads", DEFAULT_WEB_THREADS),
        ),
        pluggy=PluggySettings(item_ids=item_ids, sandbox=flag(pluggy_t, "sandbox", False)),
        teller=TellerSettings(
            application_id=_app_id(
                str(_pick(environ, ENV_TELLER_APPLICATION_ID, text(teller_t, "application_id"), ""))
            ),
            environment=_choice(
                str(_pick(environ, ENV_TELLER_ENVIRONMENT, text(teller_t, "environment"), "sandbox")),
                TELLER_ENVIRONMENTS,
                "teller.environment",
            ),
            cert_path=str(_pick(environ, ENV_TELLER_CERT_PATH, text(teller_t, "cert_path"), "")),
            key_path=str(_pick(environ, ENV_TELLER_KEY_PATH, text(teller_t, "key_path"), "")),
        ),
        source=source,
        db_explicit=bool(db_value),
    )


def default_config_text() -> str:
    """Return the commented default ``config.toml`` written by ``llmopenfinance config``.

    Returns:
        str: TOML text.
    """
    return f"""# llmopenfinance configuration. Secrets (PLUGGY_USERNAME / PLUGGY_PASSWORD, ...) go in .env, not here.
# Precedence: command-line option > environment variable > this file > built-in default.
open_finance = "pluggy"          # "pluggy" (Brazil) or "teller" (North America)
language = "{DEFAULT_LANGUAGE}"             # "pt-BR" or "en"
# data_dir = "~/.llmopenfinance" # database and Teller tokens
# db = ""                        # DuckDB file (default: <data_dir>/finance.duckdb, or finance-teller.duckdb for Teller)

[llm]
provider = "{DEFAULT_PROVIDER}"                 # pyllmrouter provider name or alias; "auto" = detect
model = ""                       # "" = the provider's default
failover = true                  # automatic selection fails over to the next provider
switch_on_quota = false          # move the conversation when credits / quota run out (the next provider bills you)

[web]
host = "{DEFAULT_WEB_HOST}"
port = {DEFAULT_WEB_PORT}
threads = {DEFAULT_WEB_THREADS}

[pluggy]
item_ids = []                    # Pluggy item ids to register at start-up
sandbox = false

[teller]
# application_id = "app_xxxxxxxx"
environment = "sandbox"          # sandbox | development | production (the last two need the mTLS certificate)
# cert_path = "~/.teller/certificate.pem"
# key_path = "~/.teller/private_key.pem"
"""


_CURRENT: list[Settings] = []  # at most one element: the process-wide settings


def current() -> Settings:
    """Return the process-wide settings, loading them from the environment and ``config.toml`` on first use.

    Returns:
        Settings: The active settings (see :func:`set_current`). The first call may raise :class:`ConfigError`
        when ``config.toml`` is broken.
    """
    if not _CURRENT:
        _CURRENT.append(load_settings())
    return _CURRENT[0]


def set_current(settings: Settings | None) -> None:
    """Install (or clear, with ``None``) the process-wide settings.

    Args:
        settings: Settings to use from now on; ``None`` forces a reload on the next :func:`current`.
    """
    _CURRENT.clear()
    if settings is not None:
        _CURRENT.append(settings)
