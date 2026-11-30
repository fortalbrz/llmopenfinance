"""Test doubles for the LLM: a real pyllmrouter ``BaseChat`` whose backend replays scripted replies.

Subclassing the real ``BaseChat`` means the tests exercise pyllmrouter's own history, rollback and locking, and only the
network call is replaced.
"""

from __future__ import annotations

import json
from collections.abc import Iterator, Sequence
from typing import ClassVar

from pyllmrouter import BaseChat, Message, Provider, ProviderStatus

from llmopenfinance.tools import ToolCall

Reply = str | Sequence[str] | Exception
"""One scripted backend call: the whole reply, its chunks, or an exception to raise."""

CALL = '<fn_call>{{"name": "{name}", "arguments": {arguments}}}</fn_call>'


def tool_call(name: str, arguments: str = "{}") -> str:
    """Render one ``<fn_call>`` block the way a well-behaved model writes it.

    Args:
        name: Tool name.
        arguments: JSON text of the arguments.

    Returns:
        str: The block.
    """
    return CALL.format(name=name, arguments=arguments)


class ScriptedChat(BaseChat):
    """A pyllmrouter chat on the local provider id (``ollama``) that answers from a script.

    Attributes:
        replies: Scripted backend calls, consumed in order.
        sent: The message list received by each backend call.
        reachable: Result of :meth:`verify_connection`.
    """

    provider: ClassVar[Provider] = Provider.OLLAMA
    default_model = "fake-model"

    def __init__(self, replies: Sequence[Reply] = (), *, reachable: bool = True) -> None:
        super().__init__("fake-model")
        self.replies: list[Reply] = list(replies)
        self.sent: list[list[Message]] = []
        self.reachable = reachable
        self.max_retries = 0

    @classmethod
    def check_available(cls) -> ProviderStatus:
        """Report the fake as available.

        Returns:
            ProviderStatus: Always available.
        """
        return ProviderStatus(cls.provider, True, "fake")

    def verify_connection(self) -> bool:
        """Return the scripted reachability.

        Returns:
            bool: ``reachable``.
        """
        return self.reachable

    @property
    def user_messages(self) -> list[str]:
        """Every user message the backend received in its last call, in order."""
        return [m["content"] for m in self.sent[-1] if m["role"] == "user"]

    def _stream(self, messages: list[Message], temperature: float | None, max_tokens: int | None) -> Iterator[str]:
        """Replay the next scripted reply.

        Args:
            messages: Message list the chat sends (recorded in ``sent``).
            temperature: Ignored.
            max_tokens: Ignored.

        Yields:
            str: Reply chunks.
        """
        self.sent.append(list(messages))
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        yield from [reply] if isinstance(reply, str) else reply


class RemoteScriptedChat(ScriptedChat):
    """Same fake, but on a provider id that is not local (the financial data leaves the machine)."""

    provider: ClassVar[Provider] = Provider.ANTHROPIC


def scripted(provider: str, replies: Sequence[Reply] = (), *, reachable: bool = True) -> ScriptedChat:
    """Build a fake chat for a provider id.

    Args:
        provider: ``"ollama"`` (local) or any other id (remote, reported as ``anthropic``).
        replies: Scripted backend calls.
        reachable: Result of the connection check.

    Returns:
        ScriptedChat: The fake.
    """
    cls = ScriptedChat if provider == "ollama" else RemoteScriptedChat
    return cls(replies, reachable=reachable)


def answer(text: str) -> str:
    """Script a plain answer (a reply without tool calls).

    Args:
        text: The answer.

    Returns:
        str: The scripted reply.
    """
    return text


def tool_turn(*calls: ToolCall) -> str:
    """Script a reply that calls tools.

    Args:
        *calls: The calls the model makes.

    Returns:
        str: One ``<fn_call>`` block per call.
    """
    return "".join(tool_call(c.name, json.dumps(dict(c.arguments))) for c in calls)


def fake_llm(replies: Sequence[Reply] = (), *, provider: str = "anthropic", reachable: bool = True) -> ScriptedChat:
    """Build a fake chat (remote unless ``provider`` is ``ollama``).

    Args:
        replies: Scripted backend calls.
        provider: ``"ollama"`` for a local chat.
        reachable: Result of the connection check.

    Returns:
        ScriptedChat: The fake.
    """
    return scripted(provider, replies, reachable=reachable)
