from __future__ import annotations

import asyncio
import time
from datetime import date, datetime, timedelta, timezone
from html import escape
from typing import Any

from fasthtml.common import A, Details, Div, Form, H1, H2, H3, Input, Label, Link, Main, NotStr, P, Script, Span, Strong, Summary, Table, Tbody, Td, Th, Thead, Tr
from faststrap import Badge, Button
from starlette.requests import Request

from ..backend import format_scope_display_id
from ..components.chartjs import _chart_host
from ..communication.dashboard_service import DashboardService
from ..communication.active_scope import active_scope_context, scope_link
from ..communication.church_data_service import ChurchDataService
from ..communication.organization_service import OrganizationService
from app.core import dashboard_perf
from app.services.analytics.program_config import ATTENTION_DECLINE_PCT, ATTENTION_MIN_COMPARABLE_LOCATIONS, reporting_today
from ..backend.config import get_backend_config
from ..auth_context import build_context


def _integer(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _period_delta(current: int | float, previous: int | float, *, previous_records: int, noun: str) -> str:
    """Describe comparable-period movement without inventing a rate from zero."""
    current_value, previous_value = float(current or 0), float(previous or 0)
    if previous_records <= 0:
        return "No prior-period records to compare" if current_value <= 0 else f"New this period · {noun}"
    if previous_value == 0:
        return f"Up from 0 · {noun}" if current_value > 0 else "No change · previous period was 0"
    change = round(100 * (current_value - previous_value) / abs(previous_value))
    if change == 0:
        return f"No change vs previous {noun}"
    direction = "Up" if change > 0 else "Down"
    return f"{direction} {abs(change)}% vs previous {noun}"


def _pooled_decline(previous: dict[str, Any], current: dict[str, Any]) -> tuple[int, float | None]:
    """Compare pooled totals only for locations counted in both weeks."""
    previous_by_location = previous.get("location_totals") or {}
    current_by_location = current.get("location_totals") or {}
    common = set(previous_by_location) & set(current_by_location)
    previous_total = sum(_integer(previous_by_location[key]) for key in common)
    current_total = sum(_integer(current_by_location[key]) for key in common)
    if len(common) < ATTENTION_MIN_COMPARABLE_LOCATIONS or previous_total <= 0:
        return len(common), None
    return len(common), 100 * (previous_total - current_total) / previous_total


def _lagos_sunday(today: date | None = None, *, now: datetime | None = None) -> date:
    today = today or reporting_today(now)
    return today - timedelta(days=(today.weekday() + 1) % 7)


_DASHBOARD_PROGRAM_WEEKDAYS = {
    "sunday_worship_service": 6,
    "monday_bible_study": 0,
    "thursday_revival_hour": 3,
}
_DASHBOARD_PROGRAM_LABELS = {
    "sunday_worship_service": "Sunday Worship",
    "monday_bible_study": "Monday Bible Study",
    "thursday_revival_hour": "Thursday Revival Hour",
}


def _collection_card_values(payload: dict[str, Any]) -> tuple[str, str]:
    if payload.get("error") or payload.get("unavailable"):
        return "Unavailable", str(payload.get("message") or "Collection data could not be loaded.")
    approved_records = _integer(payload.get("approved_records"))
    pending_records = _integer(payload.get("pending_records"))
    if not approved_records:
        value = "No approved collection"
    else:
        value = f"₦{float(payload.get('approved_total') or 0):,.2f}"
    note = f"Approved tithes and offerings for this occurrence · {approved_records} records."
    if pending_records:
        note += f" Pending: ₦{float(payload.get('pending_total') or 0):,.2f} across {pending_records} records; excluded from the approved amount."
    elif not approved_records:
        note += " No approved collection was recorded."
    return value, note


def _latest_standing_program_date(program: str, today: date) -> date:
    weekday = _DASHBOARD_PROGRAM_WEEKDAYS[program]
    return today - timedelta(days=(today.weekday() - weekday) % 7)


def _most_recent_standing_program(today: date) -> tuple[str, date]:
    """Choose the most recent scheduled program date on or before today.

    The schedule has no service-time field, so programs are considered held on
    their reporting date. Explicit program links take precedence.
    """
    candidates = [
        (program, _latest_standing_program_date(program, today))
        for program in _DASHBOARD_PROGRAM_WEEKDAYS
    ]
    return max(candidates, key=lambda item: item[1])


def _scope_level(path: str, fallback: str) -> str:
    depth = max(0, len([part for part in path.split(".") if part]) - 1)
    return {2: "State", 3: "Region", 4: "Group", 5: "Location"}.get(depth, fallback)


def _number(value: Any) -> str:
    return f"{_integer(value):,}"


def _age_label(age_hours: Any) -> str:
    age = _integer(age_hours)
    return f"{age} hours"


_DECISION_ROUTES = {
    "worker": "/people/workers?status=pending_verification",
    "count": "/church-data/count-review",
    "offering": "/church-data/finance",
    "transfer": "/workflows",
    "status": "/workflows",
    "removal": "/workflows",
    "user": "/people/users",
}


def _decision_href(ctx: Any, label: str) -> str:
    lowered = label.lower()
    for key, route in _DECISION_ROUTES.items():
        if key in lowered:
            path, _, query = route.partition("?")
            extras = dict(part.split("=", 1) for part in query.split("&") if "=" in part)
            return scope_link(ctx, path, **extras)
    return scope_link(ctx, "/inbox")


def _waiting_on_decision(summary: dict[str, Any], weeks: int, ctx: Any = None) -> Any:
    pending = summary.get("pending_approvals") or []
    rows = []
    for item in pending:
        label = str(item.get("label") or "Pending item")
        count = _integer(item.get("count"))
        age = item.get("oldest_age_hours")
        age_text = "age unavailable" if age is None else f"oldest waiting {_age_label(age)}"
        row_inner = (Span(label, cls="fw-medium"), Strong(_number(count)), Span(age_text, cls="analytics-muted"))
        if ctx is not None:
            rows.append(
                A(
                    *row_inner,
                    href=_decision_href(ctx, label),
                    cls="analytics-decision-row analytics-decision-row--link text-decoration-none",
                )
            )
        else:
            rows.append(Div(*row_inner, cls="analytics-decision-row"))
    body = Div(*rows, cls="analytics-decision-list") if rows else P("No requests waiting for a decision.", cls="analytics-muted")
    return Div(H2("Waiting on a decision", cls="analytics-panel-title"), P("Pending approvals in this scope. Select any item to review.", cls="analytics-note"), body, cls="panel analytics-decision-panel")


def _short_date(value: date) -> str:
    return value.strftime("%d %b").lstrip("0")


def _coverage_values(payload: dict[str, Any]) -> dict[str, int]:
    coverage = payload.get("coverage") or {}
    return {
        "approved": _integer(coverage.get("approved")),
        "pending": _integer(coverage.get("pending")),
        "returned": _integer(coverage.get("returned")),
        "conflict": _integer(coverage.get("conflict")),
        "missing": sum(_integer(coverage.get(key)) for key in ("missing", "late", "awaiting")),
    }


def _line_chart(points: list[dict[str, Any]], selected_weeks: int, program_label: str = "Sunday Worship") -> Any:
    shown = points[-selected_weeks:]
    labels = [str(point.get("date") or "")[5:] or str(idx + 1) for idx, point in enumerate(shown)]
    averages = [point.get("average") for point in shown]
    coverages = [
        round(min(100.0, max(0.0, 100.0 * _integer(point.get("counted")) / _integer(point.get("expected")))), 1)
        if _integer(point.get("expected"))
        else 0.0
        for point in shown
    ]
    config = {
        "type": "bar",
        "data": {
            "labels": labels,
            "datasets": [
                {
                    "type": "line",
                    "label": f"Avg {program_label} attendance",
                    "data": averages,
                    "yAxisID": "y",
                    "borderColor": "#1d4f91",
                    "backgroundColor": "rgba(29, 79, 145, 0.12)",
                    "borderWidth": 3,
                    "tension": 0.32,
                    "spanGaps": False,
                    "pointRadius": 4,
                    "pointHoverRadius": 6,
                    "pointBackgroundColor": "#1d4f91",
                    "order": 1,
                },
                {
                    "type": "bar",
                    "label": "Reporting coverage (%)",
                    "data": coverages,
                    "yAxisID": "y1",
                    "backgroundColor": "rgba(34, 160, 107, 0.35)",
                    "borderColor": "#22a06b",
                    "borderWidth": 1,
                    "borderRadius": 4,
                    "barPercentage": 0.5,
                    "order": 2,
                },
            ],
        },
        "options": {
            "responsive": True,
            "maintainAspectRatio": False,
            "interaction": {"mode": "index", "intersect": False},
            "plugins": {
                "legend": {"display": True, "position": "bottom", "labels": {"boxWidth": 12, "color": "#475569"}},
                "tooltip": {"enabled": True},
            },
            "scales": {
                "x": {"grid": {"display": False}, "ticks": {"color": "#64748b"}},
                "y": {
                    "type": "linear",
                    "position": "left",
                    "beginAtZero": True,
                    "title": {"display": True, "text": "Avg attendance", "color": "#475569"},
                    "ticks": {"color": "#64748b"},
                    "grid": {"color": "rgba(148, 163, 184, 0.18)"},
                },
                "y1": {
                    "type": "linear",
                    "position": "right",
                    "min": 0,
                    "max": 100,
                    "title": {"display": True, "text": "Coverage %", "color": "#475569"},
                    "ticks": {"color": "#64748b"},
                    "grid": {"drawOnChartArea": False},
                },
            },
        },
    }
    return Div(
        _chart_host(config, height=260, cls="analytics-chartjs-host"),
        P(
            f"Blue line: average attendance per counted location. Green bars: share of expected locations with a counted {program_label} report (0–100%). Missing weeks leave a gap rather than plotting zero.",
            cls="analytics-legend small mt-2 mb-0",
        ),
        cls="analytics-chart",
    )


_METRIC_DEFINITIONS = {
    "Reported attendance": "Counted reports in this scope are added together. Locations with no counted report are not treated as zero; the approval filter is shown above.",
    "Pooled ratio": "This compares the total counted population with the total documented population for locations that have both values.",
    "Active church workers": "Recognized workers whose current status is Active in this scope. This is not the number of people with app accounts.",
    "Reporting coverage": "The numerator is locations with a report received; the denominator is locations expected to report. The detailed coverage section separates approved, pending, returned, conflict, and missing reports.",
    "Combined collection": "Approved tithes and offerings recorded for this one program occurrence are added together. Pending records are shown separately; no approved record is not the same as a reported zero.",
}


def _metric(label: str, value: str, note: str, classification: str, *, href: str | None = None, link_label: str = "View details") -> Any:
    footer = A(f"{link_label} →", href=href, cls="analytics-metric-link small fw-semibold text-decoration-none mt-2 d-inline-block") if href else None
    return Div(
        Div(
            Span(label, cls="analytics-kicker"),
            Details(
                Summary("i", aria_label=f"Definition: {label}", title="Show definition"),
                P(_METRIC_DEFINITIONS.get(classification, "This figure is calculated from the reports in the selected period.")),
                cls="analytics-info",
            ),
            cls="analytics-card-head",
        ),
        H3(value, cls="analytics-value"),
        P(note, cls="analytics-note"),
        footer,
        cls="analytics-metric panel",
    )


def _structure_summary_values(tree_nodes: list[dict[str, Any]], scope_path: str, level: str) -> tuple[str, str]:
    scoped = [
        node for node in (tree_nodes or [])
        if _path_within(str(node.get("path") or ""), scope_path)
    ]
    regions = sum(1 for n in scoped if str(n.get("kind") or "").lower() == "region")
    groups = sum(1 for n in scoped if str(n.get("kind") or "").lower() == "group")
    locations = sum(1 for n in scoped if str(n.get("kind") or "").lower() == "location")
    if level == "State":
        return f"{_number(locations)} locations", f"{regions} regions · {groups} groups in this state."
    if level == "Region":
        return f"{_number(locations)} locations", f"{groups} groups in this region."
    if level == "Group":
        return f"{_number(locations)} locations", "Churches in this group."
    return "1 location", "Local church jurisdiction."


def _demographics_panel(
    current: dict[str, Any],
    last_approved_entry: tuple[date, dict[str, Any]] | None,
    latest_date: date,
    program_label: str,
    ctx: Any,
) -> Any:
    source_row = current
    source_date = latest_date
    cats = (source_row.get("categories") or {}) if isinstance(source_row, dict) else {}
    total = sum(_integer(cats.get(k)) for k in ("adult_male", "adult_female", "youth_male", "youth_female", "boys", "girls"))
    if total == 0 and last_approved_entry is not None:
        prev_date, prev_row = last_approved_entry
        prev_cats = (prev_row.get("categories") or {}) if isinstance(prev_row, dict) else {}
        prev_total = sum(_integer(prev_cats.get(k)) for k in ("adult_male", "adult_female", "youth_male", "youth_female", "boys", "girls"))
        if prev_total > 0:
            source_row = prev_row
            source_date = prev_date
            cats = prev_cats
            total = prev_total

    am, af = _integer(cats.get("adult_male")), _integer(cats.get("adult_female"))
    ym, yf = _integer(cats.get("youth_male")), _integer(cats.get("youth_female"))
    boys, girls = _integer(cats.get("boys")), _integer(cats.get("girls"))
    counted_locs = _integer(source_row.get("n_counted"))
    expected_locs = _integer(source_row.get("n_expected"))

    if total <= 0:
        body = P(
            f"No approved {program_label} demographic breakdown is available yet for this period.",
            cls="analytics-muted mb-0",
        )
    else:
        male_total = am + ym + boys
        female_total = af + yf + girls
        adults = am + af
        youths = ym + yf
        children = boys + girls
        pct = lambda part: round(100 * part / total)
        pills = Div(
            Badge(f"Male {pct(male_total)}% ({_number(male_total)})", variant="primary", cls="me-1 mb-1"),
            Badge(f"Female {pct(female_total)}% ({_number(female_total)})", variant="info", cls="me-1 mb-1"),
            Badge(f"Adults {pct(adults)}%", variant="secondary", cls="me-1 mb-1"),
            Badge(f"Youths {pct(youths)}%", variant="secondary", cls="me-1 mb-1"),
            Badge(f"Children {pct(children)}%", variant="secondary", cls="mb-1"),
            cls="d-flex flex-wrap gap-1 mb-2",
        )
        config = {
            "type": "bar",
            "data": {
                "labels": ["Adult M", "Adult F", "Youth M", "Youth F", "Boys", "Girls"],
                "datasets": [
                    {
                        "label": f"{program_label} ({_short_date(source_date)})",
                        "data": [am, af, ym, yf, boys, girls],
                        "backgroundColor": ["#1d4f91", "#2563eb", "#059669", "#10b981", "#d97706", "#f59e0b"],
                        "borderRadius": 4,
                    }
                ],
            },
            "options": {
                "indexAxis": "y",
                "responsive": True,
                "maintainAspectRatio": False,
                "plugins": {"legend": {"display": False}},
                "scales": {
                    "x": {"beginAtZero": True, "grid": {"color": "rgba(148,163,184,0.18)"}, "ticks": {"color": "#64748b"}},
                    "y": {"grid": {"display": False}, "ticks": {"color": "#475569"}},
                },
            },
        }
        body = Div(pills, _chart_host(config, height=200, cls="analytics-chartjs-host"))

    return Div(
        Div(
            H2("Population & demographic ratio", cls="analytics-panel-title"),
            A("People & demographics →", href=scope_link(ctx, "/people"), cls="small fw-semibold text-decoration-none"),
            cls="d-flex justify-content-between align-items-center gap-2 flex-wrap mb-1",
        ),
        P(
            f"Based on {counted_locs} of {expected_locs} locations · {_short_date(source_date)} ({program_label}).",
            cls="analytics-note",
        ),
        body,
        cls="panel analytics-demo-panel",
    )


def _recent_programs_panel(
    ctx: Any,
    program_rows: list[dict[str, Any]],
    meeting_stats: dict[str, Any],
) -> Any:
    items = []
    for row in (program_rows or [])[:4]:
        label = str(row.get("label") or "Program")
        lowered = label.lower()
        if "retreat" in lowered:
            href = scope_link(ctx, "/church-data/programs/analytics/retreat")
        elif "crusade" in lowered:
            href = scope_link(ctx, "/church-data/programs/analytics/crusade")
        elif "worker" in lowered or "leader" in lowered:
            href = scope_link(ctx, "/church-data/meetings")
        else:
            href = scope_link(ctx, "/church-data/population-attendance")
        items.append(
            Div(
                Div(
                    Strong(label, cls="d-block"),
                    Span(f"{_number(row.get('records'))} submissions", cls="small text-muted"),
                ),
                Div(
                    Strong(_number(row.get("total")), cls="me-2"),
                    A("View →", href=href, cls="btn btn-sm btn-outline-primary"),
                    cls="d-flex align-items-center",
                ),
                cls="d-flex justify-content-between align-items-center gap-2 py-2 border-bottom",
            )
        )
    if meeting_stats and (_integer(meeting_stats.get("month_events")) or _integer(meeting_stats.get("month_turnout"))):
        items.append(
            Div(
                Div(
                    Strong("Special / combined programs (this month)", cls="d-block"),
                    Span(f"{_integer(meeting_stats.get('month_events'))} events recorded", cls="small text-muted"),
                ),
                Div(
                    Strong(_number(meeting_stats.get("month_turnout")), cls="me-2"),
                    A("Programs →", href=scope_link(ctx, "/church-data/programs"), cls="btn btn-sm btn-outline-primary"),
                    cls="d-flex align-items-center",
                ),
                cls="d-flex justify-content-between align-items-center gap-2 py-2",
            )
        )
    body = Div(*items) if items else P("No recent program submissions in this scope yet.", cls="analytics-muted mb-0")
    return Div(
        Div(
            H2("Recent programs summary", cls="analytics-panel-title"),
            A("All programs →", href=scope_link(ctx, "/church-data/programs"), cls="small fw-semibold text-decoration-none"),
            cls="d-flex justify-content-between align-items-center gap-2 flex-wrap mb-1",
        ),
        P("Latest turnout across weekly and special church programs.", cls="analytics-note"),
        body,
        cls="panel analytics-programs-panel",
    )


def _spotlight_panel(
    ctx: Any,
    children: list[dict[str, Any]],
    child_reports: list[dict[str, Any]],
    level: str,
    program_label: str,
) -> Any:
    ranked = []
    for child, report in zip(children, child_reports):
        overview = report.get("overview") or {}
        total = overview.get("total")
        if total is None:
            continue
        ranked.append((
            _integer(total),
            str(child.get("name") or format_scope_display_id(str(child.get("path") or "")) or "Unit"),
            str(child.get("path") or ""),
            overview.get("expected_population_percent"),
        ))
    ranked.sort(key=lambda item: item[0], reverse=True)
    top_rows = []
    for idx, (total, name, path, pct) in enumerate(ranked[:3], start=1):
        pct_text = f" · {float(pct):.0f}% of est." if pct is not None else ""
        href = _scope_dashboard_link(ctx, path)
        top_rows.append(
            A(
                Div(
                    Badge(f"#{idx}", variant="success" if idx == 1 else "light", cls="me-2"),
                    Strong(name),
                ),
                Span(f"{_number(total)}{pct_text}", cls="small fw-semibold text-body-emphasis"),
                href=href,
                cls="d-flex justify-content-between align-items-center gap-2 py-2 border-bottom text-decoration-none text-reset",
            )
        )
    child_noun = {"State": "regions", "Region": "groups", "Group": "locations"}.get(level, "units")
    body = Div(*top_rows) if top_rows else P(f"No counted {child_noun} for this {program_label} occurrence yet.", cls="analytics-muted mb-0")
    return Div(
        H2(f"Highest turnout · {child_noun.title()}", cls="analytics-panel-title"),
        P(f"Top reporting {child_noun} for {program_label}. Select one to drill down.", cls="analytics-note"),
        body,
        cls="panel analytics-spotlight-panel",
    )


def _coverage_panel(payload: dict[str, Any], occurrence: date, include_pending: bool, program_label: str = "Sunday Worship") -> Any:
    n_expected = _integer(payload.get("n_expected"))
    received = _integer(payload.get("n_received"))
    parts = _coverage_values(payload)
    total = max(n_expected, 1)
    bars = []
    for key, label, css in (("approved", "Approved", "approved"), ("pending", "Pending review", "pending"), ("returned", "Returned", "returned"), ("conflict", "Conflict", "conflict"), ("missing", "Not reported", "missing")):
        count = parts[key]
        bars.append(Div(cls=f"analytics-coverage-segment {css}", style=f"width:{100 * count / total:.4f}%", title=f"{label}: {count}"))
    legend = [Span(Span(cls=f"analytics-dot {css}"), f"{label} {parts[key]}", cls="analytics-legend-item") for key, label, css in (("approved", "Approved", "approved"), ("pending", "Pending review", "pending"), ("returned", "Returned", "returned"), ("conflict", "Conflict", "conflict"), ("missing", "Not reported", "missing"))]
    coverage_title = f"{received} of {n_expected} locations have reported" if n_expected else "No locations are expected to report in this scope"
    return Div(
        Div(
                Div(Span(f"Reporting coverage · {program_label} · {_short_date(occurrence)}", cls="analytics-kicker"), H2(coverage_title, cls="analytics-coverage-title")),
            P("Attendance totals include reports awaiting review." if include_pending else "Attendance totals use approved reports only.", cls="analytics-note analytics-align-right"),
            cls="analytics-coverage-head",
        ),
        Div(*bars, cls="analytics-coverage-track"),
        Div(*legend, cls="analytics-coverage-legend"),
        cls="panel analytics-coverage-panel",
    )


def _children_table(
    children: list[dict[str, Any]], rows: list[dict[str, Any]], level: str, ctx: Any,
    program_label: str = "Sunday Worship", *, include_pending: bool = False,
) -> Any:
    include_documented_population = program_label == "Sunday Worship"
    child_label = {"State": "Region", "Region": "Group", "Group": "Location"}.get(level, "Location")
    cells = []
    for child, report in zip(children, rows):
        path = str(child.get("path") or "")
        overview = report.get("overview") or {}
        coverage = _coverage_values(overview)
        expected = _integer(overview.get("n_expected"))
        received = _integer(overview.get("n_received"))
        total = overview.get("total")
        counted = _integer(overview.get("n_counted"))
        expected_population = overview.get("expected_population_total") if include_documented_population else None
        expected_pct = overview.get("expected_population_percent") if include_documented_population else None
        expected_note = f"{_integer(overview.get('expected_population_counted_locations'))} counted" if expected_population is not None else "No estimate for counted reports"
        no_estimate = _integer(overview.get("expected_population_no_estimate_locations"))
        if expected_population is None:
            expected_title = "No documented population estimate is available for counted reports"
            expected_comparison = "No estimate"
        elif expected_pct is None:
            expected_title = f"{_number(expected_population)} estimated population; no counted attendance report is available for comparison"
            expected_comparison = "No counted report"
        else:
            expected_title = f"{expected_note}; {_number(expected_population)} estimated population; {no_estimate} locations without an estimate"
            expected_comparison = f"{float(expected_pct):.1f}%"
        label = str(child.get("name") or child.get("label") or format_scope_display_id(path) or "Location")
        link = _scope_dashboard_link(ctx, path)
        hx_link = _scope_dashboard_link(ctx, path, fragment=True)
        report_state = f"{received}/{expected} reported"
        if total is not None:
            latest = "Reported 0" if _integer(total) == 0 else _number(total)
        elif coverage["pending"]:
            latest = "Awaiting review"
        elif coverage["returned"]:
            latest = "Returned for correction"
        elif coverage["conflict"]:
            latest = "Conflicting report"
        else:
            latest = "No report received"
        row_cells = [
            Td(A(label, href=link, hx_get=hx_link, hx_push_url=link, hx_target="#analytics-dashboard-body", hx_swap="outerHTML", cls="analytics-child-link"), Span(format_scope_display_id(path), cls="analytics-muted analytics-code")),
            Td(Div(Div(cls="analytics-mini-track", style=f"--coverage:{100 * received / max(expected, 1):.2f}%"), Span(report_state, cls="analytics-muted"), cls="analytics-mini-coverage")),
            Td(latest, cls="text-end analytics-numeric"),
        ]
        if include_documented_population:
            row_cells.extend([
                Td(
                    expected_comparison,
                    cls="text-end analytics-numeric",
                    title=expected_title,
                ),
            ])
        row_cells.append(
            Td(
                Span(f"{coverage['pending']} pending" if coverage["pending"] else "", cls="analytics-desktop-review"),
                Div(
                    Div(Span("Latest report", cls="analytics-mobile-key"), latest),
                    *([Div(Span("Estimated population", cls="analytics-mobile-key"), "No estimate" if expected_population is None else _number(expected_population)), Div(Span("Compared with estimate", cls="analytics-mobile-key"), "—" if expected_pct is None else f"{float(expected_pct):.1f}%")] if include_documented_population else []),
                    *([Div(Span("Pending review", cls="analytics-mobile-key"), f"{coverage['pending']} reports")] if coverage["pending"] else []),
                    cls="analytics-mobile-numbers",
                ),
                cls="text-end analytics-muted analytics-review-cell",
            )
        )
        cells.append(Tr(*row_cells, cls="analytics-row", data_dashboard_href=link))
    if not cells:
        cells = [Tr(Td("No direct areas are available in this scope.", colspan="5" if include_documented_population else "4", cls="analytics-muted"))]
    documented_headers = [Th("Compared with estimate", cls="text-end")] if include_documented_population else []
    report_basis = "approved and pending reports" if include_pending else "approved reports"
    return Div(
        Div(H2(f"Your {child_label.lower()}s", cls="analytics-panel-title"), P(f"Direct areas under your scope · figures use {report_basis}. Each row opens that area’s overview.", cls="analytics-note"), cls="analytics-panel-head"),
        Div(Table(Thead(Tr(Th(child_label), Th("Reporting progress"), Th(f"Latest {program_label} attendance", cls="text-end"), *documented_headers, Th("Review", cls="text-end"))), Tbody(*cells), cls="analytics-table"), P("Swipe to see more columns", cls="analytics-scroll-hint"), cls="analytics-table-wrap analytics-child-table-wrap"),
        cls="panel analytics-table-panel",
    )


def _location_history_table(history: list[dict[str, Any]], dates: list[date], location_id: str = "", program_label: str = "Sunday Worship") -> Any:
    include_documented_population = program_label == "Sunday Worship"
    cells = []
    for when, report in zip(reversed(dates), reversed(history)):
        coverage = _coverage_values(report)
        raw_coverage = report.get("coverage") or {}
        total = report.get("total")
        if coverage["approved"]:
            state = "Included in combined report" if _integer(raw_coverage.get("combined")) and total is None else "Approved"
        elif coverage["pending"]:
            state = "Pending review"
        elif coverage["conflict"]:
            state = "Conflicting split count"
        elif coverage["returned"]:
            state = "Returned for correction"
        else:
            state = "Not reported"
        if total is not None:
            population = "Reported 0" if _integer(total) == 0 else _number(total)
        elif coverage["pending"]:
            population = "Awaiting approval"
        elif coverage["approved"] and _integer(raw_coverage.get("combined")):
            population = "No separate location total"
        elif coverage["conflict"]:
            population = "Conflict; no counted result"
        elif coverage["returned"]:
            population = "Returned; no counted result"
        else:
            population = "Not reported"
        expected = (report.get("location_expected_values") or {}).get(location_id) if include_documented_population else None
        expected_pct = (100 * _integer(total) / expected) if total is not None and expected else None
        row_cells = [Td(when.strftime("%d %b %Y").lstrip("0")), Td(state), Td(population, cls="text-end analytics-numeric")]
        if include_documented_population:
            row_cells.extend([Td("No estimate" if expected is None else _number(expected), cls="text-end analytics-numeric"), Td("—" if expected_pct is None else f"{expected_pct:.1f}%", cls="text-end analytics-numeric")])
        cells.append(Tr(*row_cells))
    estimate_headers = [Th("Documented population", cls="text-end"), Th("% of documented population", cls="text-end")] if include_documented_population else []
    return Div(
        Div(H2(f"Last 8 {program_label} records", cls="analytics-panel-title"), P(f"Each {program_label} is shown separately. Not reported and an explicit zero are different states.", cls="analytics-note"), cls="analytics-panel-head"),
        Div(Table(Thead(Tr(Th(program_label), Th("Report state"), Th("Population", cls="text-end"), *estimate_headers)), Tbody(*cells), cls="analytics-table"), cls="analytics-table-wrap"),
        cls="panel analytics-table-panel",
    )


def _dashboard_error_panel(title: str, error: str) -> Any:
    return Div(P(title, cls="analytics-error-title"), P(error, cls="analytics-error-message"), role="alert", cls="analytics-error panel")


def _review_attention_note(level: str, *, panel_id: str | None = None) -> Div:
    approver = {"Location": "Group Pastor", "Group": "Region Pastor", "Region": "State Overseer"}.get(level)
    if level == "Location":
        message = "Reports from your location are approved by your Group Pastor."
    elif approver:
        message = f"Reports from this {level.lower()} are reviewed by the {approver}."
    else:
        message = "State-level reports are auto-accepted when submitted."
    return Div(H2("Review responsibility", cls="analytics-panel-title"), P(message, cls="analytics-note mb-0"), id=panel_id, cls="panel analytics-attention-panel" if panel_id is None else "panel analytics-attention-panel analytics-lazy-panel")


def _dashboard_loading_panel(label: str) -> Any:
    return Div(Span(cls="spinner-border spinner-border-sm me-2", role="status"), P(f"Loading {label}…", cls="mb-0"), aria_live="polite", cls="panel analytics-loading-panel")


def _dashboard_panels_url(ctx: Any, path: str, *, fragment: bool = False) -> str:
    # Panel routes return a fragment to HTMX. Keep the selected scope and both
    # dashboard filters on that request; plain page links keep their own URL.
    return scope_link(
        ctx,
        "/dashboard/panels",
        weeks=str((ctx.query_extras or {}).get("weeks") or "4"),
        include_pending=str((ctx.query_extras or {}).get("include_pending") or "false"),
        program=str((ctx.query_extras or {}).get("program") or ""),
    )


def _path_within(path: str, scope_path: str) -> bool:
    path = str(path or "").strip(".").lower()
    scope_path = str(scope_path or "").strip(".").lower()
    return bool(path and scope_path and (path == scope_path or path.startswith(scope_path + ".")))


def _context_value(ctx: Any, key: str, default: Any = None) -> Any:
    return ctx.get(key, default) if isinstance(ctx, dict) else getattr(ctx, key, default)


def _has_permission(ctx: Any, permission: str) -> bool:
    checker = _context_value(ctx, "has_permission")
    if callable(checker):
        return bool(checker(permission))
    permissions = _context_value(ctx, "permissions", ()) or ()
    return permission in permissions


def _context_scope_link(ctx: Any, path: str, **overrides: str | None) -> str:
    if not isinstance(ctx, dict):
        cleaned_overrides = dict(overrides)
        if "scope_path" in cleaned_overrides:
            extras = getattr(ctx, "query_extras", None) or {}
            if "scope_kind" in extras:
                cleaned_overrides.setdefault("scope_kind", None)
            if "scope_label" in extras:
                cleaned_overrides.setdefault("scope_label", None)
        return scope_link(ctx, path, **cleaned_overrides)
    from urllib.parse import urlencode

    params = dict(ctx.get("query_extras") or {})
    if "scope_path" in overrides:
        params.pop("scope_kind", None)
        params.pop("scope_label", None)
    scope_path = str(ctx.get("current_scope_path") or ctx.get("scope_path") or "")
    if scope_path:
        params.setdefault("scope_path", scope_path)
    params.update({key: value for key, value in overrides.items() if value is not None})
    return f"{path}?{urlencode(params)}" if params else path


def _scope_dashboard_link(ctx: Any, path: str, *, fragment: bool = False) -> str:
    full_url = _context_scope_link(ctx, "/dashboard", scope_path=path)
    if not fragment:
        return full_url
    from urllib.parse import urlsplit, urlunsplit

    parts = urlsplit(full_url)
    return urlunsplit((parts.scheme, parts.netloc, "/dashboard/content", parts.query, parts.fragment))


def _scope_breadcrumb(ctx: Any, ancestors: list[dict[str, Any]], selected_path: str) -> Any:
    maximum = str((ctx.query_extras or {}).get("home_path") or ctx.profile.root_path or selected_path)
    selected_parts = [part for part in selected_path.split(".") if part]
    maximum_parts = [part for part in maximum.split(".") if part]
    paths = [".".join(selected_parts[:depth]) for depth in range(len(maximum_parts), len(selected_parts) + 1)]
    paths = [path for path in paths if _path_within(path, maximum)]
    if len(paths) <= 1:
        return None
    names = {str(item.get("path") or ""): str(item.get("name") or "") for item in ancestors}
    crumbs = []
    for index, path in enumerate(paths):
        if not _path_within(path, maximum):
            continue
        label = names.get(path) or (ctx.current_scope_label if path == selected_path else format_scope_display_id(path)) or path.rsplit(".", 1)[-1]
        if path == selected_path:
            crumbs.append(Span(label, aria_current="location", cls="analytics-crumb analytics-crumb-current"))
        else:
            href = _scope_dashboard_link(ctx, path)
            hx_href = _scope_dashboard_link(ctx, path, fragment=True)
            crumbs.append(A(label, href=href, hx_get=hx_href, hx_push_url=href, hx_target="#analytics-dashboard-body", hx_swap="outerHTML", cls="analytics-crumb"))
        if index < len(paths) - 1:
            crumbs.append(Span("›", aria_hidden="true", cls="analytics-crumb-separator"))
    return Div(*crumbs, role="navigation", aria_label="Dashboard scope breadcrumb", cls="analytics-scope-breadcrumb")


def _attention_panel(
    payload: dict[str, Any] | None, queue: list[dict[str, Any]], children: list[dict[str, Any]],
    child_reports: list[dict[str, Any]], series: dict[str, Any], ctx: Any,
    occurrence: date, program_type_id: Any, program_label: str = "Sunday Worship",
    *, panel_id: str = "analytics-attention",
) -> Any:
    scope_path = getattr(ctx, "current_scope_path", "") or (
        ctx.get("scope_path", "") if isinstance(ctx, dict) else ""
    )
    nodes = {str(item.get("location_id") or ""): item for item in series.get("location_nodes", []) if item.get("location_id")}
    missing_nodes = {str(item.get("location_id") or ""): item for item in series.get("missing_locations", []) if item.get("location_id")}
    items: list[tuple[int, Any]] = []
    for child, report in zip(children, child_reports):
        overview = report.get("overview") or {}
        values = _coverage_values(overview)
        expected, missing = _integer(overview.get("n_expected")), values["missing"]
        label = str(child.get("name") or "Reporting scope")
        child_path = str(child.get("path") or "")
        if missing:
            text = f"{label}: {missing} of {expected} locations did not report"
            link = _scope_dashboard_link(ctx, child_path)
            hx_link = _scope_dashboard_link(ctx, child_path, fragment=True)
            title = A(text, href=link, hx_get=hx_link, hx_push_url=link, hx_target="#analytics-dashboard-body", hx_swap="outerHTML", cls="analytics-attention-title")
            missing_under_child = [
                (location_id, row) for location_id, row in missing_nodes.items()
                if _path_within(str(row.get("path") or ""), child_path)
            ]
            remind_control = None
            if _has_permission(ctx, "counts:remind") and missing_under_child:
                is_location = _scope_level(child_path, "") == "Location"
                remind_label = "Remind" if is_location else "Remind all"
                if is_location:
                    location_id, _row = missing_under_child[0]
                    remind_control = Form(
                        Input(type="hidden", name="location_id", value=location_id),
                        Input(type="hidden", name="program_type_id", value=str(program_type_id or "")),
                        Input(type="hidden", name="occurrence_date", value=occurrence.isoformat()),
                        Button(remind_label, type="submit", variant="outline-primary", size="sm"),
                        hx_post=_context_scope_link(ctx, "/dashboard/remind", scope_path=scope_path),
                        hx_target="#analytics-attention-panel", hx_swap="outerHTML",
                        cls="analytics-remind-form",
                    )
                else:
                    remind_control = Form(
                        Input(type="hidden", name="child_path", value=child_path),
                        Input(type="hidden", name="program_type_id", value=str(program_type_id or "")),
                        Input(type="hidden", name="occurrence_date", value=occurrence.isoformat()),
                        Button(remind_label, type="submit", variant="outline-primary", size="sm"),
                        hx_post=_context_scope_link(ctx, "/dashboard/remind-all", scope_path=scope_path),
                        hx_target="#analytics-attention-panel", hx_swap="outerHTML",
                        cls="analytics-remind-form",
                    )
            items.append((100, Div(Span(cls="analytics-attention-dot missing"), Div(title, Span(f"{missing} locations · {program_label} · {occurrence.isoformat()}", cls="analytics-muted analytics-attention-meta"), remind_control, cls="analytics-attention-copy"), cls="analytics-attention-item")))
        if values["returned"]:
            link, hx_link = _scope_dashboard_link(ctx, child_path), _scope_dashboard_link(ctx, child_path, fragment=True)
            title = A(f"{label}: {values['returned']} returned reports", href=link, hx_get=hx_link, hx_push_url=link, hx_target="#analytics-dashboard-body", hx_swap="outerHTML", cls="analytics-attention-title")
            items.append((85, Div(Span(cls="analytics-attention-dot returned"), Div(title, P(f"Returned for correction · {program_label}", cls="analytics-muted"), cls="analytics-attention-copy"), cls="analytics-attention-item")))
        histories = child.get("history") or []
        if len(histories) >= 2:
            comparable, drop_pct = _pooled_decline(histories[-2], histories[-1])
            link, hx_link = _scope_dashboard_link(ctx, child_path), _scope_dashboard_link(ctx, child_path, fragment=True)
            if drop_pct is None and comparable < ATTENTION_MIN_COMPARABLE_LOCATIONS:
                title = A(f"{label}: Too few locations to compare", href=link, hx_get=hx_link, hx_push_url=link, hx_target="#analytics-dashboard-body", hx_swap="outerHTML", cls="analytics-attention-title")
                items.append((10, Div(Span(cls="analytics-attention-dot"), Div(title, P(f"{comparable} comparable locations; at least {ATTENTION_MIN_COMPARABLE_LOCATIONS} required", cls="analytics-muted"), cls="analytics-attention-copy"), cls="analytics-attention-item")))
            elif drop_pct is not None and drop_pct >= ATTENTION_DECLINE_PCT:
                drop = round(drop_pct)
                title = A(f"{label}: Down {drop}%", href=link, hx_get=hx_link, hx_push_url=link, hx_target="#analytics-dashboard-body", hx_swap="outerHTML", cls="analytics-attention-title")
                items.append((70, Div(Span(cls="analytics-attention-dot decline"), Div(title, P(f"{comparable} locations compared · pooled attendance", cls="analytics-muted"), cls="analytics-attention-copy"), cls="analytics-attention-item")))

    pending_by_child: dict[str, dict[str, Any]] = {}
    for row in queue:
        report_path = str(row.get("program_scope_path") or "")
        location = nodes.get(str(row.get("location_id") or ""))
        if not report_path and location:
            report_path = str(location.get("path") or "")
        if report_path and not _path_within(report_path, scope_path):
            continue
        target_child = next(
            (str(child.get("path") or "") for child in children if report_path and _path_within(report_path, str(child.get("path") or ""))),
            scope_path,
        )
        bucket = pending_by_child.setdefault(target_child, {"count": 0, "age": 0, "label": ""})
        bucket["count"] += 1
        age = _integer(row.get("age_hours"))
        bucket["age"] = max(bucket["age"], age)
    for child_path, bucket in pending_by_child.items():
        child = next((item for item in children if str(item.get("path") or "") == child_path), None)
        label = str((child or {}).get("name") or _context_value(ctx, "current_scope_label", "") or "Combined reports")
        href, hx_href = _scope_dashboard_link(ctx, child_path), _scope_dashboard_link(ctx, child_path, fragment=True)
        age = int(bucket["age"])
        flags = " · 24+ hours" if age >= 24 else (" · 10+ hours" if age >= 10 else "")
        title = A(f"{label}: {bucket['count']} pending count group(s)", href=href, hx_get=hx_href, hx_push_url=href, hx_target="#analytics-dashboard-body", hx_swap="outerHTML", cls="analytics-attention-title")
        items.append((95 if age >= 24 else 80 if age >= 10 else 50, Div(Span(cls="analytics-attention-dot pending"), Div(title, P(f"Oldest waiting {_age_label(age)}{flags}", cls="analytics-muted analytics-attention-meta"), cls="analytics-attention-copy"), cls="analytics-attention-item")))

    if _has_permission(ctx, "counts:review") and program_type_id and _scope_level(scope_path, str(_context_value(ctx, "current_scope_kind", "")).title()) == "Location":
        for location_id, row in missing_nodes.items():
            if not _path_within(str(row.get("path") or ""), scope_path):
                continue
            href, hx_href = _scope_dashboard_link(ctx, str(row["path"])), _scope_dashboard_link(ctx, str(row["path"]), fragment=True)
            status_id = f"remind-status-{escape(location_id)}"
            reminded_at = row.get("reminded_at")
            if reminded_at is not None:
                if reminded_at.tzinfo is None:
                    reminded_at = reminded_at.replace(tzinfo=timezone.utc)
                hours_ago = max(int((datetime.now(timezone.utc) - reminded_at).total_seconds() // 3600), 0)
                elapsed_label = "less than 1h ago" if hours_ago == 0 else f"{hours_ago}h ago"
                action = P(f"Reminded {elapsed_label}", cls="small text-muted analytics-remind-form")
            elif _has_permission(ctx, "counts:remind"):
                action = Form(
                    Input(type="hidden", name="location_id", value=location_id),
                    Input(type="hidden", name="program_type_id", value=str(program_type_id)),
                    Input(type="hidden", name="occurrence_date", value=occurrence.isoformat()),
                    Button("Remind", type="submit", variant="outline-primary", size="sm"),
                    hx_post=_context_scope_link(ctx, "/dashboard/remind", scope_path=scope_path), hx_target=f"#{status_id}", hx_swap="innerHTML", cls="analytics-remind-form",
                )
            else:
                action = P("Reminders are unavailable for this role.", cls="small text-muted analytics-remind-form")
            title = A(str(row.get("name") or "Location"), href=href, hx_get=hx_href, hx_push_url=href, hx_target="#analytics-dashboard-body", hx_swap="outerHTML", cls="analytics-attention-title")
            items.append((60, Div(Span(cls="analytics-attention-dot missing"), Div(title, P(f"No {program_label} report received", cls="analytics-muted"), action, Div(id=status_id, role="status", cls="analytics-remind-status"), cls="analytics-attention-copy"), cls="analytics-attention-item")))

    items.sort(key=lambda pair: pair[0], reverse=True)
    hidden_count = max(len(items) - 5, 0)
    if not items:
        rendered = P(f"No missing reports, returned reports, or major declines for this {program_label} occurrence.", cls="analytics-muted")
    else:
        visible = [item for _rank, item in items[:5]]
        remaining = [item for _rank, item in items[5:]]
        rendered = Div(
            Div(*visible, cls="analytics-attention-list"),
            *([Details(Summary(f"Show all ({len(items)})"), Div(*remaining, cls="analytics-attention-list"), cls="analytics-show-all")] if hidden_count else []),
        )
    return Div(H2(f"Needs attention · {program_label}", cls="analytics-panel-title"), P(f"Missing locations, reports awaiting review, returned reports, and declines of {ATTENTION_DECLINE_PCT}% or more.", cls="analytics-note"), rendered, id=panel_id, cls="panel analytics-attention-panel")


async def render_analytics_dashboard(request: Request, ctx: Any) -> Any:
    level = getattr(ctx, "level", 0)
    profile_key = getattr(getattr(ctx, "profile", None), "key", "")
    has_stat_read = hasattr(ctx, "has_permission") and ctx.has_permission("statistics:read")
    if level < 2 or profile_key in {"location_worker", "house_fellowship_leader", "fellowship_leader"} or not has_stat_read:
        from .dashboard import render_field_role_dashboard
        return render_field_role_dashboard(ctx)
    trace, trace_token = dashboard_perf.start_trace()
    render_started = time.perf_counter()
    try:
        ctx = active_scope_context(request, ctx)
    except Exception as exc:
        from starlette.exceptions import HTTPException

        if not isinstance(exc, HTTPException):
            raise
        result = Div(
            Div(P(f"Scope request refused ({exc.status_code})", cls="analytics-error-title"), P(str(exc.detail), cls="analytics-error-message"), id="analytics-dashboard-error", role="alert", cls="analytics-error panel"),
            id="analytics-dashboard-body", cls="prototype-dashboard",
        )
        dashboard_perf.finish_trace(trace, trace_token, render_ms=(time.perf_counter() - render_started) * 1000, request=request)
        return result
    DashboardService.configure_bootstrap_sections(request, ("summary",))
    scope_path = await DashboardService.scope_path(request, ctx)
    scope_label = ctx.current_scope_label
    level = _scope_level(scope_path, ctx.current_scope_kind.title())
    weeks = int(request.query_params.get("weeks") or 4)
    if weeks not in {4, 8}:
        weeks = 4
    include_pending = str(request.query_params.get("include_pending") or "").lower() in {"true", "1"}
    ctx.query_extras["include_pending"] = "true" if include_pending else "false"
    ctx.query_extras["weeks"] = str(weeks)
    today = reporting_today()
    latest_sunday = _lagos_sunday(today)
    data_weeks = 8 if level == "Location" else weeks

    program = str(request.query_params.get("program") or "sunday_worship_service")
    if program not in {"sunday_worship_service", "monday_bible_study", "thursday_revival_hour"}:
        program = "sunday_worship_service"
    latest = _latest_standing_program_date(program, today)
    ctx.query_extras["program"] = program
    program_label = _DASHBOARD_PROGRAM_LABELS[program]
    dates = [latest - timedelta(weeks=index) for index in reversed(range(data_weeks))]

    phase_started = time.perf_counter()
    if program == "sunday_worship_service":
        dashboard_payload = await DashboardService.sunday_worship_dashboard(
            request, ctx, weeks=data_weeks, scope_path=scope_path, latest_date=latest_sunday.isoformat(),
        )
    else:
        dashboard_payload = await DashboardService.standing_program_series(
            request, ctx, program_key=program, weeks=data_weeks, scope_path=scope_path,
            latest_date=latest.isoformat(), include_pending=include_pending,
        )
    dashboard_perf.timed_phase(trace, "dashboard_overview_single_backend_call", phase_started)
    if isinstance(dashboard_payload, dict) and "series" in dashboard_payload:
        series = dashboard_payload.get("series")
        payload = dashboard_payload.get("bootstrap")
    elif isinstance(dashboard_payload, dict):
        series = dashboard_payload
        payload = None
    else:
        series = None
        payload = None
    if isinstance(dashboard_payload, dict) and dashboard_payload.get("error"):
        series = {"error": dashboard_payload["error"]}
    if isinstance(series, dict) and series.get("error"):
        message = str(series.get("error") or "The dashboard data service refused the request.")
        result = Div(
            Div(P("Dashboard data could not be loaded", cls="analytics-error-title"), P(message, cls="analytics-error-message"), id="analytics-dashboard-error", role="alert", cls="analytics-error panel"),
            id="analytics-dashboard-body", cls="prototype-dashboard",
        )
        dashboard_perf.finish_trace(trace, trace_token, render_ms=(time.perf_counter() - render_started) * 1000, request=request)
        return result
    collection_res, tree_res, prog_res, meet_res = await asyncio.gather(
        DashboardService.program_collection_summary(
            request, ctx, program_label=program_label, occurrence_date=latest.isoformat(), scope_path=scope_path,
        ),
        OrganizationService.list_hierarchy_tree(request, ctx),
        DashboardService.program_comparison(request, ctx, limit=4),
        DashboardService.worker_meeting_comparison(request, ctx),
        return_exceptions=True,
    )
    collection = collection_res if isinstance(collection_res, dict) else {"unavailable": True, "message": "Collection data unavailable."}
    tree_nodes = tree_res if isinstance(tree_res, list) else []
    program_rows = prog_res if isinstance(prog_res, list) else []
    meeting_stats = meet_res if isinstance(meet_res, dict) else {}
    history = series.get("scope") if isinstance(series.get("scope"), list) else []
    history = history[-data_weeks:]
    current = history[-1] if history else {}
    payload = payload or {}
    children = series.get("children") if isinstance(series.get("children"), list) else []
    children = [row for row in children if row.get("path")]
    child_reports = [{"overview": (row.get("history") or [{}])[-1]} for row in children]

    summary = payload.get("summary") or {}
    counted_total = _integer(current.get("total"))
    multiple_services = current.get("service_reports") or []
    population_value = ("Separate service counts" if multiple_services and current.get("total") is None else "No counted report" if current.get("total") is None else _number(counted_total))
    ancestors = series.get("ancestors") if isinstance(series.get("ancestors"), list) else []
    named_scope = next((str(item.get("name")) for item in ancestors if item.get("path") == scope_path and item.get("name")), scope_label)
    expected_percent = current.get("expected_population_percent")
    expected_total = current.get("expected_population_total")
    if not _integer(current.get("locations_with_estimate")):
        expected_value, expected_note = "No estimates yet", "Documented population estimates have not been entered for locations in this scope."
    elif expected_percent is None:
        expected_value, expected_note = "No eligible report", "No counted location report has both an estimate and an attendance count."
    else:
        expected_value = f"{float(expected_percent):.1f}%"
        expected_note = (
            f"Pooled: {_number(current.get('expected_population_counted_total'))} counted / "
            f"{_number(expected_total)} expected across {current.get('expected_population_counted_locations', 0)} locations; "
            f"{current.get('expected_population_no_estimate_locations', 0)} counted locations have no estimate."
        )
    can_manage_expected = level == "State" and ctx.level == 5 and ctx.has_permission("population_estimates:manage")
    pending_count_this_occ = _integer((current.get("coverage") or {}).get("pending"))
    last_approved_entry = next(
        ((when, row) for when, row in reversed(list(zip(dates, history[:-1]))) if row.get("total") is not None),
        None,
    )
    occurrence_note = (
        f"{_integer(current.get('n_counted'))} locations counted · {_short_date(latest)} · "
        + ("approved and pending reports" if include_pending else "approved reports only")
    )
    if current.get("total") is None and not multiple_services:
        extra_bits = []
        if pending_count_this_occ:
            extra_bits.append(f"{pending_count_this_occ} awaiting review")
        if last_approved_entry is not None:
            prev_date, prev_row = last_approved_entry
            extra_bits.append(f"last approved {_number(prev_row.get('total'))} ({_short_date(prev_date)})")
        if extra_bits:
            occurrence_note = f"{occurrence_note} · {' · '.join(extra_bits)}."
    active_workers = summary.get("active_workers")
    structure_val, structure_note = _structure_summary_values(tree_nodes, scope_path, level)
    structure_href = scope_link(ctx, "/organization") if getattr(ctx, "level", 2) >= 3 else scope_link(ctx, "/people/workers")
    estimate_suffix = f" ({expected_value} of est.)" if expected_percent is not None else ""
    overview_metrics = [
        _metric(
            "Jurisdiction structure",
            structure_val,
            structure_note,
            "Reporting coverage",
            href=structure_href,
            link_label="View hierarchy" if getattr(ctx, "level", 2) >= 3 else "View location",
        ),
        _metric(
            f"Latest {program_label} attendance",
            f"{population_value}{estimate_suffix}" if current.get("total") is not None else population_value,
            occurrence_note,
            "Reported attendance",
            href=scope_link(ctx, "/church-data/population-attendance"),
            link_label="Open Weekly Programs",
        ),
        _metric(
            "Active church workers",
            "Unavailable" if active_workers is None else _number(active_workers),
            f"Recognized workers marked Active · {_integer(current.get('n_received'))} of {_integer(current.get('n_expected'))} locations reported.",
            "Active church workers",
            href=scope_link(ctx, "/people/workers"),
            link_label="View workers",
        ),
        _metric(
            "Combined tithes and offerings",
            *_collection_card_values(collection),
            "Combined collection",
            href=scope_link(ctx, "/church-data/finance"),
            link_label="View finance",
        ),
    ]
    demographics_panel = _demographics_panel(current, last_approved_entry, latest, program_label, ctx)
    recent_programs_panel = _recent_programs_panel(ctx, program_rows, meeting_stats)
    spotlight_panel = _spotlight_panel(ctx, children, child_reports, level, program_label) if level != "Location" else None

    if level == "Location":
        location_nodes = series.get("location_nodes") or []
        location_id = str(location_nodes[0].get("location_id") or "") if location_nodes else ""
        children_panel = _location_history_table(history, dates, location_id, program_label)
    else:
        children_panel = _children_table(children, child_reports, level, ctx, program_label, include_pending=include_pending)
    if ctx.has_permission("counts:review") or ctx.has_permission("counts:remind"):
        initial_attention = _attention_panel(
            current, [], children, child_reports, series, ctx, latest, series.get("program_type_id"), program_label,
            panel_id="analytics-attention-panel",
        )
    else:
        initial_attention = _review_attention_note(level, panel_id="analytics-attention-panel")
    dashboard_url = "/dashboard"
    filters = Form(
        Input(type="hidden", name="profile", value=ctx.profile.key),
        Input(type="hidden", name="scope_path", value=scope_path),
        Input(type="hidden", name="weeks", value=str(weeks)),
        Input(type="hidden", name="include_pending", value="true" if include_pending else "false"),
        Input(type="hidden", name="program", value=program),
        Div(
            Span("Service", cls="analytics-filter-label"),
            A("Sunday Worship", href=scope_link(ctx, dashboard_url, program="sunday_worship_service", weeks=str(weeks), include_pending="true" if include_pending else "false"), cls="analytics-period" + (" active" if program == "sunday_worship_service" else ""), data_dashboard_filter="true"),
            A("Monday Bible Study", href=scope_link(ctx, dashboard_url, program="monday_bible_study", weeks=str(weeks), include_pending="true" if include_pending else "false"), cls="analytics-period" + (" active" if program == "monday_bible_study" else ""), data_dashboard_filter="true"),
            A("Thursday Revival Hour", href=scope_link(ctx, dashboard_url, program="thursday_revival_hour", weeks=str(weeks), include_pending="true" if include_pending else "false"), cls="analytics-period" + (" active" if program == "thursday_revival_hour" else ""), data_dashboard_filter="true"),
            cls="analytics-filter-period analytics-service-filter",
        ),
        Div(Span("Window", cls="analytics-filter-label"), A("4 weeks", href=scope_link(ctx, dashboard_url, program=program, weeks="4", include_pending="true" if include_pending else "false"), cls="analytics-period" + (" active" if weeks == 4 else ""), data_dashboard_filter="true"), A("8 weeks", href=scope_link(ctx, dashboard_url, program=program, weeks="8", include_pending="true" if include_pending else "false"), cls="analytics-period" + (" active" if weeks == 8 else ""), data_dashboard_filter="true"), cls="analytics-filter-period analytics-window-filter"),
        Label(Input(type="checkbox", checked=include_pending, cls="form-check-input", onchange="this.form.elements.include_pending.value=this.checked?'true':'false';this.form.requestSubmit()"), "Include reports awaiting review in totals", cls="analytics-pending-switch"),
        action="/dashboard", method="get", cls="analytics-toolbar", id="analytics-dashboard-filters",
    )
    # The filter form submits the current jurisdiction path; scope authorization remains enforced by active_scope_context.
    result = Div(
        Script("""
        (function(){
          if (!window.__dclmDashboardFilterLoading) {
            window.__dclmDashboardFilterLoading = true;
            document.addEventListener('click', function(event){
              var link = event.target.closest('a[data-dashboard-filter]');
              var dashboard = document.querySelector('#analytics-dashboard-body');
              var status = document.querySelector('#analytics-filter-loading');
              if (!link || !dashboard || !status) return;
              dashboard.setAttribute('aria-busy', 'true');
              dashboard.classList.add('analytics-is-loading');
              status.hidden = false;
              link.setAttribute('aria-disabled', 'true');
            });
          }
          if (window.__dclmAnalyticsRowNavigation) return;
          window.__dclmAnalyticsRowNavigation = true;
          document.addEventListener('click', function(event){
            var row = event.target.closest('tr.analytics-row[data-dashboard-href]');
            if (!row || event.target.closest('a,button,input,select,textarea,summary')) return;
            var link = row.querySelector('a.analytics-child-link');
            if (link) link.click();
          });
        })();
        """),
        Div(
            Main(
                _scope_breadcrumb(ctx, ancestors, scope_path),
                Div(
                    P(f"{level.upper()}", cls="analytics-eyebrow"),
                    H1(named_scope, cls="analytics-title"),
                    P(
                        f"{level} overview · {program_label} · {latest.strftime('%d %b %Y').lstrip('0')} · ",
                        "Including reports awaiting review" if include_pending else "Approved reports only",
                        Span("Demo data", cls="analytics-demo-label") if not get_backend_config().enabled else None,
                        cls="analytics-subtitle",
                    ),
                    A("Documented population", href="/analytics/expected-population", cls="analytics-expected-link") if can_manage_expected else None,
                    cls="analytics-heading",
                ),
                Div(
                    *overview_metrics,
                    cls="analytics-metrics analytics-overview-metrics"
                    + (" analytics-overview-metrics--single" if len(overview_metrics) == 1 else " analytics-overview-metrics--three" if len(overview_metrics) == 3 else ""),
                ),
                _coverage_panel(current, latest, include_pending, program_label),
                filters,
                Div(Span(cls="spinner-border spinner-border-sm", aria_hidden="true"), Span("Loading report…", cls="ms-2"), id="analytics-filter-loading", role="status", aria_live="polite", hidden=True, cls="analytics-filter-loading"),
                Div(
                    demographics_panel,
                    recent_programs_panel,
                    cls="analytics-executive-split mb-3",
                ),
                Div(
                    Div(children_panel, id="analytics-children-panel"),
                    *([spotlight_panel] if spotlight_panel is not None else []),
                    initial_attention,
                    _waiting_on_decision(summary, weeks, ctx),
                    cls="analytics-content-split analytics-priority-panels",
                ),
                Div(
                    A("Weekly services and giving", href=scope_link(ctx, "/church-data/population-attendance"), cls="analytics-hub-link"),
                    A("Major programs", href=scope_link(ctx, "/church-data/programs"), cls="analytics-hub-link"),
                    A("People and demographics", href=scope_link(ctx, "/people"), cls="analytics-hub-link"),
                    A("Workforce", href=scope_link(ctx, "/people/workers"), cls="analytics-hub-link"),
                    A("App users", href=scope_link(ctx, "/people/users"), cls="analytics-hub-link"),
                    A("Inbox", href=scope_link(ctx, "/inbox"), cls="analytics-hub-link"),
                    A("Count Review", href=scope_link(ctx, "/church-data/count-review"), cls="analytics-hub-link"),
                    cls="analytics-hub-links",
                    aria_label="Dashboard areas",
                ),
                Div(
                    H2(f"{program_label} services reported separately", cls="h6"),
                    Table(
                        Thead(Tr(Th("Location"), Th("Service / session"), Th("Attendance", cls="text-end"))),
                        Tbody(*(Tr(Td(item.get("location_name") or scope_label), Td(item.get("service_id") or "main"), Td("Not counted" if item.get("counted_population") is None else _number(item.get("counted_population")), cls="text-end")) for item in multiple_services)),
                        cls="analytics-table",
                    ),
                    cls="analytics-panel analytics-service-breakdown",
                ) if multiple_services else None,
                Div(_dashboard_loading_panel(f"{program_label} weekly trend"), id="analytics-trend-panel", cls="analytics-lazy-panel", aria_busy="true"),
                Div(
                    id="analytics-panels-refresh",
                    hx_get=_dashboard_panels_url(ctx, "/dashboard/panels"),
                    hx_trigger="load",
                    hx_target="#analytics-panels-refresh",
                    hx_swap="none",
                    cls="d-none",
                ),
                cls="analytics-dashboard-main",
            ),
            cls="prototype-dashboard",
        ),
        id="analytics-dashboard-body",
    )
    dashboard_perf.finish_trace(trace, trace_token, render_ms=(time.perf_counter() - render_started) * 1000, request=request)
    return result


async def render_analytics_dashboard_panel(request: Request, ctx: Any, panel: str) -> Any:
    """Load all deferred panels using one weekly-series request."""
    ctx = active_scope_context(request, ctx)
    scope_path = await DashboardService.scope_path(request, ctx)
    level = _scope_level(scope_path, ctx.current_scope_kind.title())
    weeks = int(request.query_params.get("weeks") or 4)
    today = reporting_today()
    program = str(request.query_params.get("program") or "")
    if program not in _DASHBOARD_PROGRAM_WEEKDAYS:
        program, latest = _most_recent_standing_program(today)
    else:
        latest = _latest_standing_program_date(program, today)
    program_label = _DASHBOARD_PROGRAM_LABELS[program]
    data_weeks = 8 if level == "Location" else weeks
    dates = [latest - timedelta(weeks=index) for index in reversed(range(data_weeks))]
    if program == "sunday_worship_service":
        panel_payload = await DashboardService.sunday_worship_dashboard_panels(
            request, ctx, weeks=data_weeks, scope_path=scope_path, latest_date=latest.isoformat(),
        )
    else:
        panel_payload = await DashboardService.standing_program_series(
            request, ctx, program_key=program, weeks=data_weeks, scope_path=scope_path,
            latest_date=latest.isoformat(), include_pending=str(request.query_params.get("include_pending") or "").lower() in {"true", "1"},
        )
    if not isinstance(panel_payload, dict) or panel_payload.get("error"):
        message = str((panel_payload or {}).get("error") or "Dashboard panels could not load.")
        error = _dashboard_error_panel("Dashboard panels could not load", message)
        return Div(error, Div(error, id="analytics-attention-panel", cls="analytics-lazy-panel", hx_swap_oob="outerHTML"), Div(error, id="analytics-trend-panel", cls="analytics-lazy-panel", hx_swap_oob="outerHTML"))
    series = panel_payload.get("series") or {}
    can_review = bool(panel_payload.get("can_review"))
    queue = panel_payload.get("review_groups") or []
    try:
        if not can_review:
            queue = []
    except Exception as exc:
        message = f"{type(exc).__name__}: {exc}"
        error = _dashboard_error_panel("Dashboard panels could not load", message)
        return Div(error, Div(error, id="analytics-attention-panel", cls="analytics-lazy-panel", hx_swap_oob="outerHTML"), Div(error, id="analytics-trend-panel", cls="analytics-lazy-panel", hx_swap_oob="outerHTML"))
    if isinstance(series, dict) and series.get("error"):
        error = _dashboard_error_panel(f"{program_label} data could not load", str(series["error"]))
        return Div(error, Div(error, id="analytics-attention-panel", cls="analytics-lazy-panel", hx_swap_oob="outerHTML"), Div(error, id="analytics-trend-panel", cls="analytics-lazy-panel", hx_swap_oob="outerHTML"))
    history = (series.get("scope") or [])[-data_weeks:]
    children = [row for row in (series.get("children") or []) if row.get("path")]
    child_reports = [{"overview": (row.get("history") or [{}])[-1]} for row in children]
    current = history[-1] if history else {}
    if level == "Location":
        location_nodes = series.get("location_nodes") or []
        location_id = str(location_nodes[0].get("location_id") or "") if location_nodes else ""
        children_panel = _location_history_table(history, dates, location_id, program_label)
    else:
        children_panel = _children_table(
            children, child_reports, level, ctx, program_label,
            include_pending=str(request.query_params.get("include_pending") or "").lower() in {"true", "1"},
        )
    points = []
    for when, report in zip(dates, history):
        total, counted = report.get("total"), _integer(report.get("n_counted"))
        points.append({"date": when.isoformat(), "average": round(_integer(total) / counted) if total is not None and counted else None, "counted": counted, "expected": _integer(report.get("n_expected"))})
    trend_panel = Div(H2(f"{program_label} weekly trend", cls="analytics-panel-title"), P(f"Average population per reporting location and coverage of counted {program_label} reports. Missing reports are not plotted as zero.", cls="analytics-note"), _line_chart(points, weeks, program_label), cls="panel analytics-trend-panel")
    if not can_review and not ctx.has_permission("counts:remind"):
        attention_panel = _review_attention_note(level, panel_id="analytics-attention-panel")
    else:
        attention_panel = _attention_panel(panel_payload, queue, children, child_reports, series, ctx, latest, series.get("program_type_id"), program_label)
    return Div(
        children_panel,
        Div(attention_panel, id="analytics-attention-panel", cls="analytics-lazy-panel", hx_swap_oob="outerHTML"),
        Div(trend_panel, id="analytics-trend-panel", cls="analytics-lazy-panel", hx_swap_oob="outerHTML"),
    )


def register_analytics_dashboard_panel_routes(app) -> None:
    @app.get("/dashboard/panels")
    async def analytics_dashboard_panels(request: Request):
        trace, token = dashboard_perf.start_trace()
        started = time.perf_counter()
        ctx = active_scope_context(request, build_context(request))
        try:
            return await render_analytics_dashboard_panel(request, ctx, "all")
        finally:
            dashboard_perf.finish_trace(
                trace, token,
                render_ms=(time.perf_counter() - started) * 1000,
                request=request,
            )
