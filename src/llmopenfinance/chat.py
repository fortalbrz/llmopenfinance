"""LLM access through `pyllmrouter <https://github.com/fortalbrz/pyllmrouter>`_, plus tool calling over plain text.

``pyllmrouter`` is the only LLM service of this project: it owns every provider (Claude Agent SDK, Anthropic API,
Gemini, Antigravity, Codex, Ollama, llama.cpp), provider auto-detection, retries, timeouts and history rollback.
It is a *plain-text* chat API, so the assistant's tool loop cannot use a provider's native tool calling. Instead
this module implements one text protocol that works the same on every provider:

* the system prompt lists the tools (see :meth:`llmopenfinance.tools.ToolSpec.describe`) and asks the model to call
  them with ``<fn_call>{"name": ..., "arguments": {...}}</fn_call>`` blocks;
* :func:`stream_turn` streams the reply, withholds the blocks from the displayed text and parses them into
  :class:`~llmopenfinance.tools.ToolCall` values;
* :func:`format_tool_results` renders the results as the next user message, inside ``<fn_result>`` tags.

Only *events* are normalised: :class:`TextDelta` and :class:`ToolCallsReady`.
"""

from __future__ import annotations

import json
import logging
import os
import re
from collections.abc import Generator, Mapping, Sequence
from contextlib import closing
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from pyllmrouter import BaseChat, LLMError, create_chat, detect_provider, normalize_provider
from pyllmrouter.config import load_config

from llmopenfinance.constants import LLM_TEMPERATURE, LOCAL_PROVIDERS
from llmopenfinance.i18n import t
from llmopenfinance.tools import ToolCall, ToolResult

if TYPE_CHECKING:
    from llmopenfinance.settings import LlmSettings

__all__ = [
    "TOOL_CLOSE",
    "TOOL_OPEN",
    "BaseChat",
    "Event",
    "LLMError",
    "TextDelta",
    "ToolCallsReady",
    "create_llm",
    "format_tool_results",
    "is_local",
    "model_label",
    "parse_text_tool_call",
    "parse_tool_calls",
    "provider_name",
    "stream_turn",
]

logger = logging.getLogger(__name__)

# Not ``<tool_call>``: that is the native tool-call tag of Qwen and others, and Ollama's server-side parser for those
# models intercepts it, fails to read our JSON as its own XML format and answers HTTP 500.
TOOL_OPEN = "<fn_call>"
TOOL_CLOSE = "</fn_call>"
# A block ends at its closing tag, at the next opening tag, or at the end of the reply (the model may stop early).
_BLOCK = re.compile(
    re.escape(TOOL_OPEN) + r"(.*?)(?:" + re.escape(TOOL_CLOSE) + r"|(?=" + re.escape(TOOL_OPEN) + r")|\Z)", re.DOTALL
)
_JSON = json.JSONDecoder()
ESCAPED_LT = "\\u003c"  # JSON escape of "<"


@dataclass(frozen=True)
class TextDelta:
    """A chunk of assistant text to display.

    Attributes:
        text: Text fragment.
    """

    text: str


@dataclass(frozen=True)
class ToolCallsReady:
    """The model requested tool calls in this turn.

    Attributes:
        calls: Calls to execute (in order).
    """

    calls: tuple[ToolCall, ...]


Event = TextDelta | ToolCallsReady


# ---------------------------------------------------------------------------
# pyllmrouter
# ---------------------------------------------------------------------------


def _quota_switching_allowed(name: str) -> bool:
    """Tell whether quota switching may be enabled for the provider that ``name`` resolves to.

    Args:
        name: Provider name or alias as typed; blank means "automatic" (a failover router, switching is the point).

    Returns:
        bool: ``False`` for a local provider (data must stay local) and for an unknown name (fail closed).
    """
    if not name.strip():
        return True
    try:
        return normalize_provider(name).value not in LOCAL_PROVIDERS
    except (ValueError, LLMError):
        return False


