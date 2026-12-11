"""Shared chat/sync core used by every front end (terminal CLI, web chat).

Nothing here writes to the terminal: the LLM connection check, the chat commands and the Pluggy sync report what
happened as :class:`Notice` values (and per-item :class:`~llmopenfinance.sync.ItemResult` callbacks), and each front
end renders them in its own way. The factories that create the LLM backend, the store and the Pluggy client are
injected through :class:`Factories`, so callers (and tests) choose the implementations.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from llmopenfinance.chat import LLMError, is_local, model_label, provider_name
from llmopenfinance.constants import (
    ENV_PLUGGY_CLIENT_ID,
    ENV_PLUGGY_CLIENT_SECRET,
    ENV_TELLER_APPLICATION_ID,
    ENV_TELLER_CERT_PATH,
    ENV_TELLER_KEY_PATH,
)
from llmopenfinance.i18n import t
from llmopenfinance.providers import has_credentials
from llmopenfinance.settings import current

if TYPE_CHECKING:
    from llmopenfinance.sync import ItemResult

__all__ = [
    "AssistantBuild",
    "BuildOptions",
    "ChatSession",
    "Factories",
    "Notice",
    "build_assistant",
    "has_pluggy_credentials",
    "missing_credentials_text",
    "parse_command",
    "provider_text",
    "run_command",
    "run_sync",
    "source_mismatch",
]


@dataclass(frozen=True)
class Notice:
    """A message for the user.

    Attributes:
        level: ``"ok"``, ``"info"``, ``"warn"``, ``"error"`` or ``"dim"``; decides only how a front end styles it.
        text: The complete text to display.
    """

    level: str
    text: str


@dataclass(frozen=True)
class Factories:
    """Injected constructors for the external resources.

    Attributes:
        llm: ``(provider, model)`` -> pyllmrouter ``BaseChat``.
        open_store: ``(*, read_only=False)`` -> ``FinanceStore``.
        pluggy_client: ``()`` -> ``PluggyClient``.
    """

    llm: Callable[..., Any]
    open_store: Callable[..., Any]
    pluggy_client: Callable[[], Any]


@dataclass(frozen=True)
class BuildOptions:
    """Assistant options chosen by the user.

    Attributes:
        enable_sql: Expose ``run_sql`` (``None`` = on for remote providers, off for local ones).
    """

    enable_sql: bool | None


@dataclass(frozen=True)
class AssistantBuild:
    """Outcome of :func:`build_assistant`.

    Attributes:
        assistant: ``FinanceAssistant``, or ``None`` when the LLM could not be created or reached.
        notices: Messages for the user, in display order.
    """

    assistant: Any | None
    notices: tuple[Notice, ...]


def has_pluggy_credentials() -> bool:
    """Tell whether the selected Open Finance provider (Pluggy or Teller) has its credentials.

    The name is historical: it checks the provider chosen by ``open_finance`` in ``config.toml``.

    Returns:
        bool: Pluggy: client id and secret set. Teller: application id (and the certificate outside sandbox).
    """
    return has_credentials(current(), os.environ)


def source_mismatch(store: Any) -> str | None:
    """Guard one database against two Open Finance sources (BRL and USD must never be mixed).

    The source is remembered in the store's ``meta`` table on first use. A database that already has items but no
    record predates Teller, so it belongs to Pluggy.

    Args:
        store: A read-write ``FinanceStore``.

    Returns:
        str | None: An error message when the store belongs to the other source; ``None`` when it is fine (the source
        is then recorded).
    """
    source = current().open_finance
    stored = store.get_meta("open_finance") or ("pluggy" if store.list_items() else None)
    if stored is not None and stored != source:
        return t("cli.error.source_mismatch", path=store.path, stored=stored, source=source)
    if store.get_meta("open_finance") is None:
        store.set_meta("open_finance", source)
    return None


def provider_text(key: str, **values: object) -> str:
    """Render a message that has a Teller variant (``<key>_teller``); Pluggy keeps the original key.

    Args:
        key: Message key of the Pluggy text.
        **values: Placeholder values.

    Returns:
        str: The localised message for the selected Open Finance provider.
    """
    return t(f"{key}_teller" if current().open_finance == "teller" else key, **values)


def missing_credentials_text(key: str) -> str:
    """Render a "credentials missing" message for the selected provider.

    Args:
        key: Message key of the Pluggy variant (``cli.sync.no_credentials`` or ``cli.connect.missing_credentials``);
            the Teller variant is ``<key>_teller``.

    Returns:
        str: The localised message naming the variables to set.
    """
    if current().open_finance == "teller":
        return t(
            f"{key}_teller",
            app_var=ENV_TELLER_APPLICATION_ID,
            cert_var=ENV_TELLER_CERT_PATH,
            key_var=ENV_TELLER_KEY_PATH,
        )
    return t(key, id_var=ENV_PLUGGY_CLIENT_ID, secret_var=ENV_PLUGGY_CLIENT_SECRET)


class ChatSession:
    """Holds the read-only store and lets a sync close/reopen it (DuckDB allows one read-write handle)."""

    def __init__(self, open_store: Callable[..., Any]) -> None:
        """Open the read-only store.

        Args:
            open_store: ``(*, read_only=False)`` store factory, kept to reopen the store after a sync.
        """
        self._open_store = open_store
        self.store = open_store(read_only=True)

    def connection(self) -> Any:
        """Return the current DuckDB connection (it changes after :meth:`resync`).

        Returns:
            Any: The read-only connection.
        """
        return self.store.con

    def snapshot(self) -> str:
        """Build the financial snapshot from the current store.

        Returns:
            str: Markdown snapshot.
        """
        from llmopenfinance.analytics import build_snapshot

        return build_snapshot(self.store.con)

    def resync(self, run_sync: Callable[[], int]) -> int:
        """Close the read-only store, run the sync and reopen the store read-only, even if the sync fails.

        Args:
            run_sync: Sync entry point returning an exit code.

        Returns:
            int: The sync exit code.
        """
        self.store.close()
        try:
            return run_sync()
        finally:
            self.store = self._open_store(read_only=True)

    def close(self) -> None:
        """Close the store."""
        self.store.close()


def build_assistant(
    factories: Factories,
    session: ChatSession,
    *,
    provider: str | None,
    model: str,
    options: BuildOptions,
    notify: Callable[[Notice], None] | None = None,
) -> AssistantBuild:
    """Create the LLM backend, tools and assistant, verifying the LLM connection.

    Args:
        factories: Resource factories (only ``llm`` is used).
        session: Chat session whose store backs the tools and the snapshot.
        provider: A pyllmrouter provider name, or ``None``/``auto`` to let pyllmrouter choose.
        model: Model id (empty = provider default).
        options: The ``run_sql`` choice.
        notify: Optional callback receiving each notice as soon as it is created (so the "verifying" line can be
            shown before the possibly slow connection check); the notices are returned as well.

    Returns:
        AssistantBuild: The assistant (``None`` on failure) and the notices to show, in order.
    """
    from llmopenfinance.agent import FinanceAssistant
    from llmopenfinance.tools import ToolRegistry

    notices: list[Notice] = []

    def emit(level: str, text: str) -> None:
        notice = Notice(level, text)
        notices.append(notice)
        if notify is not None:
            notify(notice)

    try:
        llm = factories.llm(provider, model)
    except (LLMError, ValueError) as exc:
        emit("error", str(exc))
        emit("info", t("cli.llm.hint"))
        return AssistantBuild(assistant=None, notices=tuple(notices))
    name, label = provider_name(llm), model_label(llm)
    emit("info", t("cli.llm.verifying", provider=name, model=label))
    if not llm.verify_connection():
        emit("error", t("cli.llm.unreachable", provider=name, model=label))
        if name == "ollama":
            emit("info", t("cli.llm.ollama_hint", model=label))
        emit("info", t("cli.llm.hint"))
        return AssistantBuild(assistant=None, notices=tuple(notices))
    local = is_local(llm)
    if not local:
        emit("dim", t("cli.llm.privacy", provider=name))
    sql = bool(options.enable_sql)  # LLM-written SQL is opt-in (--sql); ask_data is the default fallback
    registry = ToolRegistry(session.connection, enable_sql=sql)
    return AssistantBuild(assistant=FinanceAssistant(llm, registry, session.snapshot), notices=tuple(notices))


# The aliases of both languages are accepted in either; only the help text names the current language's forms.
_EXIT_ALIASES = frozenset({"sair", "quit", "exit", "bye", "q", "/sair", "/exit", "/quit"})
_COMMAND_ALIASES: dict[str, str] = {
    "/reset": "reset",
    "reset": "reset",
    "/ajuda": "help",
    "/help": "help",
    "ajuda": "help",
    "help": "help",
    "/resumo": "summary",
    "/summary": "summary",
    "/sync": "sync",
    "/historico": "history",
    "/history": "history",
    "historico": "history",
    "history": "history",
}


def parse_command(text: str) -> str | None:
    """Recognise a chat command typed by the user (case-insensitive, aliases of both languages).

    Args:
        text: Raw user text.

    Returns:
        str | None: ``"help"``, ``"summary"``, ``"reset"``, ``"history"``, ``"sync"`` or ``"exit"``; ``None`` when
        the text is a question for the assistant.
    """
    command = text.strip().lower()
    if command in _EXIT_ALIASES:
        return "exit"
    return _COMMAND_ALIASES.get(command)


def _history_notices(assistant: Any) -> tuple[Notice, ...]:
    # pyllmrouter keeps the system prompt (instructions + snapshot) as the first history entry: not for display.
    history = [msg for msg in assistant.chat.get_history() if msg["role"] != "system"]
    if not history:
        return (Notice("info", t("chat.history_empty")),)
    notices: list[Notice] = []
    for i, msg in enumerate(history, 1):
        content = msg.get("content")
        text = content if isinstance(content, str) else str(content)
        snippet = text[:100] + ("…" if len(text) > 100 else "")
        notices.append(Notice("info", f"{i}. [{msg['role'].upper()}] {snippet}"))
    return tuple(notices)


def run_command(name: str, assistant: Any, session: ChatSession, run_sync: Callable[[], int]) -> tuple[Notice, ...]:
    """Run a chat command (other than ``exit``) and describe the outcome.

    Args:
        name: ``"help"``, ``"summary"``, ``"reset"``, ``"history"`` or ``"sync"`` (see :func:`parse_command`).
        assistant: Active ``FinanceAssistant``.
        session: Chat session.
        run_sync: Sync entry point used by ``sync`` (called while the read-only store is closed).

    Returns:
        tuple[Notice, ...]: Messages for the user, in display order.

    Raises:
        ValueError: For ``exit`` or an unknown command name.
    """
    match name:
        case "help":
            return (Notice("info", t("chat.help")),)
        case "summary":
            return (Notice("info", session.snapshot()),)
        case "reset":
            assistant.refresh()
            return (Notice("info", t("chat.reset")),)
        case "history":
            return _history_notices(assistant)
        case "sync":
            code = session.resync(run_sync)
            assistant.refresh()
            if code == 0:
                return (Notice("info", t("chat.sync_ok")),)
            return (Notice("warn", t("chat.sync_failed")),)
        case _:
            msg = f"not a runnable chat command: {name!r}"
            raise ValueError(msg)


def run_sync(
    factories: Factories,
    *,
    force: bool,
    notify: Callable[[Notice], None],
    on_item: Callable[[ItemResult], None],
) -> int:
    """Synchronize every registered item into the local store.

    Args:
        factories: Resource factories (``open_store`` and ``pluggy_client``, which builds the selected provider's
            client, are used).
        force: Re-download unchanged items.
        notify: Receives each message for the user, in order.
        on_item: Receives each item's result as soon as it is synced.

    Returns:
        int: Exit code (0 when at least one item synced or nothing to do).
    """
    from llmopenfinance.providers import ProviderError
    from llmopenfinance.sync import sync_all

    if not has_pluggy_credentials():
        notify(Notice("error", missing_credentials_text("cli.sync.no_credentials")))
        return 1
    import duckdb

    try:
        store = factories.open_store()
    except duckdb.IOException as exc:
        notify(Notice("warn", t("cli.sync.db_locked", error=exc)))
        return 1
    with store:
        mismatch = source_mismatch(store)
        if mismatch:
            notify(Notice("error", mismatch))
            return 1
        if not store.list_items():
            notify(Notice("info", t("cli.sync.no_items")))
            return 0
        try:
            client = factories.pluggy_client()
            client.authenticate()
        except (ProviderError, ValueError) as exc:
            notify(Notice("error", provider_text("cli.sync.auth_failed", error=exc)))
            return 1
        notify(Notice("info", provider_text("cli.sync.start")))
        try:
            report = sync_all(client, store, force=force, on_item=on_item)
        finally:
            client.close()
    notify(Notice("info", t("cli.sync.done", ok=report.n_success, failed=report.n_failed)))
    return 0 if report.n_success or not report.n_total else 1
