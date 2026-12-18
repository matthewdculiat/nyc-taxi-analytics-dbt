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

## 5. Verify Cube, run offline tests, and evaluate NLQ accuracy

Offline unit tests (no Gemini calls or running Cube server required):

```bash
.venv/bin/pytest nlq/tests
```

In a second terminal (while Cube is running):

```bash
.venv/bin/python nlq/scripts/check_cube_vs_sql.py
.venv/bin/python nlq/scripts/smoke_nlq.py
.venv/bin/python nlq/scripts/eval_golden.py --model gemini-3.5-flash --repeats 1
```

Pass `--model <model-name>` to `smoke_nlq.py` or `eval_golden.py` to test another model without editing `nlq/.env`. `eval_golden.py` also accepts `--repeats N` and `--only-dated` (to repeat only questions that name a time period) and compares Cube answers directly against DuckDB reference SQL in `nlq/tests/golden_questions.yml`.

### Deterministic date guard

Before executing a Cube query, `nlq/app/translator.py` parses the question in plain Python for any explicit or relative period (month + year, quarter + year, bare year, or phrases like "last month" / "latest month" resolved against the dataset's `max_month`). If a period is found, the query must include a `timeDimensions.dateRange` covering that exact period; otherwise the translator retries Gemini once with the specific error as feedback and returns `unsupported` rather than an unfiltered number if it still fails. Every query response also displays a code-generated `Period: ... | Filters: ...` summary of what was actually applied.

## 6. Run the Streamlit chat app

```bash
.venv/bin/streamlit run nlq/app/streamlit_app.py
```
