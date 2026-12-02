from __future__ import annotations

from collections import Counter

from fasthtml.common import A, Div, Form, H3, Input, Option, P, Select, Span, Textarea
from starlette.requests import Request
from faststrap import Badge, Button, Icon, PlaceholderCard, Spinner

from ..backend import BackendClientError, format_scope_display_id
from ..auth_context import build_context
from ..communication import PeopleService, WorkflowService
from ..communication.active_scope import active_scope_context, scope_link
from ..components.feedback import simple_toast_response
from ..components.shell import hidden_context_inputs, primary_button, shell_layout
from ..components.ui import empty_state, filter_field as _filter_field, page_intro, page_stack, responsive_table, section_card, stat_card, status_badge
from ..mock_data import STORE, TODAY
from ..source_intake import reject_source_submission, source_intake_notice


ROLE_OPTIONS = [
    "Location Worker",
    "Location Admin",
    "Choir Admin",
    "Group Admin",
    "Region Pastor",
    "State Overseer",
]


def _direct_child_distribution(rows, ctx) -> list[tuple[str, int]]:
    """Group returned records by the immediate child path, never past one level."""
    scope_parts = [part for part in str(getattr(ctx, "current_scope_path", "") or "").split(".") if part]
    if len(scope_parts) >= 6:
        return []
    label_key = {3: "region", 4: "group", 5: "location"}.get(len(scope_parts), "")
    children: dict[str, dict[str, Any]] = {}
    for row in rows:
        path_parts = [part for part in str(row.get("path") or "").split(".") if part]
        if len(path_parts) <= len(scope_parts) or [part.lower() for part in path_parts[:len(scope_parts)]] != [part.lower() for part in scope_parts]:
            continue
        child_id = path_parts[len(scope_parts)]
        child = children.setdefault(child_id, {"name": "", "count": 0})
        child["count"] += 1
        fallback_label = format_scope_display_id(".".join(path_parts[: len(scope_parts) + 1])) or child_id
        child["name"] = child["name"] or str(row.get(label_key) or fallback_label)
    return sorted(((child["name"], child["count"]) for child in children.values()), key=lambda item: (-item[1], item[0].casefold()))

MARITAL_STATUS_OPTIONS = ["Single", "Married", "Widowed"]
MEMBER_STATUS_OPTIONS = ["active", "inactive", "transferred"]
WORKER_STATUS_REQUEST_OPTIONS = ["Active", "Inactive", "Suspended"]
OFFICIAL_ROLE_OPTIONS = [
    "Follow-up Coordinator",
    "Treasury Secretary",
    "Children Coordinator",
    "Campus Prayer Secretary",
    "Welfare Assistant",
    "Evangelism Secretary",
]

_FIELD_ACCOUNT_ROLE_KEYS = {"location_worker", "house_fellowship_leader", "fellowship_leader"}
_FIELD_ACCOUNT_ROLE_LABELS = {
    "location worker",
    "location worker / usher",
    "location usher",
    "group usher",
    "region usher",
    "state usher",
    "house fellowship leader",
    "fellowship leader",
}



async def _loading_results(target_id: str, *, hx_get: str, message: str) -> Div:
    return Div(
        Div(
            P(message, cls="text-muted mb-0"),
            cls="d-flex align-items-center gap-3",
        ),
        PlaceholderCard(animation="wave", show_image=False, cls="border-0 shadow-sm"),
        PlaceholderCard(animation="wave", show_image=False, cls="border-0 shadow-sm"),
        id=target_id,
        hx_get=hx_get,
        hx_trigger="load",
        hx_swap="outerHTML",
        cls="d-grid gap-3",
    )


async def _worker_mobile_card(ctx, worker):
    return Div(
        H3(worker["name"], cls="fw-bold mb-0 lh-sm"),
        P(f"{worker['unit']} • {worker['location']}", cls="text-muted mb-3"),
        Div(status_badge(worker["approval_status"]), status_badge(worker["status"]), cls="d-flex flex-wrap gap-1 mb-2"),
        Div(
            Button(
                "View details",
                variant="outline-primary",
                size="md",
                data_bs_toggle="offcanvas",
                data_bs_target="#detail-drawer",
                hx_get=ctx.url_for(f"/people/workers/{worker['worker_id']}/drawer"),
                hx_target="#detail-drawer-body",
                hx_swap="innerHTML",
                cls="w-100",
            ),
            cls="d-grid",
        ),
        cls="mobile-worker-card",
    )


