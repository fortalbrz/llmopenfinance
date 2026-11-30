#!/usr/bin/env python3
"""llmopenfinance — command line interface.

Console chat with an LLM financial assistant (any pyllmrouter provider) over the user's Open Finance
data (Pluggy), cached in a local DuckDB database.

Commands: ``chat`` (default), ``server``, ``ask``, ``sync``, ``status``, ``connect``, ``items add|list|remove``.
Structure follows ``apexmusic.__main__``: a global ``_state`` filled by the Typer callback,
``_handle_*`` functions holding the logic (return exit codes) and thin ``@app.command`` wrappers. The chat/sync
core shared with other front ends lives in :mod:`llmopenfinance.session`; this module renders its notices.
Everything printed goes through :mod:`llmopenfinance.ui`, which styles on a terminal and prints plain text elsewhere.
Every user-visible text comes from the message catalog (``t("cli.*")`` / ``t("chat.*")``) in the language of
``LLMOPENFINANCE_LANG``, which is validated before the Typer app is built.
"""

from __future__ import annotations

import contextlib
import importlib
import logging
import os
import sys
import warnings
import webbrowser
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path
from types import ModuleType
from typing import Annotated, Any

import typer
from pyllmrouter import UnknownProviderError, normalize_provider, provider_names

from llmopenfinance import __version__, ui
from llmopenfinance.chat import model_label, provider_name
from llmopenfinance.constants import (
    DEFAULT_DB_PATH,
    DEFAULT_PROVIDER,
    DEFAULT_WEB_HOST,
    DEFAULT_WEB_PORT,
    DEFAULT_WEB_THREADS,
    ENV_DB_PATH,
    ENV_LANG,
    ENV_PLUGGY_CLIENT_ID,
    ENV_PLUGGY_CLIENT_SECRET,
    ENV_PLUGGY_ITEM_IDS,
    ENV_PROVIDER,
)
from llmopenfinance.i18n import format_date, get_language, t
from llmopenfinance.session import (
    BuildOptions,
    ChatSession,
    Factories,
    Notice,
    build_assistant,
    has_pluggy_credentials,
    parse_command,
    run_command,
    run_sync,
)

warnings.filterwarnings("ignore")
logger = logging.getLogger(__name__)
__all__ = ["app", "main"]


def _resolve_language() -> str:
    """Resolve the process language, or exit with status 2 when ``LLMOPENFINANCE_LANG`` is invalid.

    No language is known when the variable is bad, so the message is plain English and goes to stderr.

    Returns:
        str: ``"pt-BR"`` or ``"en"``.

    Raises:
        SystemExit: With status 2 when the language is not supported.
    """
    try:
        return get_language()
    except ValueError as exc:
        typer.echo(f"{ENV_LANG}: {exc}", err=True)
        raise SystemExit(2) from exc


# Must run before the Typer app below is built: its command help texts are localised at import time.
_resolve_language()


# ---------------------------------------------------------------------------
# Global state — populated by the @app.callback before each command
# ---------------------------------------------------------------------------


@dataclass
class _State:
    verbose: bool = False
    provider: str | None = None
    model: str = ""
    db_path: Path = field(default_factory=lambda: DEFAULT_DB_PATH)


_state = _State()
_PROVIDERS = " | ".join([DEFAULT_PROVIDER, *provider_names()])
_PROVIDER_HELP = t("cli.option.provider", providers=_PROVIDERS)


def _validate_provider(value: str) -> str:
    """Check ``--provider`` against pyllmrouter's providers and aliases, before anything else runs.

    Args:
        value: What the user typed (``auto`` or empty = let pyllmrouter choose).

    Returns:
        str: The value, unchanged (pyllmrouter resolves aliases itself).

    Raises:
        typer.BadParameter: When pyllmrouter does not know the provider.
    """
    if value.strip().lower() not in {"", DEFAULT_PROVIDER}:
        try:
            normalize_provider(value)
        except UnknownProviderError as exc:
            raise typer.BadParameter(t("llm.error.unknown_provider", provider=value, providers=_PROVIDERS)) from exc
    return value


# Seam for tests: the browser is never opened from them.
_open_browser = webbrowser.open

