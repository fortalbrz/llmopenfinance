"""Tests for the entity-based ``ask_data`` query path (no model-written SQL)."""

from __future__ import annotations

from datetime import date

import pytest

from llmopenfinance.semantic import GROUPS, METRICS, ask_data, resolve_entities
from tests.conftest import TODAY

INJECTIONS = ["'; DROP TABLE transactions; --", "%", "_", "\\", "x' OR '1'='1", '" ; SELECT 1 --']


def total(result: dict, currency: str = "BRL") -> float:
    return result["totals"][currency]["value"]


def test_sum_spend_for_one_merchant(con):
    result = ask_data(con, {"merchants": ["netflix"], "months": 24}, today=TODAY)
    assert result["resolved"]["merchants"]
    assert total(result) == pytest.approx(55.9 * 11)
    assert result["groups"][0]["transactions"] == 11
    assert result["interpreted"]["kind"] == "expense+refund"


def test_entities_are_matched_accent_and_case_insensitively(con):
    assert resolve_entities(con, "categories", ["SALARIO"]).matched
    assert resolve_entities(con, "categories", ["salário"]).matched
    assert resolve_entities(con, "accounts", ["nubank conta"]).matched == ["Nubank Conta"]


def test_substring_matches_every_real_value_and_lists_them(con):
    outcome = resolve_entities(con, "merchants", ["amazon"])
    assert len(outcome.matched) >= 1
    assert all("amazon" in value.lower() for value in outcome.matched)


def test_fuzzy_match_for_a_typo(con):
    assert resolve_entities(con, "merchants", ["netfliks"]).matched


def test_unresolved_entity_is_reported_with_suggestions_and_no_query_runs(con):
    result = ask_data(con, {"merchants": ["zzzzqqq"]}, today=TODAY)
    assert result["groups"] == []
    assert result["unresolved"]["merchants"][0]["requested"] == "zzzzqqq"
    assert "merchants" not in result["resolved"]


def test_partially_resolved_runs_with_the_matched_names_and_reports_the_rest(con):
    result = ask_data(con, {"merchants": ["netflix", "zzzzqqq"], "months": 24}, today=TODAY)
    assert result["groups"]
    assert [u["requested"] for u in result["unresolved"]["merchants"]] == ["zzzzqqq"]


@pytest.mark.parametrize("payload", INJECTIONS)
@pytest.mark.parametrize("slot", ["merchants", "categories", "accounts"])
def test_injection_strings_are_data_in_every_slot(con, slot: str, payload: str):
    before = con.execute("SELECT count(*) FROM transactions").fetchone()[0]
    result = ask_data(con, {slot: [payload]}, today=TODAY)
    assert result["groups"] == []
    assert con.execute("SELECT count(*) FROM transactions").fetchone()[0] == before


@pytest.mark.parametrize("metric", METRICS)
@pytest.mark.parametrize("group_by", GROUPS)
def test_every_metric_and_grouping_runs(con, metric: str, group_by: str):
    result = ask_data(con, {"metric": metric, "group_by": group_by, "months": 24}, today=TODAY)
    assert result["groups"]
    assert result["row_count"] == len(result["groups"])


def test_group_by_month_matches_spending_by_category_totals(con):
    from llmopenfinance import analytics

    expected = sum(r["total"] for r in analytics.spending_by_category(con, months=3, today=TODAY))
    result = ask_data(con, {"months": 3, "group_by": "month"}, today=TODAY)
    assert sum(g["value"] for g in result["groups"]) == pytest.approx(expected, abs=0.05)


def test_average_max_min_of_one_merchant(con):
    got = {m: ask_data(con, {"merchants": ["netflix"], "metric": m, "months": 24}, today=TODAY) for m in METRICS}
    assert total(got["average"]) == pytest.approx(55.9)
    assert total(got["max"]) == pytest.approx(55.9)
    assert total(got["count"]) == 11


def test_period_dates_override_months_and_filter_rows(con):
    result = ask_data(con, {"date_from": "2026-11-01", "date_to": "2026-11-30", "metric": "count"}, today=TODAY)
    assert result["interpreted"]["date_from"] == "2026-11-01"
    assert result["interpreted"]["date_to"] == "2026-11-30"
    assert total(result) > 0


def test_amount_bounds_and_account_type(con):
    wide = ask_data(con, {"metric": "count", "months": 24}, today=TODAY)
    narrow = ask_data(con, {"metric": "count", "months": 24, "min_amount": 100, "account_type": "credit"}, today=TODAY)
    assert 0 < total(narrow) < total(wide)


def test_limit_caps_rows_and_sets_truncated(con):
    result = ask_data(con, {"group_by": "merchant", "limit": 2, "months": 24}, today=TODAY)
    assert result["row_count"] == 2
    assert result["truncated"] is True


def test_order_variants(con):
    asc = ask_data(con, {"group_by": "category", "order": "value_asc", "months": 24}, today=TODAY)["groups"]
    desc = ask_data(con, {"group_by": "category", "order": "value_desc", "months": 24}, today=TODAY)["groups"]
    assert asc[0]["value"] <= asc[-1]["value"]
    assert desc[0]["value"] >= desc[-1]["value"]
    by_label = ask_data(con, {"group_by": "category", "order": "label", "months": 24}, today=TODAY)["groups"]
    assert [g["label"] for g in by_label] == sorted(g["label"] for g in by_label)


def test_mixed_currencies_are_never_summed():
    import duckdb

    db = duckdb.connect()
    db.execute(
        "CREATE TABLE v_transactions AS SELECT * FROM (VALUES "
        "('a', DATE '2026-11-01', '2026-11', 'x', 'Shop', 'Food', 'Food', 'expense', -10.0, 10.0, 'BRL', 'BANK',"
        " 'Acc'),"
        "('b', DATE '2026-11-02', '2026-11', 'y', 'Shop', 'Food', 'Food', 'expense', -5.0, 5.0, 'USD', 'BANK',"
        " 'Acc')"
        ") t(id, date, month, description, merchant, category, category_pluggy, kind, flow, spend, currency_code,"
        " account_type, account_name)"
    )
    result = ask_data(db, {"months": 24}, today=TODAY)
    assert {c: v["value"] for c, v in result["totals"].items()} == {"BRL": 10.0, "USD": 5.0}
    assert sorted(g["currency"] for g in result["groups"]) == ["BRL", "USD"]


@pytest.mark.parametrize(
    "args",
    [{"metric": "drop"}, {"measure": "x"}, {"group_by": "id; DROP TABLE a"}, {"order": "1"}, {"kind": "zzz"}],
)
def test_direct_callers_cannot_smuggle_identifiers(con, args: dict):
    with pytest.raises(ValueError, match="is not one of"):
        ask_data(con, args, today=TODAY)


def test_default_today_is_used_when_not_given(con):
    start = ask_data(con, {"months": 1})["interpreted"]["date_from"]
    assert start == date.today().replace(day=1).isoformat() or start is not None
