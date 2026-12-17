"""Verify Cube REST API responses match direct DuckDB SQL on data/nlq/nlq.duckdb."""

from contextlib import contextmanager
import json
import math
import os
from pathlib import Path
import shutil
import sys
import tempfile
import time
import urllib.error
import urllib.request

import duckdb

CUBE_API_URL = os.environ.get("CUBE_API_URL", "http://localhost:4000/cubejs-api/v1/load")


@contextmanager
def open_duckdb_readonly(db_path: Path):
    """Open nlq.duckdb read-only; if Cube holds a file lock, query an exact temp copy."""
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


def query_cube(query: dict) -> list[dict]:
    payload = json.dumps({"query": query}).encode("utf-8")
    req = urllib.request.Request(
        CUBE_API_URL,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    for _ in range(15):
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                body = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"Cube HTTP {exc.code}: {detail}") from exc
        except urllib.error.URLError as exc:
            raise RuntimeError(
                f"Could not reach Cube at {CUBE_API_URL}: {exc.reason}"
            ) from exc

        if body.get("error") == "Continue wait":
            time.sleep(0.5)
            continue
        if "error" in body:
            raise RuntimeError(f"Cube API error: {body['error']}")
        return body["data"]

    raise RuntimeError("Cube API timed out with 'Continue wait'")


def float_eq(a: float, b: float) -> bool:
    return math.isclose(a, b, rel_tol=1e-12, abs_tol=1e-12)