async def _workers_table(request: Request, ctx, *, search: str = "", status: str = "", approval: str = "", oob: bool = False) -> Div:
    ctx = active_scope_context(request, ctx)
    rows = await PeopleService.list_workers(request, ctx, search=search, status=status, approval=approval)
    if not rows:
        attrs = {"id": "workers-results"}
        if oob:
            attrs["hx_swap_oob"] = "outerHTML:#workers-results"
        return Div(empty_state("people", "No workers match this filter", "Change the filters to see matching worker records."), **attrs)

    active_workers = sum(
        1 for worker in rows
        if worker.get("approval_status", "").strip().lower() == "approved"
        and worker.get("status", "").strip().lower() == "active"
    )
    inactive_or_other_workers = sum(
        1 for worker in rows
        if worker.get("approval_status", "").strip().lower() == "approved"
        and worker.get("status", "").strip().lower() != "active"
    )
    pending_review = sum(1 for worker in rows if worker.get("approval_status", "").strip().lower() in {"pending", "pending_verification"})
    units = Counter((worker.get("unit") or "").strip() or "Unit not recorded" for worker in rows)
    unit_list = Div(
        *[
            Div(Span(unit, cls="text-body"), Span(str(count), cls="fw-semibold text-body"), cls="d-flex justify-content-between gap-3 py-2 border-bottom")
            for unit, count in sorted(units.items(), key=lambda item: (-item[1], item[0].casefold()))
        ],
        cls="small",
    )
    child_distribution = _direct_child_distribution(rows, ctx)
    child_list = Div(
        *[
            Div(Span(name, cls="text-body"), Span(str(count), cls="fw-semibold text-body"), cls="d-flex justify-content-between gap-3 py-2 border-bottom")
            for name, count in child_distribution
        ],
        P("Children without matching worker records are not listed.", cls="small text-muted mb-0 mt-2") if child_distribution else P("This scope has no lower jurisdiction level, or no matching child records.", cls="small text-muted mb-0"),
        cls="small",
    )
    summary = Div(
        Div(
            stat_card("Workers shown", str(len(rows)), "Records matching these filters", "people", tone="primary"),
            stat_card("Active and approved", str(active_workers), "Eligible active workers", "person-check", tone="success"),
            stat_card("Inactive / other", str(inactive_or_other_workers), "Approved workers not marked active", "person-dash", tone="info"),
            stat_card("Pending review", str(pending_review), "Workers awaiting verification", "hourglass-split", tone="warning"),
            cls="people-summary-metrics mb-3",
        ),
        section_card("Unit distribution", "Groups are based on unit names recorded on these worker records.", unit_list),
        section_card("Workers shown by direct child", "Only the next level below this scope is listed; counts follow the current filters.", child_list),
        cls="mb-3",
    )

    desktop_rows = []
    mobile_cards = []
    for worker in rows:
        desktop_rows.append(
            [
                Div(P(worker["name"], cls="fw-semibold mb-1"), P(worker.get("public_code") or worker["user_id"], cls="small text-muted mb-0")),
                worker["location"],
                worker["unit"],
                status_badge(worker["approval_status"]),
                status_badge(worker["status"]),
                Div(
                    Button(
                        "View",
                        variant="outline-primary",
                        size="sm",
                        data_bs_toggle="offcanvas",
                        data_bs_target="#detail-drawer",
                        hx_get=ctx.url_for(f"/people/workers/{worker['worker_id']}/drawer"),
                        hx_target="#detail-drawer-body",
                        hx_swap="innerHTML",
                    ),
                ),
            ]
        )
        mobile_cards.append(await _worker_mobile_card(ctx, worker))
    table = responsive_table(
        ["Worker", "Location", "Unit", "Approval", "Status", "Action"],
        desktop_rows,
        mobile_cards,
        results_id="workers-results",
    )
    return Div(summary, table.children[0], table.children[1], id="workers-results", role="region", aria_label="Results", **({"hx_swap_oob": "outerHTML:#workers-results"} if oob else {}))


