"""Pure NL-to-Cube translation logic (no Streamlit dependency)."""

from __future__ import annotations

import calendar
from dataclasses import dataclass, field
from datetime import date
import json
import os
from pathlib import Path
import re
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

# Keep NLQ chat scoped to the original 4 standalone cubes (exclude conformed dim & views).
NLQ_EXCLUDED_CUBES = frozenset({"months", "trips_and_complaints_by_month"})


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


@dataclass(frozen=True)
class ParsedPeriod:
    start: str  # YYYY-MM-DD
    end: str  # YYYY-MM-DD
    label: str  # Human-readable period label, e.g. "January 2025"


@dataclass
class TranslationResult:
    question: str
    type: str  # "query" or "unsupported"
    rows: list[dict[str, Any]] = field(default_factory=list)
    cube_query: Optional[dict[str, Any]] = None
    explanation: str = ""
    applied_summary: str = ""
    reason: Optional[str] = None
    measure_definitions: list[dict[str, str]] = field(default_factory=list)
    generated_sql: Optional[str] = None
    sql_params: list[Any] = field(default_factory=list)
    usage: TokenUsage = field(default_factory=TokenUsage)
    model: str = ""
    gemini_calls: int = 0
    available_measures_by_cube: dict[str, list[str]] = field(default_factory=dict)


# Pydantic schema passed to Gemini response_schema for strict structured JSON output.
class FilterSpec(BaseModel):
    member: str = Field(description="Exact cube.dimension or cube.measure name.")
    operator: str = Field(description="Valid Cube filter operator (e.g. equals, notEquals, gt, lt).")
    values: Optional[list[str]] = Field(
        default=None, description="String filter values matching the dimension's domain."
    )


class TimeDimensionSpec(BaseModel):
    dimension: str = Field(description="Exact cube.time_dimension name from the catalog.")
    granularity: Optional[Literal["day", "week", "month", "quarter", "year"]] = Field(
        default=None,
        description="Set ONLY when grouping over time (e.g. by month or daily); otherwise null.",
    )
    dateRange: Optional[list[str]] = Field(
        default=None,
        description="2-element [start_date, end_date] list in YYYY-MM-DD format covering the requested period.",
    )


class OrderSpec(BaseModel):
    member: str
    direction: Literal["asc", "desc"]


class CubeQuerySpec(BaseModel):
    measures: list[str] = Field(
        default_factory=list,
        description="Exact cube.measure names to compute.",
    )
    dimensions: Optional[list[str]] = Field(
        default=None,
        description="Exact cube.dimension names to group by.",
    )
    timeDimensions: list[TimeDimensionSpec] = Field(
        default_factory=list,
        description=(
            "REQUIRED whenever the question mentions any month, year, quarter, date, or "
            "relative time period, even if filters are also used. Include dimension and "
            "2-element dateRange ['YYYY-MM-DD', 'YYYY-MM-DD']. Leave empty only when no "
            "time period or time breakdown is requested."
        ),
    )
    filters: Optional[list[FilterSpec]] = Field(
        default=None,
        description="Non-date dimension filters (never put date/month filters here).",
    )
    order: Optional[list[OrderSpec]] = None
    limit: Optional[int] = None


class GeminiResponseSchema(BaseModel):
    type: Literal["query", "unsupported"]
    cube_query: Optional[CubeQuerySpec] = None
    explanation: Optional[str] = None
    reason: Optional[str] = None


_MONTH_LOOKUP: dict[str, int] = {
    "january": 1,
    "jan": 1,
    "february": 2,
    "feb": 2,
    "march": 3,
    "mar": 3,
    "april": 4,
    "apr": 4,
    "may": 5,
    "june": 6,
    "jun": 6,
    "july": 7,
    "jul": 7,
    "august": 8,
    "aug": 8,
    "september": 9,
    "sept": 9,
    "sep": 9,
    "october": 10,
    "oct": 10,
    "november": 11,
    "nov": 11,
    "december": 12,
    "dec": 12,
}

