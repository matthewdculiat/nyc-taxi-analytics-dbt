"""Offline unit tests for NL-to-Cube translator, date guard, and golden set."""

from __future__ import annotations

from contextlib import contextmanager
import json
from pathlib import Path
import shutil
import sys
import tempfile
from types import SimpleNamespace
from typing import Any

import duckdb
import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from nlq.app.translator import (  # noqa: E402
    CubeCatalog,
    MemberInfo,
    ParsedPeriod,
    SemanticTranslator,
    extract_expected_period,
    format_applied_scope,
    validate_date_guard,
    validate_query_against_catalog,
)

GOLDEN_PATH = REPO_ROOT / "nlq" / "tests" / "golden_questions.yml"
NLQ_DB_PATH = REPO_ROOT / "data" / "nlq" / "nlq.duckdb"


@contextmanager
def open_duckdb_readonly(db_path: Path):
    """Open nlq.duckdb read-only; fall back to a temp snapshot if Cube holds a lock."""
    try:
        con = duckdb.connect(str(db_path), read_only=True)
    except duckdb.IOException as exc:
        if "Conflicting lock" not in str(exc):
            raise
        with tempfile.TemporaryDirectory() as tmpdir:
            snap = Path(tmpdir) / db_path.name
            shutil.copy2(db_path, snap)
            with duckdb.connect(str(snap), read_only=True) as con:
                yield con
        return
    with con:
        yield con


def _sample_catalog() -> CubeCatalog:
    members = {
        "monthly_trend.total_trips": MemberInfo(
            name="monthly_trend.total_trips",
            title="Total Trips",
            description="Total combined Yellow taxi and FHVHV trips.",
            member_type="sum",
            kind="measure",
            cube_name="monthly_trend",
            cube_title="Monthly Trip & Complaint Trend",
        ),
        "monthly_trend.month": MemberInfo(
            name="monthly_trend.month",
            title="Month",
            description="Calendar month.",
            member_type="time",
            kind="dimension",
            cube_name="monthly_trend",
            cube_title="Monthly Trip & Complaint Trend",
        ),
        "trips.total_trips": MemberInfo(
            name="trips.total_trips",
            title="Total Trips",
            description="Completed trips.",
            member_type="sum",
            kind="measure",
            cube_name="trips",
            cube_title="Trips by Month and Hour",
        ),
        "trips.service": MemberInfo(
            name="trips.service",
            title="Ride Service",
            description="yellow or fhvhv.",
            member_type="string",
            kind="dimension",
            cube_name="trips",
            cube_title="Trips by Month and Hour",
        ),
        "trips.zone_relation": MemberInfo(
            name="trips.zone_relation",
            title="Congestion Zone Relation",
            description="entering, leaving, within, outside.",
            member_type="string",
            kind="dimension",
            cube_name="trips",
            cube_title="Trips by Month and Hour",
        ),
        "trips.month": MemberInfo(
            name="trips.month",
            title="Month",
            description="Calendar month.",
            member_type="time",
            kind="dimension",
            cube_name="trips",
            cube_title="Trips by Month and Hour",
        ),
    }
    cubes = [
        {
            "name": "monthly_trend",
            "title": "Monthly Trip & Complaint Trend",
            "description": "Monthly totals.",
            "measures": [
                {
                    "name": "monthly_trend.total_trips",
                    "title": "Total Trips",
                    "description": "Total trips.",
                    "type": "sum",
                }
            ],
            "dimensions": [
                {
                    "name": "monthly_trend.month",
                    "title": "Month",
                    "description": "Calendar month.",
                    "type": "time",
                }
            ],
        },
        {
            "name": "trips",
            "title": "Trips by Month and Hour",
            "description": "Trips by month/hour.",
            "measures": [
                {
                    "name": "trips.total_trips",
                    "title": "Total Trips",
                    "description": "Completed trips.",
                    "type": "sum",
                }
            ],
            "dimensions": [
                {
                    "name": "trips.service",
                    "title": "Ride Service",
                    "description": "yellow or fhvhv.",
                    "type": "string",
                },
                {
                    "name": "trips.zone_relation",
                    "title": "Congestion Zone Relation",
                    "description": "zone relation.",
                    "type": "string",
                },
                {
                    "name": "trips.month",
                    "title": "Month",
                    "description": "Calendar month.",
                    "type": "time",
                },
            ],
        },
    ]
    measures_by_cube = {
        "monthly_trend": [members["monthly_trend.total_trips"]],
        "trips": [members["trips.total_trips"]],
    }
    return CubeCatalog(
        cubes=cubes,
        members=members,
        measures_by_cube=measures_by_cube,
        min_month="2023-01",
        max_month="2025-03",
        available_months=[
            "2023-01",
            "2023-02",
            "2023-03",
            "2024-01",
            "2024-02",
            "2024-03",
            "2025-01",
            "2025-02",
            "2025-03",
        ],
    )