def create_llm(provider: str | None = None, model: str = "", *, settings: LlmSettings | None = None) -> BaseChat:
    """Create the pyllmrouter chat for ``provider``.

    Args:
        provider: A pyllmrouter provider name or alias. ``None``, blank or ``"auto"`` means "not chosen":
            pyllmrouter then reads ``LLMROUTER_PROVIDER`` and finally auto-detects the first usable provider.
        model: Model id (empty = the provider's default, or its model environment variable).
        settings: The ``[llm]`` options of ``config.toml``. ``switch_on_quota`` is forwarded to pyllmrouter
            (``LLMROUTER_SWITCH_ON_QUOTA``, unless you already set it); ``failover = false`` makes an automatic
            choice resolve to ONE detected provider instead of a failover router (as does an explicit ``model``).
            Web search is always off, whatever ``LLMROUTER_WEB_SEARCH`` says.

    Returns:
        BaseChat: A ready chat session. An unknown or unusable provider (missing credential or SDK, server down) raises
        a pyllmrouter ``LLMError``.
    """
    chosen = None if (provider or "").strip().lower() in {"", "auto"} else provider  # None: env var, then detection
    if settings is not None:
        automatic = chosen is None and not os.environ.get("LLMROUTER_PROVIDER")
        if automatic and (not settings.failover or model):  # a failover router ignores ``model``
            chosen = detect_provider()
        # A local model must stay local: never let quota switching fail over to a cloud provider.
        named = chosen or os.environ.get("LLMROUTER_PROVIDER") or load_config().provider or ""
        if settings.switch_on_quota and _quota_switching_allowed(named):
            os.environ.setdefault("LLMROUTER_SWITCH_ON_QUOTA", "1")  # pyllmrouter reads this variable
        elif not _quota_switching_allowed(named):
            os.environ["LLMROUTER_SWITCH_ON_QUOTA"] = "0"  # a local or unknown provider never fails over to a cloud one
    return create_chat(chosen, model or None, web_search=False)  # never let financial data reach web search


def provider_name(llm: Any) -> str:
    """Return the canonical provider id of a chat (``"ollama"``, ``"claude-agent-login"`` ...).

    Args:
        llm: A pyllmrouter chat (or a test double with a ``provider`` attribute).

    Returns:
        str: The provider id.
    """
    return str(llm.provider)


def model_label(llm: Any) -> str:
    """Return the model to show to the user.

    Args:
        llm: A pyllmrouter chat.

    Returns:
        str: The model id, or ``"default"`` when the backend picks its own model.
    """
    return str(llm.model) or "default"


def is_local(llm: Any) -> bool:
    """Tell whether the chat runs on this machine, so no financial data leaves it.

    Args:
        llm: A pyllmrouter chat.

    Returns:
        bool: ``True`` for Ollama and llama.cpp.
    """
    return provider_name(llm) in LOCAL_PROVIDERS


# ---------------------------------------------------------------------------
# Tool protocol
# ---------------------------------------------------------------------------


def _decode_call(raw: str) -> tuple[str, dict[str, Any]] | None:
    """Decode the JSON object of one tool call.

    Accepts ``{"name", "arguments"}`` (also ``parameters``, arguments as a JSON string, or wrapped in ``function``).

    Args:
        raw: Text holding one JSON object (anything before its first ``{`` and after its end is ignored).

    Returns:
        tuple[str, dict[str, Any]] | None: ``(name, arguments)``, or ``None`` when the text is not a tool call.
    """
    start = raw.find("{")
    if start < 0:
        return None
    try:
        data, _ = _JSON.raw_decode(raw[start:])
    except json.JSONDecodeError:
        return None
    if isinstance(data.get("function"), Mapping):
        data = data["function"]
    name = data.get("name")
    arguments = data.get("arguments", data.get("parameters", {}))
    if isinstance(arguments, str):
        try:
            arguments = json.loads(arguments)
        except json.JSONDecodeError:
            return None
    if not isinstance(name, str) or not isinstance(arguments, Mapping):
        return None
    return name, dict(arguments)


def parse_text_tool_call(content: str, tool_names: Sequence[str]) -> dict[str, Any] | None:
    """Recover a tool call that a model wrote as bare JSON (maybe fenced) instead of a ``<fn_call>`` block.

    Args:
        content: Full assistant text.
        tool_names: Valid tool names.

    Returns:
        dict[str, Any] | None: ``{"name", "arguments"}`` or ``None`` if the text is not a tool call.
    """
    text = content.strip()
    if text.startswith("```"):
        text = text.strip("`").removeprefix("json").strip()
    if not text.startswith("{"):
        return None
    decoded = _decode_call(text)
    if decoded is None or decoded[0] not in tool_names:
        return None
    return {"name": decoded[0], "arguments": decoded[1]}