_MONTH_NAMES_RE = (
    r"january|jan\.?|february|feb\.?|march|mar\.?|april|apr\.?|may|"
    r"june|jun\.?|july|jul\.?|august|aug\.?|september|sept\.?|sep\.?|"
    r"october|oct\.?|november|nov\.?|december|dec\.?"
)

_MONTH_YEAR_RE = re.compile(
    rf"\b(?P<month>{_MONTH_NAMES_RE})\s*,?\s+(?P<year>(?:19|20)\d{{2}})\b",
    re.IGNORECASE,
)
_ISO_MONTH_RE = re.compile(
    r"(?<!\d)(?P<year>(?:19|20)\d{2})-(?P<month>0[1-9]|1[0-2])(?!-\d{2}|\d)"
)
_QUARTER_YEAR_RE = re.compile(
    r"\bq(?P<q>[1-4])\s*(?P<year>(?:19|20)\d{2})\b",
    re.IGNORECASE,
)
_BARE_YEAR_RE = re.compile(r"\b(?P<year>(?:19|20)\d{2})\b")

_RANGE_CONNECTOR_RE = re.compile(
    r"^\s*(?:to|through|thru|until|-|–|—|and)\s*$",
    re.IGNORECASE,
)

_OPERATOR_LABELS: dict[str, str] = {
    "equals": "=",
    "notEquals": "!=",
    "gt": ">",
    "gte": ">=",
    "lt": "<",
    "lte": "<=",
    "contains": "contains",
    "notContains": "not contains",
    "startsWith": "starts with",
    "notStartsWith": "not starts with",
    "endsWith": "ends with",
    "notEndsWith": "not ends with",
    "set": "is set",
    "notSet": "is not set",
}


def _month_bounds(year: int, month: int) -> tuple[str, str]:
    last_day = calendar.monthrange(year, month)[1]
    return f"{year:04d}-{month:02d}-01", f"{year:04d}-{month:02d}-{last_day:02d}"


def _quarter_bounds(year: int, quarter: int) -> tuple[str, str]:
    start_month = (quarter - 1) * 3 + 1
    end_month = start_month + 2
    start_str, _ = _month_bounds(year, start_month)
    _, end_str = _month_bounds(year, end_month)
    return start_str, end_str


def _parse_max_month(max_month: Optional[str]) -> Optional[tuple[int, int]]:
    if not max_month:
        return None
    m = re.match(r"^((?:19|20)\d{2})-(0[1-9]|1[0-2])", max_month.strip())
    if not m:
        return None
    return int(m.group(1)), int(m.group(2))