def _make_fake_response(payload: dict[str, Any]):
    raw = json.dumps(payload)
    part = SimpleNamespace(text=raw, thought=False)
    cand = SimpleNamespace(content=SimpleNamespace(parts=[part]))
    usage = SimpleNamespace(
        prompt_token_count=100,
        candidates_token_count=40,
        thoughts_token_count=10,
        total_token_count=150,
    )
    return SimpleNamespace(candidates=[cand], text=raw, usage_metadata=usage)


def _offline_translator(responses: list[dict[str, Any]], cube_rows: list[dict[str, Any]]):
    translator = SemanticTranslator.__new__(SemanticTranslator)
    translator.model = "offline-stub"
    translator.cube_base_url = "http://offline"
    translator.catalog = _sample_catalog()

    call_log: list[str] = []
    iter_responses = iter(responses)

    def fake_generate_content(*, model, contents, config):
        call_log.append(contents)
        return _make_fake_response(next(iter_responses))

    translator._client = SimpleNamespace(
        models=SimpleNamespace(generate_content=fake_generate_content)
    )

    def fake_cube_post(path: str, query: dict[str, Any]) -> dict[str, Any]:
        if path == "/load":
            return {"data": cube_rows}
        if path == "/sql":
            return {"sql": {"sql": ["SELECT 1", []]}}
        raise AssertionError(f"Unexpected path: {path}")

    translator._cube_post = fake_cube_post  # type: ignore[method-assign]
    return translator, call_log


# --- 1. Date parser unit tests ---


@pytest.mark.parametrize(
    "question,max_month,expected",
    [
        (
            "Total trips in January 2025?",
            "2025-03",
            ParsedPeriod("2025-01-01", "2025-01-31", "January 2025"),
        ),
        (
            "How many rides in Jan 2025?",
            "2025-03",
            ParsedPeriod("2025-01-01", "2025-01-31", "January 2025"),
        ),
        (
            "Trips in Feb. 2024 (leap year)?",
            "2025-03",
            ParsedPeriod("2024-02-01", "2024-02-29", "February 2024"),
        ),
        (
            "Trips in Feb 2025?",
            "2025-03",
            ParsedPeriod("2025-02-01", "2025-02-28", "February 2025"),
        ),
        (
            "Complaints in Sept 2023?",
            "2025-03",
            ParsedPeriod("2023-09-01", "2023-09-30", "September 2023"),
        ),
        (
            "Trips for 2025-03",
            "2025-03",
            ParsedPeriod("2025-03-01", "2025-03-31", "March 2025"),
        ),
        (
            "Trips from Jan 2025 to Mar 2025",
            "2025-03",
            ParsedPeriod("2025-01-01", "2025-03-31", "January 2025 to March 2025"),
        ),
        (
            "How many trips in Q1 2025?",
            "2025-03",
            ParsedPeriod("2025-01-01", "2025-03-31", "Q1 2025"),
        ),
        (
            "How many complaints in 2024?",
            "2025-03",
            ParsedPeriod("2024-01-01", "2024-12-31", "2024"),
        ),
        (
            "What were total trips last month?",
            "2025-03",
            ParsedPeriod("2025-02-01", "2025-02-28", "February 2025"),
        ),
        (
            "What were total trips last month?",
            "2025-01",
            ParsedPeriod("2024-12-01", "2024-12-31", "December 2024"),
        ),
        (
            "How many rides in the latest month?",
            "2025-03",
            ParsedPeriod("2025-03-01", "2025-03-31", "March 2025"),
        ),
        (
            "Trips this year?",
            "2025-03",
            ParsedPeriod("2025-01-01", "2025-12-31", "2025"),
        ),
        (
            "Trips last year?",
            "2025-03",
            ParsedPeriod("2024-01-01", "2024-12-31", "2024"),
        ),
        (
            "Show the monthly trend of complaints per 100k trips.",
            "2025-03",
            None,
        ),
        (
            "Compare January 2024 vs January 2025.",
            "2025-03",
            None,
        ),
    ],
)
def test_extract_expected_period(question, max_month, expected):
    assert extract_expected_period(question, max_month) == expected


