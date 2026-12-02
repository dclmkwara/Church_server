from __future__ import annotations

import asyncio
import datetime
from typing import Any

from fasthtml.common import A, Details, Div, Form, H3, H4, Input, Label, Option, P, Select, Summary, Textarea
from decimal import Decimal, InvalidOperation
from starlette.requests import Request
from starlette.responses import RedirectResponse

from faststrap import Badge, Button, Card, PlaceholderCard, Spinner, TabPane, Tabs

from ..backend import BackendClientError
from ..auth_context import build_context
from ..communication import ChurchDataService, PeopleService
from ..communication.dashboard_service import DashboardService
from ..communication.active_scope import active_scope_context
from ..communication.count_aggregation import aggregate_count_submissions
from ..components.feedback import simple_toast_response
from ..components.shell import hidden_context_inputs, shell_layout
from ..components.ui import empty_state, filter_field, format_naira, page_intro, page_stack, responsive_table, section_card, stat_card, status_badge
from ..mock_data import STORE
from ..source_intake import reject_source_submission, source_intake_notice
from app.core.program_page_perf import program_page_trace
from app.services.analytics.program_config import reporting_today
from app.services.analytics.reporting_policy import is_counted_status, is_pending_status


FUND_TYPES = ["offering", "tithe"]
PAYMENT_METHODS = ["Cash", "Bank Transfer", "Mobile Money"]
RECORD_STATUSES = ["follow_up_pending", "contacted", "integrated"]
RECORD_GENDERS = ["Male", "Female"]
ATTENDANCE_STATUSES = ["present", "late", "absent", "excused"]



from . import church_data as _cd
from .church_data import FUND_TYPES, PAYMENT_METHODS, RECORD_GENDERS, RECORD_STATUSES, _church_data_loading_shell, _scope_events, _scope_level_number, _scope_locations, _scope_path, _summary_grid

def _finance_rows_in_view(rows, *, date_from: str = "", date_to: str = "", include_pending: bool = False):
    filtered = list(rows)
    if date_from:
        filtered = [row for row in filtered if str(row.get("date") or "")[:10] >= date_from]
    if date_to:
        filtered = [row for row in filtered if str(row.get("date") or "")[:10] <= date_to]
    return [row for row in filtered if is_counted_status(row.get("status"), include_pending)]


def _finance_summary_for_rows(rows, *, date_from: str, date_to: str):
    period = list(rows)
    if date_from:
        period = [row for row in period if str(row.get("date") or "")[:10] >= date_from]
    if date_to:
        period = [row for row in period if str(row.get("date") or "")[:10] <= date_to]
    approved = [row for row in period if is_counted_status(row.get("status"))]
    pending = [row for row in period if is_pending_status(row.get("status"))]
    rejected = [row for row in period if str(row.get("status") or "").lower() == "rejected"]
    return {
        "approved_total": sum((Decimal(str(row.get("amount") or 0)) for row in approved), Decimal("0")),
        "approved_count": len(approved),
        "pending_total": sum((Decimal(str(row.get("amount") or 0)) for row in pending), Decimal("0")),
        "pending_count": sum(str(row.get("status") or "").lower() == "pending" for row in pending),
        "corrected_count": sum(str(row.get("status") or "").lower() == "corrected" for row in pending),
        "rejected_count": len(rejected),
    }

PAYMENT_METHOD_VALUES = {
    "Cash": "cash",
    "Bank Transfer": "bank_transfer",
    "Mobile Money": "mobile_money",
}



async def _fund_badge(fund_type: str):
    return Badge(
        fund_type.replace("_", " ").title(),
        variant="primary" if fund_type == "offering" else "info",
        cls="text-uppercase fw-semibold px-3 py-2",
    )


async def _method_badge(method: str):
    variants = {"Cash": "warning", "Transfer": "success", "POS": "secondary"}
    return Badge(method, variant=variants.get(method, "secondary"), cls="fw-semibold px-3 py-2")