def extract_expected_period(
    question: str, max_month: Optional[str] = None
) -> Optional[ParsedPeriod]:
    """Parse an explicit or relative period from a question in plain Python.

    Relative phrases are resolved against ``max_month`` treated as today:
    - "latest month" / "most recent month" / "this month" / "current month" -> max_month
    - "last month" / "previous month" / "prior month" -> calendar month before max_month
    - "this year" / "current year" -> year of max_month
    - "last year" / "previous year" / "prior year" -> year before max_month
    - "this quarter" / "current quarter" / "latest quarter" -> quarter of max_month
    - "last quarter" / "previous quarter" / "prior quarter" -> quarter before max_month

    Returns None when the question does not name a single unambiguous period.
    """
    text = question.strip()
    if not text:
        return None

    # 1. Explicit month + year (e.g. "January 2025", "Jan 2025", "2025-01")
    month_matches: list[tuple[int, int, int, int]] = []
    for m in _MONTH_YEAR_RE.finditer(text):
        mon_key = m.group("month").lower().rstrip(".")
        month_num = _MONTH_LOOKUP[mon_key]
        year_num = int(m.group("year"))
        month_matches.append((m.start(), m.end(), year_num, month_num))

    for m in _ISO_MONTH_RE.finditer(text):
        year_num = int(m.group("year"))
        month_num = int(m.group("month"))
        month_matches.append((m.start(), m.end(), year_num, month_num))

    month_matches.sort(key=lambda item: item[0])
    if len(month_matches) == 1:
        _, _, y, mo = month_matches[0]
        start, end = _month_bounds(y, mo)
        return ParsedPeriod(
            start=start,
            end=end,
            label=f"{calendar.month_name[mo]} {y}",
        )
    if len(month_matches) == 2:
        (_, end1, y1, mo1), (start2, _, y2, mo2) = month_matches
        between = text[end1:start2]
        if _RANGE_CONNECTOR_RE.match(between) and (y1, mo1) <= (y2, mo2):
            start, _ = _month_bounds(y1, mo1)
            _, end = _month_bounds(y2, mo2)
            return ParsedPeriod(
                start=start,
                end=end,
                label=f"{calendar.month_name[mo1]} {y1} to {calendar.month_name[mo2]} {y2}",
            )
        # Multiple disjoint months (e.g. "Jan 2024 vs Jan 2025"): don't force one range.
        return None
    if len(month_matches) > 2:
        return None

    # 2. Explicit quarter + year (e.g. "Q1 2025")
    quarter_matches = list(_QUARTER_YEAR_RE.finditer(text))
    if len(quarter_matches) == 1:
        q = int(quarter_matches[0].group("q"))
        y = int(quarter_matches[0].group("year"))
        start, end = _quarter_bounds(y, q)
        return ParsedPeriod(start=start, end=end, label=f"Q{q} {y}")
    if len(quarter_matches) > 1:
        return None

    # 3. Relative phrases resolved against max_month as today
    ref = _parse_max_month(max_month)
    lower = text.lower()
    if ref is not None:
        ref_year, ref_month = ref
        if re.search(
            r"\b(?:last|previous|prior)\s+month\b", lower
        ):
            y, mo = (ref_year - 1, 12) if ref_month == 1 else (ref_year, ref_month - 1)
            start, end = _month_bounds(y, mo)
            return ParsedPeriod(
                start=start, end=end, label=f"{calendar.month_name[mo]} {y}"
            )
        if re.search(
            r"\b(?:latest|most\s+recent|this|current)\s+month\b", lower
        ):
            start, end = _month_bounds(ref_year, ref_month)
            return ParsedPeriod(
                start=start,
                end=end,
                label=f"{calendar.month_name[ref_month]} {ref_year}",
            )
        if re.search(r"\b(?:last|previous|prior)\s+quarter\b", lower):
            cur_q = (ref_month - 1) // 3 + 1
            y, q = (ref_year - 1, 4) if cur_q == 1 else (ref_year, cur_q - 1)
            start, end = _quarter_bounds(y, q)
            return ParsedPeriod(start=start, end=end, label=f"Q{q} {y}")
        if re.search(
            r"\b(?:latest|most\s+recent|this|current)\s+quarter\b", lower
        ):
            cur_q = (ref_month - 1) // 3 + 1
            start, end = _quarter_bounds(ref_year, cur_q)
            return ParsedPeriod(start=start, end=end, label=f"Q{cur_q} {ref_year}")
        if re.search(r"\b(?:last|previous|prior)\s+year\b", lower):
            y = ref_year - 1
            return ParsedPeriod(start=f"{y}-01-01", end=f"{y}-12-31", label=str(y))
        if re.search(r"\b(?:this|current)\s+year\b", lower):
            return ParsedPeriod(
                start=f"{ref_year}-01-01",
                end=f"{ref_year}-12-31",
                label=str(ref_year),
            )

    # 4. Bare year (e.g. "in 2024", "total trips for 2025")
    years = sorted({int(m.group("year")) for m in _BARE_YEAR_RE.finditer(text)})
    if len(years) == 1:
        y = years[0]
        return ParsedPeriod(start=f"{y}-01-01", end=f"{y}-12-31", label=str(y))

    return None