# --- 2. Validator unit tests ---


def test_validate_query_valid():
    cat = _sample_catalog()
    q = {
        "measures": ["trips.total_trips"],
        "dimensions": ["trips.service"],
        "filters": [
            {"member": "trips.zone_relation", "operator": "equals", "values": ["entering"]}
        ],
        "timeDimensions": [
            {"dimension": "trips.month", "dateRange": ["2025-01-01", "2025-01-31"]}
        ],
    }
    assert validate_query_against_catalog(q, cat) is None


def test_validate_query_rejects_unknown_measure():
    cat = _sample_catalog()
    err = validate_query_against_catalog({"measures": ["trips.avg_fare"]}, cat)
    assert err and "Unknown measure" in err


def test_validate_query_rejects_cross_cube_mix():
    cat = _sample_catalog()
    err = validate_query_against_catalog(
        {
            "measures": ["monthly_trend.total_trips"],
            "dimensions": ["trips.service"],
        },
        cat,
    )
    assert err and "unjoined cubes" in err


def test_validate_query_rejects_bad_daterange():
    cat = _sample_catalog()
    err = validate_query_against_catalog(
        {
            "measures": ["trips.total_trips"],
            "timeDimensions": [
                {"dimension": "trips.month", "dateRange": ["2025-02-01", "2025-01-01"]}
            ],
        },
        cat,
    )
    assert err and "start date" in err


def test_validate_query_rejects_invalid_operator():
    cat = _sample_catalog()
    err = validate_query_against_catalog(
        {
            "measures": ["trips.total_trips"],
            "filters": [
                {"member": "trips.service", "operator": "LIKE", "values": ["yellow"]}
            ],
        },
        cat,
    )
    assert err and "Invalid Cube filter operator" in err