app = typer.Typer(
    name="llmopenfinance",
    help=t("cli.app.help"),
    epilog=t(
        "cli.epilog",
        provider=ENV_PROVIDER,
        db=ENV_DB_PATH,
        lang=ENV_LANG,
        user=ENV_PLUGGY_CLIENT_ID,
        secret=ENV_PLUGGY_CLIENT_SECRET,
        items=ENV_PLUGGY_ITEM_IDS,
    ),
    invoke_without_command=True,
    add_completion=False,
    rich_markup_mode="rich",
    pretty_exceptions_show_locals=False,
)
items_app = typer.Typer(help=t("cli.items.help"), no_args_is_help=True)
app.add_typer(items_app, name="items", rich_help_panel=t("cli.panel.connections"))


@app.callback()
def _configure(
    ctx: typer.Context,
    verbose: Annotated[bool, typer.Option("--verbose", "-v", help=t("cli.option.verbose"))] = False,
    provider: Annotated[
        str,
        typer.Option(
            "--provider",
            "-p",
            help=_PROVIDER_HELP,
            envvar=ENV_PROVIDER,
            callback=_validate_provider,
            metavar="PROVIDER",
        ),
    ] = DEFAULT_PROVIDER,
    model: Annotated[str, typer.Option("--model", "-m", help=t("cli.option.model"))] = "",
    db: Annotated[str, typer.Option("--db", help=t("cli.option.db"), envvar=ENV_DB_PATH)] = "",
    version: Annotated[bool, typer.Option("--version", help=t("cli.option.version"))] = False,
) -> None:
    """Record the global options and start the chat when no command is given."""
    if version:
        ui.show_notice(Notice("info", f"llmopenfinance {__version__}"))
        raise typer.Exit(code=0)
    _state.verbose = verbose
    _state.provider = provider
    _state.model = model
    _state.db_path = Path(db) if db else DEFAULT_DB_PATH
    logging.basicConfig(
        level=logging.INFO if verbose else logging.WARNING,
        format="%(levelname)s %(name)s: %(message)s",
    )
    if ctx.invoked_subcommand is None:
        raise typer.Exit(code=_handle_chat())


# ---------------------------------------------------------------------------
# Factories — monkeypatched in tests
# ---------------------------------------------------------------------------


def _pluggy_client() -> Any:
    """Create a Pluggy client from the environment.

    Returns:
        Any: ``PluggyClient`` instance.
    """
    from llmopenfinance.pluggy import PluggyClient

    return PluggyClient.from_env()


def _llm(provider: str | None, model: str) -> Any:
    """Create the pyllmrouter chat for the configured provider.

    Args:
        provider: A pyllmrouter provider name or alias; ``None``, empty or ``auto`` lets pyllmrouter choose.
        model: Model id (empty = the provider's default).

    Returns:
        Any: A pyllmrouter ``BaseChat``.
    """
    from llmopenfinance.chat import create_llm

    return create_llm(provider, model)


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _open_store(*, read_only: bool = False) -> Any:
    """Open the local store; the read-write open also registers ``PLUGGY_ITEM_IDS``.

    Args:
        read_only: Open the sandboxed read-only connection.

    Returns:
        Any: ``FinanceStore`` instance.
    """
    from llmopenfinance.store import FinanceStore

    if read_only:
        if not _state.db_path.exists():
            FinanceStore(_state.db_path).close()
        return FinanceStore(_state.db_path, read_only=True)
    store = FinanceStore(_state.db_path)
    for item_id in os.environ.get(ENV_PLUGGY_ITEM_IDS, "").replace(";", ",").split(","):
        if item_id.strip() and store.add_item(item_id.strip()):
            logger.info("Registered item %s from %s", item_id.strip(), ENV_PLUGGY_ITEM_IDS)
    return store


def _factories() -> Factories:
    """Bundle the factories, looked up in this module at call time so monkeypatched ones take effect.

    Returns:
        Factories: The current ``_llm``, ``_open_store`` and ``_pluggy_client``.
    """
    return Factories(llm=_llm, open_store=_open_store, pluggy_client=_pluggy_client)