async def _finance_mobile_card(ctx, row):
    return Div(
        Div(
            H3(format_naira(row["amount"]), cls="h5 fw-semibold mb-1"),
            _fund_badge(row["fund_type"]),
            status_badge(row.get("status") or "unknown"),
            cls="d-flex align-items-start justify-content-between gap-3 mb-2",
        ),
        P(f"{row['event_title']} - {row['location']}", cls="text-muted mb-2"),
        Div(_method_badge(row["method"]), P(row["date"], cls="small text-muted mb-0"), cls="d-flex flex-wrap gap-2 align-items-center mb-3"),
        Button(
            "View details",
            variant="outline-primary",
            size="md",
            data_bs_toggle="offcanvas",
            data_bs_target="#detail-drawer",
            hx_get=ctx.url_for(f"/church-data/finance/{row['entry_id']}/drawer"),
            hx_target="#detail-drawer-body",
            hx_swap="innerHTML",
            cls="w-100",
        ),
        cls="mobile-count-card",
    )


async def _finance_stats(request: Request, ctx, *, oob: bool = False) -> Div:
    ctx = active_scope_context(request, ctx)
    today = reporting_today()
    date_from = (today - datetime.timedelta(days=27)).isoformat()
    date_to = today.isoformat()
    rows = await _load_finance_rows(request, ctx)
    return _finance_window_stats(rows, date_from=date_from, date_to=date_to, oob=oob)


def _finance_window_stats(rows, *, date_from: str, date_to: str, oob: bool = False) -> Div:
    summary = _finance_summary_for_rows(rows, date_from=date_from, date_to=date_to)
    return _summary_grid(
        [
            ("Approved in selected period", format_naira(summary["approved_total"]), f"{summary['approved_count']} approved entries - event date {date_from} to {date_to}", "cash-coin"),
            ("Awaiting review", format_naira(summary["pending_total"]), f"{summary['pending_count']} new - {summary['corrected_count']} corrected - same date range", "hourglass-split"),
            ("Rejected in selected period", str(summary["rejected_count"]), f"{date_from} to {date_to} - excluded from approved totals", "x-circle"),
        ],
        grid_id="finance-stats",
        grid_cls="counts-stat-grid",
        oob=oob,
    )


async def _load_finance_rows(request: Request, ctx, *, fund_type: str = "", location: str = "", method: str = ""):
    ctx = active_scope_context(request, ctx)
    return (await ChurchDataService.list_finance(request, ctx, fund_type=fund_type, location=location, method=method)
            if await ChurchDataService.live_enabled(request)
            else STORE.list_finance(_scope_path(ctx), fund_type=fund_type, location=location, method=method))


async def _finance_table(request: Request, ctx, *, fund_type: str = "", location: str = "", method: str = "", date_from: str = "", date_to: str = "", include_pending: bool = False, source_rows=None, results_id: str = "finance-results", oob: bool = False) -> Div:
    ctx = active_scope_context(request, ctx)
    rows = source_rows if source_rows is not None else await _load_finance_rows(request, ctx, fund_type=fund_type, location=location, method=method)
    rows = _finance_rows_in_view(rows, date_from=date_from, date_to=date_to, include_pending=include_pending)
    if not rows:
        attrs = {"id": results_id}
        if oob:
            attrs["hx_swap_oob"] = "outerHTML:#finance-results"
        return Div(
            empty_state("cash-stack", "No finance entries", "No offering or tithe records are available."),
            **attrs,
        )

    desktop_rows = []
    mobile_cards = []
    for row in rows:
        desktop_rows.append(
            [
                row["date"],
                row["event_title"],
                row["location"],
                Div(P(format_naira(row["amount"]), cls="fw-semibold mb-1"), _fund_badge(row["fund_type"]), status_badge(row.get("status") or "unknown")),
                _method_badge(row["method"]),
                row["submitted_by"],
                Button(
                    "View",
                    variant="outline-primary",
                    size="md",
                    data_bs_toggle="offcanvas",
                    data_bs_target="#detail-drawer",
                    hx_get=ctx.url_for(f"/church-data/finance/{row['entry_id']}/drawer"),
                    hx_target="#detail-drawer-body",
                    hx_swap="innerHTML",
                ),
            ]
        )
        mobile_cards.append(await _finance_mobile_card(ctx, row))
    return responsive_table(
        ["Event date", "Event", "Location", "Amount / Status", "Method", "Entered By", "Action"],
        desktop_rows,
        mobile_cards,
        results_id=results_id,
        oob="outerHTML:#finance-results" if oob else None,
    )


