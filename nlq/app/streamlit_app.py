"""Streamlit chat interface over the Cube.dev semantic layer."""

from __future__ import annotations

from pathlib import Path
import sys
from typing import Any

import pandas as pd
import streamlit as st

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from nlq.app.translator import (  # noqa: E402
    CubeConnectionError,
    CubeQueryError,
    SemanticTranslator,
    TranslationResult,
)

EXAMPLE_QUESTIONS = [
    "What were the total trips in March 2025?",
    "Compare Yellow taxi vs app-ride trips entering the congestion zone in January 2025.",
    "Show the monthly trend of complaints per 100k trips.",
    "What was the average fare in January 2025?",
]


@st.cache_resource(show_spinner="Connecting to Cube semantic layer...")
def get_translator() -> SemanticTranslator:
    return SemanticTranslator()


def _rows_to_dataframe(result: TranslationResult) -> pd.DataFrame:
    df = pd.DataFrame(result.rows)
    if df.empty:
        return df

    measure_names = set((result.cube_query or {}).get("measures", []))
    for col in df.columns:
        if col in measure_names:
            df[col] = pd.to_numeric(df[col], errors="coerce")
    return df


def _render_result(result: TranslationResult) -> None:
    st.markdown(result.explanation)

    if result.type != "query":
        return

    if result.applied_summary:
        st.caption(result.applied_summary)

    df = _rows_to_dataframe(result)
    if df.empty:
        st.info("The query returned no rows.")
    else:
        st.dataframe(df, use_container_width=True, hide_index=True)

        time_dims = [
            td["dimension"]
            for td in (result.cube_query or {}).get("timeDimensions", [])
            if td.get("granularity") and td["dimension"] in df.columns
        ]
        measure_cols = [
            m for m in (result.cube_query or {}).get("measures", []) if m in df.columns
        ]
        if time_dims and measure_cols and len(df) > 1:
            time_col = time_dims[0]
            chart_df = df.copy()
            chart_df[time_col] = pd.to_datetime(chart_df[time_col], errors="coerce")
            dim_cols = [
                d
                for d in (result.cube_query or {}).get("dimensions", [])
                if d in chart_df.columns
            ]
            if len(dim_cols) == 1 and len(measure_cols) == 1:
                pivoted = chart_df.pivot_table(
                    index=time_col,
                    columns=dim_cols[0],
                    values=measure_cols[0],
                    aggfunc="sum",
                )
                st.line_chart(pivoted)
            else:
                st.line_chart(chart_df.set_index(time_col)[measure_cols])

    with st.expander("Metric definitions used"):
        if result.measure_definitions:
            for item in result.measure_definitions:
                st.markdown(
                    f"- **{item['title']}** (`{item['name']}` — *{item['cube_title']}*): "
                    f"{item['description'] or 'No description provided.'}"
                )
        else:
            st.write("No measures selected.")

    with st.expander("Cube query Gemini picked"):
        st.json(result.cube_query or {})

    with st.expander("SQL Cube generated"):
        if result.generated_sql:
            st.code(result.generated_sql, language="sql")
            if result.sql_params:
                st.caption(f"Parameters: {result.sql_params}")
        else:
            st.write("No SQL returned.")


def main() -> None:
    st.set_page_config(page_title="NYC Taxi NLQ (Cube + Gemini)", layout="wide")
    st.title("NYC Taxi & 311 Semantic Chat")
    st.caption(
        "Ask a plain-English question. Gemini translates it to a Cube.dev query "
        "(never raw SQL), and Cube runs it against DuckDB."
    )

    try:
        translator = get_translator()
    except CubeConnectionError as exc:
        st.error(
            f"Cube semantic layer is not reachable.\n\n{exc}\n\n"
            "Start Cube in another terminal (`cd nlq/cube && npm run dev`) and reload this page."
        )
        st.stop()
    except Exception as exc:
        st.error(f"Startup error: {exc}")
        st.stop()

    with st.sidebar:
        st.subheader("Example questions")
        st.caption("Click any question to run it (the last one is unsupported on purpose).")
        clicked_question: str | None = None
        for idx, example in enumerate(EXAMPLE_QUESTIONS):
            if st.button(example, key=f"example_{idx}", use_container_width=True):
                clicked_question = example

        st.divider()
        if translator.catalog.min_month and translator.catalog.max_month:
            st.caption(
                f"Data range: {translator.catalog.min_month} to {translator.catalog.max_month}"
            )
        st.caption(f"Model: `{translator.model}`")

    if "messages" not in st.session_state:
        st.session_state.messages = []

    for msg in st.session_state.messages:
        with st.chat_message(msg["role"]):
            if msg["role"] == "user":
                st.markdown(msg["content"])
            elif isinstance(msg["content"], TranslationResult):
                _render_result(msg["content"])
            else:
                st.error(msg["content"])

    user_input = st.chat_input("Ask about NYC taxi trips, congestion zone, or 311 complaints...")
    prompt = clicked_question or user_input

    if prompt:
        st.session_state.messages.append({"role": "user", "content": prompt})
        with st.chat_message("user"):
            st.markdown(prompt)

        with st.chat_message("assistant"):
            with st.spinner("Translating question and querying Cube..."):
                try:
                    result = translator.ask(prompt)
                except CubeConnectionError as exc:
                    err = (
                        f"Cube stopped responding: {exc}\n\n"
                        "Start Cube (`cd nlq/cube && npm run dev`) and try again."
                    )
                    st.error(err)
                    st.session_state.messages.append({"role": "assistant", "content": err})
                except CubeQueryError as exc:
                    err = f"Cube query error: {exc}"
                    st.error(err)
                    st.session_state.messages.append({"role": "assistant", "content": err})
                except Exception as exc:
                    err = f"Unexpected error: {exc}"
                    st.error(err)
                    st.session_state.messages.append({"role": "assistant", "content": err})
                else:
                    _render_result(result)
                    st.session_state.messages.append({"role": "assistant", "content": result})


if __name__ == "__main__":
    main()