def test_load_catalog_excludes_conformed_dim_and_views():
    meta_payload = {
        "cubes": [
            {
                "name": "monthly_trend",
                "type": "cube",
                "title": "Monthly Trend",
                "public": True,
                "measures": [{"name": "monthly_trend.total_trips", "type": "sum", "public": True}],
                "dimensions": [{"name": "monthly_trend.month", "type": "time", "public": True}],
            },
            {
                "name": "trips",
                "type": "cube",
                "title": "Trips",
                "public": True,
                "measures": [{"name": "trips.total_trips", "type": "sum", "public": True}],
                "dimensions": [{"name": "trips.month", "type": "time", "public": True}],
            },
            {
                "name": "trips_daily",
                "type": "cube",
                "title": "Trips Daily",
                "public": True,
                "measures": [{"name": "trips_daily.total_trips", "type": "sum", "public": True}],
                "dimensions": [{"name": "trips_daily.trip_date", "type": "time", "public": True}],
            },
            {
                "name": "complaints_by_borough",
                "type": "cube",
                "title": "Complaints by Borough",
                "public": True,
                "measures": [
                    {"name": "complaints_by_borough.complaint_count", "type": "sum", "public": True}
                ],
                "dimensions": [
                    {"name": "complaints_by_borough.month", "type": "time", "public": True}
                ],
            },
            {
                "name": "months",
                "type": "cube",
                "title": "Months",
                "public": True,
                "measures": [],
                "dimensions": [{"name": "months.month", "type": "time", "public": True}],
            },
            {
                "name": "trips_and_complaints_by_month",
                "type": "view",
                "title": "Trips and 311 Complaints by Month",
                "public": True,
                "measures": [
                    {"name": "trips_and_complaints_by_month.total_trips", "type": "sum", "public": True},
                    {
                        "name": "trips_and_complaints_by_month.complaint_count",
                        "type": "sum",
                        "public": True,
                    },
                ],
                "dimensions": [
                    {"name": "trips_and_complaints_by_month.month", "type": "time", "public": True}
                ],
            },
        ]
    }
    translator = SemanticTranslator.__new__(SemanticTranslator)
    translator._cube_get = lambda path: meta_payload  # type: ignore[method-assign]
    translator._fetch_date_bounds = lambda members: ("2023-01", "2025-03", ["2023-01", "2025-03"])  # type: ignore[method-assign]

    catalog = translator._load_catalog()
    cube_names = {c["name"] for c in catalog.cubes}
    assert cube_names == {"monthly_trend", "trips", "trips_daily", "complaints_by_borough"}
    assert "months.month" not in catalog.members
    assert "trips_and_complaints_by_month.total_trips" not in catalog.members
    assert "trips_and_complaints_by_month" not in catalog.format_for_prompt()


# --- 3. Date guard & retry behavior tests (offline) ---


def test_validate_date_guard_checks_exact_range():
    expected = ParsedPeriod("2025-01-01", "2025-01-31", "January 2025")
    assert (
        validate_date_guard(
            {
                "measures": ["trips.total_trips"],
                "timeDimensions": [
                    {"dimension": "trips.month", "dateRange": ["2025-01-01", "2025-01-31"]}
                ],
            },
            expected,
        )
        is None
    )
    assert validate_date_guard({"measures": ["trips.total_trips"]}, expected) is not None
    assert (
        validate_date_guard(
            {
                "measures": ["trips.total_trips"],
                "timeDimensions": [
                    {"dimension": "trips.month", "dateRange": ["2025-02-01", "2025-02-28"]}
                ],
            },
            expected,
        )
        is not None
    )
    assert validate_date_guard({"measures": ["trips.total_trips"]}, None) is None


def test_date_guard_retries_once_and_succeeds():
    bad_first = {
        "type": "query",
        "cube_query": {
            "measures": ["trips.total_trips"],
            "dimensions": ["trips.service"],
            "filters": [
                {"member": "trips.zone_relation", "operator": "equals", "values": ["entering"]}
            ],
            "timeDimensions": [],
        },
        "explanation": "Trips entering zone.",
    }
    good_retry = {
        "type": "query",
        "cube_query": {
            "measures": ["trips.total_trips"],
            "dimensions": ["trips.service"],
            "filters": [
                {"member": "trips.zone_relation", "operator": "equals", "values": ["entering"]}
            ],
            "timeDimensions": [
                {"dimension": "trips.month", "dateRange": ["2025-01-01", "2025-01-31"]}
            ],
        },
        "explanation": "Trips entering zone in January 2025.",
    }
    translator, call_log = _offline_translator(
        [bad_first, good_retry],
        cube_rows=[
            {"trips.service": "fhvhv", "trips.total_trips": "1594878"},
            {"trips.service": "yellow", "trips.total_trips": "471810"},
        ],
    )
    res = translator.ask("Trips entering the congestion zone in January 2025?")
    assert res.type == "query"
    assert res.gemini_calls == 2
    assert len(call_log) == 2
    assert "2025-01-01" in call_log[1]
    assert res.applied_summary == "Period: 2025-01-01 to 2025-01-31 | Filters: zone_relation = entering"


