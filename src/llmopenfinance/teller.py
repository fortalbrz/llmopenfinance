"""Thin HTTP client for the Teller API (North America) that returns Pluggy-shaped dicts.

Facts encoded here (https://teller.io/docs/api):

* Authentication is HTTP Basic with the **access token as the username** (empty password). Outside ``sandbox``
  every request must also present the application's **mTLS client certificate**.
* One access token per bank enrollment, delivered by Teller Connect. Teller has no endpoint to list enrollments or
  tokens, so :class:`TellerTokenStore` keeps them locally (file mode 0600).
* ``GET /accounts``, ``/accounts/{id}/balances``, ``/accounts/{id}/transactions`` (``count`` + ``from_id`` paging
  backwards, ``amount`` is a signed string). There are no bills, investments, loans or category tree
  (:class:`~llmopenfinance.providers.UnsupportedProductError`).
* 401/403 = missing/revoked token (the user must reconnect), 429 = rate limit, 5xx = retried.

Sign convention (assumption to re-verify against live data): for ``depository`` accounts a negative amount is money
out; for ``credit`` accounts a positive amount is a charge. Both are mapped to the Pluggy ``type`` (``DEBIT`` =
money out / charge, ``CREDIT`` = money in / payment) that :func:`llmopenfinance.categorize.signed_flow` expects.
"""

from __future__ import annotations

import json
import logging
import os
import ssl
import tempfile
import threading
import time
from collections.abc import Callable, Iterator, Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any, Self

import httpx

from llmopenfinance.constants import TELLER_API_URL, TELLER_PAGE_SIZE
from llmopenfinance.providers import ProviderError, UnsupportedProductError

if TYPE_CHECKING:
    from llmopenfinance.settings import Settings

logger = logging.getLogger(__name__)

__all__ = ["TellerClient", "TellerError", "TellerTokenStore", "normalise_account", "normalise_transaction"]

JsonDict = dict[str, Any]
_RETRY_STATUS = frozenset({429, 500, 502, 503, 504})
_MAX_RETRY_WAIT_SECONDS = 60.0

#: Teller category -> the English Pluggy category the local categoriser already understands.
_CATEGORY_MAP: dict[str, str] = {
    "accommodation": "Travel",
    "advertising": "Services",
    "bar": "Eating out",
    "charity": "Donations",
    "clothing": "Clothing",
    "dining": "Eating out",
    "education": "Education",
    "electronics": "Electronics",
    "entertainment": "Leisure",
    "fuel": "Gas stations",
    "groceries": "Groceries",
    "health": "Healthcare",
    "home": "Housing",
    "income": "Income",
    "insurance": "Insurance",
    "investment": "Investments",
    "loan": "Loans",
    "office": "Office supplies",
    "phone": "Telecommunications",
    "service": "Services",
    "shopping": "Shopping",
    "software": "Digital services",
    "sport": "Wellness and fitness",
    "tax": "Taxes",
    "transport": "Transportation",
    "transportation": "Transportation",
    "utilities": "Utilities",
}
_SUBTYPES = {
    "checking": "CHECKING_ACCOUNT",
    "savings": "SAVINGS_ACCOUNT",
    "credit_card": "CREDIT_CARD",
}


class TellerError(ProviderError):
    """Raised when the Teller API answers with a non-success status (the message never contains a token)."""


def _to_float(value: Any) -> float | None:
    """Parse a Teller decimal string.

    Args:
        value: ``"12.30"``, ``None`` or a number.

    Returns:
        float | None: The number, or ``None`` when absent or malformed.
    """
    try:
        return None if value is None else float(value)
    except (TypeError, ValueError):
        return None


