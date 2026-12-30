"""Reconcile all 9 analysis months' mart metrics between local DuckDB and BigQuery.

Asserts exact equality (duckdb == bigquery) with zero adjustments.
"""

import os
from pathlib import Path
import sys

import duckdb
from google.api_core.exceptions import NotFound
from google.cloud import bigquery

REPO_ROOT = Path(__file__).resolve().parent.parent
DUCKDB_PATH = REPO_ROOT / "data" / "nyc_taxi.duckdb"
BQ_DATASET = "nyc_taxi_dbt"
BQ_LOCATION = "US"

ANALYSIS_MONTHS = (
    "2023-01-01",
    "2023-02-01",
    "2023-03-01",
    "2024-01-01",
    "2024-02-01",
    "2024-03-01",
    "2025-01-01",
    "2025-02-01",
    "2025-03-01",
)

CHECKS = [
    (
        "fct_monthly_trend",
        f"total_trips ({month})",
        f"select total_trips from {{tbl}} where month = date '{month}'",
    )
    for month in ANALYSIS_MONTHS
] + [
    (
        "fct_complaints_by_borough_month",
        "SUM(total_trips)",
        "select sum(total_trips) from {tbl}",
    ),
    (
        "fct_complaints_by_borough_month",
        "SUM(complaint_count)",
        "select sum(complaint_count) from {tbl}",
    ),
    (
        "fct_complaints_by_borough_month",
        "row_count",
        "select count(*) from {tbl}",
    ),
    (
        "fct_trips_by_month_hour",
        "row_count",
        "select count(*) from {tbl}",
    ),
    (
        "fct_trips_by_day_zone",
        "row_count",
        "select count(*) from {tbl}",
    ),
]


def query_duckdb(con: duckdb.DuckDBPyConnection, mart: str, sql_template: str):
    sql = sql_template.format(tbl=f"main.{mart}")
    row = con.execute(sql).fetchone()
    return row[0] if row else None


def query_bigquery(client: bigquery.Client, project: str, mart: str, sql_template: str):
    sql = sql_template.format(tbl=f"`{project}.{BQ_DATASET}.{mart}`")
    try:
        rows = list(client.query(sql).result())
        return rows[0][0] if rows else None
    except NotFound:
        return "MISSING"


def main() -> int:
    project = os.environ.get("GCP_PROJECT", "").strip()
    if not project:
        print(
            "ERROR: GCP_PROJECT environment variable is not set. "
            "Export GCP_PROJECT=<your-gcp-project-id> before running this script.",
            file=sys.stderr,
        )
        return 1

    if not DUCKDB_PATH.is_file():
        print(f"ERROR: DuckDB database not found at {DUCKDB_PATH}", file=sys.stderr)
        return 1

    duck_con = duckdb.connect(str(DUCKDB_PATH), read_only=True)
    bq_client = bigquery.Client(project=project, location=BQ_LOCATION)

    print("mart | check | duckdb | bigquery | status")
    print("---|---|---|---|---")

    all_passed = True
    for mart, check_name, sql_template in CHECKS:
        duck_val = query_duckdb(duck_con, mart, sql_template)
        bq_val = query_bigquery(bq_client, project, mart, sql_template)
        passed = duck_val is not None and bq_val != "MISSING" and duck_val == bq_val
        status = "PASS" if passed else "FAIL"
        if not passed:
            all_passed = False
        print(f"{mart} | {check_name} | {duck_val} | {bq_val} | {status}")

    duck_con.close()
    return 0 if all_passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