def validate_date_guard(
    cube_query: dict[str, Any], expected: Optional[ParsedPeriod]
) -> Optional[str]:
    """Ensure cube_query has a timeDimensions dateRange matching expected period."""
    if expected is None:
        return None
    for td in cube_query.get("timeDimensions") or []:
        if not isinstance(td, dict):
            continue
        dr = td.get("dateRange")
        if (
            isinstance(dr, list)
            and len(dr) == 2
            and dr[0] == expected.start
            and dr[1] == expected.end
        ):
            return None
    return (
        f"Missing or mismatched timeDimensions.dateRange for {expected.label}: "
        f"expected ['{expected.start}', '{expected.end}']."
    )


def format_applied_scope(cube_query: Optional[dict[str, Any]]) -> str:
    """Build a plain-words summary of the applied period and filters from validated query."""
    if not cube_query:
        return "Period: none | Filters: none"

    periods: list[str] = []
    for td in cube_query.get("timeDimensions") or []:
        if not isinstance(td, dict):
            continue
        dr = td.get("dateRange")
        if isinstance(dr, list) and len(dr) == 2:
            periods.append(f"{dr[0]} to {dr[1]}")
    period_str = ", ".join(periods) if periods else "all available months"

    filter_parts: list[str] = []
    for f in cube_query.get("filters") or []:
        if not isinstance(f, dict):
            continue
        member = str(f.get("member", "")).split(".")[-1]
        op = str(f.get("operator", ""))
        op_label = _OPERATOR_LABELS.get(op, op)
        values = f.get("values")
        if values is None or len(values) == 0:
            filter_parts.append(f"{member} {op_label}")
        else:
            val_str = ", ".join(str(v) for v in values)
            filter_parts.append(f"{member} {op_label} {val_str}")
    filters_str = ", ".join(filter_parts) if filter_parts else "none"

    return f"Period: {period_str} | Filters: {filters_str}"


