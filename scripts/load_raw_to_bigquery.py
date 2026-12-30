"""Load all local NYC TLC and 311 files from data/ into BigQuery (nyc_taxi_raw).

Projects only the 4 trip columns used downstream of staging (pickup/dropoff datetimes and
pickup/dropoff location IDs) via PyArrow so all 9 analysis months fit comfortably under
the BigQuery sandbox's 10 GB storage limit.
"""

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
MAX_PROJECTED_BYTES = 9 * 1000**3  # 9 GB safety ceiling below the 10 GB sandbox limit

TRIP_TABLE_SPECS = [
    (
        "yellow_trips",
        "yellow_tripdata_*.parquet",
        ("tpep_pickup_datetime", "tpep_dropoff_datetime", "PULocationID", "DOLocationID"),
    ),
    (
        "fhvhv_trips",
        "fhvhv_tripdata_*.parquet",
        ("pickup_datetime", "dropoff_datetime", "PULocationID", "DOLocationID"),
    ),
]


def project_and_normalize_parquet(file_path: Path, columns: tuple[str, ...]) -> pa.Table:
    table = pq.read_table(file_path, columns=list(columns))
    arrays = []
    fields = []
    for name in columns:
        col = table[name]
        if pa.types.is_integer(col.type) and col.type != pa.int64():
            col = pc.cast(col, pa.int64())
        arrays.append(col)
        fields.append(pa.field(name, col.type))
    return pa.Table.from_arrays(arrays, schema=pa.schema(fields))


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
    parquet_files: list[Path],
    columns: tuple[str, ...],
) -> None:
    table_id = f"{project}.{DATASET_ID}.{table_name}"
    for idx, file_path in enumerate(parquet_files):
        disposition = (
            bigquery.WriteDisposition.WRITE_TRUNCATE
            if idx == 0
            else bigquery.WriteDisposition.WRITE_APPEND
        )
        projected = project_and_normalize_parquet(file_path, columns)
        with tempfile.TemporaryFile() as tmp:
            pq.write_table(projected, tmp)
            tmp.seek(0)
            load_parquet_file(client, table_id, tmp, disposition)
        print(
            f"{DATASET_ID}.{table_name}: loaded {projected.num_rows:,} rows "
            f"(4 cols) from {file_path.name}"
        )

    table = client.get_table(table_id)
    print(
        f"{DATASET_ID}.{table_name}: {table.num_rows:,} total rows "
        f"({table.num_bytes / 1000**3:.2f} GB)"
    )


def load_csv_files(
    client: bigquery.Client,
    project: str,
    table_name: str,
    csv_files: list[Path],
) -> None:
    table_id = f"{project}.{DATASET_ID}.{table_name}"
    job_config = bigquery.LoadJobConfig(
        source_format=bigquery.SourceFormat.CSV,
        skip_leading_rows=1,
        autodetect=True,
        allow_quoted_newlines=True,
        write_disposition=bigquery.WriteDisposition.WRITE_TRUNCATE,
    )
    with tempfile.TemporaryFile() as tmp:
        for idx, file_path in enumerate(csv_files):
            with file_path.open("rb") as src:
                header = src.readline()
                if idx == 0:
                    tmp.write(header)
                tmp.write(src.read())
        tmp.seek(0)
        job = client.load_table_from_file(tmp, table_id, job_config=job_config)
        job.result()

    table = client.get_table(table_id)
    print(
        f"{DATASET_ID}.{table_name}: {table.num_rows:,} rows loaded from "
        f"{len(csv_files)} file(s) ({table.num_bytes / 1000**2:.2f} MB)"
    )


def main() -> int:
    project = os.environ.get("GCP_PROJECT", "").strip()
    if not project:
        print(
            "ERROR: GCP_PROJECT environment variable is not set. "
            "Export GCP_PROJECT=<your-gcp-project-id> before running this script.",
            file=sys.stderr,
        )
        return 1

    trip_files_by_table: list[tuple[str, list[Path], tuple[str, ...]]] = []
    total_trip_rows = 0
    for table_name, pattern, columns in TRIP_TABLE_SPECS:
        files = sorted(DATA_DIR.glob(pattern))
        if not files:
            print(f"ERROR: No local files matching {DATA_DIR / pattern}", file=sys.stderr)
            return 1
        table_rows = sum(pq.ParquetFile(p).metadata.num_rows for p in files)
        total_trip_rows += table_rows
        trip_files_by_table.append((table_name, files, columns))

    zone_file = DATA_DIR / "taxi_zone_lookup.csv"
    if not zone_file.is_file():
        print(f"ERROR: Missing local data file: {zone_file}", file=sys.stderr)
        return 1

    complaint_files = sorted(DATA_DIR.glob("311_taxi_*.csv"))
    if not complaint_files:
        print(f"ERROR: No local files matching {DATA_DIR / '311_taxi_*.csv'}", file=sys.stderr)
        return 1

    trip_projected_bytes = total_trip_rows * 8 * 4
    small_tables_bytes = zone_file.stat().st_size + sum(
        p.stat().st_size for p in complaint_files
    )
    projected_total_bytes = trip_projected_bytes + small_tables_bytes
    projected_gb = projected_total_bytes / 1000**3
    projected_gib = projected_total_bytes / 1024**3
    print(
        f"Projected BigQuery raw size: {total_trip_rows:,} trip rows x 8 B x 4 cols "
        f"({trip_projected_bytes / 1000**3:.2f} GB) + small tables "
        f"({small_tables_bytes / 1000**2:.2f} MB) = "
        f"{projected_gb:.2f} GB ({projected_gib:.2f} GiB)"
    )
    if projected_total_bytes > MAX_PROJECTED_BYTES:
        print(
            f"ERROR: Projected size ({projected_gb:.2f} GB) exceeds 9.00 GB limit. Aborting.",
            file=sys.stderr,
        )
        return 1

    client = bigquery.Client(project=project, location=LOCATION)

    dataset_ref = bigquery.Dataset(f"{project}.{DATASET_ID}")
    dataset_ref.location = LOCATION
    client.create_dataset(dataset_ref, exists_ok=True)
    print(f"Ensured dataset {DATASET_ID} ({LOCATION}).")

    for table_name, files, columns in trip_files_by_table:
        load_trip_table(client, project, table_name, files, columns)

    load_csv_files(client, project, "taxi_zones", [zone_file])
    load_csv_files(client, project, "taxi_complaints", complaint_files)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
