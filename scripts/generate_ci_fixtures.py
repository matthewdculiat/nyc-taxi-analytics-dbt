#!/usr/bin/env python3
"""Generate minimal synthetic TLC & 311 fixture files for CI runs."""

from __future__ import annotations

import argparse
import csv
import datetime as dt
from pathlib import Path
import sys

import duckdb

ANALYSIS_MONTHS = [
    (2023, 1),
    (2023, 2),
    (2023, 3),
    (2024, 1),
    (2024, 2),
    (2024, 3),
    (2025, 1),
    (2025, 2),
    (2025, 3),
]

OUTSIDE_ZONES: list[tuple[int, str, str, str]] = [
    (1, "EWR", "Newark Airport", "EWR"),
    (3, "Bronx", "Allerton/Pelham Gardens", "Boro Zone"),
    (5, "Staten Island", "Arden Heights", "Boro Zone"),
    (7, "Queens", "Astoria", "Boro Zone"),
    (132, "Queens", "JFK Airport", "Airports"),
    (138, "Queens", "LaGuardia Airport", "Airports"),
    (140, "Manhattan", "Lenox Hill East", "Yellow Zone"),
    (141, "Manhattan", "Lenox Hill West", "Yellow Zone"),
    (142, "Manhattan", "Lincoln Square East", "Yellow Zone"),
    (143, "Manhattan", "Lincoln Square West", "Yellow Zone"),
    (181, "Brooklyn", "Park Slope", "Boro Zone"),
    (236, "Manhattan", "Upper East Side North", "Yellow Zone"),
    (237, "Manhattan", "Upper East Side South", "Yellow Zone"),
    (238, "Manhattan", "Upper West Side North", "Yellow Zone"),
    (239, "Manhattan", "Upper West Side South", "Yellow Zone"),
    (263, "Manhattan", "Yorkville West", "Yellow Zone"),
]

# Representative (pickup_location_id, dropoff_location_id) pairs covering all 4 zone_relation values
# and all 5 NYC boroughs so downstream mart joins have non-null denominators.
TRIP_PATTERNS: list[tuple[int, int, int]] = [
    # (pu_id, do_id, hour)
    (161, 230, 8),   # within (Manhattan CBD -> Manhattan CBD)
    (236, 161, 12),  # entering (Manhattan outside -> Manhattan CBD)
    (161, 181, 17),  # leaving (Manhattan CBD -> Brooklyn)
    (132, 236, 21),  # outside (Queens JFK -> Manhattan outside)
    (181, 7, 9),     # outside (Brooklyn -> Queens)
    (3, 140, 14),    # outside (Bronx -> Manhattan outside)
    (5, 181, 18),    # outside (Staten Island -> Brooklyn)
    (236, 237, 8),   # manhattan_outside AM rush
    (238, 239, 12),  # manhattan_outside Midday
    (140, 141, 17),  # manhattan_outside PM rush
    (142, 263, 21),  # manhattan_outside Late eve
]

COMPLAINT_SPECS: list[tuple[str, str, str, str, float, float]] = [
    ("MANHATTAN", "Taxi Complaint", "Driver Complaint - Passenger", "10019", 40.7644, -73.9845),
    ("BROOKLYN", "For Hire Vehicle Complaint", "Driver Complaint - Non Passenger", "11215", 40.6721, -73.9810),
    ("QUEENS", "Green Taxi Complaint", "Driver Complaint - Non Passenger", "11102", 40.7720, -73.9301),
    ("BRONX", "Taxi Report", "Driver Report - Passenger", "10467", 40.8691, -73.8667),
    ("STATEN ISLAND", "FHV Licensee Complaint", "Driver Complaint - Passenger", "10312", 40.5432, -74.1776),
]


def repo_root() -> Path:
    return Path(__file__).resolve().parent.parent


