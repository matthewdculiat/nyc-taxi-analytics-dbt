"""Smoke test 5 plain-English questions through nlq/app/translator.py."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys
import warnings

warnings.filterwarnings("ignore", category=FutureWarning)

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from nlq.app.translator import CubeConnectionError, SemanticTranslator  # noqa: E402

SMOKE_CASES: list[tuple[str, str, str]] = [
    ("a", "What were the total trips in March 2025?", "query"),
    (
        "b",
        "Compare Yellow taxi vs app-ride trips entering the congestion zone in January 2025.",
        "query",
    ),
    ("c", "What was the complaint rate per 100k trips in February 2025?", "query"),
    ("d", "What was the average trip duration in January 2025?", "query"),
    ("e", "What was the average fare?", "unsupported"),
]


def _format_row(row: dict) -> str:
    if len(row) == 1:
        return str(next(iter(row.values())))
    return " ".join(f"{k.split('.')[-1]}={v}" for k, v in row.items())


def _format_results(rows: list[dict], measures: list[str]) -> str:
    if not rows:
        return "first=no_rows"
    if len(rows) <= 2:
        return "rows=" + "; ".join(_format_row(r) for r in rows)
    first_row = rows[0]
    if measures and measures[0] in first_row:
        return f"first={first_row[measures[0]]}"
    first_key = next(iter(first_row))
    return f"first={first_key}={first_row[first_key]}"


def main() -> int:
    parser = argparse.ArgumentParser(description="Smoke test NL-to-Cube translator.")
    parser.add_argument(
        "--model",
        default=None,
        help="Override GEMINI_MODEL from nlq/.env for this run.",
    )
    args = parser.parse_args()

    try:
        translator = SemanticTranslator(model=args.model)
    except CubeConnectionError as exc:
        print(f"ERROR: {' '.join(str(exc).splitlines())}", file=sys.stderr)
        return 1

    total_prompt = 0
    total_candidates = 0
    total_thoughts = 0
    total_tokens = 0
    failures = 0

    for label, question, expected_type in SMOKE_CASES:
        try:
            result = translator.ask(question)
        except CubeConnectionError as exc:
            print(f"ERROR: {' '.join(str(exc).splitlines())}", file=sys.stderr)
            return 1

        total_prompt += result.usage.prompt_tokens
        total_candidates += result.usage.candidates_tokens
        total_thoughts += result.usage.thoughts_tokens
        total_tokens += result.usage.total_tokens

        measures = (result.cube_query or {}).get("measures", [])
        measures_str = ",".join(measures) if measures else "-"

        if result.type == "query":
            result_summary = _format_results(result.rows, measures)
            ok = expected_type == "query" and len(result.rows) > 0
        else:
            has_measure_list = bool(result.available_measures_by_cube) and (
                "grouped by cube" in result.explanation.lower()
            )
            result_summary = f"first=measures_listed={sum(len(v) for v in result.available_measures_by_cube.values())}"
            ok = expected_type == "unsupported" and has_measure_list

        if not ok:
            failures += 1

        status = "OK" if ok else "FAIL"
        scope_part = f" | {result.applied_summary}" if result.applied_summary else ""
        print(
            f"[{status}] ({label}) {question} | type={result.type} | "
            f"measures={measures_str}{scope_part} | {result_summary}"
        )

    print(
        f"Total tokens: {total_tokens} "
        f"(prompt={total_prompt}, output={total_candidates}, thinking={total_thoughts}) "
        f"| model={translator.model}"
    )
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