def _run_sync(*, force: bool = False) -> int:
    """Synchronize every registered item into the local store.

    Args:
        force: Re-download unchanged items.

    Returns:
        int: Exit code (0 when at least one item synced or nothing to do).
    """
    return run_sync(_factories(), force=force, notify=ui.show_notice, on_item=ui.item_result)


_ChatSession = ChatSession


def _build_assistant(session: ChatSession, *, enable_sql: bool | None) -> Any:
    """Create the LLM backend + tools + assistant, showing the connection check and any error.

    Args:
        session: Chat session (read-only store).
        enable_sql: Expose ``run_sql`` (``None`` = on for remote providers, off for local ones).

    Returns:
        Any: ``FinanceAssistant`` or ``None`` when the LLM is unreachable.
    """
    build = build_assistant(
        _factories(),
        session,
        provider=_state.provider,
        model=_state.model,
        options=BuildOptions(enable_sql=enable_sql),
        notify=ui.show_notice,  # each line as it happens, so "verifying" shows before the slow check
    )
    return build.assistant


def _render_answer(assistant: Any, question: str) -> bool:
    """Stream an answer to the terminal.

    Args:
        assistant: ``FinanceAssistant``.
        question: User question.

    Returns:
        bool: ``False`` if the answer failed (an error was shown).
    """
    return ui.render_answer(assistant.ask(question))


def _help_text() -> str:
    """Return the in-chat help in the process language.

    Evaluated on every call so it follows the process language; never cache it in a module constant.

    Returns:
        str: The command list on the first line, then example questions.
    """
    return t("chat.help")


def _process_chat_cmd(user_input: str, assistant: Any, session: ChatSession) -> bool | None:
    """Dispatch a special chat command.

    Args:
        user_input: Raw user text (already stripped).
        assistant: Active ``FinanceAssistant``.
        session: Chat session.

    Returns:
        ``True`` if a command was handled and the loop should continue, ``False`` if the user wants
        to exit, ``None`` if the input should go to the assistant.
    """
    command = parse_command(user_input)
    if command is None:
        return None
    if command == "exit":
        ui.show_notice(Notice("info", "\n" + t("chat.goodbye")))
        return False
    for notice in run_command(command, assistant, session, _run_sync):
        ui.show_notice(notice)
    return True


def _handle_input(user_input: str, assistant: Any, session: ChatSession) -> bool:
    """Handle one line typed by the user.

    Args:
        user_input: Raw input.
        assistant: ``FinanceAssistant``.
        session: Chat session.

    Returns:
        bool: ``False`` when the user asked to exit.
    """
    text = user_input.strip()
    if not text:
        return True
    result = _process_chat_cmd(text, assistant, session)
    if result is None:
        _render_answer(assistant, text)
    return result is not False


def _prompt(label: str) -> str:
    """Read one line from the user; the label is styled when the terminal shows colour.

    Args:
        label: Prompt text.

    Returns:
        str: What the user typed.
    """
    return typer.prompt(ui.prompt_label(label))


def _chat_loop(assistant: Any, session: ChatSession, prompt: Callable[[str], str] = _prompt) -> int:
    """Run the interactive chat loop until the user exits.

    Args:
        assistant: ``FinanceAssistant``.
        session: Chat session.
        prompt: Input function (injectable for tests).

    Returns:
        int: Exit code (always 0 — errors are logged and the loop continues).
    """
    while True:
        try:
            if not _handle_input(prompt("\n" + t("chat.prompt_label")), assistant, session):
                return 0
        except KeyboardInterrupt:
            ui.show_notice(Notice("dim", "\n" + t("chat.interrupted")))
            continue
        except (EOFError, typer.Abort):
            ui.show_notice(Notice("info", "\n" + t("chat.goodbye")))
            return 0
        except Exception:
            logger.exception("Chat error")
            continue


# ---------------------------------------------------------------------------
# Handlers (logic; return exit codes)
# ---------------------------------------------------------------------------


def _maybe_sync(*, sync: bool) -> None:
    if not sync:
        return
    if not has_pluggy_credentials():
        ui.show_notice(Notice("dim", t("cli.sync.skipped_no_credentials")))
        return
    _run_sync()


