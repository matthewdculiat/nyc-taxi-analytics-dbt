"""Live evaluation of NL-to-Cube translator against DuckDB reference SQL."""

from __future__ import annotations

import argparse
from contextlib import contextmanager
import math
from pathlib import Path
import shutil
import sys
import tempfile
import time
from typing import Any
import warnings

import duckdb
import yaml

warnings.filterwarnings("ignore", category=FutureWarning)

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from nlq.app.translator import (  # noqa: E402
    CubeConnectionError,
    SemanticTranslator,
    TranslationResult,
)

GOLDEN_PATH = REPO_ROOT / "nlq" / "tests" / "golden_questions.yml"
NLQ_DB_PATH = REPO_ROOT / "data" / "nlq" / "nlq.duckdb"


@contextmanager
def open_duckdb_readonly(db_path: Path):
    """Open nlq.duckdb read-only; if Cube holds a file lock, query a temp snapshot."""
    try:
        con = duckdb.connect(str(db_path), read_only=True)
    except duckdb.IOException as exc:
        if "Conflicting lock" not in str(exc):
            raise
        with tempfile.TemporaryDirectory() as tmpdir:
            snap = Path(tmpdir) / db_path.name
            shutil.copy2(db_path, snap)
            with duckdb.connect(str(snap), read_only=True) as con:
                yield con
        return
    with con:
        yield con


def _compute_expected(
    con: duckdb.DuckDBPyConnection, item: dict[str, Any]
) -> Any:
    comp = item["comparison"]
    rows = con.execute(item["reference_sql"]).fetchall()
    if comp == "scalar_int":
        return int(rows[0][0])
    if comp == "scalar_float":
        return float(rows[0][0])
    if comp == "map_int":
        return {str(k): int(v) for k, v in rows}
    if comp == "unsupported_lists_measures":
        return "unsupported(measures_listed)"
    if comp == "no_data_or_unsupported":
        return "no_data_or_unsupported"
    raise ValueError(f"Unknown comparison mode: {comp}")


def _extract_measure_value(result: TranslationResult) -> Any:
    measures = (result.cube_query or {}).get("measures") or []
    row = result.rows[0]
    if measures and measures[0] in row:
        return row[measures[0]]
    return next(iter(row.values()))


def _extract_map_int(result: TranslationResult) -> dict[str, int] | None:
    measures = (result.cube_query or {}).get("measures") or []
    dims = (result.cube_query or {}).get("dimensions") or []
    if not result.rows or not measures:
        return None
    m_key = measures[0]
    if dims and dims[0] in result.rows[0] and m_key in result.rows[0]:
        d_key = dims[0]
        out: dict[str, int] = {}
        for r in result.rows:
            val = r.get(m_key)
            if val is None:
                return None
            fval = float(val)
            if not fval.is_integer():
                return None
            out[str(r[d_key])] = int(fval)
        return out
    return None