def main() -> int:
    repo_root = Path(__file__).resolve().parents[2]
    db_path = repo_root / "data" / "nlq" / "nlq.duckdb"
    if not db_path.exists():
        print(f"ERROR: {db_path} not found. Run nlq/scripts/export_marts.py first.", file=sys.stderr)
        return 1

    results: list[tuple[str, bool, str]] = []

    # Run all direct DuckDB SQL queries first and close the connection before
    # calling Cube, avoiding DuckDB file-lock contention between processes.
    with open_duckdb_readonly(db_path) as con:
        sql_a_rows = con.execute(
            """
            SELECT strftime(month, '%Y-%m-%d'), CAST(SUM(total_trips) AS BIGINT)
            FROM fct_monthly_trend
            GROUP BY 1
            ORDER BY 1
            """
        ).fetchall()
        sql_a_map = {m: int(v) for m, v in sql_a_rows}

        sql_b_rows = con.execute(
            """
            SELECT service, CAST(SUM(trips) AS BIGINT)
            FROM fct_trips_by_month_hour
            WHERE zone_relation = 'entering' AND month = DATE '2025-01-01'
            GROUP BY 1
            ORDER BY 1
            """
        ).fetchall()
        sql_b_map = {svc: int(v) for svc, v in sql_b_rows}

        sql_c_val = float(
            con.execute(
                """
                SELECT CAST(SUM(total_complaints) AS DOUBLE) * 100000.0
                       / CAST(SUM(total_trips) AS DOUBLE)
                FROM fct_monthly_trend
                WHERE month = DATE '2025-02-01'
                """
            ).fetchone()[0]
        )

        sql_d1_trips = int(
            con.execute(
                "SELECT CAST(SUM(trips) AS BIGINT) FROM fct_trips_by_month_hour"
            ).fetchone()[0]
        )
        sql_d1_mt = int(
            con.execute(
                "SELECT CAST(SUM(total_trips) AS BIGINT) FROM fct_monthly_trend"
            ).fetchone()[0]
        )

        sql_d2_weighted, sql_d2_plain = con.execute(
            """
            SELECT
                SUM(avg_duration_minutes * trips) / SUM(trips),
                AVG(avg_duration_minutes)
            FROM fct_trips_by_month_hour
            WHERE month = DATE '2025-01-01'
            """
        ).fetchone()
        sql_d2_weighted = float(sql_d2_weighted)
        sql_d2_plain = float(sql_d2_plain)

        sql_d3 = float(
            con.execute(
                """
                SELECT CAST(SUM(total_complaints) AS DOUBLE) * 100000.0
                       / CAST(SUM(total_trips) AS DOUBLE)
                FROM fct_monthly_trend
                """
            ).fetchone()[0]
        )

    # (a) Total trips by month (monthly_trend) for all 9 months
    cube_a = query_cube(
        {
            "measures": ["monthly_trend.total_trips"],
            "timeDimensions": [
                {"dimension": "monthly_trend.month", "granularity": "month"}
            ],
            "order": {"monthly_trend.month": "asc"},
        }
    )
    cube_a_map = {
        row["monthly_trend.month"][:10]: int(row["monthly_trend.total_trips"])
        for row in cube_a
    }
    ok_a = len(sql_a_map) == 9 and cube_a_map == sql_a_map
    results.append(
        (
            "a. monthly_trend total_trips (9 months)",
            ok_a,
            f"months={len(cube_a_map)}/9, sum={sum(cube_a_map.values()):,} vs sql={sum(sql_a_map.values()):,}",
        )
    )

    # (b) Total trips entering the zone, by service, for 2025-01 (trips cube)
    cube_b = query_cube(
        {
            "measures": ["trips.total_trips"],
            "dimensions": ["trips.service"],
            "filters": [
                {
                    "member": "trips.zone_relation",
                    "operator": "equals",
                    "values": ["entering"],
                }
            ],
            "timeDimensions": [
                {
                    "dimension": "trips.month",
                    "dateRange": ["2025-01-01", "2025-01-31"],
                }
            ],
            "order": {"trips.service": "asc"},
        }
    )
    cube_b_map = {
        row["trips.service"]: int(row["trips.total_trips"]) for row in cube_b
    }
    ok_b = cube_b_map == sql_b_map and len(sql_b_map) == 2
    detail_b = ", ".join(
        f"{k}: cube={cube_b_map.get(k):,} sql={sql_b_map.get(k):,}"
        for k in sorted(sql_b_map)
    )
    results.append(("b. entering trips by service (2025-01)", ok_b, detail_b))

    # (c) Complaints per 100k trips for 2025-02 (monthly_trend)
    cube_c = query_cube(
        {
            "measures": ["monthly_trend.complaints_per_100k_trips"],
            "timeDimensions": [
                {
                    "dimension": "monthly_trend.month",
                    "dateRange": ["2025-02-01", "2025-02-28"],
                }
            ],
        }
    )
    cube_c_val = float(cube_c[0]["monthly_trend.complaints_per_100k_trips"])
    ok_c = float_eq(cube_c_val, sql_c_val)
    results.append(
        (
            "c. complaints_per_100k_trips (2025-02)",
            ok_c,
            f"cube={cube_c_val:.8f} vs sql={sql_c_val:.8f}",
        )
    )

    # (d.i) Grain parity: trips.total_trips == monthly_trend.total_trips == SQL sums
    cube_d1_trips = int(
        query_cube({"measures": ["trips.total_trips"]})[0]["trips.total_trips"]
    )
    cube_d1_mt = int(
        query_cube({"measures": ["monthly_trend.total_trips"]})[0][
            "monthly_trend.total_trips"
        ]
    )
    ok_d1 = cube_d1_trips == cube_d1_mt == sql_d1_trips == sql_d1_mt
    results.append(
        (
            "d(i). grain parity total_trips (all 9m)",
            ok_d1,
            f"cube_trips={cube_d1_trips:,} cube_mt={cube_d1_mt:,} sql_trips={sql_d1_trips:,} sql_mt={sql_d1_mt:,}",
        )
    )

    # (d.ii) Weighted avg_duration_minutes (2025-01) vs plain AVG
    cube_d2 = float(
        query_cube(
            {
                "measures": ["trips.avg_duration_minutes"],
                "timeDimensions": [
                    {
                        "dimension": "trips.month",
                        "dateRange": ["2025-01-01", "2025-01-31"],
                    }
                ],
            }
        )[0]["trips.avg_duration_minutes"]
    )
    ok_d2 = float_eq(cube_d2, sql_d2_weighted) and not float_eq(cube_d2, sql_d2_plain)
    results.append(
        (
            "d(ii). weighted avg_duration (2025-01)",
            ok_d2,
            f"cube={cube_d2:.8f} vs sql_weighted={sql_d2_weighted:.8f} (plain_avg={sql_d2_plain:.8f})",
        )
    )

    # (d.iii) Recomputed complaints_per_100k_trips across all months combined
    cube_d3 = float(
        query_cube({"measures": ["monthly_trend.complaints_per_100k_trips"]})[0][
            "monthly_trend.complaints_per_100k_trips"
        ]
    )
    ok_d3 = float_eq(cube_d3, sql_d3)
    results.append(
        (
            "d(iii). complaints_per_100k_trips (all)",
            ok_d3,
            f"cube={cube_d3:.8f} vs sql={sql_d3:.8f}",
        )
    )

    print(f"{'Check':<42} {'Result':<6} Details")
    print("-" * 110)
    for name, passed, details in results:
        tag = "PASS" if passed else "FAIL"
        print(f"{name:<42} {tag:<6} {details}")

    passed_count = sum(1 for _, ok, _ in results if ok)
    print(f"\nSummary: {passed_count}/{len(results)} passed")
    return 0 if passed_count == len(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