async def _worker_detail_panel(request: Request, ctx, worker):
    if await PeopleService.live_enabled(request):
        linked_user = await PeopleService.get_user_by_worker(request, ctx, worker["worker_id"])
        requests = [
            row
            for row in await WorkflowService.list_requests(request, ctx, request_type="all", status="all")
            if row.get("worker_id") == worker["worker_id"]
        ]
        visible_locations = [
            row.get("location_name") or row.get("location_id") or ""
            for row in await PeopleService.list_locations(request, ctx)
            if (row.get("location_name") or row.get("location_id") or "") != worker["location"]
        ]
    else:
        linked_user = STORE.get_user_by_worker(worker["worker_id"])
        requests = STORE.list_worker_requests(worker["worker_id"])
        visible_locations = [row["location"] for row in STORE.visible_locations(ctx.current_scope_path) if row["location"] != worker["location"]]
    account_action = (
        Button(
            "Open app account",
            variant="outline-primary",
            size="md",
            data_bs_toggle="offcanvas",
            data_bs_target="#detail-drawer",
            hx_get=ctx.url_for(f"/people/users/{linked_user['account_id']}/drawer"),
            hx_target="#detail-drawer-body",
            hx_swap="innerHTML",
        )
        if linked_user
        else Button(
            "Create app account",
            variant="primary",
            size="md",
            data_bs_toggle="offcanvas",
            data_bs_target="#form-drawer",
            hx_get=ctx.url_for(f"/people/workers/{worker['worker_id']}/account"),
            hx_target="#form-drawer-body",
            hx_swap="innerHTML",
        )
    )
    history_block = (
        Div(
            H3("Workflow history", cls="h6 fw-semibold mt-4 mb-3"),
            *[
                Div(
                    Div(
                        P(row["request_type"].replace("_", " ").title(), cls="fw-semibold mb-1"),
                        P(row["current_stage"], cls="small text-muted mb-0"),
                    ),
                    Div(
                        status_badge(row["status"]),
                        Button(
                            "Open",
                            variant="outline-primary",
                            size="md",
                            data_bs_toggle="offcanvas",
                            data_bs_target="#detail-drawer",
                            hx_get=ctx.url_for(f"/workflows/requests/{row['request_id']}/drawer"),
                            hx_target="#detail-drawer-body",
                            hx_swap="innerHTML",
                        ),
                        cls="d-grid gap-2",
                    ),
                    P(row["summary"], cls="small text-muted mb-0 mt-3"),
                    cls="drawer-note-box",
                )
                for row in requests[:3]
            ],
            cls="d-grid gap-3",
        )
        if requests
        else Div(
            H3("Workflow history", cls="h6 fw-semibold mt-4 mb-3"),
            P("No workflow requests have been raised for this worker.", cls="text-muted mb-0"),
        )
    )
    return Div(
        H3(worker["name"], cls="h5 fw-semibold"),
        P(f"{worker['unit']} - {worker['location']}", cls="text-muted"),
        Div(
            Div(P("Worker Code", cls="small text-muted mb-1"), P(worker.get("public_code") or worker["user_id"], cls="fw-semibold mb-0")),
            Div(P("Phone", cls="small text-muted mb-1"), P(worker["phone"], cls="fw-semibold mb-0")),
            Div(P("Approval", cls="small text-muted mb-1"), status_badge(worker["approval_status"])),
            Div(P("Status", cls="small text-muted mb-1"), status_badge(worker["status"])),
            Div(P("App account", cls="small text-muted mb-1"), P(linked_user["name"] if linked_user else "No account", cls="fw-semibold mb-0")),
            cls="drawer-meta-grid",
        ),
        Div(
            account_action,
            Button(
                "Suspend worker",
                variant="outline-danger",
                size="md",
                disabled=worker["status"].lower() == "suspended",
                data_bs_toggle="modal",
                data_bs_target="#confirm-modal",
                hx_get=ctx.url_for(f"/people/workers/{worker['worker_id']}/suspend"),
                hx_target="#confirm-modal-body",
                hx_swap="innerHTML",
            ),
            Button(
                "Transfer request",
                variant="outline-primary",
                size="md",
                data_bs_toggle="offcanvas",
                data_bs_target="#form-drawer",
                hx_get=ctx.url_for(f"/people/workers/{worker['worker_id']}/transfer"),
                hx_target="#form-drawer-body",
                hx_swap="innerHTML",
                disabled=not visible_locations,
            ),
            Button(
                "Status change",
                variant="outline-primary",
                size="md",
                data_bs_toggle="offcanvas",
                data_bs_target="#form-drawer",
                hx_get=ctx.url_for(f"/people/workers/{worker['worker_id']}/status-change"),
                hx_target="#form-drawer-body",
                hx_swap="innerHTML",
            ),
            Button(
                "Request removal",
                variant="outline-primary",
                size="md",
                data_bs_toggle="offcanvas",
                data_bs_target="#form-drawer",
                hx_get=ctx.url_for(f"/people/workers/{worker['worker_id']}/removal"),
                hx_target="#form-drawer-body",
                hx_swap="innerHTML",
            ),
            cls="d-grid gap-2 mt-3",
        ),
        history_block,
    )


from .people_users import _has_user_account_permission, _live_people_review_form, _live_role_selects, _user_mobile_card, _users_table

