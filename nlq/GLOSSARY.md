# NLQ Semantic Layer Glossary

Every cube, measure, dimension, and date bound below is derived directly from the Cube.dev model files in [`cube/model/cubes/`](cube/model/cubes/) and the exported DuckDB database (`data/nlq/nlq.duckdb`).

## Dataset Coverage

- **Available months (`min_month` to `max_month`):** `2023-01` to `2025-03`, covering **9 calendar months** across three Q1 windows:
  - Q1 2023: `2023-01`, `2023-02`, `2023-03`
  - Q1 2024: `2024-01`, `2024-02`, `2024-03`
  - Q1 2025: `2025-01`, `2025-02`, `2025-03`
- **Daily trip coverage (`trips_daily.trip_date`):** `2023-01-01` through `2025-03-31` across **271 distinct calendar dates** (Q1 of 2023, 2024, and 2025; Q2–Q4 of 2023 and 2024 are not loaded).
- **Relative date anchor:** The translator treats `max_month` (`2025-03`) as "today" when resolving phrases such as "latest month" (`2025-03`) or "last month" (`2025-02`).

## Cubes & Grain

The NLQ chat translator queries the first four standalone cubes (one cube per query). A conformed `months` dimension cube and a `trips_and_complaints_by_month` multi-fact view are also defined in Cube to demonstrate safe multi-fact joins without a chasm trap (excluded from the NLQ chat catalog).

| Cube / View | Type | Title | Source (`nlq.duckdb`) | Rows | Grain (1 row per) |
| :--- | :--- | :--- | :--- | ---: | :--- |
| `monthly_trend` | cube | Monthly Trip & Complaint Trend | `fct_monthly_trend` | 9 | `month` |
| `trips` | cube | Trips by Month and Hour | `fct_trips_by_month_hour` | 3,456 | `month`, `hour_of_day`, `day_type`, `service`, `zone_relation` |
| `trips_daily` | cube | Daily Trips by Zone Relation | `fct_trips_by_day_zone` | 52,020 | `trip_date`, `service`, `zone_relation`, `hour_of_day` |
| `complaints_by_borough` | cube | 311 Complaints by Borough and Month | `fct_complaints_by_borough_month` | 54 | `borough`, `month` |
| `months` | cube | Months *(conformed dimension)* | `SELECT DISTINCT month FROM fct_monthly_trend` | 9 | `month` (`primary_key: true`) |
| `trips_and_complaints_by_month` | view | Trips and 311 Complaints by Month | `months` + `trips` + `complaints_by_borough` | 9 | `month` |

## Measures

### `monthly_trend` ([`monthly_trend.yml`](cube/model/cubes/monthly_trend.yml))

| Measure | Title | Type | Formula / SQL | Plain-English Definition |
| :--- | :--- | :--- | :--- | :--- |
| `monthly_trend.total_trips` | Total Trips | `sum` | `SUM(total_trips)` | Total combined Yellow taxi and FHVHV app-ride trips. |
| `monthly_trend.yellow_trips` | Yellow Taxi Trips | `sum` | `SUM(yellow_trips)` | Total Yellow taxi trips. |
| `monthly_trend.fhvhv_trips` | FHVHV App-Ride Trips | `sum` | `SUM(fhvhv_trips)` | Total high-volume app-ride (Uber/Lyft) trips. |
| `monthly_trend.total_complaints` | Total 311 Complaints | `sum` | `SUM(total_complaints)` | Total NYC 311 taxi and for-hire vehicle complaints filed with the TLC. |
| `monthly_trend.fhv_complaints` | FHV 311 Complaints | `sum` | `SUM(fhv_complaints)` | Total NYC 311 complaints filed specifically against for-hire vehicles. |
| `monthly_trend.complaints_per_100k_trips` | Complaints per 100k Trips | `number` | `CAST({total_complaints} AS DOUBLE) * 100000.0 / NULLIF(CAST({total_trips} AS DOUBLE), 0)` | Total 311 taxi and FHV complaints per 100,000 total trips, recomputed from the underlying complaint and trip sums. |
| `monthly_trend.fhv_complaints_per_100k_fhvhv_trips` | FHV Complaints per 100k FHVHV Trips | `number` | `CAST({fhv_complaints} AS DOUBLE) * 100000.0 / NULLIF(CAST({fhvhv_trips} AS DOUBLE), 0)` | FHV 311 complaints per 100,000 FHVHV app-ride trips, recomputed from the underlying FHV complaint and FHVHV trip sums. |