def _handle_chat(*, sync: bool = True, enable_sql: bool | None = None) -> int:
    """Run the interactive chat session.

    Args:
        sync: Synchronize Pluggy data before chatting.
        enable_sql: Expose ``run_sql`` (``None`` = provider default).

    Returns:
        int: Exit code.
    """
    _maybe_sync(sync=sync)
    session = _ChatSession(_open_store)
    try:
        assistant = _build_assistant(session, enable_sql=enable_sql)
        if assistant is None:
            return 1
        if session.store.counts()["transactions"] == 0:
            ui.show_notice(Notice("warn", t("chat.no_transactions")))
        ui.banner(provider_name(assistant.chat), model_label(assistant.chat), get_language(), __version__)
        ui.show_notice(Notice("info", "\n" + t("chat.ready") + " " + _help_text().splitlines()[0]))
        ui.show_notice(Notice("dim", "=" * 70))
        return _chat_loop(assistant, session)
    finally:
        session.close()


@dataclass(frozen=True)
class ServerOptions:
    """Options of the ``server`` command.

    Attributes:
        host: Address to listen on.
        port: TCP port.
        threads: Waitress worker threads.
        open_browser: Open the page in the browser once the server is ready.
        sync: Synchronize Pluggy data before serving.
        enable_sql: Expose ``run_sql`` (``None`` = provider default).
    """

    host: str
    port: int
    threads: int
    open_browser: bool
    sync: bool
    enable_sql: bool | None


def _load_web() -> ModuleType | None:
    """Import the web module, which needs the optional ``web`` extra (Flask, Waitress).

    Waitress is imported by ``web.serve`` only, so it is checked here too: a missing one must fail before any sync.

    Returns:
        ModuleType | None: ``llmopenfinance.web``, or ``None`` after printing the install hint when it is missing.
    """
    try:
        importlib.import_module("waitress")
        return importlib.import_module("llmopenfinance.web")
    except ImportError:
        ui.show_notice(Notice("error", t("cli.server.missing_extra")))
        return None


def _announce_server(web: ModuleType, host: str, url: str) -> None:
    """Print the URL (the only place the token is shown) and, off loopback, the plain-HTTP warning.

    Args:
        web: The imported ``llmopenfinance.web`` (its host classification decides the warnings).
        host: The ``--host`` value.
        url: The tokened URL.
    """
    ui.show_notice(Notice("ok", t("cli.server.url", url=url)))
    if web.is_loopback_host(host):
        return
    ui.show_notice(Notice("warn", t("cli.server.warn_plain_http", host=host)))
    if web.is_wildcard_host(host):
        ui.show_notice(Notice("warn", t("cli.server.warn_wildcard", host=host)))


def _bind_failed(options: ServerOptions, error: OSError) -> int:
    """Print the one-line bind error.

    Args:
        options: The ``server`` options.
        error: What the OS said (address in use, permission, unresolvable host).

    Returns:
        int: ``1``.
    """
    ui.show_notice(Notice("error", t("cli.server.bind_failed", host=options.host, port=options.port, error=error)))
    return 1


def _web_context(web: ModuleType, session: ChatSession, assistant: Any, options: ServerOptions) -> Any:
    """Build the web context, which also reads the store for its status line.

    Args:
        web: The imported ``llmopenfinance.web``.
        session: Chat session (read-only store).
        assistant: Active ``FinanceAssistant``.
        options: The ``server`` options.

    Returns:
        Any: The ``WebContext``, or ``None`` after printing one error line when it could not be built.
    """
    try:
        return web.WebContext(
            session=session,
            assistant=assistant,
            factories=_factories(),
            token=web.new_token(),
            host=options.host,
            port=options.port,
            options=BuildOptions(enable_sql=options.enable_sql),
            provider=provider_name(assistant.chat),
            model=model_label(assistant.chat),
        )
    except Exception as exc:
        # No logger.exception: through the CLI's handler it would print a traceback; the details are INFO (``-v``).
        logger.error("Could not build the web context (%s)", type(exc).__name__)  # ruff: ignore[error-instead-of-exception] — see above
        logger.info("Web context failure details", exc_info=True)
        ui.show_notice(Notice("error", t("cli.server.context_failed", error=exc)))
        return None


