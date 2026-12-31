# NYC Taxi & FHV Analytics Platform (dbt, Cube, BigQuery, OpenMetadata, NLQ)

[![CI](https://github.com/matthewdculiat/nyc-taxi-analytics-dbt/actions/workflows/ci.yml/badge.svg)](https://github.com/matthewdculiat/nyc-taxi-analytics-dbt/actions/workflows/ci.yml)

Ad-hoc SQL over raw trip and complaint files breaks quickly: joining facts at different grains causes chasm-trap fan-outs, ratios and averages drift when re-aggregated, local and cloud warehouses diverge, lineage stays buried in scripts, and LLM-to-SQL demos silently return wrong numbers.

This personal learning portfolio project addresses those failure modes end to end on **dbt Core 1.10**:

- **Governed metrics (Cube.dev):** A semantic layer defines conformed dimensions, weighted averages, and recomputed ratios once, preventing multi-fact chasm traps.
- **Exact DuckDB & BigQuery reconciliation:** The same dbt models build locally in **DuckDB** (zero cloud spend) and on the **BigQuery** free sandbox, with automated mart-level reconciliation across all 9 analysis months.
- **Lineage & catalog (OpenMetadata 2.1):** Local OpenMetadata ingestion combines BigQuery table metadata with dbt model docs, lineage, and test results.
- **Natural-language query layer with evals:** A local **Streamlit + Gemini + Cube.dev** app translates plain-English questions into validated Cube JSON—never raw SQL—guarded by a deterministic date check, offline unit tests, Cube-vs-SQL parity checks, and a golden-question eval suite.

The analytical case study exercises this stack on ~208M public NYC TLC trip records (`207,576,704` Yellow + FHVHV rows) and NYC 311 complaints across Q1 2023, Q1 2024, and Q1 2025 to test whether NYC's January 2025 Manhattan congestion toll changed taxi and app-ride (Uber/Lyft) trips into the zone.

**Data sources:** [NYC TLC Trip Record Data](https://www.nyc.gov/site/tlc/about/tlc-trip-record-data.page) (Yellow & FHVHV monthly Parquet, Taxi Zone Lookup CSV) and [NYC 311 Service Requests](https://data.cityofnewyork.us/Social-Services/311-Service-Requests-from-2020-to-Present/erm2-nwe9) (Socrata `erm2-nwe9`).

## Architecture

```mermaid
flowchart LR
    RAW["Raw files\n(TLC Parquet, Zone CSV, 311 CSV)"]
    WH["Warehouses\n(DuckDB local / BigQuery sandbox)"]
    DBT["dbt Core 1.10\n(staging -> intermediate -> marts)"]
    CUBE["Cube.dev\n(Governed Semantic Layer)"]
    NLQ["NL Query Layer\n(Streamlit + Gemini + Evals)"]
    OM["OpenMetadata 2.1\n(Catalog & Lineage)"]

    RAW --> WH
    WH --> DBT
    DBT --> CUBE
    CUBE --> NLQ
    DBT -. "manifest, catalog, run_results" .-> OM
    WH -. "BigQuery metadata" .-> OM
```

## Key finding

Trips into the Congestion Relief Zone grew ~3% slower than the rest of Manhattan in Q1 2025—**but they also grew ~3% slower in Q1 2024 with no toll**, so the overall gap cannot be attributed to congestion pricing.

Comparing weekdays (`Jan 5–Mar 31`) in Q1 2025 vs. Q1 2024 (real) against Q1 2024 vs. Q1 2023 (pre-toll placebo), `All 24h` `log_did_entering`:

| Control group | Placebo (2024 vs. 2023) | Real (2025 vs. 2024) | Reading |
| :--- | ---: | ---: | :--- |
| `all_outside` (all non-CBD trips) | **-0.0656** | **-0.0379** | Pre-trend larger than 2025 gap (outer-borough FHVHV growth) |
| `manhattan_outside` (intra-Manhattan non-CBD, excl. 103/104/105) | **-0.0273** | **-0.0306** | Tighter control cuts placebo >50%, but overall pre-trend remains |

- **Late evening (`hours 20–23`, `8:00–11:59pm`, labeled `'Late eve (8-11pm)'` in SQL) is the one exception (suggestive):** Under `manhattan_outside`, pooled late-evening `log_did_entering` is **+0.0040** in the placebo vs. **-0.0476** in 2025. Across matched full ISO weeks (`W02`–`W13`), placebo weeks split **6/12 negative** (median **-0.0002**, range **-0.1012** to **+0.1082**) vs. **11/12 negative** in 2025 (median **-0.0490**, range **-0.0946** to **+0.0266**). Getting `11+` of `12` negative weeks by chance under a symmetric coin flip is ~0.3% (`13/4096`), **but** this slice was examined after inspecting all 5 periods, so it is **suggestive rather than causal**. These weekly late-evening figures come from querying `fct_trips_by_day_zone` with `hour_of_day between 20 and 23` under `manhattan_outside` (the weekly analysis files report `All 24h`).
- **Yellow vs. app-ride shift inside the zone (descriptive):** In Q1 2025, within-zone trips shifted from FHVHV (**-4.6%**) toward Yellow (**+19.0%**), widest in `hours 20–23` (FHVHV **-9.7%**, Yellow **+31.5%**).

<details>
<summary>Additional Q1 2025 baseline metrics (sources &amp; 311 complaint rates)</summary>

- **Jan–Mar 2025 raw source rows:** `11,198,026` Yellow trips, `60,282,006` FHVHV trips, `265` taxi zones, and `6,465` 311 taxi/FHV complaint rows.
- **Daily trip pace:** February's raw total (`22.91M`) looks lower than January (`23.87M`), but normalizing by `days_in_month` shows February had the highest daily pace (**818,131 trips/day** vs. **770,020** in Jan and **795,873** in Mar).
- **311 complaint rates:** Overall complaints stayed roughly flat (**8.97–9.11** per 100k trips across Q1 2025), with FHV-specific complaints peaking in February at **7.62** per 100k FHVHV trips.

</details>

## What this project demonstrates

- **`seeds` + `ref()`:** [`seeds/congestion_zone_ids.csv`](seeds/congestion_zone_ids.csv) defines the 38-zone Manhattan Congestion Relief Zone allowlist, referenced via `ref('congestion_zone_ids')` in downstream models.
- **Custom generic test:** [`tests/generic/unique_combination_of_columns.sql`](tests/generic/unique_combination_of_columns.sql) enforces composite-key uniqueness in [`models/marts/schema.yml`](models/marts/schema.yml) (`fct_trips_by_month_hour` and `fct_trips_by_day_zone`).
- **Singular reconciliation tests:** [`tests/`](tests/) includes 10 singular SQL assertions checking exact month coverage, valid hour/month bounds, `manhattan_outside_trips` invariants, complaint-mart uniqueness, intermediate month scope, and trip-count reconciliation across marts (`assert_fct_trips_by_day_zone_reconciles_month_hour.sql`, `assert_fct_trips_by_month_hour_reconciles_monthly_trend.sql`).
- **`var`-driven scope & controls:** `analysis_months` in [`dbt_project.yml`](dbt_project.yml) scopes models to the nine target months (`2023-01-01`–`2023-03-01`, `2024-01-01`–`2024-03-01`, `2025-01-01`–`2025-03-01`), and `control_group` (`all_outside` default or `manhattan_outside`) switches the DiD control via [`macros/did_outside_trips_expr.sql`](macros/did_outside_trips_expr.sql).
- **`analyses/` for reproducible SQL:** [`analyses/congestion_did_pooled.sql`](analyses/congestion_did_pooled.sql), [`analyses/congestion_did_weekly.sql`](analyses/congestion_did_weekly.sql), [`analyses/parallel_trends_placebo.sql`](analyses/parallel_trends_placebo.sql), and [`analyses/parallel_trends_placebo_weekly.sql`](analyses/parallel_trends_placebo_weekly.sql) compute the 2025-vs-2024 and 2024-vs-2023 placebo DiD estimates from `fct_trips_by_day_zone`.
- **`union_by_name` for schema drift:** [`models/staging/sources.yml`](models/staging/sources.yml) reads monthly Parquet files with `read_parquet(..., union_by_name=true)` so DuckDB reconciles schema changes across years (such as `2023-01`'s lowercase `airport_fee` and `BIGINT`/`DOUBLE` types vs. `Airport_fee` from `2023-02` onward, and `cbd_congestion_fee` added in `2025`).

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
        A["analyses/* (pooled and weekly, 2025 and placebo)"]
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

`dbt build` runs **12 models** (6 views, 6 mart tables), **2 seeds**, and **72 data tests** (`Done. PASS=86 WARN=0 ERROR=0 SKIP=0 NO-OP=0 TOTAL=86`) to check:

- **Keys and uniqueness:** `not_null` and `unique` on true keys (`stg_taxi_zones.location_id`, `stg_311_complaints.complaint_id`, `fct_monthly_trend.month`), composite-key uniqueness on `fct_trips_by_month_hour` and `fct_trips_by_day_zone`, and singular uniqueness checks on the complaint marts.
- **Referential integrity:** `relationships` checks that Yellow and FHVHV pickup/dropoff `location_id`s match `stg_taxi_zones.location_id`.
- **Accepted values and bounds:** `accepted_values` on `complaint_type` (across the 9 TLC complaint/report types), `day_type`, `service`, and `zone_relation`, plus valid hour (`0–23`) and month checks.
- **Intermediate scope:** `int_trips_by_borough_month` filters trips to `analysis_months`, enforced by `assert_int_trips_by_borough_month_in_analysis_months.sql`.
- **Cross-mart reconciliation:** Singular tests confirm that total trips in `fct_trips_by_day_zone` reconcile to `fct_trips_by_month_hour`, and `fct_trips_by_month_hour` reconciles to `fct_monthly_trend` across `analysis_months`.

Staging row counts run slightly higher than downstream marts (for example, Jan 2025 Yellow is `3,475,234` in `stg_yellow_trips` vs. `3,465,713` in `int_trips_by_borough_month` / `fct_monthly_trend`) because downstream models exclude `Unknown` / `N/A` pickup zones and out-of-range pickup timestamps.

## Data modeling decisions

Every mart has one explicit grain (what one row stands for), enforced by composite-key tests:

| Mart | Grain (1 row per) | Rows |
| :--- | :--- | ---: |
| `fct_monthly_trend` | `month` | 9 |
| `fct_trips_by_month_hour` | `month` × `hour_of_day` × `day_type` × `service` × `zone_relation` | 3,456 |
| `fct_trips_by_day_zone` | `trip_date` × `service` × `zone_relation` × `hour_of_day` | 52,020 |
| `fct_complaints_by_borough_month` | `month` × `borough` | 54 |
| `fct_complaints_by_type_hour` | `year` × `complaint_type` × `hour_of_day` | — |

- **Chasm-trap prevention:** Trips (384 rows per month) and complaints (6 rows per month) are never joined row-to-row on `month`, which would inflate January 2025 trips 6× (`143,223,636` vs. `23,870,606`). Each fact is aggregated to `month` first, then joined 1-to-1 through a conformed `months` dimension in Cube (see [`nlq/GLOSSARY.md`](nlq/GLOSSARY.md)).
- **Conformed dimensions:** `month` and `borough` use one shared set of keys across marts; `dim_borough` (backed by `seeds/boroughs.csv`) holds the canonical borough list, and `relationships` tests enforce that both `int_trips_by_borough_month` and `fct_complaints_by_borough_month` match it.
- **Non-additive metrics:** Ratios and averages are stored as their parts and divided at query time. `complaints_per_100k_trips` is `sum(complaints) / sum(trips)`, never an average of monthly ratios, and average trip duration is trip-weighted (January 2025: `17.76` min weighted vs. `18.12` min from a plain average of rows).
- **Tests that are proven to fail:** The monthly reconciliation test was checked by temporarily adding `+ 1` to the totals (9 failing rows) before being restored, so a passing result is meaningful.

## How to run

```bash
# 1. Create a virtual environment and install dbt Core + DuckDB
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# 2. Download Q1 2023, Q1 2024 & Q1 2025 TLC Parquet, zone lookup, and 311 CSVs into data/
bash scripts/download_data.sh

# 3. Load seeds and build/test all models
dbt seed
dbt build

# 4. Compile analyses under default control (all_outside) or manhattan_outside, then run against data/nyc_taxi.duckdb
dbt compile --select congestion_did_pooled parallel_trends_placebo
dbt compile --select congestion_did_pooled parallel_trends_placebo --vars '{control_group: manhattan_outside}'
python3 -c "import duckdb; con = duckdb.connect('data/nyc_taxi.duckdb', read_only=True); con.sql(open('target/compiled/nyc_taxi_analytics/analyses/congestion_did_pooled.sql').read()).show(max_width=250)"
```

## Running on BigQuery

The same dbt project also builds all 9 analysis months (Q1 2023, Q1 2024, Q1 2025) on BigQuery using the free sandbox (no billing required). Because downstream models, marts, and tests only use 4 trip columns (`pickup_datetime`, `dropoff_datetime`, `pickup_location_id`, `dropoff_location_id`), the loader projects only those 4 columns from the local Yellow and FHVHV Parquet files into `nyc_taxi_raw`—keeping total storage under the sandbox's 10 GB limit while building the exact same marts into `nyc_taxi_dbt`. GitHub Actions CI continues to run DuckDB only.

```bash
# 1. Install BigQuery dependencies into your existing venv
pip install -r requirements-bigquery.txt

# 2. Authenticate with Application Default Credentials and set your GCP project
gcloud auth application-default login
export GCP_PROJECT=<your-gcp-project-id>

# 3. Load all 9 months of raw Parquet (4 used trip columns) and CSV files into BigQuery (nyc_taxi_raw)
python3 scripts/load_raw_to_bigquery.py

# 4. Seed and build/test all models against BigQuery
dbt seed --target bigquery
dbt build --target bigquery

# 5. Reconcile all 9 months' mart metrics between local DuckDB and BigQuery
python3 scripts/reconcile_bigquery.py
```

## Data catalog (OpenMetadata)

The BigQuery tables (`nyc_taxi_raw` and `nyc_taxi_dbt`) and dbt metadata (model descriptions, lineage, and test results) can be cataloged locally in **OpenMetadata 2.1** using the configs in [`catalog/openmetadata/`](catalog/openmetadata/). Because `openmetadata-ingestion` requires **Python 3.10+**, install it in its own virtual environment outside this repo. GitHub Actions CI does not run OpenMetadata ingestion.

```bash
# 1. Start OpenMetadata 2.1 locally in Docker using the compose file from the official 2.1.0 release
#    (UI at http://localhost:8585; copy the JWT token from the ingestion bot)

# 2. Install the ingestion CLI in a separate Python 3.10+ venv outside this repo
python3 -m venv ~/openmetadata-ingest/.venv
source ~/openmetadata-ingest/.venv/bin/activate
pip install -r requirements-openmetadata.txt

# 3. Generate dbt docs and test results on the BigQuery target (in your dbt venv)
dbt docs generate --target bigquery
dbt test --target bigquery

# 4. Set env vars and ingest BigQuery metadata first, then dbt metadata (in the ingestion venv)
export GCP_PROJECT=<your-gcp-project-id>
export OM_JWT_TOKEN=<ingestion-bot-jwt-token>
export DBT_PROJECT_DIR="$(pwd)"
metadata ingest -c catalog/openmetadata/bigquery_metadata.yaml
metadata ingest -c catalog/openmetadata/dbt_ingest.yaml
```

## Natural-Language Query Layer (Cube.dev + Gemini)

This repo also includes a local natural-language query demo over the exported dbt marts using **Cube.dev**, **DuckDB**, **Gemini**, and **Streamlit** (zero cloud spend). Gemini translates plain-English questions into validated Cube JSON queries—never raw SQL—backed by a deterministic date guard, code-generated applied-scope display, offline unit tests, Cube-vs-SQL parity checks, and a golden-question eval suite.

- Setup, architecture, verification, and eval results: [`nlq/README.md`](nlq/README.md)
- Metric definitions, cube grains, and unsupported-metric policy: [`nlq/GLOSSARY.md`](nlq/GLOSSARY.md)

## Limitations

- **38-zone allowlist approximation:** `taxi_zone_lookup.csv` has no CBD flag, so `seeds/congestion_zone_ids.csv` uses an explicit 38-zone Manhattan allowlist south of 60th St. Validated on Jan–Mar 2025 trips, those 38 zones have an `86.1%–96.5%` `cbd_congestion_fee > 0` share per zone across Yellow and FHVHV separately. Six borderline zones along 59th–60th St (`Central Park` (43), `Lenox Hill East` (140), `Lenox Hill West` (141), `Lincoln Square East` (142), `Lincoln Square West` (143), `Upper East Side South` (237)) sit outside the allowlist but show `42.6%–66.5%` fee share because southbound trips originating there enter the CBD.
- **Jan 1–4 excluded:** The toll launched on `2025-01-05`, so `Jan 1–4` are excluded from the DiD window (which also creates a ~95% practical fee ceiling across full-Q1 2025 validation).
- **Failed overall parallel-trends check:** Both `all_outside` (**-0.0656**) and `manhattan_outside` (**-0.0273**) show pre-toll negative gaps in Q1 2024 vs. Q1 2023, so overall entering-vs-outside DiD cannot isolate a causal toll effect.
- **One pre-period year & no standard errors:** Only Q1 2023 is loaded as a pre-2024 baseline, and results report aggregate counts/log ratios without clustered standard errors (neighboring weeks are not independent, and Yellow cabs had strong YoY growth outside this dataset).
- **Possible spillover above 60th St:** Borderline zones just north of the allowlist (`43`, `140–143`, `237`) belong to the `manhattan_outside` control; any toll-induced dropoff/pickup shifting just above 60th St would inflate the control denominator.
- **Holiday alignment shift:** MLK Day falls in `W03` in both `2023` and `2024`, but shifts to `W04` in `2025` (Presidents Day falls in `W08` in all three years).
- **311 filing lag & Green Taxi scope:** 311 `created_date` reflects when a complaint was filed rather than trip time (month-end trips can spill into the next month), and Green Taxi Parquet files are not yet loaded so Green Taxi 311 rows lack a trip denominator.
