# NLQ Semantic Layer (Cube.dev + DuckDB)

Local semantic layer over the dbt marts in `data/nyc_taxi.duckdb`, built with **Cube Core** (`@cubejs-backend/server` + `@cubejs-backend/duckdb-driver`) as the foundation for a natural-language query demo.

## 1. Export dbt marts

Reads `data/nyc_taxi.duckdb` in read-only mode, writes a standalone copy to `data/nlq/nlq.duckdb`, exports each mart to `data/nlq/parquet/<mart>.parquet`, and checks row-count parity:

```bash
.venv/bin/python nlq/scripts/export_marts.py
```

## 2. Configure and start Cube

Create `nlq/cube/.env` from `nlq/cube/.env.example` (set `CUBEJS_DB_DUCKDB_DATABASE_PATH` to the absolute path of `data/nlq/nlq.duckdb`), install dependencies, and start the dev server:

```bash
cd nlq/cube
npm install
npm run dev
```

## 3. Open the Cube Playground

With `npm run dev` running, open <http://localhost:4000> in your browser to explore cubes (`trips`, `trips_daily`, `monthly_trend`, `complaints_by_borough`), test queries, and inspect generated SQL.

## 4. Verify Cube vs. DuckDB SQL

In a second terminal (while Cube is running), run the parity checks:

```bash
.venv/bin/python nlq/scripts/check_cube_vs_sql.py
```
