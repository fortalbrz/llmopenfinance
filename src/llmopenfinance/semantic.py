"""Entity-based questions without model-written SQL (the ``ask_data`` tool).

The chat model extracts the entities of a question (merchants, categories, accounts, period, amounts, metric,
grouping) into a closed schema. This module grounds the free-text entities against the values that really exist in
the local database, then runs ONE parameterised query assembled from fixed fragments:

* identifiers (columns, aggregates, group expressions, ordering) come only from the maps below, keyed by enums;
* every value, including the matched entity names, is a bound parameter;
* an entity that matches nothing is reported with suggestions instead of being dropped, so a wrong filter never
  produces a plausible but wrong number.
"""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field
from datetime import date
from typing import Any

import duckdb

from llmopenfinance.analytics import KINDS, month_start, today_local
from llmopenfinance.categorize import strip_accents
from llmopenfinance.constants import TOOL_ROW_LIMIT

__all__ = [
    "GROUPS",
    "MAX_ENTITIES",
    "MEASURES",
    "METRICS",
    "ORDERS",
    "Resolution",
    "ask_data",
    "resolve_entities",
]

METRICS = ("sum", "count", "average", "max", "min")
MEASURES = ("spend", "flow")
GROUPS = ("none", "month", "year", "weekday", "category", "merchant", "account", "account_type", "kind")
ORDERS = ("value_desc", "value_asc", "label")
MAX_ENTITIES = 10
FUZZY_CUTOFF = 0.75
SUGGESTION_CUTOFF = 0.4
MAX_SUGGESTIONS = 5
TOKEN_MIN_LENGTH = 4

_MERCHANT = "coalesce(nullif(merchant, ''), description)"
_SLOT_COLUMNS: dict[str, tuple[str, ...]] = {
    "merchants": (_MERCHANT,),
    "categories": ("category", "category_pluggy"),
    "accounts": ("account_name",),
}
_MEASURE_SQL = {"spend": "spend", "flow": "flow"}
_METRIC_SQL = {"sum": "sum({m})", "count": "count(*)", "average": "avg({m})", "max": "max({m})", "min": "min({m})"}
_GROUP_SQL = {
    "none": "'all'",
    "month": "month",
    "year": "strftime(date, '%Y')",
    "weekday": "dayname(date)",
    "category": "coalesce(category, '')",
    "merchant": _MERCHANT,
    "account": "coalesce(account_name, '')",
    "account_type": "coalesce(account_type, '')",
    "kind": "kind",
}
_ORDER_SQL = {"value_desc": "value DESC, label", "value_asc": "value ASC, label", "label": "label"}


@dataclass(frozen=True)
class Resolution:
    """The outcome of grounding one entity slot.

    Attributes:
        matched: Real database values to filter on (empty when nothing matched).
        unresolved: One ``{"requested": str, "suggestions": list[str]}`` per requested name with no match.
    """

    matched: list[str] = field(default_factory=list)
    unresolved: list[dict[str, Any]] = field(default_factory=list)


def _candidates(con: duckdb.DuckDBPyConnection, slot: str) -> dict[str, list[str]]:
    """Map every folded value of a slot to the real values it stands for.

    Args:
        con: DuckDB connection.
        slot: Key of :data:`_SLOT_COLUMNS`.

    Returns:
        dict[str, list[str]]: ``strip_accents(value)`` -> distinct real values.
    """
    folded: dict[str, list[str]] = {}
    for column in _SLOT_COLUMNS[slot]:
        rows = con.execute(f"SELECT DISTINCT {column} FROM v_transactions").fetchall()  # ruff: ignore[hardcoded-sql-expression] — fixed map
        for (value,) in rows:
            if value:
                real = folded.setdefault(strip_accents(str(value)).strip(), [])
                if str(value) not in real:
                    real.append(str(value))
    return folded


def _with_tokens(folded: dict[str, list[str]]) -> dict[str, list[str]]:
    """Add every word of a candidate as an extra key, so ``netfliks`` can reach ``netflix.com``.

    Args:
        folded: Candidates from :func:`_candidates`.

    Returns:
        dict[str, list[str]]: ``folded`` plus the word keys (full values win on a clash).
    """
    pool = dict(folded)
    for cand, values in folded.items():
        for token in re.split(r"[^a-z0-9]+", cand):
            if len(token) >= TOKEN_MIN_LENGTH:
                pool.setdefault(token, [])
                pool[token] += [v for v in values if v not in pool[token]]
    return pool