def normalise_account(raw: Mapping[str, Any], balances: Mapping[str, Any] | None = None) -> JsonDict:
    """Convert a Teller account (+ its balances) to a Pluggy-shaped account.

    Args:
        raw: Teller account JSON.
        balances: Teller ``/balances`` JSON (``ledger`` / ``available``), if fetched.

    Returns:
        JsonDict: Pluggy-shaped account (``id``, ``itemId``, ``type``, ``balance``, ``currencyCode``...).
    """
    is_credit = str(raw.get("type")) == "credit"
    ledger = _to_float((balances or {}).get("ledger"))
    available = _to_float((balances or {}).get("available"))
    institution = str((raw.get("institution") or {}).get("name") or "")
    name = str(raw.get("name") or "")
    account: JsonDict = {
        "id": str(raw.get("id")),
        "itemId": str(raw.get("enrollment_id") or ""),
        "type": "CREDIT" if is_credit else "BANK",
        "subtype": _SUBTYPES.get(str(raw.get("subtype")), str(raw.get("subtype") or "").upper() or None),
        "name": name,
        "marketingName": f"{institution} {name}".strip() or None,
        "number": raw.get("last_four"),
        "balance": ledger if ledger is not None else available,
        "currencyCode": str(raw.get("currency") or "USD").upper(),
    }
    if is_credit and available is not None:
        account["creditData"] = {
            "availableCreditLimit": available,
            "creditLimit": None if ledger is None else ledger + available,
        }
    return account


_OWN_COUNTERPARTIES = frozenset({"yourself", "self", "you"})


def _pluggy_category(
    tx_type: str, details: Mapping[str, Any], *, is_credit_account: bool, counterparty: str
) -> str | None:
    """Pick the English Pluggy category of a Teller transaction, preferring its ``type`` code.

    Transfers and card payments must be recognised (they are not spending); Teller's ``details.category`` is often just
    ``general`` for them, so the ``type`` code decides first.

    Args:
        tx_type: Teller ``type`` (``transfer``, ``payment``, ``interest``, ``fee``, ``card_payment``...).
        details: Teller ``details`` object.
        is_credit_account: Whether the owning account is a credit card.
        counterparty: Counterparty name (may be empty).

    Returns:
        str | None: A Pluggy category name, or ``None`` when unknown.
    """
    if tx_type == "transfer":
        return "Same person transfer" if counterparty.strip().lower() in _OWN_COUNTERPARTIES else "Transfers"
    if is_credit_account and tx_type == "payment":
        return "Credit card payment"  # money in on the card = a bill payment, not income
    if tx_type == "interest":
        return "Interests charged"
    if tx_type == "fee":
        return "Bank fees"
    return _CATEGORY_MAP.get(str(details.get("category") or "").lower())


def normalise_transaction(raw: Mapping[str, Any], account_type: str | None, currency: str = "USD") -> JsonDict:
    """Convert a Teller transaction to a Pluggy-shaped transaction. Never raises on missing fields.

    Args:
        raw: Teller transaction JSON.
        account_type: ``credit`` (Teller) or anything else for a deposit account.
        currency: ISO code of the owning account.

    Returns:
        JsonDict: Pluggy-shaped transaction (``type`` ``DEBIT``/``CREDIT``, ``status`` ``POSTED``/``PENDING``).
    """
    amount = _to_float(raw.get("amount")) or 0.0
    is_credit_account = str(account_type) in {"credit", "CREDIT"}
    money_out = amount > 0 if is_credit_account else amount < 0
    details = raw.get("details") or {}
    counterparty = (details.get("counterparty") or {}).get("name")
    tx: JsonDict = {
        "id": str(raw.get("id")),
        "date": raw.get("date"),
        "description": raw.get("description") or "",
        "amount": amount,
        "currencyCode": currency,
        "type": "DEBIT" if money_out else "CREDIT",
        "status": "PENDING" if str(raw.get("status")) == "pending" else "POSTED",
        "category": _pluggy_category(
            str(raw.get("type") or ""),
            details,
            is_credit_account=is_credit_account,
            counterparty=str(counterparty or ""),
        ),
        "operationType": raw.get("type"),
    }
    if counterparty:
        tx["merchant"] = {"name": str(counterparty), "businessName": str(counterparty)}
    return tx


