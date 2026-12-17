"""Export dbt mart tables from data/nyc_taxi.duckdb (read-only) to data/nlq/."""

from pathlib import Path
import sys

import duckdb

MARTS = [
    "fct_monthly_trend",
    "fct_trips_by_month_hour",
    "fct_trips_by_day_zone",
    "fct_complaints_by_borough_month",
    "fct_complaints_by_type_hour",
]


def main() -> int:
    repo_root = Path(__file__).resolve().parents[2]
    src_db = repo_root / "data" / "nyc_taxi.duckdb"
    dst_dir = repo_root / "data" / "nlq"
    parquet_dir = dst_dir / "parquet"
    dst_db = dst_dir / "nlq.duckdb"

    if not src_db.exists():
        print(f"ERROR: source database not found: {src_db}", file=sys.stderr)
        return 1

    dst_dir.mkdir(parents=True, exist_ok=True)
    parquet_dir.mkdir(parents=True, exist_ok=True)

    # Read source row counts via a read-only connection first.
    src_counts: dict[str, int] = {}
    with duckdb.connect(str(src_db), read_only=True) as src_con:
        for mart in MARTS:
            src_counts[mart] = src_con.execute(
                f"SELECT COUNT(*) FROM main.{mart}"
            ).fetchone()[0]

    # Overwrite destination DuckDB file cleanly.
    for path in (dst_db, Path(f"{dst_db}.wal")):
        if path.exists():
            path.unlink()

    all_ok = True
    with duckdb.connect(str(dst_db)) as dst_con:
        src_sql_path = str(src_db).replace("'", "''")
        dst_con.execute(f"ATTACH '{src_sql_path}' AS src (READ_ONLY)")
        try:
            for mart in MARTS:
                dst_con.execute(
                    f"CREATE TABLE main.{mart} AS SELECT * FROM src.main.{mart}"
                )
        finally:
            dst_con.execute("DETACH src")

        print(f"{'mart':<34} {'source':>10} {'nlq_db':>10} {'parquet':>10}  status")
        print("-" * 74)
        for mart in MARTS:
            parquet_path = parquet_dir / f"{mart}.parquet"
            pq_sql_path = str(parquet_path).replace("'", "''")
            dst_con.execute(
                f"COPY main.{mart} TO '{pq_sql_path}' (FORMAT PARQUET)"
            )

            dst_count = dst_con.execute(
                f"SELECT COUNT(*) FROM main.{mart}"
            ).fetchone()[0]
            pq_count = dst_con.execute(
                f"SELECT COUNT(*) FROM read_parquet('{pq_sql_path}')"
            ).fetchone()[0]

            ok = src_counts[mart] == dst_count == pq_count
            if not ok:
                all_ok = False
            status = "OK" if ok else "MISMATCH"
            print(
                f"{mart:<34} {src_counts[mart]:>10,} {dst_count:>10,} {pq_count:>10,}  {status}"
            )

    if not all_ok:
        print("ERROR: row count mismatch detected.", file=sys.stderr)
        return 1

    print(f"\nExported {len(MARTS)} marts to {dst_db} and {parquet_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