def _match(name: str, folded: dict[str, list[str]]) -> list[str]:
    """Find the real values for one requested name: exact, then substring, then fuzzy.

    Args:
        name: Name as the user said it.
        folded: Candidates from :func:`_candidates`.

    Returns:
        list[str]: Real values (empty when nothing is close enough).
    """
    key = strip_accents(name).strip()
    if not key:
        return []
    if key in folded:
        return list(folded[key])
    contained = [value for cand, values in folded.items() if key in cand for value in values]
    if contained:
        return contained
    pool = _with_tokens(folded)
    close = difflib.get_close_matches(key, list(pool), n=1, cutoff=FUZZY_CUTOFF)
    return list(pool[close[0]]) if close else []


def resolve_entities(con: duckdb.DuckDBPyConnection, slot: str, names: list[str]) -> Resolution:
    """Ground requested entity names against the values stored in the database.

    Args:
        con: DuckDB connection.
        slot: ``merchants``, ``categories`` or ``accounts``.
        names: Names extracted from the user's question.

    Returns:
        Resolution: Matched real values plus the unmatched names with close suggestions.
    """
    folded = _candidates(con, slot)
    matched: list[str] = []
    unresolved: list[dict[str, Any]] = []
    for name in names:
        found = _match(name, folded)
        if found:
            matched += [value for value in found if value not in matched]
            continue
        near = difflib.get_close_matches(
            strip_accents(name).strip(), list(folded), n=MAX_SUGGESTIONS, cutoff=SUGGESTION_CUTOFF
        )
        unresolved.append({"requested": name, "suggestions": [folded[cand][0] for cand in near]})
    return Resolution(matched, unresolved)


def _period(args: dict[str, Any], today: date) -> tuple[date | None, date | None]:
    """Work out the inclusive date range from ``date_from`` / ``date_to`` / ``months``.

    Args:
        args: Validated tool arguments.
        today: Reference date.

    Returns:
        tuple[date | None, date | None]: ``(start, end)``; explicit dates win over ``months``.
    """
    start = date.fromisoformat(args["date_from"]) if args.get("date_from") else None
    end = date.fromisoformat(args["date_to"]) if args.get("date_to") else None
    if start is None and end is None and args.get("months"):
        start = month_start(today, int(args["months"]) - 1)
    return start, end


def _entity_filters(
    con: duckdb.DuckDBPyConnection, args: dict[str, Any]
) -> tuple[list[str], list[Any], dict[str, list[str]], dict[str, list[dict[str, Any]]], bool]:
    """Ground the entity slots and turn the matches into ``IN (?, ...)`` clauses.

    Args:
        con: DuckDB connection.
        args: Tool arguments.

    Returns:
        tuple: ``(clauses, params, resolved, unresolved, blocked)``; ``blocked`` is true when a requested slot
        matched nothing at all (filtering on nothing would answer a different question).
    """
    clauses: list[str] = []
    params: list[Any] = []
    resolved: dict[str, list[str]] = {}
    unresolved: dict[str, list[dict[str, Any]]] = {}
    blocked = False
    for slot, columns in _SLOT_COLUMNS.items():
        names = [str(n) for n in args.get(slot, [])][:MAX_ENTITIES]
        if not names:
            continue
        outcome = resolve_entities(con, slot, names)
        if outcome.unresolved:
            unresolved[slot] = outcome.unresolved
        if not outcome.matched:
            blocked = True
            continue
        resolved[slot] = outcome.matched
        marks = ", ".join("?" for _ in outcome.matched)
        clauses.append("(" + " OR ".join(f"{column} IN ({marks})" for column in columns) + ")")
        params += outcome.matched * len(columns)
    return clauses, params, resolved, unresolved, blocked