def test_date_guard_fails_twice_returns_unsupported_never_number():
    bad_query = {
        "type": "query",
        "cube_query": {
            "measures": ["trips.total_trips"],
            "timeDimensions": [],
        },
        "explanation": "All trips.",
    }
    translator, call_log = _offline_translator(
        [bad_query, bad_query],
        cube_rows=[{"trips.total_trips": "999999"}],
    )
    res = translator.ask("Total trips in January 2025?")
    assert res.type == "unsupported"
    assert res.rows == []
    assert res.gemini_calls == 2
    assert len(call_log) == 2
    assert res.explanation == "I couldn't apply the date filter for January 2025."


def test_no_period_question_unaffected_by_date_guard():
    ok_query = {
        "type": "query",
        "cube_query": {
            "measures": ["monthly_trend.total_trips"],
            "timeDimensions": [{"dimension": "monthly_trend.month", "granularity": "month"}],
        },
        "explanation": "Monthly trips across all available months.",
    }
    translator, call_log = _offline_translator(
        [ok_query],
        cube_rows=[{"monthly_trend.month": "2025-01-01", "monthly_trend.total_trips": "100"}],
    )
    res = translator.ask("Show monthly trips across all months.")
    assert res.type == "query"
    assert res.gemini_calls == 1
    assert len(call_log) == 1
    assert res.applied_summary == "Period: all available months | Filters: none"


# --- 4. Applied scope formatting tests ---


def test_format_applied_scope():
    q = {
        "measures": ["trips.total_trips"],
        "timeDimensions": [
            {"dimension": "trips.month", "dateRange": ["2025-01-01", "2025-01-31"]}
        ],
        "filters": [
            {"member": "trips.zone_relation", "operator": "equals", "values": ["entering"]}
        ],
    }
    assert (
        format_applied_scope(q)
        == "Period: 2025-01-01 to 2025-01-31 | Filters: zone_relation = entering"
    )


# --- 5. Golden file structure and reference SQL execution tests ---


def test_golden_file_structure():
    data = yaml.safe_load(GOLDEN_PATH.read_text(encoding="utf-8"))
    questions = data.get("questions", [])
    assert len(questions) == 10

    categories = [q["category"] for q in questions]
    assert categories.count("core") == 5
    assert categories.count("rephrasing") == 2
    assert categories.count("unsupported") == 2
    assert categories.count("edge_case") == 1

    ids = [q["id"] for q in questions]
    assert len(ids) == len(set(ids))

    for q in questions:
        assert q["question"].strip()
        assert q["reference_sql"].strip()
        assert q["expected_type"] in {"query", "unsupported", "no_data_or_unsupported"}
        assert isinstance(q["has_period"], bool)


def test_golden_questions_not_in_translator_prompt():
    translator = SemanticTranslator.__new__(SemanticTranslator)
    translator.catalog = _sample_catalog()
    prompt = translator._build_system_instruction().lower()

    data = yaml.safe_load(GOLDEN_PATH.read_text(encoding="utf-8"))
    for q in data["questions"]:
        assert q["question"].lower() not in prompt


def test_every_golden_reference_sql_runs():
    assert NLQ_DB_PATH.exists(), f"Missing {NLQ_DB_PATH}"
    data = yaml.safe_load(GOLDEN_PATH.read_text(encoding="utf-8"))
    with open_duckdb_readonly(NLQ_DB_PATH) as con:
        for q in data["questions"]:
            rows = con.execute(q["reference_sql"]).fetchall()
            if q["comparison"] == "scalar_int":
                assert len(rows) == 1 and rows[0][0] is not None and int(rows[0][0]) > 0
            elif q["comparison"] == "scalar_float":
                assert len(rows) == 1 and rows[0][0] is not None and float(rows[0][0]) > 0
            elif q["comparison"] == "map_int":
                assert len(rows) >= 2
                assert all(r[0] is not None and int(r[1]) > 0 for r in rows)
            elif q["comparison"] == "unsupported_lists_measures":
                assert len(rows) == 1 and int(rows[0][0]) == 0
            elif q["comparison"] == "no_data_or_unsupported":
                assert len(rows) == 0 or rows[0][0] is None