def validate_query_against_catalog(
    cube_query: dict[str, Any], catalog: CubeCatalog
) -> Optional[str]:
    """Return None if valid against catalog, or an error string if invalid."""
    measures = cube_query.get("measures") or []
    if not measures:
        return "Query must select at least one measure."

    referenced_cubes: set[str] = set()

    for m in measures:
        info = catalog.members.get(m)
        if not info or info.kind != "measure":
            return f"Unknown measure: {m}"
        referenced_cubes.add(info.cube_name)

    for d in cube_query.get("dimensions") or []:
        info = catalog.members.get(d)
        if not info or info.kind != "dimension":
            return f"Unknown dimension: {d}"
        referenced_cubes.add(info.cube_name)

    for td in cube_query.get("timeDimensions") or []:
        if not isinstance(td, dict):
            return "Invalid timeDimensions entry: expected an object."
        dim_name = td.get("dimension", "")
        info = catalog.members.get(dim_name)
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
                return "Invalid dateRange: expected valid YYYY-MM-DD dates."
            if start_dt > end_dt:
                return (
                    f"Invalid dateRange: start date {date_range[0]} is after end date {date_range[1]}."
                )

    for f in cube_query.get("filters") or []:
        member_name = f.get("member", "")
        info = catalog.members.get(member_name)
        if not info:
            return f"Unknown filter member: {member_name}"
        referenced_cubes.add(info.cube_name)
        op = f.get("operator", "")
        if op not in VALID_CUBE_OPERATORS:
            return f"Invalid Cube filter operator: {op}"

    order = cube_query.get("order") or {}
    if isinstance(order, dict):
        for member_name, direction in order.items():
            info = catalog.members.get(member_name)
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
            if cube.get("type") == "view" or cube["name"] in NLQ_EXCLUDED_CUBES:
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
        ref = _parse_max_month(self.catalog.max_month)
        if ref is not None:
            ref_y, ref_m = ref
            prev_y, prev_m = (ref_y - 1, 12) if ref_m == 1 else (ref_y, ref_m - 1)
            rel_hint = (
                f"Treat max_month ({max_month}) as today: "
                f"'latest month'/'this month' = {ref_y:04d}-{ref_m:02d}, "
                f"'last month'/'previous month' = {prev_y:04d}-{prev_m:02d}, "
                f"'this year' = {ref_y}, 'last year' = {ref_y - 1}."
            )
        else:
            rel_hint = f"Resolve relative dates against max_month ({max_month})."

        return (
            "You translate plain-English business questions into Cube.dev JSON queries "
            "using ONLY the semantic layer catalog below. Never write SQL.\n\n"
            "RULES:\n"
            "1. Use ONLY exact member names from the catalog. Do NOT invent measures, "
            "dimensions, or columns (if a requested metric is not in the catalog, "
            "return type='unsupported').\n"
            "2. All members in a single query MUST come from ONE cube (cubes are not joined).\n"
            "3. Cube selection: use 'monthly_trend' for monthly totals and complaint rates "
            "per 100k trips; use 'trips' for hour_of_day, day_type, zone_relation, "
            "service breakdowns, or avg_duration_minutes; use 'trips_daily' for daily "
            "granularity or manhattan_outside_trips; use 'complaints_by_borough' for "
            "borough-level complaints.\n"
            "4. Service terminology: yellow taxi/cab maps to service='yellow'; "
            "app rides/Uber/Lyft/rideshare/FHVHV maps to service='fhvhv'.\n"
            f"5. {rel_hint} When a relative date is resolved, name the resolved period "
            "in the one-sentence explanation.\n"
            "6. CRITICAL — TIME FILTERING: Whenever the question mentions ANY month, "
            "year, quarter, date, or relative period (even when filters or dimensions "
            "are also present), you MUST populate timeDimensions with the cube's time "
            "dimension and an explicit 2-element dateRange: ['YYYY-MM-DD', 'YYYY-MM-DD'] "
            "spanning the exact start and end calendar dates of that period. Never omit "
            "timeDimensions when filters are present, and never put date/month conditions "
            "in filters[]. Set granularity ONLY when the user asks for a breakdown over "
            "time (e.g. 'by month', 'monthly trend', 'daily').\n"
            "7. If a question asks for a period outside the DATA DATE RANGE, do NOT "
            "substitute another period; either return type='unsupported' explaining that "
            "the requested period is outside the available data, or query the exact "
            "requested dateRange.\n"
            "8. Valid Cube filter operators: equals, notEquals, contains, notContains, "
            "startsWith, notStartsWith, endsWith, notEndsWith, gt, gte, lt, lte, set, "
            "notSet, inDateRange, notInDateRange, beforeDate, afterDate.\n"
            "9. If the question asks for any metric or attribute not present in the catalog, "
            "return type='unsupported' with a concise reason. Never substitute an unrelated metric.\n"
            "10. When type='query', provide a concise one-sentence explanation of what the query computes.\n\n"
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
        return validate_query_against_catalog(cube_query, self.catalog)

    def _call_gemini(
        self, prompt_contents: str, config: types.GenerateContentConfig
    ) -> tuple[Optional[GeminiResponseSchema], TokenUsage, Optional[str]]:
        response = self._client.models.generate_content(
            model=self.model,
            contents=prompt_contents,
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
        raw_text = (
            "".join(raw_parts).strip()
            if raw_parts
            else (response.text or "").strip()
        )
        try:
            parsed = GeminiResponseSchema.model_validate_json(raw_text)
        except Exception:
            try:
                parsed = GeminiResponseSchema.model_validate(json.loads(raw_text))
            except Exception as exc:
                return None, usage, f"Could not parse structured response ({exc})"
        return parsed, usage, None

    @staticmethod
    def _merge_usage(a: TokenUsage, b: TokenUsage) -> TokenUsage:
        return TokenUsage(
            prompt_tokens=a.prompt_tokens + b.prompt_tokens,
            candidates_tokens=a.candidates_tokens + b.candidates_tokens,
            thoughts_tokens=a.thoughts_tokens + b.thoughts_tokens,
            total_tokens=a.total_tokens + b.total_tokens,
        )

    def ask(self, question: str) -> TranslationResult:
        measures_by_cube = self.catalog.available_measure_titles_by_cube()
        expected_period = extract_expected_period(question, self.catalog.max_month)
        config = types.GenerateContentConfig(
            system_instruction=self._build_system_instruction(),
            temperature=0.0,
            response_mime_type="application/json",
            response_schema=GeminiResponseSchema,
        )

        parsed, usage, parse_error = self._call_gemini(question, config)
        gemini_calls = 1

        if parse_error is not None or parsed is None:
            reason = parse_error or "Could not parse structured response."
            return TranslationResult(
                question=question,
                type="unsupported",
                explanation=_format_unsupported_message(reason, measures_by_cube),
                reason=reason,
                usage=usage,
                model=self.model,
                gemini_calls=gemini_calls,
                available_measures_by_cube=measures_by_cube,
            )

        if parsed.type != "query" or parsed.cube_query is None:
            reason = (
                parsed.reason or "requested metric is not in the semantic layer"
            ).strip()
            return TranslationResult(
                question=question,
                type="unsupported",
                explanation=_format_unsupported_message(reason, measures_by_cube),
                reason=reason,
                usage=usage,
                model=self.model,
                gemini_calls=gemini_calls,
                available_measures_by_cube=measures_by_cube,
            )

        cube_query = self._to_cube_query_dict(parsed.cube_query)
        date_error = validate_date_guard(cube_query, expected_period)

        # If the question named a period and Gemini missed or mismatched dateRange,
        # retry ONCE with the specific error as feedback.
        if date_error is not None and expected_period is not None:
            retry_prompt = (
                f"Original question: {question}\n\n"
                f"Your previous cube_query was rejected because of a date-filter error:\n"
                f"{date_error}\n"
                f"Previous cube_query: {json.dumps(cube_query)}\n\n"
                f"Fix the query so that timeDimensions includes the cube's time dimension "
                f"with dateRange: ['{expected_period.start}', '{expected_period.end}']. "
                f"Keep all other valid measures, dimensions, and filters."
            )
            retry_parsed, retry_usage, retry_parse_error = self._call_gemini(
                retry_prompt, config
            )
            usage = self._merge_usage(usage, retry_usage)
            gemini_calls += 1

            if (
                retry_parse_error is not None
                or retry_parsed is None
                or retry_parsed.type != "query"
                or retry_parsed.cube_query is None
            ):
                msg = f"I couldn't apply the date filter for {expected_period.label}."
                return TranslationResult(
                    question=question,
                    type="unsupported",
                    explanation=msg,
                    reason=date_error,
                    usage=usage,
                    model=self.model,
                    gemini_calls=gemini_calls,
                    available_measures_by_cube=measures_by_cube,
                )

            parsed = retry_parsed
            cube_query = self._to_cube_query_dict(parsed.cube_query)
            date_error = validate_date_guard(cube_query, expected_period)
            if date_error is not None:
                msg = f"I couldn't apply the date filter for {expected_period.label}."
                return TranslationResult(
                    question=question,
                    type="unsupported",
                    explanation=msg,
                    reason=date_error,
                    usage=usage,
                    model=self.model,
                    gemini_calls=gemini_calls,
                    available_measures_by_cube=measures_by_cube,
                )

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
                gemini_calls=gemini_calls,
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

        explanation = (
            parsed.explanation or "Here are the results from the semantic layer."
        ).strip()
        applied_summary = format_applied_scope(cube_query)
        return TranslationResult(
            question=question,
            type="query",
            rows=rows,
            cube_query=cube_query,
            explanation=explanation,
            applied_summary=applied_summary,
            measure_definitions=measure_defs,
            generated_sql=generated_sql,
            sql_params=sql_params,
            usage=usage,
            model=self.model,
            gemini_calls=gemini_calls,
            available_measures_by_cube=measures_by_cube,
        )