def load_congestion_zones(seed_path: Path) -> list[tuple[int, str, str, str]]:
    zones: list[tuple[int, str, str, str]] = []
    with seed_path.open("r", newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            zones.append((int(row["location_id"]), "Manhattan", row["zone_name"], "Yellow Zone"))
    return zones


def write_taxi_zone_lookup(output_dir: Path, seed_path: Path) -> None:
    zones_by_id: dict[int, tuple[int, str, str, str]] = {}
    for z in load_congestion_zones(seed_path) + OUTSIDE_ZONES:
        zones_by_id[z[0]] = z

    dest = output_dir / "taxi_zone_lookup.csv"
    with dest.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(["LocationID", "Borough", "Zone", "service_zone"])
        for loc_id in sorted(zones_by_id):
            writer.writerow(zones_by_id[loc_id])


def first_weekday_and_weekend(year: int, month: int) -> tuple[dt.date, dt.date]:
    """Pick one weekday and one weekend day on or after the 6th of the month."""
    weekday_date: dt.date | None = None
    weekend_date: dt.date | None = None
    for day in range(6, 20):
        candidate = dt.date(year, month, day)
        if candidate.weekday() < 5 and weekday_date is None:
            weekday_date = candidate
        elif candidate.weekday() >= 5 and weekend_date is None:
            weekend_date = candidate
        if weekday_date is not None and weekend_date is not None:
            return weekday_date, weekend_date
    raise RuntimeError(f"Could not find weekday and weekend dates for {year}-{month:02d}")


def write_yellow_parquet(con: duckdb.DuckDBPyConnection, output_dir: Path, year: int, month: int) -> None:
    include_cbd = year >= 2025
    weekday_date, weekend_date = first_weekday_and_weekend(year, month)

    rows: list[tuple[object, ...]] = []
    for day in (weekday_date, weekend_date):
        for pu_id, do_id, hour in TRIP_PATTERNS:
            pickup_ts = dt.datetime(day.year, day.month, day.day, hour, 15, 0)
            dropoff_ts = pickup_ts + dt.timedelta(minutes=18)
            cbd_fee = 0.75 if (include_cbd and (pu_id in (161, 230) or do_id in (161, 230))) else 0.0
            base_row: tuple[object, ...] = (
                1,                  # VendorID
                pickup_ts,          # tpep_pickup_datetime
                dropoff_ts,         # tpep_dropoff_datetime
                1,                  # passenger_count
                3.2,                # trip_distance
                1,                  # RatecodeID
                "N",                # store_and_fwd_flag
                pu_id,              # PULocationID
                do_id,              # DOLocationID
                1,                  # payment_type
                18.50,              # fare_amount
                1.00,               # extra
                0.50,               # mta_tax
                3.50,               # tip_amount
                0.00,               # tolls_amount
                1.00,               # improvement_surcharge
                27.00 + cbd_fee,    # total_amount
                2.50,               # congestion_surcharge
                0.00,               # Airport_fee
            )
            if include_cbd:
                base_row = (*base_row, cbd_fee)
            rows.append(base_row)

    airport_fee_col = "airport_fee" if (year, month) == (2023, 1) else "Airport_fee"
    columns = [
        ("VendorID", "INTEGER"),
        ("tpep_pickup_datetime", "TIMESTAMP"),
        ("tpep_dropoff_datetime", "TIMESTAMP"),
        ("passenger_count", "BIGINT"),
        ("trip_distance", "DOUBLE"),
        ("RatecodeID", "BIGINT"),
        ("store_and_fwd_flag", "VARCHAR"),
        ("PULocationID", "INTEGER"),
        ("DOLocationID", "INTEGER"),
        ("payment_type", "BIGINT"),
        ("fare_amount", "DOUBLE"),
        ("extra", "DOUBLE"),
        ("mta_tax", "DOUBLE"),
        ("tip_amount", "DOUBLE"),
        ("tolls_amount", "DOUBLE"),
        ("improvement_surcharge", "DOUBLE"),
        ("total_amount", "DOUBLE"),
        ("congestion_surcharge", "DOUBLE"),
        (airport_fee_col, "DOUBLE"),
    ]
    if include_cbd:
        columns.append(("cbd_congestion_fee", "DOUBLE"))

    col_defs = ", ".join(f"{name} {dtype}" for name, dtype in columns)
    placeholders = ", ".join(["?"] * len(columns))
    con.execute(f"CREATE OR REPLACE TEMP TABLE tmp_yellow ({col_defs})")
    con.executemany(f"INSERT INTO tmp_yellow VALUES ({placeholders})", rows)

    dest = output_dir / f"yellow_tripdata_{year}-{month:02d}.parquet"
    con.execute(f"COPY tmp_yellow TO '{dest}' (FORMAT PARQUET)")


def write_fhvhv_parquet(con: duckdb.DuckDBPyConnection, output_dir: Path, year: int, month: int) -> None:
    include_cbd = year >= 2025
    weekday_date, weekend_date = first_weekday_and_weekend(year, month)

    rows: list[tuple[object, ...]] = []
    for day in (weekday_date, weekend_date):
        for pu_id, do_id, hour in TRIP_PATTERNS:
            pickup_ts = dt.datetime(day.year, day.month, day.day, hour, 20, 0)
            request_ts = pickup_ts - dt.timedelta(minutes=5)
            on_scene_ts = pickup_ts - dt.timedelta(minutes=1)
            dropoff_ts = pickup_ts + dt.timedelta(minutes=22)
            cbd_fee = 1.50 if (include_cbd and (pu_id in (161, 230) or do_id in (161, 230))) else 0.0
            base_row: tuple[object, ...] = (
                "HV0003",           # hvfhs_license_num
                "B03404",           # dispatching_base_num
                "B03404",           # originating_base_num
                request_ts,         # request_datetime
                on_scene_ts,        # on_scene_datetime
                pickup_ts,          # pickup_datetime
                dropoff_ts,         # dropoff_datetime
                pu_id,              # PULocationID
                do_id,              # DOLocationID
                4.1,                # trip_miles
                1320,               # trip_time
                21.00,              # base_passenger_fare
                0.00,               # tolls
                0.60,               # bcf
                1.86,               # sales_tax
                2.75,               # congestion_surcharge
                0.00,               # airport_fee
                3.00,               # tips
                17.50,              # driver_pay
                "N",                # shared_request_flag
                "N",                # shared_match_flag
                "N",                # access_a_ride_flag
                "N",                # wav_request_flag
                "N",                # wav_match_flag
            )
            if include_cbd:
                base_row = (*base_row, cbd_fee)
            rows.append(base_row)

    columns = [
        ("hvfhs_license_num", "VARCHAR"),
        ("dispatching_base_num", "VARCHAR"),
        ("originating_base_num", "VARCHAR"),
        ("request_datetime", "TIMESTAMP"),
        ("on_scene_datetime", "TIMESTAMP"),
        ("pickup_datetime", "TIMESTAMP"),
        ("dropoff_datetime", "TIMESTAMP"),
        ("PULocationID", "INTEGER"),
        ("DOLocationID", "INTEGER"),
        ("trip_miles", "DOUBLE"),
        ("trip_time", "BIGINT"),
        ("base_passenger_fare", "DOUBLE"),
        ("tolls", "DOUBLE"),
        ("bcf", "DOUBLE"),
        ("sales_tax", "DOUBLE"),
        ("congestion_surcharge", "DOUBLE"),
        ("airport_fee", "DOUBLE"),
        ("tips", "DOUBLE"),
        ("driver_pay", "DOUBLE"),
        ("shared_request_flag", "VARCHAR"),
        ("shared_match_flag", "VARCHAR"),
        ("access_a_ride_flag", "VARCHAR"),
        ("wav_request_flag", "VARCHAR"),
        ("wav_match_flag", "VARCHAR"),
    ]
    if include_cbd:
        columns.append(("cbd_congestion_fee", "DOUBLE"))

    col_defs = ", ".join(f"{name} {dtype}" for name, dtype in columns)
    placeholders = ", ".join(["?"] * len(columns))
    con.execute(f"CREATE OR REPLACE TEMP TABLE tmp_fhvhv ({col_defs})")
    con.executemany(f"INSERT INTO tmp_fhvhv VALUES ({placeholders})", rows)

    dest = output_dir / f"fhvhv_tripdata_{year}-{month:02d}.parquet"
    con.execute(f"COPY tmp_fhvhv TO '{dest}' (FORMAT PARQUET)")


def write_311_csv(output_dir: Path, year: int, month: int, month_idx: int) -> None:
    dest = output_dir / f"311_taxi_{year}-{month:02d}.csv"
    header = [
        "unique_key",
        "created_date",
        "closed_date",
        "agency",
        "complaint_type",
        "descriptor",
        "descriptor_2",
        "location_type",
        "incident_zip",
        "borough",
        "status",
        "open_data_channel_type",
        "vehicle_type",
        "taxi_company_borough",
        "taxi_pick_up_location",
        "latitude",
        "longitude",
    ]

    with dest.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(header)
        for idx, (borough, complaint_type, descriptor, zipcode, lat, lon) in enumerate(COMPLAINT_SPECS, start=1):
            unique_key = 90000000 + month_idx * 100 + idx
            hour = (idx * 4) % 24
            created = dt.datetime(year, month, 10 + idx, hour, 30, 0)
            closed = created + dt.timedelta(days=5)
            writer.writerow([
                unique_key,
                created.strftime("%Y-%m-%dT%H:%M:%S.000"),
                closed.strftime("%Y-%m-%dT%H:%M:%S.000"),
                "TLC",
                complaint_type,
                descriptor,
                "Unsafe Driving - Non-Passenger",
                "Street",
                zipcode,
                borough,
                "Closed",
                "ONLINE",
                "Car Service",
                borough,
                "123 Main St, New York, NY",
                f"{lat:.6f}",
                f"{lon:.6f}",
            ])


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Generate tiny synthetic TLC & 311 CI fixtures.")
    parser.add_argument(
        "--output-dir",
        default="data",
        help="Directory where fixture files will be written (default: data).",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Allow writing into an existing non-empty output directory.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    output_dir = Path(args.output_dir)

    if output_dir.exists():
        if not output_dir.is_dir():
            print(f"Error: '{output_dir}' exists and is not a directory.", file=sys.stderr)
            return 1
        if any(output_dir.iterdir()) and not args.force:
            print(
                f"Error: '{output_dir}' already exists and is non-empty. "
                "Refusing to overwrite without --force.",
                file=sys.stderr,
            )
            return 1

    output_dir.mkdir(parents=True, exist_ok=True)
    seed_path = repo_root() / "seeds" / "congestion_zone_ids.csv"
    write_taxi_zone_lookup(output_dir, seed_path)

    con = duckdb.connect(":memory:")
    try:
        for month_idx, (year, month) in enumerate(ANALYSIS_MONTHS, start=1):
            write_yellow_parquet(con, output_dir, year, month)
            write_fhvhv_parquet(con, output_dir, year, month)
            write_311_csv(output_dir, year, month, month_idx)
    finally:
        con.close()

    print(f"Generated CI fixtures in '{output_dir}' for {len(ANALYSIS_MONTHS)} months.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
