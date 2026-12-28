# NLQ Semantic Layer & Chat App

Local natural-language analytics layer over the dbt marts in this portfolio repo, built with **Cube.dev** (`@cubejs-backend/server` + `@cubejs-backend/duckdb-driver`), **Gemini** (`google-genai`), and **Streamlit**. All data stays local in DuckDB with zero cloud warehouse spend.

See [GLOSSARY.md](GLOSSARY.md) for the exact dataset coverage, cube grains, measure formulas, dimension values, and unsupported metrics.

## Architecture

```mermaid
flowchart LR
    UI["Streamlit UI\n(nlq/app/streamlit_app.py)"]
    TR["Translator + Deterministic Date Guard\n(nlq/app/translator.py + Gemini)"]
    CUBE["Cube.dev Semantic Layer\n(nlq/cube/model/cubes/*.yml)"]
    DB["DuckDB\n(data/nlq/nlq.duckdb)"]

    UI -->|"plain-English question"| TR
    TR -->|"GET /meta (catalog)"| CUBE
    TR -->|"validated JSON query\nPOST /load & /sql"| CUBE
    CUBE -->|"generated SQL"| DB
    DB -->|"rows"| CUBE
    CUBE -->|"results + SQL"| TR
    TR -->|"answer + applied scope\n+ definitions"| UI
```

## Quickstart (from a fresh clone)

1. **Build the dbt marts and export them for NLQ** (from the repo root, after running `bash scripts/download_data.sh`, `dbt seed`, and `dbt build` per the [root README](../README.md)):

   ```bash
   .venv/bin/python nlq/scripts/export_marts.py
   ```

   This writes `data/nlq/nlq.duckdb` and `data/nlq/parquet/`.

2. **Install Python NLQ dependencies**:

   ```bash
   .venv/bin/pip install -r nlq/requirements.txt
   ```

3. **Configure environment files**:
   - Copy `nlq/cube/.env.example` to `nlq/cube/.env` and set `CUBEJS_DB_DUCKDB_DATABASE_PATH` to the absolute path of `data/nlq/nlq.duckdb`.
   - Copy `nlq/.env.example` to `nlq/.env` and add your `GEMINI_API_KEY` (`GEMINI_MODEL` defaults to `gemini-4-hydrogen`; `CUBE_API_URL` defaults to `http://localhost:4000/cubejs-api/v1`).

4. **Install and start Cube.dev**:

   ```bash
   cd nlq/cube
   npm install
   npm run dev
   ```

   Cube Playground is available at `http://localhost:4000`.

5. **Start the Streamlit chat app** (in a second terminal from the repo root):

   ```bash
   .venv/bin/streamlit run nlq/app/streamlit_app.py
   ```

## Verification Layers

Three independent checks verify the semantic layer, guardrails, and LLM translation accuracy:

1. **Offline unit tests (30 tests — no Cube server or Gemini API calls):**

   ```bash
   .venv/bin/pytest nlq/tests
   ```

   Covers period parsing (explicit months, quarters, years, relative dates), the deterministic date guard, catalog validation, single-cube enforcement, conformed-dimension/view exclusion, and code-generated applied-scope formatting.

2. **Cube-vs-SQL parity check (8/8 — requires Cube running, no Gemini calls):**

   ```bash
   .venv/bin/python nlq/scripts/check_cube_vs_sql.py
   ```

   Verifies that Cube `/load` results match direct DuckDB SQL across all 4 cubes and the `trips_and_complaints_by_month` multi-fact view (including weighted `avg_duration_minutes`, recomputed `complaints_per_100k_trips`, and chasm-trap prevention).