def _serve(web: ModuleType, ctx: Any, options: ServerOptions) -> int:
    """Serve until interrupted; a port that cannot be bound is one error line, not a traceback.

    Args:
        web: The imported ``llmopenfinance.web``.
        ctx: The ``WebContext``.
        options: The ``server`` options.

    Returns:
        int: ``0`` after Ctrl+C, ``1`` when the address cannot be bound.
    """
    try:
        web.serve(ctx, threads=options.threads)
    except KeyboardInterrupt:
        pass  # Waitress may also swallow Ctrl+C and return; both end here
    except OSError as exc:  # the address was free when checked; this is the race
        return _bind_failed(options, exc)
    ui.show_notice(Notice("info", "\n" + t("chat.goodbye")))
    return 0


def _handle_server(options: ServerOptions) -> int:
    """Serve the chat as a local web page.

    Fails fast, cheapest check first: the ``web`` extra, then the optional sync, the LLM connection and the store.

    Args:
        options: The ``server`` options.

    Returns:
        int: Exit code.
    """
    web = _load_web()
    if web is None:
        return 1
    options = replace(options, host=web.normalize_host(options.host))
    _maybe_sync(sync=options.sync)
    session = _ChatSession(_open_store)
    try:
        assistant = _build_assistant(session, enable_sql=options.enable_sql)
        if assistant is None:
            return 1
        if session.store.counts()["transactions"] == 0:
            ui.show_notice(Notice("warn", t("chat.no_transactions")))
        ctx = _web_context(web, session, assistant, options)
        if ctx is None:
            return 1
        try:
            web.check_address(options.host, options.port)  # before the URL: never send the browser to another server
        except OSError as exc:
            return _bind_failed(options, exc)
        url = web.server_url(options.host, options.port, ctx.token)  # printed once, never logged
        _announce_server(web, options.host, url)
        if options.open_browser:
            with contextlib.suppress(Exception):  # a missing browser must not stop the server
                _open_browser(url)
        return _serve(web, ctx, options)
    finally:
        session.close()


def _handle_ask(question: str, *, sync: bool = False, enable_sql: bool | None = None) -> int:
    """Answer one question non-interactively.

    Args:
        question: The question.
        sync: Synchronize first.
        enable_sql: Expose ``run_sql``.

    Returns:
        int: Exit code.
    """
    _maybe_sync(sync=sync)
    session = _ChatSession(_open_store)
    try:
        assistant = _build_assistant(session, enable_sql=enable_sql)
        if assistant is None:
            return 1
        return 0 if _render_answer(assistant, question) else 1
    finally:
        session.close()


def _handle_status() -> int:
    """Show registered items, their health and local data counts.

    Returns:
        int: Exit code.
    """
    with _open_store(read_only=True) as store:
        items = store.list_items()
        counts = store.counts()
        last_sync = store.get_meta("last_sync")
    ui.show_notice(Notice("info", t("cli.status.database", path=_state.db_path)))
    ui.show_notice(Notice("info", t("cli.status.last_sync", when=last_sync or t("cli.status.never"))))
    ui.data_counts(counts)
    if not items:
        ui.show_notice(Notice("info", t("cli.no_connections")))
    ui.status_items(_item_rows(items, no_status="?", consent=True))
    return 0


def _item_rows(items: list[dict[str, Any]], *, no_status: str, consent: bool) -> list[ui.ItemRow]:
    """Turn store items into the rows ``ui`` prints.

    Args:
        items: Rows of ``FinanceStore.list_items``.
        no_status: Text for an item that has no status yet.
        consent: Fill the consent text (``consentimento até ...``) when the item has an expiry date.

    Returns:
        list[ui.ItemRow]: One row per item, in the same order.
    """
    rows = []
    for item in items:
        expires = item.get("consent_expires_at")
        rows.append(
            ui.ItemRow(
                item_id=item["id"],
                connector=item.get("connector_name") or "?",
                status=item.get("status") or no_status,
                consent=t("cli.status.consent_until", date=format_date(expires)) if consent and expires else "",
            )
        )
    return rows


