# NYC Taxi & FHV Analytics (dbt Core + DuckDB)

Local analytics engineering portfolio project modeling public NYC Taxi & Limousine Commission (TLC) trip records alongside NYC 311 taxi and for-hire-vehicle (FHV) complaints using **dbt Core** and **DuckDB**.

## Project Question

**Where and when do NYC taxi and FHV complaints spike relative to trip volume, what trip conditions line up with them, and what should the TLC or an operator do about it?**

Supporting analytical angles (in progress):
- **Complaints per 10k trips** by borough and month, broken out by `complaint_type` and `descriptor`.
- **Congestion pricing (started Jan 2025):** how trips, fares, tolls, and complaint rates into the Manhattan congestion zone shifted.
- **Yellow cab vs. app rides (FHVHV):** where and when each wins on volume, price, and complaint rate.
- **Data quality transparency:** explicit tracking of bad trips (zero/negative fares, impossible distances/durations) and unmapped 311 rows (missing coordinates or `Unspecified` borough).

## Data Sources (Jan 2025 loaded so far)

Raw files are stored locally in `data/` (gitignored) and queried directly by DuckDB via `read_parquet` / `read_csv_auto` in `models/staging/sources.yml`:

| Source | Description | Jan 2025 Rows |
| --- | --- | ---: |
| `nyc_tlc.yellow_trips` | Yellow Taxi monthly trip records (Parquet) | 3,475,226 |
| `nyc_tlc.fhvhv_trips` | High-Volume For-Hire Vehicle (Uber/Lyft) trip records (Parquet) | 20,405,666 |
| `nyc_tlc.taxi_zones` | NYC TLC taxi zone lookup table (CSV) | 265 |
| `nyc_311.taxi_complaints` | NYC 311 taxi/FHV complaint & report requests (filtered Socrata CSV, `erm2-nwe9`) | 2,140 |

*Note: Green Taxi Parquet files are not yet loaded, so Green Taxi 311 rows do not yet have a trip denominator.*

## Stack

- **Transformation & Testing:** dbt Core (`1.10.23`)
- **Engine:** DuckDB (`1.4.5`) via `dbt-duckdb` (`1.10.0`), local-only (`data/nyc_taxi.duckdb`, zero cloud spend)
- **Language:** SQL + Jinja

## Model Layers

```mermaid
flowchart LR
    subgraph Sources["Raw Sources (data/, gitignored)"]
        Y["yellow_tripdata_*.parquet"]
        F["fhvhv_tripdata_*.parquet"]
        Z["taxi_zone_lookup.csv"]
        C["311_taxi_*.csv"]
    end

    subgraph Staging["Staging (views — Done)"]
        SY["stg_yellow_trips"]
        SF["stg_fhvhv_trips"]
        SZ["stg_taxi_zones"]
        SC["stg_311_complaints"]
    end

    subgraph Intermediate["Intermediate (In Progress)"]
        IT["int_trips_unified"]
        IC["int_311_complaints"]
    end

    subgraph Marts["Marts & Snapshots (Planned)"]
        FT["fct_trips (incremental)"]
        DZ["dim_zones + SCD2 snapshot"]
        MC["mart_complaints_by_borough"]
        MP["mart_congestion_pricing"]
        MQ["mart_data_quality"]
    end

    Y --> SY --> IT
    F --> SF --> IT
    Z --> SZ --> IT
    SZ --> DZ
    C --> SC --> IC
    IT --> FT
    FT --> MC
    FT --> MP
    FT --> MQ
    IC --> MC
```

## Data Tests

`dbt build` currently runs **4 staging views** and **18 data tests** (`PASS=22 WARN=0 ERROR=0`):
- `not_null` + `unique` on true keys (`stg_taxi_zones.location_id`, `stg_311_complaints.complaint_id`)
- `not_null` on trip pickup/dropoff timestamps and pickup/dropoff location IDs
- `relationships` from Yellow and FHVHV pickup/dropoff `location_id`s to `stg_taxi_zones.location_id`
- `accepted_values` on `stg_311_complaints.complaint_type` across the 9 TLC complaint/report types

## How to Run

### 1. Create a virtual environment and install dbt

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install dbt-core dbt-duckdb
```

### 2. Download the Jan 2025 datasets into `data/`

- **Yellow, FHVHV Parquet & Zone Lookup CSV:** download from the [NYC TLC Trip Record Data](https://www.nyc.gov/site/tlc/about/tlc-trip-record-data.page) page into `data/`:
  - `data/yellow_tripdata_2025-01.parquet`
  - `data/fhvhv_tripdata_2025-01.parquet`
  - `data/taxi_zone_lookup.csv`
- **NYC 311 Taxi/FHV Complaints (Jan 2025):** download via the [NYC Open Data 311 Socrata API](https://data.cityofnewyork.us/Social-Services/311-Service-Requests-from-2020-to-Present/erm2-nwe9) into `data/311_taxi_2025-01.csv`:

```bash
mkdir -p data
curl -fLG \
  --data-urlencode "\$where=complaint_type in('Taxi Complaint','For Hire Vehicle Complaint','Green Taxi Complaint','Taxi Report','For Hire Vehicle Report','Green Taxi Report','Dispatched Taxi Complaint','FHV Licensee Complaint','Taxi Licensee Complaint') AND created_date >= '2025-01-01T00:00:00' AND created_date < '2025-02-01T00:00:00'" \
  --data-urlencode "\$limit=50000" \
  "https://data.cityofnewyork.us/resource/erm2-nwe9.csv" \
  -o data/311_taxi_2025-01.csv
```

### 3. Verify and build

```bash
dbt deps
dbt debug
dbt build
```

## Status & Roadmap

- [x] Local Python venv, `dbt-core` + `dbt-duckdb` setup, and `dbt debug` passing
- [x] Jan 2025 Yellow, FHVHV, Taxi Zone Lookup, and 311 CSV sources configured
- [x] Staging views (`stg_yellow_trips`, `stg_fhvhv_trips`, `stg_taxi_zones`, `stg_311_complaints`) + 18 data tests passing
- [ ] Intermediate models (`int_trips_unified`, `int_311_complaints`)
- [ ] Incremental `fct_trips`, `dim_zones` + SCD2 zone snapshot, and analytical marts
- [ ] Custom Jinja macro + singular data quality tests
- [ ] dbt docs generation, GitHub Actions CI, and findings write-up
