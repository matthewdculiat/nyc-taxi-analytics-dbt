"""Demonstrate the January 2025 chasm trap in SQL vs. Cube's multi-fact view."""

from contextlib import contextmanager
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import time
import urllib.error
import urllib.request

import duckdb

RAW_CUBE_URL = os.environ.get("CUBE_API_URL", "http://localhost:4000/cubejs-api/v1")


def _cube_base_url(raw_url: str) -> str:
    url = raw_url.strip().rstrip("/")
    for suffix in ("/load", "/meta", "/sql"):
        if url.endswith(suffix):
            url = url[: -len(suffix)]
    return url


@contextmanager
def open_duckdb_readonly(db_path: Path):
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


def cube_post(base_url: str, path: str, query: dict) -> dict:
    payload = json.dumps({"query": query}).encode("utf-8")
    req = urllib.request.Request(
        f"{base_url}{path}",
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
                f"Could not reach Cube at {base_url}: {exc.reason}"
            ) from exc

        if body.get("error") == "Continue wait":
            time.sleep(0.5)
            continue
        if "error" in body:
            raise RuntimeError(f"Cube API error: {body['error']}")
        return body
    raise RuntimeError("Cube API timed out with 'Continue wait'")


def main() -> int:
    repo_root = Path(__file__).resolve().parents[2]
    db_path = repo_root / "data" / "nlq" / "nlq.duckdb"
    if not db_path.exists():
        print(f"ERROR: {db_path} not found.", file=sys.stderr)
        return 1

    with open_duckdb_readonly(db_path) as con:
        naive_trips, naive_complaints = con.execute(
            """
            SELECT CAST(SUM(t.trips) AS BIGINT), CAST(SUM(c.complaint_count) AS BIGINT)
            FROM fct_trips_by_month_hour AS t
            INNER JOIN fct_complaints_by_borough_month AS c
                ON t.month = c.month
            WHERE t.month = DATE '2025-01-01'
            """
        ).fetchone()

        agg_trips, agg_complaints = con.execute(
            """
            WITH t AS (
                SELECT month, CAST(SUM(trips) AS BIGINT) AS trips
                FROM fct_trips_by_month_hour
                WHERE month = DATE '2025-01-01'
                GROUP BY 1
            ),
            c AS (
                SELECT month, CAST(SUM(complaint_count) AS BIGINT) AS complaints
                FROM fct_complaints_by_borough_month
                WHERE month = DATE '2025-01-01'
                GROUP BY 1
            )
            SELECT t.trips, c.complaints
            FROM t
            INNER JOIN c ON t.month = c.month
            """
        ).fetchone()

    view_query = {
        "measures": [
            "trips_and_complaints_by_month.total_trips",
            "trips_and_complaints_by_month.complaint_count",
        ],
        "timeDimensions": [
            {
                "dimension": "trips_and_complaints_by_month.month",
                "granularity": "month",
                "dateRange": ["2025-01-01", "2025-01-31"],
            }
        ],
    }

    base_url = _cube_base_url(RAW_CUBE_URL)
    load_row = cube_post(base_url, "/load", view_query)["data"][0]
    cube_trips = int(load_row["trips_and_complaints_by_month.total_trips"])
    cube_complaints = int(load_row["trips_and_complaints_by_month.complaint_count"])
    cube_sql = cube_post(base_url, "/sql", view_query)["sql"]["sql"][0].strip()

    trip_mult = naive_trips // agg_trips
    comp_mult = naive_complaints // agg_complaints

    print(
        f"Naive SQL join (2025-01):   trips={naive_trips:>11,} ({trip_mult}x)  "
        f"complaints={naive_complaints:>7,} ({comp_mult}x)"
    )
    print(
        f"Correct SQL agg (2025-01):  trips={agg_trips:>11,} (1x)  "
        f"complaints={agg_complaints:>7,} (1x)"
    )
    print(
        f"Cube view (2025-01):        trips={cube_trips:>11,} (1x)  "
        f"complaints={cube_complaints:>7,} (1x)"
    )
    print("\nCube-generated SQL:")
    print(cube_sql)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