def _handle_items_add(item_ids: list[str], *, verify: bool = True) -> int:
    """Register item ids (and optionally validate them against Pluggy).

    Args:
        item_ids: Pluggy item ids.
        verify: Call ``GET /items/{id}`` to validate each id.

    Returns:
        int: Exit code (1 if any id is invalid).
    """
    from llmopenfinance.pluggy import PluggyError

    failed = 0
    client = _pluggy_client() if verify and has_pluggy_credentials() else None
    with _open_store() as store:
        for item_id in item_ids:
            if client is not None:
                try:
                    item = client.get_item(item_id)
                except PluggyError as exc:
                    ui.show_notice(Notice("error", f"✗ {item_id}: {exc}"))
                    failed += 1
                    continue
                store.add_item(item_id)
                store.update_item(item)
                connector = (item.get("connector") or {}).get("name", "?")
                ui.show_notice(Notice("ok", f"✓ {item_id} ({connector}, {item.get('status')})"))
            else:
                added = store.add_item(item_id)
                note = "" if added else " " + t("cli.items.already_registered")
                ui.show_notice(Notice("ok" if added else "dim", f"{'✓' if added else '='} {item_id}{note}"))
    if client is not None:
        client.close()
    return 1 if failed else 0


def _handle_items_list() -> int:
    """List registered items.

    Returns:
        int: Exit code.
    """
    with _open_store(read_only=True) as store:
        items = store.list_items()
    if not items:
        ui.show_notice(Notice("info", t("cli.no_connections")))
    ui.item_list(_item_rows(items, no_status=t("cli.items.not_synced"), consent=False))
    return 0


def _handle_items_remove(item_id: str) -> int:
    """Forget an item and its local data.

    Args:
        item_id: Pluggy item id.

    Returns:
        int: Exit code.
    """
    with _open_store() as store:
        removed = store.remove_item(item_id)
    if removed:
        ui.show_notice(Notice("ok", t("cli.items.removed", item_id=item_id)))
    else:
        ui.show_notice(Notice("warn", t("cli.items.not_found", item_id=item_id)))
    return 0 if removed else 1


def _connect_items(client: Any, *, sandbox: bool) -> list[str]:
    """Run the browser Connect flow, persisting each item id as soon as it arrives.

    Args:
        client: Pluggy client.
        sandbox: Show sandbox connectors.

    Returns:
        list[str]: Item ids created.
    """
    from llmopenfinance.connect import run_connect_flow, wait_for_item

    with _open_store() as store:

        def _on_item(item_id: str) -> None:
            store.add_item(item_id)
            ui.show_notice(Notice("info", t("cli.connect.received", item_id=item_id)))
            item = wait_for_item(client, item_id)
            store.update_item(item)
            ui.show_notice(Notice("info", f"  status: {item.get('status')} ({item.get('executionStatus')})"))

        ui.show_notice(Notice("info", t("cli.connect.opening")))
        return run_connect_flow(
            client,
            _on_item,
            sandbox=sandbox,
            on_url=lambda url: ui.show_notice(Notice("dim", t("cli.connect.browser_hint", url=url))),
        )


def _handle_connect(*, sandbox: bool = False, sync: bool = True) -> int:
    """Open the Pluggy Connect widget in the browser and register the created items.

    Args:
        sandbox: Show sandbox connectors (testing).
        sync: Synchronize after connecting.

    Returns:
        int: Exit code.
    """
    from llmopenfinance.pluggy import PluggyError

    if not has_pluggy_credentials():
        missing = t("cli.connect.missing_credentials", id_var=ENV_PLUGGY_CLIENT_ID, secret_var=ENV_PLUGGY_CLIENT_SECRET)
        ui.show_notice(Notice("error", missing))
        return 1
    client = _pluggy_client()
    try:
        received = _connect_items(client, sandbox=sandbox)
    except PluggyError as exc:
        ui.show_notice(Notice("error", t("cli.connect.pluggy_failed", error=exc)))
        return 1
    finally:
        client.close()
    if not received:
        ui.show_notice(Notice("warn", t("cli.connect.none_created")))
        return 1
    return _run_sync() if sync else 0


# ---------------------------------------------------------------------------
# Typer commands
# ---------------------------------------------------------------------------