def _compare_result(
    result: TranslationResult, comparison: str, expected: Any
) -> tuple[bool, str, str]:
    """Return (passed, got_str, expected_str)."""
    if comparison == "scalar_int":
        exp_str = f"{expected:,}"
        if result.type != "query" or len(result.rows) != 1:
            return False, f"type={result.type},rows={len(result.rows)}", exp_str
        raw = _extract_measure_value(result)
        if raw is None:
            return False, "None", exp_str
        try:
            fval = float(raw)
        except (TypeError, ValueError):
            return False, str(raw), exp_str
        if not fval.is_integer():
            return False, str(raw), exp_str
        got = int(fval)
        return got == expected, f"{got:,}", exp_str

    if comparison == "scalar_float":
        exp_str = f"{expected:.6f}"
        if result.type != "query" or len(result.rows) != 1:
            return False, f"type={result.type},rows={len(result.rows)}", exp_str
        raw = _extract_measure_value(result)
        if raw is None:
            return False, "None", exp_str
        try:
            got = float(raw)
        except (TypeError, ValueError):
            return False, str(raw), exp_str
        ok = math.isclose(got, expected, rel_tol=1e-6, abs_tol=1e-9)
        return ok, f"{got:.6f}", exp_str

    if comparison == "map_int":
        exp_str = ",".join(f"{k}={v:,}" for k, v in sorted(expected.items()))
        if result.type != "query":
            return False, f"type={result.type}", exp_str
        got_map = _extract_map_int(result)
        if got_map is None:
            return False, f"rows={result.rows}", exp_str
        got_str = ",".join(f"{k}={v:,}" for k, v in sorted(got_map.items()))
        return got_map == expected, got_str, exp_str

    if comparison == "unsupported_lists_measures":
        has_list = bool(result.available_measures_by_cube) and (
            "grouped by cube" in result.explanation.lower()
        )
        ok = result.type == "unsupported" and has_list
        got_str = f"type={result.type}(listed={has_list})"
        return ok, got_str, str(expected)

    if comparison == "no_data_or_unsupported":
        if result.type == "unsupported":
            return True, "type=unsupported", str(expected)
        if result.type == "query":
            if not result.rows:
                return True, "rows=0", str(expected)
            measures = (result.cube_query or {}).get("measures") or []
            all_null = all(
                r.get(m) is None for r in result.rows for m in measures
            )
            if all_null:
                return True, "rows=null", str(expected)
            return False, f"rows={result.rows}", str(expected)
        return False, f"type={result.type}", str(expected)

    raise ValueError(f"Unknown comparison mode: {comparison}")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Evaluate NL-to-Cube translator against golden_questions.yml."
    )
    parser.add_argument(
        "--model",
        default=None,
        help="Gemini model name (defaults to GEMINI_MODEL in nlq/.env).",
    )
    parser.add_argument(
        "--repeats",
        type=int,
        default=1,
        help="Number of times to run each question (default: 1).",
    )
    parser.add_argument(
        "--only-dated",
        action="store_true",
        help="Run only questions that name a time period (has_period: true).",
    )
    args = parser.parse_args()

    if args.repeats < 1:
        print("ERROR: --repeats must be >= 1", file=sys.stderr)
        return 1
    if not NLQ_DB_PATH.exists():
        print(f"ERROR: {NLQ_DB_PATH} not found.", file=sys.stderr)
        return 1

    data = yaml.safe_load(GOLDEN_PATH.read_text(encoding="utf-8"))
    questions: list[dict[str, Any]] = data.get("questions", [])
    if args.only_dated:
        questions = [q for q in questions if q.get("has_period")]

    expected_by_id: dict[str, Any] = {}
    with open_duckdb_readonly(NLQ_DB_PATH) as con:
        for item in questions:
            expected_by_id[item["id"]] = _compute_expected(con, item)

    try:
        translator = SemanticTranslator(model=args.model)
    except CubeConnectionError as exc:
        print(f"ERROR: {' '.join(str(exc).splitlines())}", file=sys.stderr)
        return 1

    total_prompt = 0
    total_output = 0
    total_thinking = 0
    total_tokens = 0
    total_gemini_calls = 0
    total_latency_s = 0.0
    total_runs = 0
    passed_runs = 0
    passed_questions = 0

    for item in questions:
        qid = item["id"]
        q_passes = 0
        last_scope = ""
        last_got = ""
        last_exp = ""

        for _ in range(args.repeats):
            t0 = time.perf_counter()
            result = translator.ask(item["question"])
            elapsed = time.perf_counter() - t0

            total_latency_s += elapsed
            total_runs += 1
            total_gemini_calls += result.gemini_calls
            total_prompt += result.usage.prompt_tokens
            total_output += result.usage.candidates_tokens
            total_thinking += result.usage.thoughts_tokens
            total_tokens += result.usage.total_tokens

            ok, got_str, exp_str = _compare_result(
                result, item["comparison"], expected_by_id[qid]
            )
            if ok:
                q_passes += 1
                passed_runs += 1
            last_scope = result.applied_summary or f"type={result.type}"
            last_got = got_str
            last_exp = exp_str

        all_ok = q_passes == args.repeats
        if all_ok:
            passed_questions += 1
        tag = "PASS" if all_ok else "FAIL"
        rate_part = (
            f" ({q_passes}/{args.repeats}, {100.0 * q_passes / args.repeats:.0f}%)"
            if args.repeats > 1
            else ""
        )
        print(
            f"[{tag}] {qid}{rate_part} | {last_scope} | got={last_got} vs expected={last_exp}"
        )

    avg_latency = total_latency_s / total_runs if total_runs else 0.0
    if args.repeats > 1:
        print(
            f"Score: {passed_questions}/{len(questions)} questions all-pass "
            f"({passed_runs}/{total_runs} runs passed)"
        )
    else:
        print(f"Score: {passed_questions}/{len(questions)}")
    print(
        f"Model: {translator.model} | Gemini calls: {total_gemini_calls} | "
        f"Avg latency: {avg_latency:.2f}s/q"
    )
    print(
        f"Total tokens: {total_tokens} "
        f"(prompt={total_prompt}, output={total_output}, thinking={total_thinking})"
    )
    return 0 if passed_questions == len(questions) else 1


if __name__ == "__main__":
    raise SystemExit(main())
