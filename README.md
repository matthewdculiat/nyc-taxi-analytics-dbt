# NYC Taxi & FHV Congestion Pricing Analytics

[![CI](https://github.com/matthewdculiat/nyc-taxi-analytics-dbt/actions/workflows/ci.yml/badge.svg)](https://github.com/matthewdculiat/nyc-taxi-analytics-dbt/actions/workflows/ci.yml)

Did NYC's January 2025 Manhattan congestion toll change taxi and app-ride (Uber/Lyft) trips into the zone? This personal learning project models about 141M public NYC TLC trip records and NYC 311 complaints across Q1 2024 and Q1 2025 using **dbt Core 1.10** and **DuckDB** (local-only, zero cloud spend).

**Data sources:** [NYC TLC Trip Record Data](https://www.nyc.gov/site/tlc/about/tlc-trip-record-data.page) (Yellow & FHVHV monthly Parquet, Taxi Zone Lookup CSV) and [NYC 311 Service Requests](https://data.cityofnewyork.us/Social-Services/311-Service-Requests-from-2020-to-Present/erm2-nwe9) (Socrata `erm2-nwe9`).

## Key finding

Comparing Q1 2024 to Q1 2025 weekdays (Jan 5–Mar 31):

- **Slower growth into the zone:** Pooled Yellow + FHVHV trips entering the Congestion Relief Zone grew **+1.7%** YoY vs. **+5.6%** for trips outside the zone — a log difference-in-differences of **-0.038** (~4% relative).
- **Consistent across weeks:** All **12** of **12** matched full ISO weeks (`W02`–`W13`) were negative (range **-0.011** to **-0.102**, median **-0.038**).
- **Yellow vs. app-ride shift inside the zone:** Within-zone trips shifted from FHVHV (**-4.6%**) toward Yellow (**+19.0%**), widest in late evenings (`8–11pm`: FHVHV **-9.7%**, Yellow **+31.5%**). The pooled entering gap remains after accounting for this shift.
- **Interpretation:** Consistent with a modest toll effect, not proof of causation.

<details>
<summary>Additional Q1 2025 baseline metrics (sources &amp; 311 complaint rates)</summary>

- **Jan–Mar 2025 raw source rows:** `11,198,026` Yellow trips, `60,282,006` FHVHV trips, `265` taxi zones, and `6,465` 311 taxi/FHV complaint rows.
- **Daily trip pace:** February's raw total (`22.91M`) looks lower than January (`23.87M`), but normalizing by `days_in_month` shows February had the highest daily pace (**818,131 trips/day** vs. **770,020** in Jan and **795,873** in Mar).
- **311 complaint rates:** Overall complaints stayed roughly flat (**8.97–9.11** per 100k trips across Q1 2025), with FHV-specific complaints peaking in February at **7.62** per 100k FHVHV trips.

</details>

## What this project demonstrates

- **`seeds` + `ref()`:** [`seeds/congestion_zone_ids.csv`](seeds/congestion_zone_ids.csv) defines the 38-zone Manhattan Congestion Relief Zone allowlist, referenced via `ref('congestion_zone_ids')` in downstream models.
- **Custom generic test:** [`tests/generic/unique_combination_of_columns.sql`](tests/generic/unique_combination_of_columns.sql) enforces composite-key uniqueness in [`models/marts/schema.yml`](models/marts/schema.yml) (`fct_trips_by_month_hour` and `fct_trips_by_day_zone`).
- **Singular reconciliation tests:** [`tests/`](tests/) includes 7 singular SQL assertions checking exact month coverage, valid hour/month bounds, complaint-mart uniqueness, and trip-count reconciliation across marts (`assert_fct_trips_by_day_zone_reconciles_month_hour.sql`, `assert_fct_trips_by_month_hour_reconciles_monthly_trend.sql`).
- **`var`-driven month list:** `analysis_months` in [`dbt_project.yml`](dbt_project.yml) scopes models to the six target months (`2024-01-01`–`2024-03-01`, `2025-01-01`–`2025-03-01`) and filters out stray out-of-range timestamps.
- **`analyses/` for reproducible SQL:** [`analyses/congestion_did_pooled.sql`](analyses/congestion_did_pooled.sql) and [`analyses/congestion_did_weekly.sql`](analyses/congestion_did_weekly.sql) compute the pooled and weekly difference-in-differences estimates directly from `fct_trips_by_day_zone`.
- **`union_by_name` for schema drift:** [`models/staging/sources.yml`](models/staging/sources.yml) reads monthly Parquet files with `read_parquet(..., union_by_name=true)` so DuckDB handles columns added across years (such as `cbd_congestion_fee` in 2025).

## Lineage

```mermaid
flowchart LR
    subgraph Sources["Raw Sources (data/, gitignored)"]
        Y["yellow_tripdata_*.parquet"]
        F["fhvhv_tripdata_*.parquet"]
        Z["taxi_zone_lookup.csv"]
        C["311_taxi_*.csv"]
        S["seeds/congestion_zone_ids.csv"]
    end

    subgraph Staging["Staging (views)"]
        SY["stg_yellow_trips"]
        SF["stg_fhvhv_trips"]
        SZ["stg_taxi_zones"]
        SC["stg_311_complaints"]
    end

    subgraph Intermediate["Intermediate (views)"]
        IB["int_trips_by_borough_month"]
        IH["int_trips_by_hour"]
    end

    subgraph Marts["Marts (tables)"]
        FMT["fct_monthly_trend"]
        FMH["fct_trips_by_month_hour"]
        FDZ["fct_trips_by_day_zone"]
        FCB["fct_complaints_by_borough_month"]
        FCT["fct_complaints_by_type_hour"]
    end

    subgraph Side["Tests & Analyses"]
        T["Data Tests (schema + singular reconciliation)"]
        A["analyses/congestion_did_pooled.sql & weekly.sql"]
    end

    Y --> SY
    F --> SF
    Z --> SZ
    C --> SC

    SY --> IB
    SF --> IB
    SZ --> IB

    SY --> IH
    SF --> IH

    IB --> FMT
    SC --> FMT
    IB --> FCB
    SC --> FCB

    IH --> FCT
    SC --> FCT

    SY --> FMH
    SF --> FMH
    SZ --> FMH
    S --> FMH

    SY --> FDZ
    SF --> FDZ
    SZ --> FDZ
    S --> FDZ

    FDZ -.-> A
    FMT -.-> T
    FMH -.-> T
    FDZ -.-> T
    FCB -.-> T
    FCT -.-> T
```

## Data quality

`dbt build` runs **11 models** (6 views, 5 mart tables), **1 seed**, and **61 data tests** (`Done. PASS=73 WARN=0 ERROR=0 SKIP=0 NO-OP=0 TOTAL=73`) to check:

- **Keys and uniqueness:** `not_null` and `unique` on true keys (`stg_taxi_zones.location_id`, `stg_311_complaints.complaint_id`, `fct_monthly_trend.month`), composite-key uniqueness on `fct_trips_by_month_hour` and `fct_trips_by_day_zone`, and singular uniqueness checks on the complaint marts.
- **Referential integrity:** `relationships` checks that Yellow and FHVHV pickup/dropoff `location_id`s match `stg_taxi_zones.location_id`.
- **Accepted values and bounds:** `accepted_values` on `complaint_type` (across the 9 TLC complaint/report types), `day_type`, `service`, and `zone_relation`, plus valid hour (`0–23`) and month checks.
- **Cross-mart reconciliation:** Singular tests confirm that total trips in `fct_trips_by_day_zone` reconcile to `fct_trips_by_month_hour`, and `fct_trips_by_month_hour` reconciles to `fct_monthly_trend` across `analysis_months`.

Staging row counts run slightly higher than downstream marts (for example, Jan 2025 Yellow is `3,475,234` in `stg_yellow_trips` vs. `3,465,713` in `int_trips_by_borough_month` / `fct_monthly_trend`) because downstream models exclude `Unknown` / `N/A` pickup zones and out-of-range pickup timestamps.

## How to run

```bash
# 1. Create a virtual environment and install dbt Core + DuckDB
python3 -m venv .venv
source .venv/bin/activate
pip install "dbt-core==1.10.23" "dbt-duckdb==1.10.0" "duckdb==1.4.5"

# 2. Download Q1 2024 & Q1 2025 TLC Parquet, zone lookup, and 311 CSVs into data/
bash scripts/download_data.sh

# 3. Load seeds and build/test all models
dbt seed
dbt build

# 4. Compile and run an analysis against data/nyc_taxi.duckdb
dbt compile --select congestion_did_pooled
python3 -c "import duckdb; con = duckdb.connect('data/nyc_taxi.duckdb', read_only=True); con.sql(open('target/compiled/nyc_taxi_analytics/analyses/congestion_did_pooled.sql').read()).show(max_width=250)"
```

## Limitations

- **38-zone allowlist approximation:** `taxi_zone_lookup.csv` has no CBD flag, so `seeds/congestion_zone_ids.csv` uses an explicit 38-zone Manhattan allowlist south of 60th St. Validated on Jan–Mar 2025 trips, those 38 zones have an `86.1%–96.6%` `cbd_congestion_fee > 0` share. Six borderline zones along 59th–60th St (`Central Park` (43), `Lenox Hill East` (140), `Lenox Hill West` (141), `Lincoln Square East` (142), `Lincoln Square West` (143), `Upper East Side South` (237)) sit outside the allowlist but show `42.6%–66.5%` fee share because southbound trips originating there enter the CBD.
- **Jan 1–4 excluded:** The toll launched on `2025-01-05`, so `Jan 1–4` are excluded from the DiD window (which also creates a ~95% practical fee ceiling across full-Q1 2025 validation).
- **No parallel-trends test yet:** With only one pre-toll baseline (Q1 2024), parallel trends between entering and outside trips cannot be verified.
- **Weekly non-independence & external Yellow growth:** Neighboring weeks are not independent, and Yellow cabs had strong YoY growth for reasons outside this dataset.
- **Holiday alignment shift:** MLK Day falls in `W03` in 2024 vs. `W04` in 2025.
- **311 filing lag & Green Taxi scope:** 311 `created_date` reflects when a complaint was filed rather than trip time (month-end trips can spill into the next month), and Green Taxi Parquet files are not yet loaded so Green Taxi 311 rows lack a trip denominator.

## Next steps

- Load Q1 2023 TLC trip records to test parallel trends prior to the 2024–2025 comparison.