async def _record_mobile_card(ctx, row):
    return Div(
        H3(row["name"], cls="h6 fw-semibold mb-1"),
        P(f"{row['service']} - {row['location']}", cls="text-muted mb-2"),
        Div(status_badge(row["record_type"]), status_badge(row["status"]), cls="d-flex flex-wrap gap-2 mb-2"),
        Div(P(row["phone"], cls="small text-muted mb-0"), P(row["date"], cls="small text-muted mb-0"), cls="d-flex justify-content-between gap-2 mb-3"),
        Button(
            "View details",
            variant="outline-primary",
            size="md",
            data_bs_toggle="offcanvas",
            data_bs_target="#detail-drawer",
            hx_get=ctx.url_for(f"/church-data/newcomers/{row['record_id']}/drawer"),
            hx_target="#detail-drawer-body",
            hx_swap="innerHTML",
            cls="w-100",
        ),
        cls="mobile-worker-card",
    )


async def _record_rows(ctx, rows, *, suffix: str):
    if not rows:
        return empty_state("person-hearts", "No follow-up records here", "Adjust the filters or add a new newcomer record.")

    desktop_rows = []
    mobile_cards = []
    for row in rows:
        desktop_rows.append(
            [
                row["name"],
                row["phone"],
                status_badge(row["record_type"]),
                row.get("gender", "-"),
                row["service"],
                row["location"],
                status_badge(row["status"]),
                row["date"],
                Button(
                    "View",
                    variant="outline-primary",
                    size="md",
                    data_bs_toggle="offcanvas",
                    data_bs_target="#detail-drawer",
                    hx_get=ctx.url_for(f"/church-data/newcomers/{row['record_id']}/drawer"),
                    hx_target="#detail-drawer-body",
                    hx_swap="innerHTML",
                ),
            ]
        )
        mobile_cards.append(await _record_mobile_card(ctx, row))
    return responsive_table(
        ["Person", "Phone", "Type", "Gender", "Service", "Location", "Follow-up", "Date", "Action"],
        desktop_rows,
        mobile_cards,
        results_id=f"records-{suffix}",
    )


async def _records_workspace(request: Request, ctx, *, search: str = "", status: str = "", location: str = "", gender: str = "", oob: bool = False):
    ctx = active_scope_context(request, ctx)
    all_rows = await ChurchDataService.list_records(
        request,
        ctx,
        search=search,
        status=status,
        location=location,
        gender=gender,
    ) if await ChurchDataService.live_enabled(request) else STORE.list_records(
        _scope_path(ctx),
        search=search,
        status=status,
        location=location,
        gender=gender,
    )
    newcomer_rows = [row for row in all_rows if row["record_type"] == "newcomer"]
    convert_rows = [row for row in all_rows if row["record_type"] == "convert"]
    attrs = {"id": "records-results"}
    if oob:
        attrs["hx_swap_oob"] = "outerHTML:#records-results"
    return Div(
        Tabs(
            ("records-all", "All", True),
            ("records-newcomers", "Newcomers"),
            ("records-converts", "New Converts"),
            variant="pills",
            cls="mb-3",
        ),
        Div(
            TabPane(_record_rows(ctx, all_rows, suffix="all"), tab_id="records-all", active=True),
            TabPane(_record_rows(ctx, newcomer_rows, suffix="newcomers"), tab_id="records-newcomers"),
            TabPane(_record_rows(ctx, convert_rows, suffix="converts"), tab_id="records-converts"),
            cls="tab-content",
        ),
        **attrs,
    )



