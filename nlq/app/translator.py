"""Pure NL-to-Cube translation logic (no Streamlit dependency)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
import json
import os
from pathlib import Path
import time
from typing import Any, Literal, Optional

from dotenv import load_dotenv
from google import genai
from google.genai import types
from pydantic import BaseModel, Field
import requests

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_ENV_PATH = REPO_ROOT / "nlq" / ".env"
DEFAULT_CUBE_API_URL = "http://localhost:4000/cubejs-api/v1"

VALID_CUBE_OPERATORS = frozenset(
    {
        "equals",
        "notEquals",
        "contains",
        "notContains",
        "startsWith",
        "notStartsWith",
        "endsWith",
        "notEndsWith",
        "gt",
        "gte",
        "lt",
        "lte",
        "set",
        "notSet",
        "inDateRange",
        "notInDateRange",
        "beforeDate",
        "afterDate",
    }
)

VALID_GRANULARITIES = frozenset(
    {"second", "minute", "hour", "day", "week", "month", "quarter", "year"}
)


class CubeConnectionError(RuntimeError):
    """Raised when the local Cube API cannot be reached."""


class CubeQueryError(RuntimeError):
    """Raised when Cube returns an error for a query."""


@dataclass
class TokenUsage:
    prompt_tokens: int = 0
    candidates_tokens: int = 0
    thoughts_tokens: int = 0
    total_tokens: int = 0


@dataclass
class MemberInfo:
    name: str
    title: str
    description: str
    member_type: str
    kind: str  # "measure" or "dimension"
    cube_name: str
    cube_title: str


@dataclass
class CubeCatalog:
    cubes: list[dict[str, Any]]
    members: dict[str, MemberInfo]
    measures_by_cube: dict[str, list[MemberInfo]]
    min_month: Optional[str] = None
    max_month: Optional[str] = None
    available_months: list[str] = field(default_factory=list)

    def available_measure_titles_by_cube(self) -> dict[str, list[str]]:
        return {
            cube["title"]: [m.title for m in self.measures_by_cube.get(cube["name"], [])]
            for cube in self.cubes
            if self.measures_by_cube.get(cube["name"])
        }

    def format_for_prompt(self) -> str:
        lines: list[str] = []
        if self.min_month and self.max_month:
            months_str = ", ".join(self.available_months) if self.available_months else f"{self.min_month} to {self.max_month}"
            lines.append(
                f"DATA DATE RANGE: min_month={self.min_month}, max_month={self.max_month} "
                f"(available months: {months_str})"
            )
            lines.append("")

        for cube in self.cubes:
            lines.append(f"CUBE: {cube['name']} ({cube['title']})")
            if cube.get("description"):
                lines.append(f"  Description: {cube['description']}")
            lines.append("  Measures:")
            for m in cube["measures"]:
                desc = f" — {m['description']}" if m.get("description") else ""
                lines.append(f"    - {m['name']} [{m['type']}] ({m['title']}){desc}")
            lines.append("  Dimensions:")
            for d in cube["dimensions"]:
                desc = f" — {d['description']}" if d.get("description") else ""
                lines.append(f"    - {d['name']} [{d['type']}] ({d['title']}){desc}")
            lines.append("")

        return "\n".join(lines).strip()


@dataclass
class TranslationResult:
    question: str
    type: str  # "query" or "unsupported"
    rows: list[dict[str, Any]] = field(default_factory=list)
    cube_query: Optional[dict[str, Any]] = None
    explanation: str = ""
    reason: Optional[str] = None
    measure_definitions: list[dict[str, str]] = field(default_factory=list)
    generated_sql: Optional[str] = None
    sql_params: list[Any] = field(default_factory=list)
    usage: TokenUsage = field(default_factory=TokenUsage)
    model: str = ""
    available_measures_by_cube: dict[str, list[str]] = field(default_factory=dict)


# Pydantic schema passed to Gemini response_schema for strict structured JSON output.
class FilterSpec(BaseModel):
    member: str
    operator: str
    values: Optional[list[str]] = None


class TimeDimensionSpec(BaseModel):
    dimension: str
    granularity: Optional[Literal["day", "week", "month", "quarter", "year"]] = None
    dateRange: Optional[list[str]] = None


class OrderSpec(BaseModel):
    member: str
    direction: Literal["asc", "desc"]


class CubeQuerySpec(BaseModel):
    measures: list[str] = Field(default_factory=list)
    dimensions: Optional[list[str]] = None
    timeDimensions: Optional[list[TimeDimensionSpec]] = None
    filters: Optional[list[FilterSpec]] = None
    order: Optional[list[OrderSpec]] = None
    limit: Optional[int] = None


class GeminiResponseSchema(BaseModel):
    type: Literal["query", "unsupported"]
    cube_query: Optional[CubeQuerySpec] = None
    explanation: Optional[str] = None
    reason: Optional[str] = None


def _normalize_cube_base_url(raw_url: str) -> str:
    url = raw_url.strip().rstrip("/")
    for suffix in ("/load", "/meta", "/sql"):
        if url.endswith(suffix):
            url = url[: -len(suffix)]
    return url


def _format_unsupported_message(
    reason: str, measures_by_cube: dict[str, list[str]]
) -> str:
    lines = [
        f"That metric isn't available in this semantic layer ({reason}).",
        "",
        "Here are the metrics I can answer, grouped by cube:",
    ]
    for cube_title, titles in measures_by_cube.items():
        lines.append(f"- **{cube_title}**: {', '.join(titles)}")
    return "\n".join(lines)


class SemanticTranslator:
    """Translates plain-English questions into validated Cube queries via Gemini."""

    def __init__(
        self,
        model: Optional[str] = None,
        cube_api_url: Optional[str] = None,
        env_path: Path = DEFAULT_ENV_PATH,
    ) -> None:
        if env_path.exists():
            load_dotenv(env_path, override=False)

        api_key = os.environ.get("GEMINI_API_KEY", "").strip()
        if not api_key:
            raise RuntimeError(
                "GEMINI_API_KEY is not set. Add it to nlq/.env before running."
            )

        resolved_model = (model or os.environ.get("GEMINI_MODEL", "")).strip()
        if not resolved_model:
            raise RuntimeError(
                "GEMINI_MODEL is not set. Add GEMINI_MODEL=<model> to nlq/.env "
                "or pass --model."
            )

        raw_cube_url = cube_api_url or os.environ.get(
            "CUBE_API_URL", DEFAULT_CUBE_API_URL
        )
        self.cube_base_url = _normalize_cube_base_url(raw_cube_url)
        self.model = resolved_model
        self._client = genai.Client(api_key=api_key)
        self.catalog = self._load_catalog()

    def _cube_get(self, path: str) -> dict[str, Any]:
        url = f"{self.cube_base_url}{path}"
        try:
            resp = requests.get(url, timeout=15)
        except requests.RequestException as exc:
            raise CubeConnectionError(
                f"Could not reach Cube at {self.cube_base_url}. "
                "Start it with: cd nlq/cube && npm run dev"
            ) from exc
        if resp.status_code >= 400:
            raise CubeQueryError(f"Cube HTTP {resp.status_code}: {resp.text[:300]}")
        return resp.json()

    def _cube_post(self, path: str, query: dict[str, Any]) -> dict[str, Any]:
        url = f"{self.cube_base_url}{path}"
        for _ in range(15):
            try:
                resp = requests.post(url, json={"query": query}, timeout=20)
            except requests.RequestException as exc:
                raise CubeConnectionError(
                    f"Could not reach Cube at {self.cube_base_url}. "
                    "Start it with: cd nlq/cube && npm run dev"
                ) from exc
            if resp.status_code >= 400:
                raise CubeQueryError(
                    f"Cube HTTP {resp.status_code}: {resp.text[:300]}"
                )
            body = resp.json()
            if body.get("error") == "Continue wait":
                time.sleep(0.5)
                continue
            if "error" in body:
                raise CubeQueryError(f"Cube API error: {body['error']}")
            return body
        raise CubeQueryError("Cube API timed out waiting for query completion.")

    def _load_catalog(self) -> CubeCatalog:
        meta = self._cube_get("/meta")
        cubes_out: list[dict[str, Any]] = []
        members: dict[str, MemberInfo] = {}
        measures_by_cube: dict[str, list[MemberInfo]] = {}

        for cube in meta.get("cubes", []):
            if cube.get("public") is False:
                continue
            cube_name = cube["name"]
            cube_title = cube.get("title") or cube_name
            cube_desc = (cube.get("description") or "").strip()

            pub_measures: list[dict[str, str]] = []
            measures_by_cube[cube_name] = []
            for m in cube.get("measures", []):
                if m.get("public") is False or m.get("isVisible") is False:
                    continue
                info = MemberInfo(
                    name=m["name"],
                    title=m.get("shortTitle") or m.get("title") or m["name"],
                    description=(m.get("description") or "").strip(),
                    member_type=m.get("type", "number"),
                    kind="measure",
                    cube_name=cube_name,
                    cube_title=cube_title,
                )
                members[info.name] = info
                measures_by_cube[cube_name].append(info)
                pub_measures.append(
                    {
                        "name": info.name,
                        "title": info.title,
                        "description": info.description,
                        "type": info.member_type,
                    }
                )

            pub_dimensions: list[dict[str, str]] = []
            for d in cube.get("dimensions", []):
                if d.get("public") is False or d.get("isVisible") is False:
                    continue
                info = MemberInfo(
                    name=d["name"],
                    title=d.get("shortTitle") or d.get("title") or d["name"],
                    description=(d.get("description") or "").strip(),
                    member_type=d.get("type", "string"),
                    kind="dimension",
                    cube_name=cube_name,
                    cube_title=cube_title,
                )
                members[info.name] = info
                pub_dimensions.append(
                    {
                        "name": info.name,
                        "title": info.title,
                        "description": info.description,
                        "type": info.member_type,
                    }
                )

            cubes_out.append(
                {
                    "name": cube_name,
                    "title": cube_title,
                    "description": cube_desc,
                    "measures": pub_measures,
                    "dimensions": pub_dimensions,
                }
            )

        min_month, max_month, available_months = self._fetch_date_bounds(members)
        return CubeCatalog(
            cubes=cubes_out,
            members=members,
            measures_by_cube=measures_by_cube,
            min_month=min_month,
            max_month=max_month,
            available_months=available_months,
        )

    def _fetch_date_bounds(
        self, members: dict[str, MemberInfo]
    ) -> tuple[Optional[str], Optional[str], list[str]]:
        time_dim = None
        if "monthly_trend.month" in members:
            time_dim = "monthly_trend.month"
        else:
            for m in members.values():
                if m.kind == "dimension" and m.member_type == "time":
                    time_dim = m.name
                    break
        if not time_dim:
            return None, None, []

        body = self._cube_post(
            "/load",
            {
                "timeDimensions": [{"dimension": time_dim, "granularity": "month"}],
                "order": {time_dim: "asc"},
            },
        )
        months = sorted(
            {
                str(row[time_dim])[:7]
                for row in body.get("data", [])
                if row.get(time_dim)
            }
        )
        if not months:
            return None, None, []
        return months[0], months[-1], months

    def _build_system_instruction(self) -> str:
        max_month = self.catalog.max_month or "unknown"
        return (
            "You translate plain-English business questions into Cube.dev JSON queries "
            "using ONLY the semantic layer catalog below. Never write SQL.\n\n"
            "RULES:\n"
            "1. Use ONLY exact member names from the catalog. Do NOT invent measures, "
            "dimensions, or columns (for example, fares, tips, tolls, revenue, distance, "
            "or passenger counts are NOT in the catalog — return type='unsupported').\n"
            "2. All members in a single query MUST come from ONE cube (cubes are not joined).\n"
            "3. Prefer 'monthly_trend' for monthly totals and complaint rates per 100k trips; "
            "prefer 'trips' for hour_of_day, day_type, zone_relation, service breakdowns, "
            "or avg_duration_minutes; prefer 'trips_daily' for daily granularity or "
            "manhattan_outside_trips; prefer 'complaints_by_borough' for borough-level complaints.\n"
            "4. Resolve relative dates ('last month', 'latest month', 'this year', 'last quarter') "
            f"against the data's max_month ({max_month}), NOT today's calendar date. "
            "When a relative date is resolved, explicitly name the month or period used in "
            "the one-sentence explanation.\n"
            "5. Whenever the question mentions ANY month, year, quarter, or date (even when "
            "also filtering by service, zone_relation, or borough), you MUST include a "
            "timeDimensions entry with an explicit 2-element dateRange: ['YYYY-MM-DD', 'YYYY-MM-DD'] "
            "(e.g., ['2025-01-01', '2025-01-31'] for January 2025, ['2025-02-01', '2025-02-28'] "
            "for February 2025, ['2025-03-01', '2025-03-31'] for March 2025). Never omit "
            "timeDimensions when other filters are present, and do not put month filters in "
            "filters[]. Only set granularity when the user asks for a breakdown over time "
            "(e.g. 'by month', 'monthly trend', 'daily').\n"
            "6. Valid Cube filter operators: equals, notEquals, contains, notContains, "
            "startsWith, notStartsWith, endsWith, notEndsWith, gt, gte, lt, lte, set, "
            "notSet, inDateRange, notInDateRange, beforeDate, afterDate.\n"
            "7. If the question asks for any metric or attribute not present in the catalog, "
            "return type='unsupported' with a concise reason. Never substitute an unrelated metric.\n"
            "8. When type='query', provide a concise one-sentence explanation of what the query computes.\n\n"
            "SEMANTIC LAYER CATALOG:\n"
            f"{self.catalog.format_for_prompt()}"
        )

    def _to_cube_query_dict(self, spec: CubeQuerySpec) -> dict[str, Any]:
        query: dict[str, Any] = {"measures": list(spec.measures)}
        if spec.dimensions:
            query["dimensions"] = list(spec.dimensions)
        if spec.timeDimensions:
            tds: list[dict[str, Any]] = []
            for td in spec.timeDimensions:
                item: dict[str, Any] = {"dimension": td.dimension}
                if td.granularity:
                    item["granularity"] = td.granularity
                if td.dateRange:
                    item["dateRange"] = list(td.dateRange)
                tds.append(item)
            query["timeDimensions"] = tds
        if spec.filters:
            filters: list[dict[str, Any]] = []
            for f in spec.filters:
                f_item: dict[str, Any] = {
                    "member": f.member,
                    "operator": f.operator,
                }
                if f.values is not None:
                    f_item["values"] = list(f.values)
                filters.append(f_item)
            query["filters"] = filters
        if spec.order:
            query["order"] = {o.member: o.direction for o in spec.order}
        if spec.limit is not None and spec.limit > 0:
            query["limit"] = int(spec.limit)
        return query

    def validate_query(self, cube_query: dict[str, Any]) -> Optional[str]:
        """Return None if valid, or an error string if invalid."""
        measures = cube_query.get("measures") or []
        if not measures:
            return "Query must select at least one measure."

        referenced_cubes: set[str] = set()

        for m in measures:
            info = self.catalog.members.get(m)
            if not info or info.kind != "measure":
                return f"Unknown measure: {m}"
            referenced_cubes.add(info.cube_name)

        for d in cube_query.get("dimensions") or []:
            info = self.catalog.members.get(d)
            if not info or info.kind != "dimension":
                return f"Unknown dimension: {d}"
            referenced_cubes.add(info.cube_name)

        for td in cube_query.get("timeDimensions") or []:
            if not isinstance(td, dict):
                return "Invalid timeDimensions entry: expected an object."
            dim_name = td.get("dimension", "")
            info = self.catalog.members.get(dim_name)
            if not info or info.kind != "dimension" or info.member_type != "time":
                return f"Unknown or non-time dimension: {dim_name}"
            referenced_cubes.add(info.cube_name)
            gran = td.get("granularity")
            if gran is not None and gran not in VALID_GRANULARITIES:
                return f"Invalid time granularity: {gran}"
            if "dateRange" in td and td["dateRange"] is not None:
                date_range = td["dateRange"]
                if (
                    not isinstance(date_range, list)
                    or len(date_range) != 2
                    or not all(isinstance(d, str) and len(d) == 10 for d in date_range)
                ):
                    return (
                        "Invalid dateRange: expected a 2-element list of YYYY-MM-DD strings."
                    )
                try:
                    start_dt = date.fromisoformat(date_range[0])
                    end_dt = date.fromisoformat(date_range[1])
                except ValueError:
                    return (
                        "Invalid dateRange: expected valid YYYY-MM-DD dates."
                    )
                if start_dt > end_dt:
                    return (
                        f"Invalid dateRange: start date {date_range[0]} is after end date {date_range[1]}."
                    )

        for f in cube_query.get("filters") or []:
            member_name = f.get("member", "")
            info = self.catalog.members.get(member_name)
            if not info:
                return f"Unknown filter member: {member_name}"
            referenced_cubes.add(info.cube_name)
            op = f.get("operator", "")
            if op not in VALID_CUBE_OPERATORS:
                return f"Invalid Cube filter operator: {op}"

        order = cube_query.get("order") or {}
        if isinstance(order, dict):
            for member_name, direction in order.items():
                info = self.catalog.members.get(member_name)
                if not info:
                    return f"Unknown order member: {member_name}"
                referenced_cubes.add(info.cube_name)
                if direction not in ("asc", "desc"):
                    return f"Invalid order direction: {direction}"

        if len(referenced_cubes) > 1:
            return (
                "Query mixes members from unjoined cubes: "
                + ", ".join(sorted(referenced_cubes))
            )

        return None

    def ask(self, question: str) -> TranslationResult:
        measures_by_cube = self.catalog.available_measure_titles_by_cube()
        config = types.GenerateContentConfig(
            system_instruction=self._build_system_instruction(),
            temperature=0.0,
            response_mime_type="application/json",
            response_schema=GeminiResponseSchema,
        )
        response = self._client.models.generate_content(
            model=self.model,
            contents=question,
            config=config,
        )

        usage_meta = getattr(response, "usage_metadata", None)
        usage = TokenUsage(
            prompt_tokens=int(getattr(usage_meta, "prompt_token_count", 0) or 0),
            candidates_tokens=int(
                getattr(usage_meta, "candidates_token_count", 0) or 0
            ),
            thoughts_tokens=int(getattr(usage_meta, "thoughts_token_count", 0) or 0),
            total_tokens=int(getattr(usage_meta, "total_token_count", 0) or 0),
        )

        raw_parts: list[str] = []
        candidates = getattr(response, "candidates", None) or []
        if candidates and getattr(candidates[0], "content", None):
            for part in candidates[0].content.parts or []:
                text_val = getattr(part, "text", None)
                if text_val and not getattr(part, "thought", False):
                    raw_parts.append(text_val)
        raw_text = "".join(raw_parts).strip() if raw_parts else (response.text or "").strip()
        try:
            parsed = GeminiResponseSchema.model_validate_json(raw_text)
        except Exception:
            try:
                parsed = GeminiResponseSchema.model_validate(json.loads(raw_text))
            except Exception as exc:
                reason = f"Could not parse structured response ({exc})"
                return TranslationResult(
                    question=question,
                    type="unsupported",
                    explanation=_format_unsupported_message(reason, measures_by_cube),
                    reason=reason,
                    usage=usage,
                    model=self.model,
                    available_measures_by_cube=measures_by_cube,
                )

        if parsed.type != "query" or parsed.cube_query is None:
            reason = (parsed.reason or "requested metric is not in the semantic layer").strip()
            return TranslationResult(
                question=question,
                type="unsupported",
                explanation=_format_unsupported_message(reason, measures_by_cube),
                reason=reason,
                usage=usage,
                model=self.model,
                available_measures_by_cube=measures_by_cube,
            )

        cube_query = self._to_cube_query_dict(parsed.cube_query)
        validation_error = self.validate_query(cube_query)
        if validation_error is not None:
            return TranslationResult(
                question=question,
                type="unsupported",
                explanation=_format_unsupported_message(
                    validation_error, measures_by_cube
                ),
                reason=validation_error,
                usage=usage,
                model=self.model,
                available_measures_by_cube=measures_by_cube,
            )

        load_body = self._cube_post("/load", cube_query)
        rows = load_body.get("data", [])

        sql_body = self._cube_post("/sql", cube_query)
        sql_block = sql_body.get("sql", {}).get("sql", [])
        generated_sql = sql_block[0] if len(sql_block) >= 1 else None
        sql_params = sql_block[1] if len(sql_block) >= 2 else []

        measure_defs: list[dict[str, str]] = []
        for m_name in cube_query.get("measures", []):
            info = self.catalog.members[m_name]
            measure_defs.append(
                {
                    "name": info.name,
                    "title": info.title,
                    "description": info.description,
                    "cube_title": info.cube_title,
                }
            )

        explanation = (parsed.explanation or "Here are the results from the semantic layer.").strip()
        return TranslationResult(
            question=question,
            type="query",
            rows=rows,
            cube_query=cube_query,
            explanation=explanation,
            measure_definitions=measure_defs,
            generated_sql=generated_sql,
            sql_params=sql_params,
            usage=usage,
            model=self.model,
            available_measures_by_cube=measures_by_cube,
        )