3. **Live smoke check and golden evaluation (requires Cube running + `GEMINI_API_KEY`):**

   ```bash
   .venv/bin/python nlq/scripts/smoke_nlq.py
   .venv/bin/python nlq/scripts/eval_golden.py --model gemini-4-hydrogen --repeats 1
   .venv/bin/python nlq/scripts/eval_golden.py --model gemini-4-hydrogen --only-dated --repeats 3
   ```

   `eval_golden.py` runs the 10-question suite in [`tests/golden_questions.yml`](tests/golden_questions.yml) (core queries, rephrasings, unsupported-metric refusals, and out-of-range dates) and compares every Cube answer dynamically against reference SQL on `data/nlq/nlq.duckdb`. Pass `--model <name>` to benchmark any model without editing `nlq/.env`.

## Chasm Trap Check

Joining two fact tables at different grains (`fct_trips_by_month_hour` at 384 rows/month and `fct_complaints_by_borough_month` at 6 rows/month) directly on `month` creates a 2,304-row Cartesian product per month. The conformed `months` dimension and `trips_and_complaints_by_month` Cube view prevent this by aggregating each fact in a separate CTE before joining on `month`.

Run the demo (with Cube running):

```bash
.venv/bin/python nlq/scripts/demo_chasm_trap.py
```

January 2025 comparison:

| Method | Trips | Complaints | Note |
| :--- | ---: | ---: | :--- |
| Naive SQL join on `month` | `143,223,636` | `821,760` | Inflated **6×** (trips) and **384×** (complaints) |
| Correct SQL (aggregate first, then join) | `23,870,606` | `2,140` | Exact monthly totals |
| Cube view (`trips_and_complaints_by_month`) | `23,870,606` | `2,140` | Matches aggregate-first SQL via separate CTEs |

## Evaluation Summary

Measured against [`tests/golden_questions.yml`](tests/golden_questions.yml) with live Cube + DuckDB reference SQL:

| Model | Full Golden Suite | Date-Guard Retries | Avg Latency | Dated Repeats (3×) |
| :--- | :---: | :---: | ---: | :---: |
| `gemini-4-hydrogen` *(default)* | **10/10** | **0** | **3.50s / q** | **24/24** |
| `gemini-3.5-flash` | 10/10 | 2 | 5.22s / q | — |

`gemini-4-hydrogen` is set as the recommended default in [`.env.example`](.env.example) because it achieved 10/10 with zero date-guard retries, ~33% lower latency than `gemini-3.5-flash`, and 24/24 consistency across 3× repeats on dated questions.

## Design Choices & Debugging Order

- **Semantic layer over raw NL-to-SQL:** Gemini never writes SQL. It emits a structured Cube JSON query constrained to live `/meta` members from one cube, so non-additive ratios (`complaints_per_100k_trips`) and weighted averages (`avg_duration_minutes`) are always computed by Cube's governed definitions rather than ad-hoc LLM SQL.
- **Deterministic date guard + code-built applied scope:** In plain Python, [`app/translator.py`](app/translator.py) parses explicit and relative periods from the user's question and verifies that `timeDimensions.dateRange` matches before executing the query (retrying Gemini once with the exact mismatch, or returning `unsupported` rather than an unfiltered total). Every answer also renders a code-built `Period: ... | Filters: ...` line straight from the validated query so the user never relies on LLM prose to know what was filtered.
- **Eval-driven model selection:** Model defaults are chosen from repeatable golden-suite accuracy, retry rate, and latency against DuckDB reference SQL rather than spot checks.
- **Debugging order:** When an answer looks wrong, isolate layers bottom-up: (1) check the exported table in `data/nlq/nlq.duckdb`, (2) run `check_cube_vs_sql.py` to confirm Cube's generated SQL matches DuckDB, (3) run `pytest nlq/tests` to verify period parsing and catalog validation offline, and (4) inspect the expanded Cube JSON and generated SQL in Streamlit or `eval_golden.py`.

## Screenshots

### Dated query with applied scope and expanded Cube query
![Dated query with applied Period/Filters and expanded Cube query](docs/images/query-example.png)

### Unsupported metric refusal listing supported measures
![Unsupported metric refusal listing supported measures](docs/images/unsupported-refusal.png)