def register_church_data_finance_routes(app) -> None:
    @app.get("/church-data/finance")
    async def finance_page(request: Request, fund_type: str = "", location: str = "", method: str = "", date_from: str = "", date_to: str = "", include_pending: bool = False):
        ctx = active_scope_context(request, _cd.build_context(request))
        today = reporting_today()
        date_from = date_from or (today - datetime.timedelta(days=27)).isoformat()
        date_to = date_to or today.isoformat()
        body = await _church_data_loading_shell(
            request,
            ctx,
            title="Offerings and Tithes",
            subtitle="Record and review finance entries.",
            section_title="Finance overview",
            section_note="Offering, tithe, and payment records.",
            target_url=ctx.url_for("/church-data/finance/content", fund_type=fund_type, location=location, method=method, date_from=date_from, date_to=date_to, include_pending=str(include_pending).lower()),
        )
        return shell_layout(
            ctx,
            request_path=request.url.path,
            active_key="finance",
            title="Offerings and Tithes",
            subtitle="Offering, tithe, and payment records.",
            primary_action=None,
            content=body,
            show_shell_intro=False,
        )

    @app.get("/church-data/finance/content")
    async def finance_content(request: Request, fund_type: str = "", location: str = "", method: str = "", date_from: str = "", date_to: str = "", include_pending: bool = False):
        ctx = active_scope_context(request, _cd.build_context(request))
        today = reporting_today()
        date_from = date_from or (today - datetime.timedelta(days=27)).isoformat()
        date_to = date_to or today.isoformat()
        locations, source_rows = await asyncio.gather(
            _cd._scope_locations(request, ctx),
            _load_finance_rows(request, ctx, fund_type=fund_type, location=location, method=method),
        )
        stats = _finance_window_stats(source_rows, date_from=date_from, date_to=date_to)
        table = await _finance_table(
            request, ctx, fund_type=fund_type, location=location, method=method,
            date_from=date_from, date_to=date_to, include_pending=include_pending,
            source_rows=source_rows,
        )
        filter_form = Form(
            *hidden_context_inputs(ctx),
            filter_field(
                "Fund type",
                Select(
                    Option("All fund types", value=""),
                    *[Option(name.title(), value=name, selected=fund_type == name) for name in FUND_TYPES],
                    name="fund_type",
                    cls="form-select",
                ),
                field_id="finance-fund-type",
            ),
            filter_field(
                "Payment method",
                Select(
                    Option("All payment methods", value=""),
                    *[Option(name, value=name, selected=method == name) for name in PAYMENT_METHODS],
                    name="method",
                    cls="form-select",
                ),
                field_id="finance-method",
            ),
            filter_field(
                "Location",
                Select(
                    Option("All locations", value=""),
                    *[Option(row["label"], value=row["value"], selected=location == row["value"]) for row in locations],
                    name="location",
                    cls="form-select",
                ),
                field_id="finance-location",
            ),
            filter_field("From", Input(type="date", name="date_from", value=date_from, cls="form-control"), field_id="finance-date-from"),
            filter_field("To", Input(type="date", name="date_to", value=date_to, cls="form-control"), field_id="finance-date-to"),
            Label(Input(type="checkbox", name="include_pending", value="true", checked=include_pending), " Include pending entries", cls="form-check-label d-flex align-items-center gap-2"),
            Button("Apply filters", variant="primary", type="submit"),
            hx_get=ctx.url_for("/church-data/finance/list"),
            hx_target="#finance-results",
            hx_swap="outerHTML",
            hx_trigger="change from:select, change from:input[type=checkbox], submit",
            cls="admin-filter-grid",
        )
        return section_card(
            "Finance overview",
            "Offering, tithe, and payment records.",
            source_intake_notice("Tithe and offering entries"),
            stats,
            filter_form,
            table,
        )

    @app.get("/church-data/finance/list")
    async def finance_list(request: Request, fund_type: str = "", location: str = "", method: str = "", date_from: str = "", date_to: str = "", include_pending: bool = False):
        ctx = active_scope_context(request, _cd.build_context(request))
        rows = await _load_finance_rows(request, ctx, fund_type=fund_type, location=location, method=method)
        stats = _finance_window_stats(rows, date_from=date_from, date_to=date_to, oob=True)
        table = await _finance_table(
            request, ctx, fund_type=fund_type, location=location, method=method,
            date_from=date_from, date_to=date_to, include_pending=include_pending,
            source_rows=rows, results_id="finance-results-content",
        )
        return Div(stats, table, id="finance-results")

    @app.get("/church-data/finance/new")
    async def new_finance_form(request: Request):
        return source_intake_notice("Tithe and offering entries")

    @app.post("/church-data/finance/create")
    async def create_finance(request: Request):
        return reject_source_submission()

    async def _render_finance_drawer(request: Request, entry_id: str):
        ctx = _cd.build_context(request)
        try:
            row = await ChurchDataService.get_finance_entry(request, ctx, entry_id)
        except BackendClientError as exc:
            return P(f"Could not load this finance entry right now: {exc}", cls="text-muted")
        if row is None:
            return P("Finance entry not found.", cls="text-muted")
        audit = []
        if ctx.has_permission("offerings:read") and await ChurchDataService.live_enabled(request):
            try:
                audit = await ChurchDataService.finance_audit_history(request, entry_id)
            except BackendClientError as exc:
                return P(f"Finance details loaded, but audit history could not be loaded: {exc}", cls="text-muted")
        review_form = ""
        if row.get("status") in {"pending", "corrected"} and ctx.has_permission("offerings:review"):
            review_form = Form(
                P("Returning sends the entry back to its submitter and opens a fresh 24-hour edit window. Rejection is final.", cls="small text-muted"),
                Textarea(name="note", placeholder="Review note or correction instructions", cls="form-control", rows="3"),
                Div(
                    Button("Approve", type="submit", name="decision", value="approved", variant="success", size="md"),
                    Button("Return for correction", type="submit", name="decision", value="returned", variant="outline-warning", size="md"),
                    Button("Reject", type="submit", name="decision", value="rejected", variant="outline-danger", size="md"),
                    cls="d-flex gap-2 mt-2",
                ),
                hx_post=ctx.url_for(f"/church-data/finance/{entry_id}/review"),
                hx_target="#detail-drawer-body",
                hx_swap="innerHTML",
                cls="border rounded p-3 mt-3",
            )
        correction_form = ""
        if row.get("status") != "reversed" and ctx.has_permission("offerings:update"):
            correction_form = Form(
                H4("Correct entry", cls="h6 fw-semibold"),
                P("Corrections require a reason and return the entry to pending review.", cls="small text-muted"),
                Input(type="number", name="amount", min="0.01", step="0.01", placeholder=f"Amount (current {row['amount']:.2f})", cls="form-control mb-2"),
                Select(Option("Keep fund type", value=""), Option("Offering", value="offering"), Option("Tithe", value="tithe"), cls="form-select mb-2", name="fund_type"),
                Select(Option("Keep payment method", value=""), *[Option(label, value=value) for value, label in (("cash", "Cash"), ("bank_transfer", "Bank Transfer"), ("mobile_money", "Mobile Money"), ("check", "Check"))], cls="form-select mb-2", name="payment_method"),
                Textarea(name="note", placeholder="Replacement submitter note (optional)", cls="form-control mb-2", rows="2"),
                Textarea(name="reason", placeholder="Correction reason (minimum 20 characters)", cls="form-control", rows="3", required=True),
                Button("Submit correction", type="submit", variant="outline-primary", size="md", cls="mt-2"),
                hx_post=ctx.url_for(f"/church-data/finance/{entry_id}/correction"),
                hx_target="#detail-drawer-body",
                hx_swap="innerHTML",
                cls="border rounded p-3 mt-3",
            )
        reversal_form = ""
        if row.get("status") == "approved" and ctx.has_permission("offerings:update"):
            reversal_form = Form(
                H4("Reverse approved entry", cls="h6 fw-semibold"),
                P("Reversal removes this amount from approved totals and is permanently recorded in the audit history. The original entry is retained.", cls="small text-muted"),
                Textarea(name="reason", placeholder="Reversal reason (minimum 20 characters)", cls="form-control", rows="3", required=True),
                Button("Reverse entry", type="submit", variant="outline-danger", size="md", cls="mt-2"),
                hx_post=ctx.url_for(f"/church-data/finance/{entry_id}/reverse"),
                hx_target="#detail-drawer-body",
                hx_swap="innerHTML",
                cls="border border-danger-subtle rounded p-3 mt-3",
            )
        return Div(
            H3(row["event_title"], cls="h5 fw-semibold"),
            P(f"{row['location']} - event date {row.get('entry_date') or row['date']}", cls="text-muted"),
            Div(
                P(format_naira(row["amount"]), cls="display-6 fw-semibold mb-2"),
                Div(_fund_badge(row["fund_type"]), _method_badge(row["method"]), status_badge(row.get("status") or "unknown"), cls="d-flex flex-wrap gap-2"),
                cls="drawer-note-box mb-3",
            ),
            Div(
                Div(P("Entered by", cls="small text-muted mb-1"), P(row["submitted_by"], cls="fw-semibold mb-0")),
                Div(P("Entry date / created", cls="small text-muted mb-1"), P(f"{row.get('entry_date') or '—'} / {row.get('created_at') or '—'}", cls="fw-semibold mb-0")),
                Div(P("Reviewed by / at", cls="small text-muted mb-1"), P(f"{row.get('reviewed_by_id') or 'Not reviewed'} / {row.get('reviewed_at') or '—'}", cls="fw-semibold mb-0")),
                Div(P("Review note", cls="small text-muted mb-1"), P(row.get("review_note") or "No review note.", cls="fw-semibold mb-0")),
                Div(P("Submitter note", cls="small text-muted mb-1"), P(row.get("notes") or "No note added.", cls="fw-semibold mb-0")),
                cls="drawer-meta-grid",
            ),
            review_form,
            correction_form,
            reversal_form,
            Div(
                H4("Review and correction history", cls="h6 fw-semibold mt-4"),
                *[
                    Div(
                        P(f"{str(item.get('action') or 'action').replace('_', ' ').title()} · {item.get('created_at') or ''}", cls="fw-semibold mb-1"),
                        P(item.get("reason") or "No reason supplied.", cls="small mb-1"),
                        P(f"Actor: {item.get('actor_id') or 'Unknown'}", cls="small text-muted mb-0"),
                        cls="border rounded p-2 mb-2",
                    )
                    for item in audit
                ] or [P("No review or correction history.", cls="small text-muted")],
            ) if ctx.has_permission("offerings:read") else "",
        )

    @app.get("/church-data/finance/{entry_id}/drawer")
    async def finance_drawer(request: Request, entry_id: str):
        return await _render_finance_drawer(request, entry_id)

    @app.post("/church-data/finance/{entry_id}/review")
    async def finance_review_action(request: Request, entry_id: str):
        ctx = _cd.build_context(request)
        if not ctx.has_permission("offerings:review"):
            return P("You do not have permission to review finance entries.", cls="text-danger")
        form = await request.form()
        decision = str(form.get("decision") or "")
        note = str(form.get("note") or "").strip()
        if decision not in {"approved", "rejected", "returned"}:
            return P("Choose approve or reject.", cls="text-danger")
        if decision == "rejected" and len(note) < 20:
            return P("A rejection reason must contain at least 20 characters.", cls="text-danger")
        try:
            if decision == "returned":
                await ChurchDataService.return_finance(request, entry_id, note or "Please review and correct this offering.")
            else:
                await ChurchDataService.review_finance(request, entry_id, decision=decision, note=note)
            drawer = await _render_finance_drawer(request, entry_id)
            return simple_toast_response(
                (drawer, await _finance_stats(request, ctx, oob=True), await _finance_table(request, ctx, oob=True)),
                f"Finance entry {decision}.", title="Finance review saved",
            )
        except BackendClientError as exc:
            return P(f"Finance review was not saved: {exc}", cls="text-danger")

    @app.post("/church-data/finance/{entry_id}/correction")
    async def finance_correction_action(request: Request, entry_id: str):
        ctx = _cd.build_context(request)
        if not ctx.has_permission("offerings:update"):
            return P("You do not have permission to correct finance entries.", cls="text-danger")
        form = await request.form()
        reason = str(form.get("reason") or "").strip()
        if len(reason) < 20:
            return P("A correction reason must contain at least 20 characters.", cls="text-danger")
        payload = {"reason": reason}
        for field in ("fund_type", "payment_method"):
            value = str(form.get(field) or "").strip()
            if value:
                payload[field] = value
        amount = str(form.get("amount") or "").strip()
        if amount:
            try:
                parsed_amount = Decimal(amount)
            except InvalidOperation:
                return P("Enter a valid amount with no more than two decimal places.", cls="text-danger")
            if parsed_amount <= 0 or parsed_amount.quantize(Decimal("0.01")) != parsed_amount:
                return P("Enter a positive amount with no more than two decimal places.", cls="text-danger")
            payload["amount"] = str(parsed_amount)
        note = str(form.get("note") or "").strip()
        if note:
            payload["note"] = note
        if len(payload) == 1:
            return P("Change at least one finance field before submitting a correction.", cls="text-danger")
        try:
            await ChurchDataService.correct_finance(request, entry_id, payload)
            drawer = await _render_finance_drawer(request, entry_id)
            return simple_toast_response(
                (drawer, await _finance_stats(request, ctx, oob=True), await _finance_table(request, ctx, oob=True)),
                "The corrected entry is pending review.", title="Finance correction saved", variant="warning",
            )
        except BackendClientError as exc:
            return P(f"Finance correction was not saved: {exc}", cls="text-danger")

    @app.post("/church-data/finance/{entry_id}/reverse")
    async def finance_reversal_action(request: Request, entry_id: str):
        ctx = _cd.build_context(request)
        if not ctx.has_permission("offerings:update"):
            return P("You do not have permission to reverse finance entries.", cls="text-danger")
        form = await request.form()
        reason = str(form.get("reason") or "").strip()
        if len(reason) < 20:
            return P("A reversal reason must contain at least 20 characters.", cls="text-danger")
        try:
            await ChurchDataService.reverse_finance(request, entry_id, reason)
            drawer = await _render_finance_drawer(request, entry_id)
            return simple_toast_response(
                (drawer, await _finance_stats(request, ctx, oob=True), await _finance_table(request, ctx, oob=True)),
                "The approved amount has been reversed and removed from approved totals.",
                title="Finance entry reversed", variant="warning",
            )
        except BackendClientError as exc:
            return P(f"Finance reversal was not saved: {exc}", cls="text-danger")

    @app.get("/church-data/newcomers")
    async def newcomers_page(request: Request, search: str = "", status: str = "", location: str = "", gender: str = ""):
        ctx = active_scope_context(request, _cd.build_context(request))
        body = await _church_data_loading_shell(
            request,
            ctx,
            title="Newcomers and Converts",
            subtitle="Track newcomer and convert follow-up.",
            section_title="Follow-up records",
            section_note="Newcomer and convert records.",
            target_url=ctx.url_for("/church-data/newcomers/content", search=search, status=status, location=location, gender=gender),
        )
        return shell_layout(
            ctx,
            request_path=request.url.path,
            active_key="newcomers",
            title="Newcomers and Converts",
            subtitle="Follow-up tracking for people newly attending or newly converted.",
            primary_action=None,
            content=body,
            show_shell_intro=False,
        )

    @app.get("/church-data/newcomers/content")
    async def newcomers_content(request: Request, search: str = "", status: str = "", location: str = "", gender: str = ""):
        ctx = active_scope_context(request, _cd.build_context(request))
        if _scope_level_number(ctx) <= 3:
            analytics = await DashboardService.newcomer_analytics(request, ctx)
            return Div(
                section_card(
                    "Privacy-protected summary",
                    "Person-level names and contact details are available only at Group and Location scope.",
                    Div(
                        await _summary_grid([
                            ("Newcomers", str(analytics.get("newcomers_total", 0)), "Count in this scope", "person-plus"),
                            ("Converts", str(analytics.get("converts_total", 0)), "Count in this scope", "people"),
                            ("Male", str(analytics.get("male", 0)), "Recorded gender", "person"),
                            ("Female", str(analytics.get("female", 0)), "Recorded gender", "person"),
                        ], grid_id="newcomer-privacy-summary", grid_cls="counts-stat-grid"),
                        P("Individual records are intentionally withheld at Region and State scope.", cls="small text-muted mb-0 mt-2"),
                    ),
                ),
                id="newcomer-page-content",
            )
        locations, workspace = await asyncio.gather(
            _cd._scope_locations(request, ctx),
            _cd._records_workspace(request, ctx, search=search, status=status, location=location, gender=gender),
        )
        filter_form = Form(
            *hidden_context_inputs(ctx),
            filter_field(
                "Search records",
                Input(
                    type="search",
                    name="search",
                    value=search,
                    placeholder="Search person, phone, service or location",
                    cls="form-control",
                ),
                field_id="records-search",
            ),
            filter_field(
                "Follow-up status",
                Select(
                    Option("All follow-up status", value=""),
                    *[
                        Option(name.replace("_", " ").title(), value=name, selected=status == name)
                        for name in RECORD_STATUSES
                    ],
                    name="status",
                    cls="form-select",
                ),
                field_id="records-status",
            ),
            filter_field(
                "Gender",
                Select(
                    Option("All gender", value=""),
                    *[Option(name, value=name, selected=gender == name) for name in RECORD_GENDERS],
                    name="gender",
                    cls="form-select",
                ),
                field_id="records-gender",
            ),
            filter_field(
                "Location",
                Select(
                    Option("All locations", value=""),
                    *[Option(row["label"], value=row["value"], selected=location == row["value"]) for row in locations],
                    name="location",
                    cls="form-select",
                ),
                field_id="records-location",
            ),
            hx_get=ctx.url_for("/church-data/newcomers/list"),
            hx_target="#records-results",
            hx_swap="outerHTML",
            hx_trigger="keyup changed delay:350ms from:input, change from:select",
            cls="admin-filter-grid",
        )
        return section_card(
            "Follow-up records",
            "Newcomer and convert records.",
            source_intake_notice("Newcomer and convert registrations"),
            filter_form,
            workspace,
        )

    @app.get("/church-data/newcomers/list")
    async def newcomers_list(request: Request, search: str = "", status: str = "", location: str = "", gender: str = ""):
        ctx = active_scope_context(request, _cd.build_context(request))
        if _scope_level_number(ctx) <= 3:
            return P("Person-level records are available only at Group and Location scope.", cls="text-muted", role="status")
        return await _cd._records_workspace(request, ctx, search=search, status=status, location=location, gender=gender)

    @app.get("/church-data/newcomers/new")
    async def new_record_form(request: Request):
        return source_intake_notice("Newcomer and convert registrations")

    @app.post("/church-data/newcomers/create")
    async def create_record(request: Request):
        return reject_source_submission()

    @app.get("/church-data/newcomers/{record_id}/drawer")
    async def record_drawer(request: Request, record_id: str):
        ctx = active_scope_context(request, _cd.build_context(request))
        if _scope_level_number(ctx) <= 3:
            return P("Person-level details are available only at Group and Location scope.", cls="text-muted", role="status")
        row = await ChurchDataService.get_record(request, ctx, record_id) if await ChurchDataService.live_enabled(request) else STORE.get_record(record_id)
        if row is None:
            return P("Record not found.", cls="text-muted")
        return Div(
            H3(row["name"], cls="h5 fw-semibold"),
            P(f"{row['service']} - {row['location']}", cls="text-muted"),
            Div(
                Div(P("Phone", cls="small text-muted mb-1"), P(row["phone"], cls="fw-semibold mb-0")),
                Div(P("Type", cls="small text-muted mb-1"), status_badge(row["record_type"])),
                Div(P("Gender", cls="small text-muted mb-1"), P(row.get("gender", "-"), cls="fw-semibold mb-0")),
                Div(P("Follow-up", cls="small text-muted mb-1"), status_badge(row["status"])),
                Div(P("Assigned to", cls="small text-muted mb-1"), P(row["assigned_to"], cls="fw-semibold mb-0")),
                Div(P("Date added", cls="small text-muted mb-1"), P(row["date"], cls="fw-semibold mb-0")),
                cls="drawer-meta-grid",
            ),
            Div(
                H4("Notes", cls="h6 fw-semibold mb-2"),
                P(row.get("notes") or "No note added.", cls="mb-0"),
                cls="drawer-note-box mt-3",
            ),
        )

