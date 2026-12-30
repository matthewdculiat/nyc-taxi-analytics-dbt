"""Load January 2025 raw NYC TLC and 311 files from data/ into BigQuery (nyc_taxi_raw).

For trip tables (Yellow and FHVHV), loads each configured month's Parquet file and also
scans every other local Yellow/FHVHV Parquet file in data/ for cross-file spillover rows
whose pickup timestamp falls in the configured BigQuery months.
"""

from datetime import datetime
import os
from pathlib import Path
import sys
import tempfile

from google.cloud import bigquery
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

DATASET_ID = "nyc_taxi_raw"
LOCATION = "US"
DATA_DIR = Path(__file__).resolve().parent.parent / "data"
BIGQUERY_MONTHS = ("2025-01",)

TRIP_TABLE_SPECS = [
    ("yellow_trips", "yellow_tripdata", "tpep_pickup_datetime"),
    ("fhvhv_trips", "fhvhv_tripdata", "pickup_datetime"),
]

CSV_SPECS = [
    ("taxi_zones", [DATA_DIR / "taxi_zone_lookup.csv"]),
    ("taxi_complaints", [DATA_DIR / f"311_taxi_{ym}.csv" for ym in BIGQUERY_MONTHS]),
]


def month_range(year_month: str) -> tuple[datetime, datetime]:
    year, month = (int(part) for part in year_month.split("-"))
    start = datetime(year, month, 1)
    end = datetime(year + 1, 1, 1) if month == 12 else datetime(year, month + 1, 1)
    return start, end


def align_table_to_schema(table: pa.Table, target_schema: pa.Schema) -> pa.Table:
    cols_by_lower = {name.lower(): table[name] for name in table.column_names}
    aligned_cols = []
    for field in target_schema:
        col = cols_by_lower.get(field.name.lower())
        if col is None:
            col = pa.nulls(table.num_rows, type=field.type)
        elif col.type != field.type:
            col = pc.cast(col, field.type)
        aligned_cols.append(col)
    return pa.Table.from_arrays(aligned_cols, schema=target_schema)


def load_parquet_file(
    client: bigquery.Client,
    table_id: str,
    file_obj,
    write_disposition: str,
) -> None:
    job_config = bigquery.LoadJobConfig(
        source_format=bigquery.SourceFormat.PARQUET,
        write_disposition=write_disposition,
    )
    job = client.load_table_from_file(file_obj, table_id, job_config=job_config)
    job.result()


def load_trip_table(
    client: bigquery.Client,
    project: str,
    table_name: str,
    file_prefix: str,
    pickup_col: str,
    month_ranges: list[tuple[datetime, datetime]],
) -> None:
    table_id = f"{project}.{DATASET_ID}.{table_name}"
    primary_files = [DATA_DIR / f"{file_prefix}_{ym}.parquet" for ym in BIGQUERY_MONTHS]
    primary_set = {p.resolve() for p in primary_files}
    primary_schema = pq.read_schema(primary_files[0])

    for idx, file_path in enumerate(primary_files):
        disposition = (
            bigquery.WriteDisposition.WRITE_TRUNCATE
            if idx == 0
            else bigquery.WriteDisposition.WRITE_APPEND
        )
        with file_path.open("rb") as f:
            load_parquet_file(client, table_id, f, disposition)
        print(f"{DATASET_ID}.{table_name}: loaded primary file {file_path.name}")

    dnf_filters = [
        [(pickup_col, ">=", start_dt), (pickup_col, "<", end_dt)]
        for start_dt, end_dt in month_ranges
    ]
    other_files = [
        p
        for p in sorted(DATA_DIR.glob(f"{file_prefix}_*.parquet"))
        if p.resolve() not in primary_set
    ]

    spillover_tables: list[pa.Table] = []
    spillover_sources: list[str] = []
    for other_path in other_files:
        matched = pq.read_table(other_path, filters=dnf_filters)
        if matched.num_rows > 0:
            spillover_tables.append(align_table_to_schema(matched, primary_schema))
            spillover_sources.append(f"{other_path.name} ({matched.num_rows:,})")

    if spillover_tables:
        combined = pa.concat_tables(spillover_tables)
        with tempfile.TemporaryFile() as tmp:
            pq.write_table(combined, tmp)
            tmp.seek(0)
            load_parquet_file(
                client, table_id, tmp, bigquery.WriteDisposition.WRITE_APPEND
            )
        print(
            f"{DATASET_ID}.{table_name}: appended {combined.num_rows:,} spillover rows "
            f"from {', '.join(spillover_sources)}"
        )
    else:
        print(
            f"{DATASET_ID}.{table_name}: 0 spillover rows across "
            f"{len(other_files)} other {file_prefix}_*.parquet files"
        )

    table = client.get_table(table_id)
    print(f"{DATASET_ID}.{table_name}: {table.num_rows:,} total rows loaded")


def main() -> int:
    project = os.environ.get("GCP_PROJECT", "").strip()
    if not project:
        print(
            "ERROR: GCP_PROJECT environment variable is not set. "
            "Export GCP_PROJECT=<your-gcp-project-id> before running this script.",
            file=sys.stderr,
        )
        return 1

    required_files = [
        DATA_DIR / f"{file_prefix}_{ym}.parquet"
        for _, file_prefix, _ in TRIP_TABLE_SPECS
        for ym in BIGQUERY_MONTHS
    ] + [path for _, paths in CSV_SPECS for path in paths]

    missing = [str(path) for path in required_files if not path.is_file()]
    if missing:
        print(f"ERROR: Missing local data files: {', '.join(missing)}", file=sys.stderr)
        return 1

    client = bigquery.Client(project=project, location=LOCATION)

    dataset_ref = bigquery.Dataset(f"{project}.{DATASET_ID}")
    dataset_ref.location = LOCATION
    client.create_dataset(dataset_ref, exists_ok=True)
    print(f"Ensured dataset {DATASET_ID} ({LOCATION}).")

    month_ranges = [month_range(ym) for ym in BIGQUERY_MONTHS]
    for table_name, file_prefix, pickup_col in TRIP_TABLE_SPECS:
        load_trip_table(client, project, table_name, file_prefix, pickup_col, month_ranges)

    for table_name, file_paths in CSV_SPECS:
        table_id = f"{project}.{DATASET_ID}.{table_name}"
        for idx, file_path in enumerate(file_paths):
            disposition = (
                bigquery.WriteDisposition.WRITE_TRUNCATE
                if idx == 0
                else bigquery.WriteDisposition.WRITE_APPEND
            )
            job_config = bigquery.LoadJobConfig(
                source_format=bigquery.SourceFormat.CSV,
                skip_leading_rows=1,
                autodetect=True,
                allow_quoted_newlines=True,
                write_disposition=disposition,
            )
            with file_path.open("rb") as f:
                job = client.load_table_from_file(f, table_id, job_config=job_config)
            job.result()

        table = client.get_table(table_id)
        names = ", ".join(p.name for p in file_paths)
        print(f"{DATASET_ID}.{table_name}: {table.num_rows:,} rows loaded from {names}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
