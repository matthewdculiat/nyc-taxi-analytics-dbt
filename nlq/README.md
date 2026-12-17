# NLQ Semantic Layer & Chat App (Cube.dev + DuckDB + Gemini)

Local natural-language query demo over the dbt marts in `data/nyc_taxi.duckdb`, using **Cube Core** (`@cubejs-backend/server` + `@cubejs-backend/duckdb-driver`), **Gemini** (`google-genai`), and **Streamlit**.

## 1. Export dbt marts

Exports the marts from `data/nyc_taxi.duckdb` into `data/nlq/nlq.duckdb` and `data/nlq/parquet/`:

```bash
.venv/bin/python nlq/scripts/export_marts.py
```

## 2. Configure environment files

1. Copy `nlq/cube/.env.example` to `nlq/cube/.env` and set `CUBEJS_DB_DUCKDB_DATABASE_PATH` to the absolute path of `data/nlq/nlq.duckdb`.
2. Copy `nlq/.env.example` to `nlq/.env` and fill in `GEMINI_API_KEY`, `GEMINI_MODEL`, and `CUBE_API_URL` (default `http://localhost:4000/cubejs-api/v1`).

## 3. Install Python dependencies

```bash
.venv/bin/pip install -r nlq/requirements.txt
```

## 4. Start Cube

```bash
cd nlq/cube
npm install
npm run dev
```

Cube Playground is available at <http://localhost:4000>.

## 5. Verify Cube and run the NLQ smoke test

In a second terminal (while Cube is running):

```bash
.venv/bin/python nlq/scripts/check_cube_vs_sql.py
.venv/bin/python nlq/scripts/smoke_nlq.py
```

Pass `--model <model-name>` to `smoke_nlq.py` to test a model without editing `nlq/.env`.

## 6. Run the Streamlit chat app

```bash
.venv/bin/streamlit run nlq/app/streamlit_app.py
```