def parse_tool_calls(text: str) -> tuple[ToolCall, ...]:
    """Extract every ``<fn_call>`` block of a reply.

    A block that is not valid JSON becomes a call with an empty name, which the registry answers with an error
    listing the valid tools, so the model can correct itself instead of the question failing.

    Args:
        text: Full assistant text.

    Returns:
        tuple[ToolCall, ...]: The calls in order (empty when the reply has no block).
    """
    calls: list[ToolCall] = []
    for index, raw in enumerate(_BLOCK.findall(text), start=1):
        decoded = _decode_call(raw)
        if decoded is None:
            logger.warning("Unparseable tool call from the model: %.200s", raw.strip())
            calls.append(ToolCall(f"call_{index}", "", {}))
        else:
            calls.append(ToolCall(f"call_{index}", decoded[0], decoded[1]))
    return tuple(calls)


def format_tool_results(results: Sequence[ToolResult], *, final: bool) -> str:
    """Render tool results as the next user message.

    ``<`` is escaped as ``\\u003c`` so third-party text inside a result (a merchant name, say) can never close the
    ``<fn_result>`` tag or open a ``<fn_call>`` block; in JSON strings the escape means the same character.

    Args:
        results: Results in call order.
        final: Add the note that no more tool calls are allowed.

    Returns:
        str: The message text.
    """
    parts = []
    for result in results:
        attrs = f' name="{result.name}"' + (' error="true"' if result.is_error else "")
        body = result.content.replace("<", ESCAPED_LT)
        parts.append(f"<fn_result{attrs}>\n{body}\n</fn_result>")
    parts.append(t("llm.final_answer_note") if final else t("llm.tool_results_note"))
    return "\n".join(parts)


class _TextGate:
    """Withholds tool-call text from the stream shown to the user.

    Text is passed through until a ``<fn_call>`` block starts; from there on everything is kept for parsing. A reply
    that *starts* like JSON (``{`` or a code fence) is withheld entirely, because small models sometimes write their
    call as bare JSON; if it turns out not to be a call, :meth:`flush` returns it as text.

    Args:
        active: ``False`` passes everything through (no tools offered).
    """

    def __init__(self, *, active: bool) -> None:
        self._active = active
        self._pending = ""
        self._lead_checked = False
        self.held = False

    def feed(self, chunk: str) -> str:
        """Consume one streamed chunk.

        Args:
            chunk: Text from the model.

        Returns:
            str: Text that is safe to display now (possibly empty).
        """
        if not self._active:
            return chunk
        self._pending += chunk
        if self.held:
            return ""
        if not self._lead_checked:
            lead = self._pending.lstrip()
            if not lead:
                return ""
            if lead.startswith(("{", "```")):
                self.held = True
                return ""
            self._lead_checked = True
        start = self._pending.find(TOOL_OPEN)
        if start >= 0:
            shown, self._pending = self._pending[:start], self._pending[start:]
            self.held = True
            return shown
        keep = next((n for n in range(len(TOOL_OPEN) - 1, 0, -1) if self._pending.endswith(TOOL_OPEN[:n])), 0)
        shown, self._pending = self._pending[: len(self._pending) - keep], self._pending[len(self._pending) - keep :]
        return shown

    @property
    def withheld(self) -> str:
        """Text kept back so far (the tool-call part of the reply)."""
        return self._pending

    def flush(self) -> str:
        """Return and clear what is still pending (a partial tag prefix, or a JSON-looking reply that was no call).

        Returns:
            str: Text to display.
        """
        text, self._pending = self._pending, ""
        return text


def stream_turn(chat: BaseChat, message: str, tool_names: Sequence[str] = ()) -> Generator[Event]:
    """Send one user message and stream the reply, separating text from tool calls.

    Args:
        chat: The pyllmrouter chat. It records the exchange in its history (and rolls it back on failure).
        message: The user message, or the rendered tool results.
        tool_names: Tools the model may call; empty means a plain answer (no tool-call parsing).

    Yields:
        Event: Text deltas, then :class:`ToolCallsReady` when the reply requested tools. A provider failure or an empty
        answer raises a pyllmrouter ``LLMError`` (the exchange is then not added to the history).
    """
    gate = _TextGate(active=bool(tool_names))
    with closing(chat.chat_stream(message, LLM_TEMPERATURE)) as stream:
        for chunk in stream:
            shown = gate.feed(chunk)
            if shown:
                yield TextDelta(shown)
    if not tool_names:
        return
    calls = parse_tool_calls(gate.withheld)
    if not calls:
        recovered = parse_text_tool_call(gate.withheld, tool_names)
        if recovered is not None:
            calls = (ToolCall("call_1", recovered["name"], recovered["arguments"]),)
    if calls:
        yield ToolCallsReady(calls)
        return
    rest = gate.flush()
    if rest:
        yield TextDelta(rest)
