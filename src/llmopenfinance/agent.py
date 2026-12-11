"""The financial assistant: system prompt + provider-agnostic tool loop over a pyllmrouter chat.

For each user question: stream a model turn; if the model requests tools (text protocol, see
:mod:`llmopenfinance.chat`), execute them against the read-only DuckDB connection, send the results back as the
next message and repeat (at most ``max_rounds`` tool rounds, then ask for a final answer). Answers follow the
process language (Brazilian Portuguese by default).
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Generator, Iterator, Sequence
from contextlib import closing
from dataclasses import dataclass
from datetime import date

from llmopenfinance.analytics import currency_symbol, home_currency, money, today_brt
from llmopenfinance.chat import (
    TOOL_CLOSE,
    TOOL_OPEN,
    BaseChat,
    LLMError,
    TextDelta,
    ToolCallsReady,
    format_tool_results,
    stream_turn,
)
from llmopenfinance.constants import MAX_TOOL_ROUNDS
from llmopenfinance.i18n import format_date, t
from llmopenfinance.tools import ToolCall, ToolRegistry, ToolSpec

logger = logging.getLogger(__name__)


def system_prompt() -> str:
    """Return the localised system prompt (without date, tools or snapshot).

    Evaluated on every call so it follows the process language; never cache it in a module constant.

    Returns:
        str: The instruction text in the process language.
    """
    symbol = currency_symbol()
    sample = money(1234.56)
    provider = "Teller" if home_currency() == "USD" else "Pluggy"
    return t("prompt.system", money_example=sample, currency=symbol, provider=provider)


def build_system_prompt(snapshot: str, today: date | None = None, tools: Sequence[ToolSpec] = ()) -> str:
    """Compose the system prompt with the tool catalogue and the current financial snapshot.

    Args:
        snapshot: Output of :func:`llmopenfinance.analytics.build_snapshot`.
        today: Reference date.
        tools: Tools the model may call, described in the prompt because pyllmrouter has no native tool calling.

    Returns:
        str: Full system prompt.
    """
    ref = today or today_brt()
    prompt = f"{system_prompt()}\n{t('prompt.today', date=format_date(ref))}"
    if tools:
        catalogue = "\n\n".join(spec.describe() for spec in tools)
        prompt += "\n\n" + t("prompt.tools", open=TOOL_OPEN, close=TOOL_CLOSE, catalogue=catalogue)
    return f"{prompt}\n\n{snapshot}"


@dataclass(frozen=True)
class ToolStatus:
    """A tool call about to run (for the UI).

    Attributes:
        call: The call.
    """

    call: ToolCall


@dataclass(frozen=True)
class AssistantError:
    """A recoverable failure while answering (shown to the user; the loop continues).

    Attributes:
        message: Human-readable error.
    """

    message: str


AssistantEvent = TextDelta | ToolStatus | AssistantError


class FinanceAssistant:
    """Tool-using financial assistant over one pyllmrouter chat.

    Args:
        chat: LLM backend (a pyllmrouter ``BaseChat``).
        registry: Tool registry bound to the read-only store.
        snapshot: Callable returning the current financial snapshot text.
        max_rounds: Maximum tool rounds per question.
    """

    def __init__(
        self,
        chat: BaseChat,
        registry: ToolRegistry,
        snapshot: Callable[[], str],
        *,
        max_rounds: int = MAX_TOOL_ROUNDS,
    ) -> None:
        self.chat = chat
        self.registry = registry
        self._snapshot = snapshot
        self.max_rounds = max_rounds
        self.refresh()

    def refresh(self) -> None:
        """Rebuild the system prompt from fresh data and start a new conversation."""
        self.chat.reset_conversation()  # pyllmrouter keeps the system message in the history, so reset first
        self.chat.set_system_message(build_system_prompt(self._snapshot(), tools=self.registry.specs))
        self.registry.reset_cache()

    def _truncate(self, length: int) -> None:
        """Roll the chat history back to ``length`` messages (between turns, so no turn is running).

        Args:
            length: Number of messages to keep.
        """
        self.chat.conversation_history = self.chat.conversation_history[:length]

    def _compact(self, length: int) -> None:
        """Drop the intermediate tool rounds of the question that started at ``length``.

        Only the question and the final answer are kept, which saves context on every provider (several of them
        re-send the whole transcript each turn).

        Args:
            length: History length before the question was added.
        """
        history = self.chat.conversation_history
        if len(history) > length + 2:
            self.chat.conversation_history = [*history[: length + 1], history[-1]]

    def ask(self, question: str) -> Generator[AssistantEvent]:
        """Answer one question, streaming text and tool-status events.

        Never raises for LLM failures: they are yielded as :class:`AssistantError` and the
        history is rolled back so the next question starts clean.

        Args:
            question: User question.

        Yields:
            AssistantEvent: Text deltas, tool statuses and errors.
        """
        history_length = len(self.chat.get_history())
        self.registry.reset_cache()
        completed = False
        try:
            yield from self._rounds(question)
            completed = True
        except LLMError as exc:
            logger.warning("LLM failure: %s", exc)
            self._truncate(history_length)
            yield AssistantError(str(exc))
            return
        finally:
            # Ctrl+C, a closed generator or any unexpected error must not leave half a question in the history.
            if not completed:
                self._truncate(history_length)
        self._compact(history_length)

    def _rounds(self, question: str) -> Iterator[AssistantEvent]:
        """Run model turns and tool rounds until the model answers (or the budget is spent).

        Args:
            question: User question; the first message sent.

        Yields:
            AssistantEvent: Text deltas and tool statuses.
        """
        message = question
        for round_index in range(self.max_rounds + 1):
            final = round_index == self.max_rounds
            calls: tuple[ToolCall, ...] = ()
            with closing(stream_turn(self.chat, message, () if final else self.registry.names)) as turn:
                for event in turn:
                    if isinstance(event, TextDelta):
                        yield event
                    elif isinstance(event, ToolCallsReady):
                        calls = event.calls
            if not calls:
                return
            for call in calls:
                yield ToolStatus(call)
            message = format_tool_results(self.registry.run_all(calls), final=round_index + 1 == self.max_rounds)

    def answer(self, question: str) -> str:
        """Answer a question and return only the final text (no tool statuses).

        Args:
            question: User question.

        Returns:
            str: Concatenated answer text (errors included as lines prefixed with the localised
            ``chat.error`` label: ``[erro]`` in Portuguese, ``[error]`` in English).
        """
        parts: list[str] = []
        for event in self.ask(question):
            if isinstance(event, TextDelta):
                parts.append(event.text)
            elif isinstance(event, AssistantError):
                parts.append("\n" + t("chat.error", message=event.message))
        return "".join(parts)
