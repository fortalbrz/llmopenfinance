"""Teller Connect loopback flow, provider-aware money format and system prompt."""

from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request

import pytest

from llmopenfinance.agent import system_prompt
from llmopenfinance.analytics import money, set_home_currency, today_local
from llmopenfinance.connect import build_teller_page, run_teller_connect_flow
from llmopenfinance.i18n import reset_language


def _post(url: str, payload: object) -> int:
    request = urllib.request.Request(  # ruff: ignore[suspicious-url-open-usage] - loopback test server
        url, data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"}, method="POST"
    )
    try:
        with urllib.request.urlopen(request, timeout=5) as response:  # ruff: ignore[suspicious-url-open-usage]
            return response.status
    except urllib.error.HTTPError as exc:
        return exc.code


def test_page_has_application_id_and_environment_but_no_token() -> None:
    page = build_teller_page("app_abc", "development", "/nonce")
    assert "TellerConnect.setup" in page
    assert "app_abc" in page
    assert '"environment": "development"' in page
    assert "cdn.teller.io/connect/connect.js" in page
    assert "accessToken: e.accessToken" in page
    assert "tok_" not in page


def test_flow_persists_token_before_registering_and_ignores_bad_posts() -> None:
    events: list[tuple[str, ...]] = []

    def browser(url: str) -> None:
        def drive() -> None:
            assert _post(url + "/item", {"enrollmentId": "enr_1"}) == 400  # token missing -> refused
            assert _post(url + "/item", {"enrollmentId": "enr_1", "accessToken": "tok_1"}) == 204
            assert _post(url + "/item", {"enrollmentId": "enr_1", "accessToken": "tok_1"}) == 204  # duplicate
            _post(url + "/done", {})

        threading.Thread(target=drive, daemon=True).start()

    received = run_teller_connect_flow(
        "app_abc",
        "sandbox",
        lambda enrollment, token: events.append(("token", enrollment, token)),
        lambda enrollment: events.append(("item", enrollment)),
        open_browser=browser,
        timeout=10,
    )
    assert received == ["enr_1"]
    assert events[0] == ("token", "enr_1", "tok_1")
    assert ("item", "enr_1") in events


def test_flow_times_out_with_nothing() -> None:
    assert (
        run_teller_connect_flow(
            "app", "sandbox", lambda *_: None, lambda _i: None, open_browser=lambda _u: None, timeout=0.2
        )
        == []
    )


@pytest.mark.parametrize(
    ("value", "currency", "language", "expected"),
    [
        (1234.5, "BRL", "pt-BR", "R$ 1.234,50"),
        (-1234.5, "BRL", "en", "-R$ 1,234.50"),
        (1234.5, "USD", "en", "$1,234.50"),
        (-9.0, "USD", "pt-BR", "-$9,00"),
        (5.0, "CHF", "en", "CHF 5.00"),
        (None, "USD", "en", "—"),
    ],
)
def test_money_formats_by_currency(value: float | None, currency: str, language: str, expected: str) -> None:
    reset_language(language)
    assert money(value, currency) == expected


def test_usd_user_never_sees_reais_in_the_prompt() -> None:
    reset_language("en")
    set_home_currency("USD")
    prompt = system_prompt()
    assert "R$" not in prompt
    assert "$1,234.56" in prompt
    assert "Open Finance (Teller)" in prompt
    assert "Open Finance (Pluggy)" not in prompt
    set_home_currency("BRL")
    assert "R$ 1,234.56" in system_prompt()
    assert "Pluggy" in system_prompt()


def test_today_local_is_a_date_in_both_markets() -> None:
    set_home_currency("USD")
    us = today_local()
    set_home_currency("BRL")
    assert abs((today_local() - us).days) <= 1


def test_teller_page_json_cannot_close_the_script():
    html = build_teller_page("app_x</script><script>alert(1)//", "sandbox", "/n</script>")
    assert html.count("</script>") == 2  # the Teller Connect loader and the inline script only
    assert "\\u003c/script" in html