class TellerTokenStore:
    """Local store of ``{enrollment_id: access_token}`` (JSON file, mode 0600, atomic writes).

    Args:
        path: Token file; created on the first :meth:`add`.
    """

    def __init__(self, path: Path) -> None:
        self._path = path
        self._lock = threading.Lock()

    def _read(self) -> dict[str, str]:
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return {str(k): str(v) for k, v in data.items()} if isinstance(data, dict) else {}

    def ids(self) -> list[str]:
        """Return the enrollment ids with a stored token.

        Returns:
            list[str]: Ids in insertion order.
        """
        with self._lock:
            return list(self._read())

    def get(self, enrollment_id: str) -> str | None:
        """Return the access token of an enrollment.

        Args:
            enrollment_id: Teller enrollment id.

        Returns:
            str | None: The token, or ``None`` when unknown.
        """
        with self._lock:
            return self._read().get(enrollment_id)

    def remove(self, enrollment_id: str) -> bool:
        """Delete the token of an enrollment (the file is rewritten atomically).

        Args:
            enrollment_id: Teller enrollment id.

        Returns:
            bool: ``True`` when a token was stored and removed.
        """
        with self._lock:
            data = self._read()
            if enrollment_id not in data:
                return False
            del data[enrollment_id]
            self._write(data)
            return True

    def add(self, enrollment_id: str, token: str) -> None:
        """Store (or replace) a token; the file is written atomically with owner-only permissions.

        Args:
            enrollment_id: Teller enrollment id.
            token: Access token (never logged).
        """
        with self._lock:
            data = self._read()
            data[enrollment_id] = token
            self._write(data)

    def _write(self, data: Mapping[str, str]) -> None:
        """Write the token file atomically (caller holds the lock).

        Args:
            data: Complete ``{enrollment_id: token}`` mapping.
        """
        self._path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self._path.parent, prefix=".teller-", suffix=".tmp")
        try:  # mkstemp creates the file owner-only (0600 on POSIX; on Windows it inherits the profile's ACL)
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(data, handle)
            Path(tmp).replace(self._path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise


def _ssl_context(cert: tuple[str, str] | None) -> ssl.SSLContext:
    """Build the TLS context for Teller, presenting the mTLS client certificate when one is configured.

    httpx deprecates its ``cert=`` argument in favour of a context with ``load_cert_chain``.

    Args:
        cert: ``(certificate_path, private_key_path)`` or ``None`` (sandbox).

    Returns:
        ssl.SSLContext: Context trusting certifi's CA bundle. An unreadable file raises ``OSError`` and a malformed PEM
        ``ssl.SSLError``; :meth:`TellerClient.from_settings` turns both into a ``ValueError``.
    """
    import certifi

    context = ssl.create_default_context(cafile=certifi.where())
    if cert is not None:
        context.load_cert_chain(certfile=cert[0], keyfile=cert[1])
    return context


class TellerClient:
    """Teller API client with per-enrollment tokens, retries and pagination.

    Args:
        application_id: Teller application id (``app_...``); used by Teller Connect, kept for diagnostics.
        tokens: Token store with the enrollments' access tokens.
        base_url: API base URL.
        cert: ``(certificate_path, private_key_path)`` for mTLS (required outside sandbox).
        http: Optional pre-built ``httpx.Client`` (tests inject a ``MockTransport``).
        max_retries: Retries for 429/5xx responses.
        sleep: Sleep function (injectable for tests).
    """

    currency = "USD"

    def __init__(
        self,
        application_id: str,
        tokens: TellerTokenStore,
        *,
        base_url: str = TELLER_API_URL,
        cert: tuple[str, str] | None = None,
        http: httpx.Client | None = None,
        max_retries: int = 3,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.application_id = application_id
        self._tokens = tokens
        self._http = http or httpx.Client(base_url=base_url, timeout=60.0, verify=_ssl_context(cert))
        self._max_retries = max_retries
        self._sleep = sleep
        self._lock = threading.Lock()
        self._account_tokens: dict[str, str] = {}
        self._account_types: dict[str, tuple[str, str]] = {}

    @classmethod
    def from_settings(cls, settings: Settings, **kwargs: Any) -> TellerClient:
        """Create a client from settings.

        Args:
            settings: Merged settings (``teller`` section and the token file path).
            **kwargs: Forwarded to the constructor.

        Returns:
            TellerClient: Configured client.

        Raises:
            ValueError: When the application id is missing, or the certificate/key are missing outside sandbox.
        """
        teller = settings.teller
        if not teller.application_id:
            raise ValueError("Teller application id missing: set TELLER_APPLICATION_ID (dashboard.teller.io)")
        cert: tuple[str, str] | None = None
        if teller.cert_path or teller.key_path:
            cert = (str(Path(teller.cert_path).expanduser()), str(Path(teller.key_path).expanduser()))
        if teller.environment != "sandbox" and not (teller.cert_path and teller.key_path):
            raise ValueError(
                f"Teller environment {teller.environment!r} requires the mTLS certificate: "
                "set TELLER_CERT_PATH and TELLER_KEY_PATH"
            )
        try:
            return cls(teller.application_id, TellerTokenStore(settings.teller_tokens_path), cert=cert, **kwargs)
        except (OSError, ssl.SSLError) as exc:  # unreadable or malformed PEM
            raise ValueError(
                f"cannot load the Teller mTLS certificate/key ({teller.cert_path}, {teller.key_path}): {exc}"
            ) from exc

    def authenticate(self) -> None:
        """Nothing to do: Teller has no application-level login (each request carries its enrollment's token)."""

    def close(self) -> None:
        """Close the underlying HTTP connection pool."""
        self._http.close()

    def __enter__(self) -> Self:
        """Enter a context manager.

        Returns:
            TellerClient: ``self``.
        """
        return self

    def __exit__(self, *exc_info: object) -> None:
        """Close the client when leaving a ``with`` block.

        Args:
            *exc_info: Exception information (ignored).
        """
        self.close()

    # ------------------------------------------------------------------ plumbing

    def _request(self, token: str, path: str, params: JsonDict | None = None) -> Any:
        """GET ``path`` with the enrollment's token, retrying 429/5xx.

        Args:
            token: Enrollment access token (sent as the Basic-auth username, never logged).
            path: Path relative to the base URL.
            params: Query parameters (``None`` values dropped).

        Returns:
            Any: Decoded JSON body.

        Raises:
            TellerError: On a non-success status or a transport error.
        """
        clean = {k: v for k, v in (params or {}).items() if v is not None}
        attempt = 0
        while True:
            try:
                response = self._http.get(path, params=clean, auth=(token, ""))
            except httpx.TransportError as exc:
                if attempt >= self._max_retries:
                    raise TellerError(f"Teller GET {path} transport error: {type(exc).__name__}") from exc
                self._sleep(min(2.0**attempt, _MAX_RETRY_WAIT_SECONDS))
                attempt += 1
                continue
            if response.status_code in _RETRY_STATUS and attempt < self._max_retries:
                wait = _retry_wait(response, attempt)
                logger.warning("Teller GET %s -> %d; retrying in %.1fs", path, response.status_code, wait)
                self._sleep(wait)
                attempt += 1
                continue
            if response.status_code >= 400:
                raise _error(response, path)
            return response.json() if response.content else {}

    def _token(self, item_id: str) -> str:
        """Return the stored token of an enrollment.

        Args:
            item_id: Enrollment id.

        Returns:
            str: The token. A missing one raises :class:`TellerError` (the user must connect the bank again).
        """
        token = self._tokens.get(item_id)
        if not token:
            raise TellerError(f"no Teller access token stored for enrollment {item_id}: connect the bank again", 401)
        return token

    # ------------------------------------------------------------------ endpoints

    def get_item(self, item_id: str) -> JsonDict:
        """Describe an enrollment (Teller has no item endpoint: ``GET /accounts`` validates the token).

        Args:
            item_id: Enrollment id.

        Returns:
            JsonDict: Pluggy-shaped item. ``lastUpdatedAt`` is absent, so every sync downloads the data. A missing or
            revoked token (401/403) raises :class:`TellerError`.
        """
        accounts = self._request(self._token(item_id), "/accounts")
        institution = (accounts[0].get("institution") or {}) if accounts else {}
        return {
            "id": item_id,
            "status": "UPDATED",
            "executionStatus": "SUCCESS",
            "connector": {"name": institution.get("name") or "Teller"},
        }

    def list_accounts(self, item_id: str) -> list[JsonDict]:
        """List the accounts of an enrollment, with their balances.

        Args:
            item_id: Enrollment id.

        Returns:
            list[JsonDict]: Pluggy-shaped accounts. A failing ``/balances`` call only leaves that balance empty.
        """
        token = self._token(item_id)
        out: list[JsonDict] = []
        for raw in self._request(token, "/accounts") or []:
            account_id = str(raw.get("id"))
            try:
                balances = self._request(token, f"/accounts/{account_id}/balances")
            except TellerError as exc:
                logger.warning("Teller balances unavailable for %s: %s", account_id, exc)
                balances = None
            account = normalise_account({**raw, "enrollment_id": raw.get("enrollment_id") or item_id}, balances)
            with self._lock:
                self._account_tokens[account_id] = token
                self._account_types[account_id] = (str(raw.get("type")), account["currencyCode"])
            out.append(account)
        return out

    def iter_transactions(self, account_id: str) -> Iterator[JsonDict]:
        """Iterate every transaction of an account, newest first (``from_id`` paging).

        Args:
            account_id: Teller account id (call :meth:`list_accounts` first so its token is known).

        Yields:
            JsonDict: Pluggy-shaped transactions.

        Raises:
            TellerError: When the account was not listed first or the API fails.
        """
        with self._lock:
            token = self._account_tokens.get(account_id)
            account_type, currency = self._account_types.get(account_id, ("depository", self.currency))
        if token is None:
            raise TellerError(f"unknown Teller account {account_id}: list the enrollment's accounts first")
        from_id: str | None = None
        while True:
            page = self._request(
                token, f"/accounts/{account_id}/transactions", {"count": TELLER_PAGE_SIZE, "from_id": from_id}
            )
            for raw in page or []:
                yield normalise_transaction(raw, account_type, currency)
            if not page or len(page) < TELLER_PAGE_SIZE:
                return
            from_id = str(page[-1].get("id"))

    def list_bills(self, account_id: str) -> list[JsonDict]:  # ruff: ignore[unused-method-argument]
        """Teller has no card bills.

        Args:
            account_id: Ignored.

        Raises:
            UnsupportedProductError: Always.
        """
        raise UnsupportedProductError("Teller does not offer credit-card bills")

    def list_investments(self, item_id: str) -> list[JsonDict]:  # ruff: ignore[unused-method-argument]
        """Teller has no investment positions.

        Args:
            item_id: Ignored.

        Raises:
            UnsupportedProductError: Always.
        """
        raise UnsupportedProductError("Teller does not offer investments")

    def list_loans(self, item_id: str) -> list[JsonDict]:  # ruff: ignore[unused-method-argument]
        """Teller has no loans.

        Args:
            item_id: Ignored.

        Raises:
            UnsupportedProductError: Always.
        """
        raise UnsupportedProductError("Teller does not offer loans")

    def list_categories(self) -> list[JsonDict]:
        """Teller has no category tree (categories arrive on each transaction).

        Returns:
            list[JsonDict]: Always empty.
        """
        return []


def _retry_wait(response: httpx.Response, attempt: int) -> float:
    """Seconds to wait before retrying (``Retry-After`` when present, else exponential).

    Args:
        response: The 429/5xx response.
        attempt: Zero-based retry number.

    Returns:
        float: Seconds, capped at 60.
    """
    value = response.headers.get("Retry-After")
    if value:
        try:
            return min(max(float(value), 0.0), _MAX_RETRY_WAIT_SECONDS)
        except ValueError:
            pass
    return min(2.0**attempt, _MAX_RETRY_WAIT_SECONDS)


def _error(response: httpx.Response, path: str) -> TellerError:
    """Build a :class:`TellerError` from an error response (token-free message).

    Args:
        response: The failed response.
        path: Request path.

    Returns:
        TellerError: Exception carrying status and Teller's error code.
    """
    code: str | None = None
    message = ""
    try:
        body = response.json()
        error = body.get("error", body) if isinstance(body, dict) else {}
        if isinstance(error, dict):
            code = str(error["code"]) if error.get("code") else None
            message = str(error.get("message") or "")
    except ValueError:
        pass
    hint = " (token revoked or expired: connect the bank again)" if response.status_code in {401, 403} else ""
    return TellerError(
        f"Teller GET {path} -> {response.status_code}: {message[:200]}{hint}".replace("  ", " "),
        status_code=response.status_code,
        code=code,
    )