def _scalar_filters(
    args: dict[str, Any], kind: str | None, measure: str, start: date | None, end: date | None
) -> tuple[list[str], list[Any]]:
    """Build the clauses for kind, account type, period and amount bounds (all values bound).

    Args:
        args: Tool arguments.
        kind: Validated transaction kind, if any.
        measure: ``spend`` or ``flow``.
        start: Inclusive start date.
        end: Inclusive end date.

    Returns:
        tuple[list[str], list[Any]]: Clauses and their parameters.
    """
    clauses: list[str] = []
    params: list[Any] = []
    if kind:
        clauses.append("kind = ?")
        params.append(kind)
    elif measure == "spend":
        clauses.append("kind IN ('expense', 'refund')")
    if args.get("account_type"):
        clauses.append("account_type = ?")
        params.append(str(args["account_type"]).upper())
    for column_sql, bound in (("date >= CAST(? AS DATE)", start), ("date <= CAST(? AS DATE)", end)):
        if bound:
            clauses.append(column_sql)
            params.append(bound.isoformat())
    for column_sql, name in (("abs(flow) >= ?", "min_amount"), ("abs(flow) <= ?", "max_amount")):
        if args.get(name) is not None:
            clauses.append(column_sql)
            params.append(float(args[name]))
    return clauses, params


def ask_data(con: duckdb.DuckDBPyConnection, args: dict[str, Any], *, today: date | None = None) -> dict[str, Any]:
    """Answer an entity-based question over ``v_transactions`` with one parameterised query.

    Args:
        con: DuckDB connection (read-only).
        args: Arguments already validated against the tool schema (enums are trusted by construction but
            re-checked here, so a direct caller cannot smuggle an identifier in).
        today: Reference date (default: today in the home time zone).

    Returns:
        dict[str, Any]: ``interpreted`` (the final filters), ``resolved`` and ``unresolved`` entities, ``groups``
        (``label``, ``value``, ``transactions``, ``currency``), ``totals`` per currency, ``row_count``, ``truncated``.

    Raises:
        ValueError: If an enum argument is not one of the allowed values.
    """
    metric = args.get("metric", "sum")
    measure = args.get("measure", "spend")
    group_by = args.get("group_by", "none")
    order = args.get("order", "value_desc")
    for value, allowed in ((metric, METRICS), (measure, MEASURES), (group_by, GROUPS), (order, ORDERS)):
        if value not in allowed:
            raise ValueError(f"{value!r} is not one of {list(allowed)}")
    kind = args.get("kind")
    if kind is not None and kind not in KINDS:
        raise ValueError(f"{kind!r} is not one of {list(KINDS)}")
    limit = max(1, min(int(args.get("limit", TOOL_ROW_LIMIT)), TOOL_ROW_LIMIT))
    start, end = _period(args, today or today_local())

    clauses, params, resolved, unresolved, blocked = _entity_filters(con, args)
    scalar_clauses, scalar_params = _scalar_filters(args, kind, measure, start, end)
    clauses += scalar_clauses
    params += scalar_params

    interpreted = {
        "metric": metric,
        "measure": measure,
        "group_by": group_by,
        "kind": kind or ("expense+refund" if measure == "spend" else "any"),
        "date_from": start.isoformat() if start else None,
        "date_to": end.isoformat() if end else None,
        "account_type": args.get("account_type"),
        "min_amount": args.get("min_amount"),
        "max_amount": args.get("max_amount"),
        "order": order,
        "limit": limit,
    }
    result: dict[str, Any] = {
        "interpreted": interpreted,
        "resolved": resolved,
        "unresolved": unresolved,
        "groups": [],
        "totals": {},
        "row_count": 0,
        "truncated": False,
    }
    if blocked:
        return result
    where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    value_sql = _METRIC_SQL[metric].format(m=_MEASURE_SQL[measure])
    cursor = con.execute(
        f"SELECT {_GROUP_SQL[group_by]} AS label, currency_code AS currency, round({value_sql}, 2) AS value, "  # ruff: ignore[hardcoded-sql-expression] — fixed maps, values bound
        f"count(*) AS transactions FROM v_transactions {where} GROUP BY 1, 2 ORDER BY {_ORDER_SQL[order]} "
        f"LIMIT {limit + 1}",
        params,
    )
    rows = [dict(zip(("label", "currency", "value", "transactions"), row, strict=True)) for row in cursor.fetchall()]
    result["truncated"] = len(rows) > limit
    result["groups"] = rows[:limit]
    result["row_count"] = len(result["groups"])
    totals = con.execute(
        f"SELECT currency_code, round({value_sql}, 2), count(*) FROM v_transactions {where} GROUP BY 1 ORDER BY 1",  # ruff: ignore[hardcoded-sql-expression] — fixed maps, values bound
        params,
    ).fetchall()
    result["totals"] = {str(currency): {"value": value, "transactions": count} for currency, value, count in totals}
    return result