> **Why `complaints_per_100k_trips` is recomputed as a ratio of sums:** When aggregating across multiple months (for example, Q1 2025), averaging pre-computed monthly rates would weight a shorter or lower-volume month (such as 28-day February) equally with a higher-volume month. Recomputing `SUM(total_complaints) * 100000.0 / NULLIF(SUM(total_trips), 0)` guarantees the exact trip-weighted complaint rate for any selected period. The same applies to `fhv_complaints_per_100k_fhvhv_trips`.

### `trips` ([`trips.yml`](cube/model/cubes/trips.yml))

| Measure | Title | Type | Formula / SQL | Plain-English Definition |
| :--- | :--- | :--- | :--- | :--- |
| `trips.total_trips` | Total Trips | `sum` | `SUM(trips)` | Total number of completed trips matching the selected filters. |
| `trips.avg_duration_minutes` | Average Trip Duration (Minutes) | `number` | `{total_weighted_duration_minutes} / NULLIF({total_trips}, 0)` | Trip-weighted average trip duration in minutes across all matching trips. |

> **Weighted `avg_duration_minutes` vs. a plain average:** Each row in `fct_trips_by_month_hour` aggregates a different number of trips (for example, an evening rush-hour FHVHV bucket holds orders of magnitude more trips than a 3 AM Yellow cab bucket). Taking a plain `AVG(avg_duration_minutes)` across rows would give every bucket equal weight and distort the result. Instead, Cube maintains a hidden helper measure `total_weighted_duration_minutes` (`public: false`, `SUM(avg_duration_minutes * trips)`) and divides it by `NULLIF({total_trips}, 0)` to recover the exact trip-weighted mean across any combination of months, hours, day types, services, or zone relations.

### `trips_daily` ([`trips_daily.yml`](cube/model/cubes/trips_daily.yml))

| Measure | Title | Type | Formula / SQL | Plain-English Definition |
| :--- | :--- | :--- | :--- | :--- |
| `trips_daily.total_trips` | Total Trips | `sum` | `SUM(trips)` | Total number of completed trips matching the selected filters. |
| `trips_daily.manhattan_outside_trips` | Manhattan Outside-Zone Trips | `sum` | `SUM(manhattan_outside_trips)` | Total trips occurring within Manhattan outside the Congestion Relief Zone (used as the intra-Manhattan control group for congestion pricing analysis). |

### `complaints_by_borough` ([`complaints_by_borough.yml`](cube/model/cubes/complaints_by_borough.yml))

| Measure | Title | Type | Formula / SQL | Plain-English Definition |
| :--- | :--- | :--- | :--- | :--- |
| `complaints_by_borough.complaint_count` | Complaint Count | `sum` | `SUM(complaint_count)` | Total number of NYC 311 taxi and for-hire vehicle complaints. |

### `months` & `trips_and_complaints_by_month` (Chasm-Trap Prevention)

- **`months`** ([`months.yml`](cube/model/cubes/months.yml)): Conformed calendar-month dimension (`SELECT DISTINCT month FROM fct_monthly_trend`) with `month` marked `primary_key: true`. Both `trips` and `complaints_by_borough` declare composite `primary_key: true` dimensions (`row_key`, `public: false`) and `many_to_one` joins to `months` on `{CUBE}.month = {months}.month`.
- **`trips_and_complaints_by_month`** ([`trips_and_complaints_by_month.yml`](cube/model/views/trips_and_complaints_by_month.yml)): Multi-fact view exposing `months.month`, `trips.total_trips`, and `complaints_by_borough.complaint_count`. Excluded from the NLQ chat catalog so the translator remains on the original four standalone cubes.