def register_people_routes(app) -> None:
    @app.get("/people")
    async def people_home(request: Request):
        ctx = active_scope_context(request, build_context(request))
        items = []
        destinations = [
            ("Workers", "workers:read", "/people/workers", "Workers and their approval status."),
            ("Members", "records:read", "/people/members", "Church member records."),
            ("Newcomers", "records:read", "/church-data/newcomers", "Newcomer follow-up."),
            ("Fellowships", "fellowship:read", "/fellowship", "Fellowship groups and activity."),
            ("App users", "users:read", "/people/users", "Accounts and access status."),
        ]
        for label, permission, href, description in destinations:
            allowed = (
                _has_user_account_permission(ctx, "users:read")
                if permission == "users:read"
                else ctx.has_permission(permission)
            )
            if allowed:
                items.append(
                    section_card(
                        label,
                        description,
                        Button("Open", variant="outline-primary", href=scope_link(ctx, href)),
                        cls="people-hub-card",
                    )
                )
        if ctx.level >= 3 and "organization" in ctx.visible_modules:
            items.append(
                section_card(
                    "Organization",
                    "Locations and hierarchy.",
                    Button("Open", variant="outline-primary", href=scope_link(ctx, "/organization")),
                    cls="people-hub-card",
                )
            )
        if ctx.level >= 3:
            items.append(
                section_card(
                    "Officials",
                    "Appointments and assigned scopes.",
                    Button("Open", variant="outline-primary", href=scope_link(ctx, "/people/officials")),
                    cls="people-hub-card",
                )
            )
        content = (
            Div(*items, cls="people-hub-grid")
            if items
            else empty_state("people", "No People pages available", "Your role has no People tasks in this scope.")
        )
        return shell_layout(
            ctx,
            request_path=request.url.path,
            active_key="people",
            title="People",
            subtitle="Choose a people task.",
            primary_action=None,
            content=content,
        )

    @app.get("/people/workers")
    async def workers_page(request: Request, search: str = "", status: str = "", approval: str = ""):
        ctx = active_scope_context(request, build_context(request))
        filter_status = status
        filter_approval = approval
        if status in ("Pending Verification", "pending_verification"):
            filter_approval = "pending_verification"
            filter_status = ""
        elif status == "approved":
            filter_approval = "approved"
            filter_status = "" 
        workers_results = await _loading_results(
            "workers-results",
            hx_get=ctx.url_for("/people/workers/list", search=search, status=status, approval=approval),
            message="Loading workers.",
        )
        filter_form = Form(
            *hidden_context_inputs(ctx),
            _filter_field(
                "Search workers",
                "workers-filter-search",
                Input(
                    type="search",
                    id="workers-filter-search",
                    name="search",
                    value=search,
                    placeholder="Search workers",
                    cls="form-control",
                ),
            ),
            _filter_field(
                "Status",
                "workers-filter-status",
                Select(
                    Option("All status", value=""),
                    Option("Active", value="Active", selected=status == "Active"),
                    Option("Pending Verification", value="Pending Verification", selected=status in ("Pending Verification", "pending_verification") or approval == "pending_verification"),
                    Option("Approved", value="approved", selected=status == "approved" or approval == "approved"),
                    Option("Inactive", value="Inactive", selected=status == "Inactive"),
                    Option("Suspended", value="Suspended", selected=status == "Suspended"),
                    id="workers-filter-status",
                    name="status",
                    cls="form-select",
                ),
            ),
            hx_get=ctx.url_for("/people/workers/list"),
            hx_target="#workers-results",
            hx_swap="outerHTML",
            hx_trigger="keyup changed delay:350ms from:input, change from:select",
            cls="admin-filter-grid",
        )
        body = page_stack(
            source_intake_notice("Worker registrations and routine updates"),
            section_card(
                "Workers directory",
                "Filter by name, unit, worker code, approval, or status.",
                filter_form,
                workers_results,
            ),
        )
        return shell_layout(
            ctx,
            request_path=request.url.path,
            active_key="workers",
            title="Workers",
            subtitle="Worker records and review actions.",
            primary_action=None,
            content=body,
            show_shell_intro=False,
        )

    @app.get("/people/workers/list")
    async def workers_list(request: Request, search: str = "", status: str = "", approval: str = ""):
        ctx = active_scope_context(request, build_context(request))
        filter_status = status
        filter_approval = approval
        if status in ("Pending Verification", "pending_verification"):
            filter_approval = "pending_verification"
            filter_status = ""
        elif status == "approved":
            filter_approval = "approved"
            filter_status = ""
        try:
            return await _workers_table(request, ctx, search=search, status=filter_status, approval=filter_approval)
        except BackendClientError as exc:
            return Div(empty_state("cloud-slash", "Live worker directory is unavailable", str(exc)), id="workers-results")

    @app.get("/people/workers/new")
    async def new_worker_drawer(request: Request):
        return source_intake_notice("Worker registrations")

    @app.post("/people/workers/create")
    async def create_worker(request: Request):
        return reject_source_submission()

    @app.get("/people/workers/{worker_id}/drawer")
    async def worker_drawer(request: Request, worker_id: str):
        ctx = build_context(request)
        try:
            worker = await PeopleService.get_worker(request, worker_id)
        except BackendClientError as exc:
            return P(f"Could not load worker right now: {exc}", cls="text-muted")
        if worker is None:
            return P("Worker not found.", cls="text-muted")
        if await PeopleService.live_enabled(request):
            linked_user = await PeopleService.get_user_by_worker(request, ctx, worker_id)
            live_actions = []
            if worker["approval_status"] == "pending_verification":
                live_actions.extend(
                    [
                        Button(
                            "Approve worker",
                            variant="primary",
                            size="md",
                            data_bs_toggle="modal",
                            data_bs_target="#confirm-modal",
                            hx_get=ctx.url_for(f"/people/workers/{worker_id}/review?action=approve"),
                            hx_target="#confirm-modal-body",
                            hx_swap="innerHTML",
                        ),
                        Button(
                            "Reject worker",
                            variant="outline-danger",
                            size="md",
                            data_bs_toggle="modal",
                            data_bs_target="#confirm-modal",
                            hx_get=ctx.url_for(f"/people/workers/{worker_id}/review?action=reject"),
                            hx_target="#confirm-modal-body",
                            hx_swap="innerHTML",
                        ),
                    ]
                )
            elif worker["approval_status"] == "approved":
                live_actions.extend(
                    [
                        Button(
                            "Transfer request",
                            variant="outline-primary",
                            size="md",
                            data_bs_toggle="offcanvas",
                            data_bs_target="#form-drawer",
                            hx_get=ctx.url_for(f"/people/workers/{worker_id}/transfer"),
                            hx_target="#form-drawer-body",
                            hx_swap="innerHTML",
                        ),
                        Button(
                            "Status change",
                            variant="outline-primary",
                            size="md",
                            data_bs_toggle="offcanvas",
                            data_bs_target="#form-drawer",
                            hx_get=ctx.url_for(f"/people/workers/{worker_id}/status-change"),
                            hx_target="#form-drawer-body",
                            hx_swap="innerHTML",
                        ),
                        Button(
                            "Request removal",
                            variant="outline-primary",
                            size="md",
                            data_bs_toggle="offcanvas",
                            data_bs_target="#form-drawer",
                            hx_get=ctx.url_for(f"/people/workers/{worker_id}/removal"),
                            hx_target="#form-drawer-body",
                            hx_swap="innerHTML",
                        ),
                    ]
                )
            if linked_user:
                live_actions.append(
                    Button(
                        "Open app account",
                        variant="outline-primary",
                        size="md",
                        data_bs_toggle="offcanvas",
                        data_bs_target="#detail-drawer",
                        hx_get=ctx.url_for(f"/people/users/{linked_user['account_id']}/drawer"),
                        hx_target="#detail-drawer-body",
                        hx_swap="innerHTML",
                    )
                )
            elif worker["approval_status"] == "approved":
                live_actions.append(
                    Button(
                        "Create app account",
                        variant="primary",
                        size="md",
                        data_bs_toggle="offcanvas",
                        data_bs_target="#form-drawer",
                        hx_get=ctx.url_for(f"/people/workers/{worker_id}/account"),
                        hx_target="#form-drawer-body",
                        hx_swap="innerHTML",
                    )
                )
            live_note = (
                "Approve or reject this worker here, then continue the wider lifecycle in Workflows."
                if worker["approval_status"] == "pending_verification"
                else "This worker can now raise live transfer, status-change, and removal requests."
            )
            return Div(
                H3(worker["name"], cls="h5 fw-semibold"),
                P(f"{worker['unit']} - {worker['location']}", cls="text-muted"),
                Div(
                    Div(P("Worker Code", cls="small text-muted mb-1"), P(worker.get("public_code") or worker["user_id"], cls="fw-semibold mb-0")),
                    Div(P("Phone", cls="small text-muted mb-1"), P(worker["phone"], cls="fw-semibold mb-0")),
                    Div(P("Email", cls="small text-muted mb-1"), P(worker.get("email") or "Not available", cls="fw-semibold mb-0")),
                    Div(P("Approval", cls="small text-muted mb-1"), status_badge(worker["approval_status"])),
                    Div(P("Status", cls="small text-muted mb-1"), status_badge(worker["status"])),
                    Div(P("Scope path", cls="small text-muted mb-1"), P(worker.get("path") or "Not available", cls="fw-semibold mb-0")),
                    Div(P("Review note", cls="small text-muted mb-1"), P(worker.get("rejection_reason") or "No review note recorded", cls="fw-semibold mb-0")),
                    cls="drawer-meta-grid",
                ),
                Div(
                    *live_actions,
                    P(live_note, cls="small text-muted mb-0"),
                    cls="d-grid gap-2 mt-3",
                ),
            )
        return await _worker_detail_panel(request, ctx, worker)

    @app.get("/people/workers/{worker_id}/review")
    async def worker_review_confirm(request: Request, worker_id: str, action: str = "approve"):
        ctx = build_context(request)
        if not await PeopleService.live_enabled(request):
            return P("Live worker review is only available in backend mode.", cls="text-muted")
        try:
            worker = await PeopleService.get_worker(request, worker_id)
        except BackendClientError as exc:
            return P(f"Could not load worker right now: {exc}", cls="text-muted")
        if worker is None:
            return P("Worker not found.", cls="text-muted")
        if action == "reject":
            return await _live_people_review_form(
                ctx,
                heading="Reject worker",
                subtitle=f"{worker['name']} will be marked as rejected until a fresh registration is made.",
                post_url=ctx.url_for(f"/people/workers/{worker_id}/review"),
                action="reject",
                submit_label="Reject worker",
                require_reason=True,
            )
        return await _live_people_review_form(
            ctx,
            heading="Approve worker",
            subtitle=f"{worker['name']} will become an approved worker.",
            post_url=ctx.url_for(f"/people/workers/{worker_id}/review"),
            action="approve",
            submit_label="Approve worker",
        )

    @app.post("/people/workers/{worker_id}/review")
    async def worker_review_action(request: Request, worker_id: str):
        form = await request.form()
        data = {key: str(value) for key, value in form.items()}
        ctx = build_context(request)
        action = data.get("action", "approve")
        try:
            worker = (
                await PeopleService.reject_worker(request, worker_id, data.get("reason", "").strip())
                if action == "reject"
                else await PeopleService.approve_worker(request, worker_id)
            )
        except BackendClientError as exc:
            return P(f"Could not save this worker review right now: {exc}", cls="text-muted")
        except Exception as exc:
            return P("Could not save this worker review right now.", cls="text-muted")
        if worker is None:
            return P("Worker not found.", cls="text-muted")
        refreshed = await _workers_table(request, ctx, oob=True)
        title = "Worker rejected" if action == "reject" else "Worker approved"
        message = "Worker review saved."
        body = (
            f"{worker['name']} is now marked as rejected."
            if action == "reject"
            else f"{worker['name']} is now approved and active."
        )
        variant = "warning" if action == "reject" else "success"
        return simple_toast_response(
            content=(Div(H3(title, cls="h5 fw-semibold"), P(body, cls="mb-0")), refreshed),
            message=message,
            variant=variant,
        )

    @app.get("/people/workers/{worker_id}/account")
    async def worker_account_drawer(request: Request, worker_id: str):
        ctx = build_context(request)
        if await PeopleService.live_enabled(request):
            try:
                worker = await PeopleService.get_worker(request, worker_id)
                live_roles = await PeopleService.list_assignable_roles(request)
                existing_user = await PeopleService.get_user_by_worker(request, ctx, worker_id)
            except BackendClientError as exc:
                return P(f"Could not load this account form right now: {exc}", cls="text-muted")
            if worker is None:
                return P("Worker not found.", cls="text-muted")
            if existing_user is not None:
                return Div(
                    H3("App account already exists", cls="h5 fw-semibold"),
                    P(f"{worker['name']} already has an app account.", cls="text-muted"),
                    Button(
                        "Open app account",
                        variant="outline-primary",
                        size="md",
                        data_bs_toggle="offcanvas",
                        data_bs_target="#detail-drawer",
                        hx_get=ctx.url_for(f"/people/users/{existing_user['account_id']}/drawer"),
                        hx_target="#detail-drawer-body",
                        hx_swap="innerHTML",
                        cls="w-100",
                    ),
                )
            return Form(
                *hidden_context_inputs(ctx),
                H3("Create app account", cls="h5 fw-semibold"),
                P(f"Create a backend user account for {worker['name']} using the worker's registered email address.", cls="text-muted"),
                Input(type="hidden", name="worker_id", value=worker["worker_id"]),
                Input(type="text", name="name", value=worker["name"], cls="form-control mb-3", readonly=True),
                Input(type="email", name="email_preview", value=worker.get("email") or "", cls="form-control mb-3", readonly=True),
                _live_role_selects(live_roles),
                Input(type="password", name="password", placeholder="Temporary password", cls="form-control mb-3", minlength="8", required=True),
                Button("Create user", variant="primary", type="submit", cls="w-100"),
                hx_post=ctx.url_for("/people/users/create"),
                hx_target="#form-drawer-body",
                hx_swap="innerHTML",
            )
        worker = STORE.get_worker(worker_id)
        if worker is None:
            return P("Worker not found.", cls="text-muted")
        existing_user = STORE.get_user_by_worker(worker_id)
        if existing_user is not None:
            return Div(
                H3("App account already exists", cls="h5 fw-semibold"),
                P(f"{worker['name']} already has an app account.", cls="text-muted"),
                Button(
                    "Open app account",
                    variant="outline-primary",
                    size="md",
                    data_bs_toggle="offcanvas",
                    data_bs_target="#detail-drawer",
                    hx_get=ctx.url_for(f"/people/users/{existing_user['account_id']}/drawer"),
                    hx_target="#detail-drawer-body",
                    hx_swap="innerHTML",
                    cls="w-100",
                ),
            )
        return Form(
            *hidden_context_inputs(ctx),
            H3("Create app account", cls="h5 fw-semibold"),
            P(f"Start access from the worker record so the linked account stays easy to track for {worker['name']}.", cls="text-muted"),
            Input(type="hidden", name="worker_id", value=worker["worker_id"]),
            Input(type="text", name="name", value=worker["name"], cls="form-control mb-3", readonly=True),
            Div(
                Input(type="text", name="phone", value=worker["phone"], cls="form-control", readonly=True),
                Select(
                    *([Option("Select role", value="")] + [Option(role, value=role) for role in ROLE_OPTIONS]),
                    name="role",
                    cls="form-select",
                    required=True,
                ),
                cls="drawer-two-up mb-3",
            ),
            Input(type="text", name="location", value=worker["location"], cls="form-control mb-3", readonly=True),
            Button("Create user", variant="primary", type="submit", cls="w-100"),
            hx_post=ctx.url_for("/people/users/create"),
            hx_target="#form-drawer-body",
            hx_swap="innerHTML",
        )

    @app.get("/people/workers/{worker_id}/suspend")
    async def suspend_worker_confirm(request: Request, worker_id: str):
        ctx = build_context(request)
        try:
            worker = await PeopleService.get_worker(request, worker_id) if await PeopleService.live_enabled(request) else STORE.get_worker(worker_id)
        except BackendClientError as exc:
            return P(f"Could not load worker right now: {exc}", cls="text-muted")
        if worker is None:
            return P("Worker not found.", cls="text-muted")
        return Form(
            *hidden_context_inputs(ctx),
            H3("Suspend worker", cls="h5 fw-semibold"),
            P(worker["name"], cls="text-muted"),
            Textarea(name="note", placeholder="Add a short reason for the suspension record", cls="form-control mb-3", rows="4"),
            Button("Suspend worker", variant="danger", type="submit", cls="w-100"),
            hx_post=ctx.url_for(f"/people/workers/{worker_id}/suspend"),
            hx_target="#confirm-modal-body",
            hx_swap="innerHTML",
        )

    @app.post("/people/workers/{worker_id}/suspend")
    async def suspend_worker(request: Request, worker_id: str):
        form = await request.form()
        data = {key: str(value) for key, value in form.items()}
        ctx = build_context(request)
        try:
            worker = (
                await PeopleService.suspend_worker(request, worker_id, data.get("note", "").strip())
                if await PeopleService.live_enabled(request)
                else STORE.suspend_worker(worker_id, actor_name=ctx.profile.user_name, note=data.get("note", ""))
            )
        except BackendClientError as exc:
            return P(f"Could not suspend this worker right now: {exc}", cls="text-muted")
        if worker is None:
            return P("Worker not found.", cls="text-muted")
        refreshed = await _workers_table(request, ctx, oob=True)
        return simple_toast_response(
            content=(
                Div(H3("Worker suspended", cls="h5 fw-semibold"), P(f"{worker['name']} is now marked as suspended.", cls="mb-0")),
                refreshed,
            ),
            message="Worker suspended.",
            variant="warning",
        )

    @app.get("/people/workers/{worker_id}/removal")
    async def worker_removal_drawer(request: Request, worker_id: str):
        ctx = build_context(request)
        try:
            worker = await PeopleService.get_worker(request, worker_id) if await PeopleService.live_enabled(request) else STORE.get_worker(worker_id)
        except BackendClientError as exc:
            return P(f"Could not load worker right now: {exc}", cls="text-muted")
        if worker is None:
            return P("Worker not found.", cls="text-muted")
        return Form(
            *hidden_context_inputs(ctx),
            H3("Request worker removal", cls="h5 fw-semibold"),
            P(f"{worker['name']} - {worker['unit']} - {worker['location']}", cls="text-muted"),
            Input(type="hidden", name="worker_id", value=worker_id),
            Input(type="hidden", name="request_type", value="removal_request"),
            Textarea(name="reason", placeholder="State clearly why this worker should be removed", cls="form-control mb-3", rows="5", required=True),
            Button("Submit request", variant="primary", type="submit", cls="w-100"),
            hx_post=ctx.url_for(f"/people/workers/{worker_id}/removal"),
            hx_target="#form-drawer-body",
            hx_swap="innerHTML",
        )

    @app.post("/people/workers/{worker_id}/removal")
    async def create_worker_removal_request(request: Request, worker_id: str):
        form = await request.form()
        data = {key: str(value) for key, value in form.items()}
        ctx = build_context(request)
        try:
            request_row = (
                await WorkflowService.create_request(
                    request,
                    ctx,
                    request_type="removal_request",
                    worker_id=worker_id,
                    reason=data.get("reason", "").strip(),
                )
                if await PeopleService.live_enabled(request)
                else STORE.add_request({**data, "worker_id": worker_id, "request_type": "removal_request"}, requester_name=ctx.profile.user_name)
            )
        except BackendClientError as exc:
            return P(f"Could not submit this removal request right now: {exc}", cls="text-muted")
        return simple_toast_response(
            content=Div(H3("Removal request submitted", cls="h5 fw-semibold"), P(f"Removal request for {request_row['worker_name']} is now in the workflow queue.", cls="mb-0")),
            message="Removal request submitted.",
            variant="success",
        )

    @app.get("/people/workers/{worker_id}/transfer")
    async def worker_transfer_drawer(request: Request, worker_id: str):
        ctx = build_context(request)
        try:
            worker = await PeopleService.get_worker(request, worker_id) if await PeopleService.live_enabled(request) else STORE.get_worker(worker_id)
        except BackendClientError as exc:
            return P(f"Could not load worker right now: {exc}", cls="text-muted")
        if worker is None:
            return P("Worker not found.", cls="text-muted")
        destination_locations = (
            [row for row in await PeopleService.list_locations(request, ctx) if row["location_id"] != worker.get("location_id")]
            if await PeopleService.live_enabled(request)
            else [{"location_id": row["location"], "location_name": row["location"]} for row in STORE.visible_locations(ctx.current_scope_path) if row["location"] != worker["location"]]
        )
        if not destination_locations:
            return P("No other destination locations are available.", cls="text-muted")
        return Form(
            *hidden_context_inputs(ctx),
            H3("Create transfer request", cls="h5 fw-semibold"),
            P(f"{worker['name']} - {worker['unit']} - {worker['location']}", cls="text-muted"),
            Input(type="hidden", name="worker_id", value=worker_id),
            Input(type="hidden", name="request_type", value="transfer_request"),
            Select(
                Option("Select destination location", value=""),
                *[Option(row["location_name"], value=row["location_id"]) for row in destination_locations],
                name="destination_location",
                cls="form-select mb-3",
                required=True,
            ),
            Textarea(name="reason", placeholder="Explain why this transfer is needed", cls="form-control mb-3", rows="5", required=True),
            Button("Submit transfer", variant="primary", type="submit", cls="w-100"),
            hx_post=ctx.url_for(f"/people/workers/{worker_id}/transfer"),
            hx_target="#form-drawer-body",
            hx_swap="innerHTML",
        )

    @app.post("/people/workers/{worker_id}/transfer")
    async def create_worker_transfer_request(request: Request, worker_id: str):
        form = await request.form()
        data = {key: str(value) for key, value in form.items()}
        ctx = build_context(request)
        try:
            request_row = (
                await WorkflowService.create_request(
                    request,
                    ctx,
                    request_type="transfer_request",
                    worker_id=worker_id,
                    reason=data.get("reason", "").strip(),
                    destination_location_id=data.get("destination_location", "").strip(),
                )
                if await PeopleService.live_enabled(request)
                else STORE.add_request({**data, "worker_id": worker_id, "request_type": "transfer_request"}, requester_name=ctx.profile.user_name)
            )
        except BackendClientError as exc:
            return P(f"Could not submit this transfer request right now: {exc}", cls="text-muted")
        return simple_toast_response(
            content=Div(H3("Transfer request submitted", cls="h5 fw-semibold"), P(f"Transfer request for {request_row['worker_name']} is now in the workflow queue.", cls="mb-0")),
            message="Transfer request submitted.",
            variant="success",
        )

    @app.get("/people/workers/{worker_id}/status-change")
    async def worker_status_change_drawer(request: Request, worker_id: str):
        ctx = build_context(request)
        try:
            worker = await PeopleService.get_worker(request, worker_id) if await PeopleService.live_enabled(request) else STORE.get_worker(worker_id)
        except BackendClientError as exc:
            return P(f"Could not load worker right now: {exc}", cls="text-muted")
        if worker is None:
            return P("Worker not found.", cls="text-muted")
        return Form(
            *hidden_context_inputs(ctx),
            H3("Create status change request", cls="h5 fw-semibold"),
            P(f"{worker['name']} - {worker['unit']} - {worker['location']}", cls="text-muted"),
            Input(type="hidden", name="worker_id", value=worker_id),
            Input(type="hidden", name="request_type", value="status_change"),
            Select(
                Option("Select new status", value=""),
                *[Option(status, value=status) for status in WORKER_STATUS_REQUEST_OPTIONS if status != worker["status"]],
                name="new_status",
                cls="form-select mb-3",
                required=True,
            ),
            Textarea(name="reason", placeholder="Explain why this status should change", cls="form-control mb-3", rows="5", required=True),
            Button("Submit status change", variant="primary", type="submit", cls="w-100"),
            hx_post=ctx.url_for(f"/people/workers/{worker_id}/status-change"),
            hx_target="#form-drawer-body",
            hx_swap="innerHTML",
        )

    @app.post("/people/workers/{worker_id}/status-change")
    async def create_worker_status_change_request(request: Request, worker_id: str):
        form = await request.form()
        data = {key: str(value) for key, value in form.items()}
        ctx = build_context(request)
        try:
            request_row = (
                await WorkflowService.create_request(
                    request,
                    ctx,
                    request_type="status_change",
                    worker_id=worker_id,
                    reason=data.get("reason", "").strip(),
                    new_status=data.get("new_status", "").strip(),
                )
                if await PeopleService.live_enabled(request)
                else STORE.add_request({**data, "worker_id": worker_id, "request_type": "status_change"}, requester_name=ctx.profile.user_name)
            )
        except BackendClientError as exc:
            return P(f"Could not submit this status change right now: {exc}", cls="text-muted")
        return simple_toast_response(
            content=Div(H3("Status change submitted", cls="h5 fw-semibold"), P(f"Status change request for {request_row['worker_name']} is now in the workflow queue.", cls="mb-0")),
            message="Status change request submitted.",
            variant="success",
        )

    @app.get("/people/workers/import")
    async def workers_import_form(request: Request):
        return source_intake_notice("Bulk worker registrations")

    @app.post("/people/workers/import/preview")
    async def workers_import_preview_route(request: Request):
        return reject_source_submission()

    @app.post("/people/workers/import/commit")
    async def workers_import_commit_route(request: Request):
        return reject_source_submission()

    from .people_members import register_people_member_routes
    from .people_users import register_people_user_routes
    register_people_member_routes(app)
    register_people_user_routes(app)