@app.command(help=t("cli.chat.help"), rich_help_panel=t("cli.panel.chat"))
def chat(
    sync: Annotated[bool, typer.Option("--sync/--no-sync", help=t("cli.chat.sync"))] = True,
    sql: Annotated[bool | None, typer.Option("--sql/--no-sql", help=t("cli.chat.sql"))] = None,
) -> None:
    """Run the interactive chat (default command)."""
    raise typer.Exit(code=_handle_chat(sync=sync, enable_sql=sql))


@app.command(help=t("cli.server.help"), rich_help_panel=t("cli.panel.chat"))
def server(
    host: Annotated[str, typer.Option("--host", help=t("cli.server.host"))] = DEFAULT_WEB_HOST,
    port: Annotated[int, typer.Option("--port", min=1, max=65535, help=t("cli.server.port"))] = DEFAULT_WEB_PORT,
    threads: Annotated[int, typer.Option("--threads", min=2, help=t("cli.server.threads"))] = DEFAULT_WEB_THREADS,
    browser: Annotated[bool, typer.Option("--browser/--no-browser", help=t("cli.server.browser"))] = True,
    sync: Annotated[bool, typer.Option("--sync/--no-sync", help=t("cli.server.sync"))] = True,
    sql: Annotated[bool | None, typer.Option("--sql/--no-sql", help=t("cli.server.sql"))] = None,
) -> None:
    """Serve the chat as a local web page."""
    options = ServerOptions(host=host, port=port, threads=threads, open_browser=browser, sync=sync, enable_sql=sql)
    raise typer.Exit(code=_handle_server(options))


@app.command(help=t("cli.ask.help"), rich_help_panel=t("cli.panel.chat"))
def ask(
    question: Annotated[str, typer.Argument(help=t("cli.ask.question"))],
    sync: Annotated[bool, typer.Option("--sync/--no-sync", help=t("cli.ask.sync"))] = False,
    sql: Annotated[bool | None, typer.Option("--sql/--no-sql", help=t("cli.ask.sql"))] = None,
) -> None:
    """Answer one question and exit."""
    raise typer.Exit(code=_handle_ask(question, sync=sync, enable_sql=sql))


@app.command(help=t("cli.sync.help"), rich_help_panel=t("cli.panel.data"))
def sync(force: Annotated[bool, typer.Option("--force", help=t("cli.sync.force"))] = False) -> None:
    """Sync every registered item from Pluggy."""
    raise typer.Exit(code=_run_sync(force=force))


@app.command(help=t("cli.status.help"), rich_help_panel=t("cli.panel.data"))
def status() -> None:
    """Show registered connections, consents and local data counts."""
    raise typer.Exit(code=_handle_status())


@app.command(help=t("cli.connect.help"), rich_help_panel=t("cli.panel.connections"))
def connect(
    sandbox: Annotated[bool, typer.Option("--sandbox", help=t("cli.connect.sandbox"))] = False,
    sync: Annotated[bool, typer.Option("--sync/--no-sync", help=t("cli.connect.sync"))] = True,
) -> None:
    """Connect accounts through Pluggy Connect in the browser."""
    raise typer.Exit(code=_handle_connect(sandbox=sandbox, sync=sync))


@items_app.command("add", help=t("cli.items.add.help"))
def items_add(
    item_ids: Annotated[list[str], typer.Argument(help=t("cli.items.add.ids"))],
    verify: Annotated[bool, typer.Option("--verify/--no-verify", help=t("cli.items.add.verify"))] = True,
) -> None:
    """Register Pluggy item ids for syncing."""
    raise typer.Exit(code=_handle_items_add(item_ids, verify=verify))


@items_app.command("list", help=t("cli.items.list.help"))
def items_list() -> None:
    """List the registered connections."""
    raise typer.Exit(code=_handle_items_list())


@items_app.command("remove", help=t("cli.items.remove.help"))
def items_remove(item_id: Annotated[str, typer.Argument(help=t("cli.items.remove.id"))]) -> None:
    """Remove a connection and its local data."""
    raise typer.Exit(code=_handle_items_remove(item_id))


@app.command("ver", help=t("cli.ver.help"))
def version_cmd() -> None:
    """Print the version."""
    ui.show_notice(Notice("info", f"llmopenfinance {__version__}"))


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def main() -> None:
    """CLI entry point registered in pyproject.toml."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")
    app()


if __name__ == "__main__":
    main()
