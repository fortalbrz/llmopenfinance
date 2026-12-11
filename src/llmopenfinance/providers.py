"""Open Finance providers: the common error types, the client protocol and the factory.

Two providers exist: Pluggy (Brazil, :mod:`llmopenfinance.pluggy`) and Teller (North America,
:mod:`llmopenfinance.teller`). Both return **Pluggy-shaped dicts** so the store, analytics and tools are shared.
Products a provider does not offer raise :class:`UnsupportedProductError` (a warning in the sync, never a failure).
"""

from __future__ import annotations

import os
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

from llmopenfinance.constants import ENV_PLUGGY_CLIENT_ID, ENV_PLUGGY_CLIENT_SECRET

if TYPE_CHECKING:
    from llmopenfinance.settings import Settings

__all__ = [
    "OpenFinanceClient",
    "ProviderError",
    "UnsupportedProductError",
    "has_credentials",
    "make_client",
    "provider_currency",
]

JsonDict = dict[str, Any]


class ProviderError(RuntimeError):
    """Base of every Open Finance provider failure.

    Attributes:
        status_code: HTTP status code (0 for transport errors).
        code: Provider error code, if any.
    """

    def __init__(self, message: str, status_code: int = 0, code: str | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code


class UnsupportedProductError(ProviderError):
    """The provider does not offer this product (bills, investments, loans...); not an error for the user."""

    def __init__(self, message: str) -> None:
        super().__init__(message, status_code=404, code="UNSUPPORTED")


class OpenFinanceClient(Protocol):
    """What the sync needs from a provider (items are bank connections: Pluggy items, Teller enrollments)."""

    def get_item(self, item_id: str) -> JsonDict:
        """Fetch one connection (Pluggy-shaped: ``status``, ``lastUpdatedAt``, ``connector``...)."""
        ...

    def list_accounts(self, item_id: str) -> list[JsonDict]:
        """List the accounts of a connection (Pluggy-shaped)."""
        ...

    def iter_transactions(self, account_id: str) -> Iterator[JsonDict]:
        """Iterate every transaction of an account (Pluggy-shaped)."""
        ...

    def list_bills(self, account_id: str) -> list[JsonDict]:
        """List credit-card bills."""
        ...

    def list_investments(self, item_id: str) -> list[JsonDict]:
        """List investment positions."""
        ...

    def list_loans(self, item_id: str) -> list[JsonDict]:
        """List loans."""
        ...

    def list_categories(self) -> list[JsonDict]:
        """List the provider's category tree."""
        ...

    def authenticate(self) -> None:
        """Validate the credentials early (a no-op for providers without an application-level login)."""
        ...

    def close(self) -> None:
        """Release the HTTP connection pool."""
        ...


def provider_currency(open_finance: str) -> str:
    """Return the home currency of a provider.

    Args:
        open_finance: ``pluggy`` or ``teller``.

    Returns:
        str: ISO 4217 code (``BRL`` or ``USD``).
    """
    return "USD" if open_finance == "teller" else "BRL"


def has_credentials(settings: Settings, environ: Mapping[str, str] | None = None) -> bool:
    """Tell whether the selected provider has what it needs to call its API.

    Args:
        settings: Merged settings.
        environ: Environment mapping (default: ``os.environ``).

    Returns:
        bool: Pluggy: client id and secret set. Teller: application id set, and certificate and key files exist
        unless the environment is ``sandbox``.
    """
    env = os.environ if environ is None else environ
    if settings.open_finance == "pluggy":
        return bool(env.get(ENV_PLUGGY_CLIENT_ID) and env.get(ENV_PLUGGY_CLIENT_SECRET))
    teller = settings.teller
    if not teller.application_id:
        return False
    if teller.environment == "sandbox":
        return True
    return all(p and Path(p).expanduser().is_file() for p in (teller.cert_path, teller.key_path))


def make_client(settings: Settings, **kwargs: Any) -> Any:
    """Create the client of the selected provider.

    Args:
        settings: Merged settings.
        **kwargs: Forwarded to the client constructor (tests inject ``http=``).

    Returns:
        Any: A ``PluggyClient`` or ``TellerClient`` (both satisfy :class:`OpenFinanceClient`).
    """
    if settings.open_finance == "teller":
        from llmopenfinance.teller import TellerClient

        return TellerClient.from_settings(settings, **kwargs)
    from llmopenfinance.pluggy import PluggyClient

    return PluggyClient.from_env(**kwargs)