> **Why a naive join causes a chasm trap:** `fct_trips_by_month_hour` has **384** rows for January 2025 (24 hours × 2 day types × 2 services × 4 zone relations) and `fct_complaints_by_borough_month` has **6** rows (6 boroughs). Joining them directly on `month` produces `384 × 6 = 2,304` rows, inflating `SUM(trips)` **6×** (`143,223,636` vs. `23,870,606`) and `SUM(complaint_count)` **384×** (`821,760` vs. `2,140`). When querying `trips_and_complaints_by_month`, Cube 1.8.44 avoids the Cartesian explosion by generating two separate CTEs (`cte_0` for `trips` joined to `months`, `cte_1` for `complaints_by_borough` joined to `months`), aggregating each fact to `month` first, and stitching them via `LEFT JOIN` onto the distinct union of month keys.

## Dimensions

| Cube | Dimension | Type | Allowed Values / Bounds | Plain-English Definition |
| :--- | :--- | :--- | :--- | :--- |
| `monthly_trend` | `month` | `time` | `2023-01-01`–`2023-03-01`, `2024-01-01`–`2024-03-01`, `2025-01-01`–`2025-03-01` | Calendar month (first day of the month across Q1 2023, Q1 2024, and Q1 2025). |
| `trips` | `month` | `time` | Same 9 months as `monthly_trend.month` | Calendar month of the trip. |
| `trips` | `hour_of_day` | `number` | Integers `0`–`23` | Pickup hour of the day in 24-hour local time (`0` = midnight through `23` = 11 PM). |
| `trips` | `day_type` | `string` | `weekday`, `weekend` | Whether trips occurred on a weekday (Monday–Friday) or weekend (Saturday–Sunday). |
| `trips` | `service` | `string` | `yellow`, `fhvhv` | Ride service: `yellow` for Yellow taxis, `fhvhv` for high-volume app rides (Uber/Lyft). |
| `trips` | `zone_relation` | `string` | `within`, `entering`, `leaving`, `outside` | Trip relationship to the 38-zone Manhattan Congestion Relief Zone (south of 60th St). |
| `trips_daily` | `trip_date` | `time` | `2023-01-01`–`2025-03-31` (271 dates in Q1 2023/2024/2025) | Calendar date of the trip pickup. |
| `trips_daily` | `service` | `string` | `yellow`, `fhvhv` | Ride service (`yellow` or `fhvhv`). |
| `trips_daily` | `zone_relation` | `string` | `within`, `entering`, `leaving`, `outside` | Trip relationship to the Manhattan Congestion Relief Zone. |
| `trips_daily` | `hour_of_day` | `number` | Integers `0`–`23` | Pickup hour of the day in 24-hour local time. |
| `complaints_by_borough` | `borough` | `string` | `Bronx`, `Brooklyn`, `Manhattan`, `Queens`, `Staten Island`, `Unspecified` | NYC borough where the 311 complaint was reported. |
| `complaints_by_borough` | `month` | `time` | Same 9 months as `monthly_trend.month` | Calendar month when the 311 complaint was filed. |

## Not in This Semantic Layer

The following metrics and breakdowns are **intentionally not exposed** in the Cube semantic layer:

- **Fares, tips, tip percentages, tolls, and congestion fees** — not present in the aggregated dbt marts backing these cubes.
- **Trip distance, passenger count, payment type, or individual taxi zones / OD pairs** — not modeled in the exported marts.
- **`trips_per_day`** — present in `fct_trips_by_month_hour`, but intentionally omitted from the `trips` cube because daily trip pace is not additive across months.
- **Complaint type / descriptor breakdowns (`fct_complaints_by_type_hour`)** — present in DuckDB but not exposed as a Cube model in this pass.
- **Months outside Q1 2023, Q1 2024, and Q1 2025** — not loaded in DuckDB.

### How unsupported questions are handled

`nlq/app/translator.py` injects only the live `/meta` catalog from Cube into the Gemini prompt with a strict structured-output schema (`type: "query" | "unsupported"`), and then validates every returned measure, dimension, operator, and cube boundary against that catalog before any query runs. When a user asks for an unavailable metric (such as average fare or tip percentage), the app refuses cleanly with a plain-English explanation and lists the supported measures grouped by cube rather than hallucinating SQL or returning a misleading number.
