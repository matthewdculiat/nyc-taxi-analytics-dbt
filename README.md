# NYC Taxi & FHV Analytics (dbt Core + DuckDB)

Local analytics engineering portfolio project modeling public NYC Taxi & Limousine Commission (TLC) trip records alongside NYC 311 taxi and for-hire-vehicle (FHV) complaints using **dbt Core** and **DuckDB**.

## Project Question

**Where and when do NYC taxi and FHV complaints spike relative to trip volume, what trip conditions line up with them, and what should the TLC or an operator do about it?**

Supporting analytical angles (in progress):
- **Complaints per 10k trips** by borough and month, broken out by `complaint_type` and `descriptor`.
- **Congestion pricing (started Jan 2025):** how trips, fares, tolls, and complaint rates into the Manhattan congestion zone shifted.
- **Yellow cab vs. app rides (FHVHV):** where and when each wins on volume, price, and complaint rate.
- **Data quality transparency:** explicit tracking of bad trips (zero/negative fares, impossible distances/durations) and unmapped 311 rows (missing coordinates or `Unspecified` borough).

## Data Sources (Jan–Mar 2025 loaded)

Raw files are stored locally in `data/` (gitignored) and queried directly by DuckDB via `read_parquet` / `read_csv_auto` in `models/staging/sources.yml`:

| Source | Description | Jan–Mar 2025 Rows |
| --- | --- | ---: |
| `nyc_tlc.yellow_trips` | Yellow Taxi monthly trip records (`yellow_tripdata_*.parquet`) | 11,198,026 |
| `nyc_tlc.fhvhv_trips` | High-Volume For-Hire Vehicle (Uber/Lyft) trip records (`fhvhv_tripdata_*.parquet`) | 60,282,006 |
| `nyc_tlc.taxi_zones` | NYC TLC taxi zone lookup table (`taxi_zone_lookup.csv`) | 265 |
| `nyc_311.taxi_complaints` | NYC 311 taxi/FHV complaint & report requests (`311_taxi_*.csv`, Socrata `erm2-nwe9`) | 6,465 |

*Note: Green Taxi Parquet files are not yet loaded, so Green Taxi 311 rows do not yet have a trip denominator. Staging counts run slightly higher than downstream marts (for example, Jan Yellow is 3,475,234 in `stg_yellow_trips` vs. 3,465,713 in `int_trips_by_borough_month` / `fct_monthly_trend`) because downstream models exclude `Unknown` / `N/A` pickup zones and out-of-range pickup timestamps.*

## Marts & Early Findings

Built marts:
- `fct_complaints_by_borough_month`: 311 complaints joined to Yellow + FHVHV trips at `(borough, month)` grain.
- `fct_complaints_by_type_hour`: 311 complaints by `(complaint_type, hour_of_day)` joined to 3-month hourly trip volume.
- `fct_monthly_trend`: Q1 2024 & Q1 2025 monthly summary (`month`, `days_in_month`, `total_trips`, `trips_per_day`, `total_complaints`, `complaints_per_100k_trips`, and matching-denominator `fhv_complaints_per_100k_fhvhv_trips`), scoped via `analysis_months` dbt var to exclude stray out-of-range Yellow timestamps.
- `fct_trips_by_day_zone`: daily trip counts at `(trip_date, service, zone_relation, hour_of_day)` grain across `analysis_months` for date-window and ISO-week congestion-zone comparisons.

**Finding (Jan–Mar 2025):** February's raw trip total (`22.91M`) looks lower than January (`23.87M`), but normalizing by `days_in_month` shows February actually had the highest daily ride pace (**818,131 trips/day** vs **770,020** in Jan and **795,873** in Mar). Overall 311 complaint rates stayed roughly flat (**8.97–9.11** per 100k trips across Q1), with FHV-specific complaints peaking in February at **7.62** per 100k FHVHV trips.

**Known limitations:**
- **311 filing lag:** 311 `created_date` reflects when a complaint was *filed*, not when the ride occurred. Because riders can submit complaints days after a trip, rides near month-end (e.g., March 30–31) may be undercounted in that month's complaint total and spill into the following month.
- **Congestion Relief Zone (below 60th St) boundary:** `taxi_zone_lookup.csv` has no CBD flag, so `seeds/congestion_zone_ids.csv` defines an explicit 38-zone Manhattan allowlist south of 60th St. Validated on Jan–Mar 2025 trips, all 38 allowlisted zones have an 86.1%–96.6% `cbd_congestion_fee > 0` share (~95% practical ceiling because Jan 1–4 preceded the 2025-01-05 launch). Six borderline zones along 59th–60th St — `Central Park` (43), `Lenox Hill East` (140), `Lenox Hill West` (141), `Lincoln Square East` (142), `Lincoln Square West` (143), and `Upper East Side South` (237) — sit outside the allowlist but show 42.6%–66.5% fee share because the toll applies upon *entering or traveling within* the CBD, so northbound-origin trips heading south into Midtown still incur the fee.

## Findings

- **Congestion-zone entry (Q1 2024 → Q1 2025 weekdays, Jan 5–Mar 31):** Pooled Yellow + FHVHV trips entering the zone grew **+1.7%** YoY vs. **+5.6%** for trips outside the zone — a log difference-in-differences of **-0.038** (~4% relative). All **12** matched full ISO weeks (`W02`–`W13`) were negative (range **-0.011** to **-0.102**, median **-0.038**).
- **Service substitution:** Within-zone trips shifted from FHVHV (**-4.6%**) toward Yellow (**+19.0%**), widest in late evenings (`8–11pm`: FHVHV **-9.7%**, Yellow **+31.5%**); the pooled entering gap remains after accounting for substitution.
- **Caveats:** With one pre-toll period, parallel trends cannot be tested (an earlier baseline such as Q1 2023 is needed); neighboring weeks are not independent; Yellow had strong YoY growth for reasons outside this dataset; and holiday alignment shifts (MLK Day falls in `W03` in 2024 vs. `W04` in 2025). Consistent with a modest toll effect, not proof of causation.
- **Reproducible SQL:** [`analyses/congestion_did_pooled.sql`](analyses/congestion_did_pooled.sql) and [`analyses/congestion_did_weekly.sql`](analyses/congestion_did_weekly.sql).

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

`dbt build` currently runs **9 models** (6 views, 3 mart tables) and **32 data tests** (`PASS=41 WARN=0 ERROR=0`):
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

### 2. Download the datasets into `data/`

- **Yellow, FHVHV Parquet & Zone Lookup CSV:** download from the [NYC TLC Trip Record Data](https://www.nyc.gov/site/tlc/about/tlc-trip-record-data.page) page into `data/` for each month (`YYYY-MM`, e.g. `2025-01` through `2025-03`):
  - `data/yellow_tripdata_YYYY-MM.parquet`
  - `data/fhvhv_tripdata_YYYY-MM.parquet`
  - `data/taxi_zone_lookup.csv`
- **NYC 311 Taxi/FHV Complaints:** download one CSV per month via the [NYC Open Data 311 Socrata API](https://data.cityofnewyork.us/Social-Services/311-Service-Requests-from-2020-to-Present/erm2-nwe9) into `data/311_taxi_YYYY-MM.csv` (adjust `created_date` bounds per month; if any month returns 50,000 rows, raise `$limit` or page with `$offset`):

```bash
mkdir -p data
for month in 2025-01 2025-02 2025-03; do
  start="${month}-01T00:00:00"
  next=$(python3 -c "from datetime import date; y,m=map(int,'${month}'.split('-')); print(f'{y+(m==12):04d}-{m%12+1:02d}-01T00:00:00')")
  curl -fLG \
    --data-urlencode "\$where=complaint_type in('Taxi Complaint','For Hire Vehicle Complaint','Green Taxi Complaint','Taxi Report','For Hire Vehicle Report','Green Taxi Report','Dispatched Taxi Complaint','FHV Licensee Complaint','Taxi Licensee Complaint') AND created_date >= '${start}' AND created_date < '${next}'" \
    --data-urlencode "\$limit=50000" \
    "https://data.cityofnewyork.us/resource/erm2-nwe9.csv" \
    -o "data/311_taxi_${month}.csv"
done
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
