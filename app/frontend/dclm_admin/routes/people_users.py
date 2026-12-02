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



from . import people as _people

def _has_user_account_permission(ctx, permission: str) -> bool:
    """Require both the named permission and a non-field staff persona.

    Some authenticated identities map to a broad location-level profile key;
    the signed-in role label must therefore also exclude field users.
    """
    profile = getattr(ctx, "profile", None)
    key = str(getattr(profile, "key", "") or "").strip().lower()
    label = " ".join(str(getattr(profile, "role_label", "") or "").strip().lower().split())
    is_field_role = (
        getattr(ctx, "level", 0) < 2
        or key in _FIELD_ACCOUNT_ROLE_KEYS
        or label in _FIELD_ACCOUNT_ROLE_LABELS
        or label.endswith(" usher")
        or label.endswith(" worker")
    )
    return not is_field_role and bool(ctx.has_permission(permission))


def _user_account_access_refusal() -> Div:
    return Div(
        empty_state(
            "shield-lock",
            "User management not available",
            "User account management is restricted to administrative staff.",
        ),
        role="alert",
    )



async def _user_mobile_card(ctx, user):
    user_code = user.get("public_code") or user.get("phone") or "No Code"
    loc_display = user.get("location_display") or user.get("location") or "No Location"
    return Div(
        H3(user["name"], cls="fw-bold mb-0 lh-sm"),
        P(f"{user_code} • {loc_display}", cls="text-muted small mb-2"),
        Div(*[status_badge(role) for role in user["roles"]], cls="d-flex flex-wrap gap-1 mb-2"),
        Div(status_badge(user["approval_status"]), status_badge(user["status"]), cls="d-flex flex-wrap gap-1 mb-2"),
        Div(
            Button(
                "View details",
                variant="outline-primary",
                size="md",
                data_bs_toggle="offcanvas",
                data_bs_target="#detail-drawer",
                hx_get=ctx.url_for(f"/people/users/{user['account_id']}/drawer"),
                hx_target="#detail-drawer-body",
                hx_swap="innerHTML",
                cls="w-100",
            ),
            cls="d-grid",
        ),
        cls="mobile-worker-card",
    )


async def _live_people_review_form(ctx, *, heading: str, subtitle: str, post_url: str, action: str, submit_label: str, require_reason: bool = False):
    fields = [
        *hidden_context_inputs(ctx),
        Input(type="hidden", name="action", value=action),
        H3(heading, cls="h5 fw-semibold"),
        P(subtitle, cls="text-muted"),
    ]
    if require_reason:
        fields.append(
            Textarea(
                name="reason",
                placeholder="Add a clear reason so the worker or pastor can understand the decision",
                cls="form-control mb-3",
                rows="4",
                minlength="10",
                required=True,
            )
        )
    fields.extend(
        [
            Button(submit_label, variant="primary" if action == "approve" else "danger", type="submit", cls="w-100"),
        ]
    )
    return Form(*fields, hx_post=post_url, hx_target="#confirm-modal-body", hx_swap="innerHTML")


async def _live_role_selects(role_rows, *, primary_name: str = "role_primary", secondary_name: str = "role_secondary", primary_value: str = "", secondary_value: str = ""):
    return Div(
        Select(
            *([Option("Select primary role", value="")] + [Option(role["role_name"], value=str(role["id"]), selected=str(role["id"]) == primary_value) for role in role_rows]),
            name=primary_name,
            cls="form-select",
            required=True,
        ),
        Select(
            *([Option("No support role", value="")] + [Option(role["role_name"], value=str(role["id"]), selected=str(role["id"]) == secondary_value) for role in role_rows]),
            name=secondary_name,
            cls="form-select",
        ),
        cls="drawer-two-up mb-3",
    )


async def _users_table(request: Request, ctx, *, search: str = "", approval: str = "", status: str = "", oob: bool = False) -> Div:
    rows = await PeopleService.list_users(request, ctx, search=search, approval=approval, status=status)
    if not rows:
        attrs = {"id": "users-results"}
        if oob:
            attrs["hx_swap_oob"] = "outerHTML:#users-results"
        return Div(empty_state("person-badge", "No users match this filter", "Change the filters to see matching app accounts."), **attrs)

    active_accounts = sum(1 for user in rows if user.get("status", "").strip().lower() == "active")
    inactive_accounts = sum(1 for user in rows if user.get("status", "").strip().lower() == "inactive")
    pending_accounts = sum(1 for user in rows if user.get("approval_status", "").strip().lower() in {"pending", "pending_verification"})
    child_distribution = _direct_child_distribution(rows, ctx)
    child_list = Div(
        *[
            Div(Span(name, cls="text-body"), Span(str(count), cls="fw-semibold text-body"), cls="d-flex justify-content-between gap-3 py-2 border-bottom")
            for name, count in child_distribution
        ],
        P("Children without matching app accounts are not listed.", cls="small text-muted mb-0 mt-2") if child_distribution else P("This scope has no lower jurisdiction level, or no matching child accounts.", cls="small text-muted mb-0"),
        cls="small",
    )
    summary = Div(
        stat_card("Accounts shown", str(len(rows)), "App accounts matching these filters", "person-badge", tone="primary"),
        stat_card("Active accounts", str(active_accounts), "Accounts currently enabled", "check2-circle", tone="success"),
        stat_card("Inactive accounts", str(inactive_accounts), "Accounts currently disabled", "person-dash", tone="info"),
        stat_card("Pending approval", str(pending_accounts), "Accounts awaiting approval", "hourglass-split", tone="warning"),
        cls="people-summary-metrics mb-3",
    )

    desktop_rows = []
    mobile_cards = []
    for user in rows:
        user_code = user.get("public_code") or user.get("phone") or "No Code"
        loc_display = user.get("location_display") or user.get("location") or "No Location"
        desktop_rows.append(
            [
                Div(P(user["name"], cls="fw-semibold mb-1"), P(user_code, cls="small text-muted mb-0")),
                loc_display,
                Div(*[status_badge(role) for role in user["roles"]], cls="d-flex flex-wrap gap-1"),
                status_badge(user["approval_status"]),
                status_badge(user["status"]),
                Button(
                    "View",
                    variant="outline-primary",
                    size="sm",
                    data_bs_toggle="offcanvas",
                    data_bs_target="#detail-drawer",
                    hx_get=ctx.url_for(f"/people/users/{user['account_id']}/drawer"),
                    hx_target="#detail-drawer-body",
                    hx_swap="innerHTML",
                ),
            ]
        )
        mobile_cards.append(await _people._user_mobile_card(ctx, user))
    table = responsive_table(
        ["User", "Location", "Roles", "Approval", "Status", "Action"],
        desktop_rows,
        mobile_cards,
        results_id="users-results",
    )
    child_summary = section_card("App users shown by direct child", "People with app access, grouped one level below this scope. A scope code is shown when the account source has no child name.", child_list)
    return Div(summary, child_summary, table.children[0], table.children[1], id="users-results", role="region", aria_label="Results", **({"hx_swap_oob": "outerHTML:#users-results"} if oob else {}))



def register_people_user_routes(app) -> None:
    @app.get("/people/users")
    async def users_page(request: Request, search: str = "", approval: str = "", status: str = ""):
        ctx = _people.build_context(request)
        # Security: user account directory is for permitted non-field staff only.
        if not _has_user_account_permission(ctx, "users:read"):
            return shell_layout(
                ctx, request_path=request.url.path, active_key="users",
                title="Access Restricted", subtitle="", primary_action=None,
                content=_user_account_access_refusal(),
            )
        users_results = await _people._loading_results(
            "users-results",
            hx_get=ctx.url_for("/people/users/list", search=search, approval=approval, status=status),
            message="Loading app users.",
        )
        filter_form = Form(
            *hidden_context_inputs(ctx),
            _filter_field(
                "Search users",
                "users-filter-search",
                Input(type="search", id="users-filter-search", name="search", value=search, placeholder="Search users", cls="form-control"),
            ),
            _filter_field(
                "Approval status",
                "users-filter-approval",
                Select(
                    Option("All approvals", value=""),
                    Option("Approved", value="approved", selected=approval == "approved"),
                    Option("Pending", value="pending", selected=approval == "pending"),
                    id="users-filter-approval",
                    name="approval",
                    cls="form-select",
                ),
            ),
            _filter_field(
                "User status",
                "users-filter-status",
                Select(
                    Option("All status", value=""),
                    Option("Active", value="active", selected=status == "active"),
                    Option("Inactive", value="inactive", selected=status == "inactive"),
                    Option("Suspended", value="suspended", selected=status == "suspended"),
                    id="users-filter-status",
                    name="status",
                    cls="form-select",
                ),
            ),
            hx_get=ctx.url_for("/people/users/list"),
            hx_target="#users-results",
            hx_swap="outerHTML",
            hx_trigger="keyup changed delay:350ms from:input, change from:select",
            cls="admin-filter-grid",
        )
        body = page_stack(
            section_card(
                "User accounts",
                "App accounts belong to registered church workers. Approval and enabled status are shown separately; this is not the total workforce.",
                filter_form,
                users_results,
            ),
        )
        return shell_layout(
            ctx,
            request_path=request.url.path,
            active_key="users",
            title="App Users",
            subtitle="Accounts for workers who use the app, separate from the full church workforce.",
            primary_action=primary_button(
                "Create User",
                href="#",
                data_bs_toggle="offcanvas",
                data_bs_target="#form-drawer",
                hx_get=ctx.url_for("/people/users/new"),
                hx_target="#form-drawer-body",
                hx_swap="innerHTML",
            ),
            content=body,
            show_shell_intro=False,
        )

    @app.get("/people/users/list")
    async def users_list(request: Request, search: str = "", approval: str = "", status: str = ""):
        ctx = _people.active_scope_context(request, _people.build_context(request))
        if not _has_user_account_permission(ctx, "users:read"):
            return Div(_user_account_access_refusal(), id="users-results")
        try:
            return await _people._users_table(request, ctx, search=search, approval=approval, status=status)
        except BackendClientError as exc:
            return Div(empty_state("cloud-slash", "Live user directory is unavailable", str(exc)), id="users-results")

    @app.get("/people/users/new")
    async def new_user_drawer(request: Request):
        ctx = _people.build_context(request)
        if not _has_user_account_permission(ctx, "users:create"):
            return _user_account_access_refusal()
        if await PeopleService.live_enabled(request):
            try:
                live_roles = await PeopleService.list_assignable_roles(request)
                live_workers = [row for row in await PeopleService.list_workers(request, ctx) if row.get("approval_status") == "approved"]
                existing_users = {row.get("worker_id") for row in await PeopleService.list_users(request, ctx) if row.get("worker_id")}
            except BackendClientError as exc:
                return P(f"Could not load user form right now: {exc}", cls="text-muted")
            worker_options = [row for row in live_workers if row["worker_id"] not in existing_users]
            if not worker_options:
                return P("No approved workers without app accounts are available.", cls="text-muted")
            return Form(
                *hidden_context_inputs(ctx),
                H3("Create user account", cls="h5 fw-semibold"),
                P("Create an app account for an approved worker and assign only roles the backend says you can grant.", cls="text-muted"),
                Select(
                    Option("Select worker", value=""),
                    *[Option(f"{worker['name']} - {worker['location']}", value=worker["worker_id"]) for worker in worker_options],
                    name="worker_id",
                    cls="form-select mb-3",
                    required=True,
                ),
                _live_role_selects(live_roles),
                Input(type="password", name="password", placeholder="Temporary password", cls="form-control mb-3", minlength="8", required=True),
                Button("Save user", variant="primary", type="submit", cls="w-100"),
                hx_post=ctx.url_for("/people/users/create"),
                hx_target="#form-drawer-body",
                hx_swap="innerHTML",
            )
        visible_locations = [row["location"] for row in STORE.visible_locations(ctx.current_scope_path)]
        return Form(
            *hidden_context_inputs(ctx),
            H3("Create user account", cls="h5 fw-semibold"),
            P("Keep access creation simple and role-based for pastors and admins.", cls="text-muted"),
            Input(type="text", name="name", placeholder="Full name", cls="form-control mb-3", required=True),
            Div(
                Input(type="text", name="phone", placeholder="Phone number", cls="form-control", required=True),
                Select(
                    *([Option("Select role", value="")] + [Option(role, value=role) for role in ROLE_OPTIONS]),
                    name="role",
                    cls="form-select",
                    required=True,
                ),
                cls="drawer-two-up mb-3",
            ),
            Select(
                *([Option("Select location", value="")] + [Option(name, value=name) for name in visible_locations]),
                name="location",
                cls="form-select mb-3",
                required=True,
            ),
            Button("Save user", variant="primary", type="submit", cls="w-100"),
            hx_post=ctx.url_for("/people/users/create"),
            hx_target="#form-drawer-body",
            hx_swap="innerHTML",
        )

    @app.post("/people/users/create")
    async def create_user(request: Request):
        ctx = _people.build_context(request)
        if not _has_user_account_permission(ctx, "users:create"):
            return _user_account_access_refusal()
        form = await request.form()
        data = {key: str(value) for key, value in form.items()}
        worker_id = data.get("worker_id", "").strip()
        try:
            if await PeopleService.live_enabled(request):
                if not worker_id:
                    return P("Select the linked worker before saving this app account.", cls="text-muted")
                existing_user = await PeopleService.get_user_by_worker(request, ctx, worker_id)
                if existing_user is not None:
                    return simple_toast_response(
                        content=Div(
                            H3("App account already exists", cls="h5 fw-semibold"),
                            P(f"{existing_user['name']} already has a linked app account.", cls="mb-0"),
                        ),
                        message="App account already exists.",
                        variant="info",
                    )
                worker = await PeopleService.get_worker(request, worker_id)
                if worker is None:
                    return P("The selected worker could not be found right now.", cls="text-muted")
                role_ids = []
                for raw_value in [data.get("role_primary", ""), data.get("role_secondary", "")]:
                    cleaned = raw_value.strip()
                    if cleaned and cleaned.isdigit() and int(cleaned) not in role_ids:
                        role_ids.append(int(cleaned))
                user = await PeopleService.create_user_account(
                    request,
                    {
                        "worker_id": worker_id,
                        "email": worker.get("email") or "",
                        "password": data.get("password", "").strip(),
                        "roles": role_ids,
                    },
                )
            else:
                if worker_id:
                    existing_user = STORE.get_user_by_worker(worker_id)
                    if existing_user is not None:
                        return simple_toast_response(
                            content=Div(
                                H3("App account already exists", cls="h5 fw-semibold"),
                                P(f"{existing_user['name']} already has a linked app account.", cls="mb-0"),
                            ),
                            message="App account already exists.",
                            variant="info",
                        )
                user = STORE.add_user(data)
        except BackendClientError as exc:
            return P(f"Could not save this user account right now: {exc}", cls="text-muted")
        except ValueError as exc:
            return P(f"Check the account details and try again: {exc}", cls="text-muted")
        if user is None:
            return P("User could not be created.", cls="text-muted")
        refreshed = await _people._users_table(request, ctx, oob=True)
        return simple_toast_response(
            content=(
                Div(
                    H3("User request saved", cls="h5 fw-semibold"),
                    P(f"{user['name']} is now waiting for access approval.", cls="mb-0"),
                ),
                refreshed,
            ),
            message="User account request saved.",
            variant="success",
        )

    @app.get("/people/users/{account_id}/drawer")
    async def user_drawer(request: Request, account_id: str):
        ctx = _people.build_context(request)
        if not _has_user_account_permission(ctx, "users:read"):
            return _user_account_access_refusal()
        try:
            user = await PeopleService.get_user(request, account_id)
        except BackendClientError as exc:
            return P(f"Could not load user right now: {exc}", cls="text-muted")
        if user is None:
            return P("User not found.", cls="text-muted")
        worker = user.get("worker") if await PeopleService.live_enabled(request) else (STORE.get_worker(user["worker_id"]) if user.get("worker_id") else None)
        if await PeopleService.live_enabled(request):
            action_buttons = []
            if user["approval_status"] == "pending":
                action_buttons.extend(
                    [
                        Button(
                            "Approve access",
                            variant="primary",
                            size="md",
                            data_bs_toggle="modal",
                            data_bs_target="#confirm-modal",
                            hx_get=ctx.url_for(f"/people/users/{account_id}/review?action=approve"),
                            hx_target="#confirm-modal-body",
                            hx_swap="innerHTML",
                        ),
                        Button(
                            "Reject access",
                            variant="outline-danger",
                            size="md",
                            data_bs_toggle="modal",
                            data_bs_target="#confirm-modal",
                            hx_get=ctx.url_for(f"/people/users/{account_id}/review?action=reject"),
                            hx_target="#confirm-modal-body",
                            hx_swap="innerHTML",
                        ),
                    ]
                )
            elif user["approval_status"] == "approved":
                action_buttons.append(
                    Button(
                        "Assign roles",
                        variant="primary",
                        size="md",
                        data_bs_toggle="offcanvas",
                        data_bs_target="#form-drawer",
                        hx_get=ctx.url_for(f"/people/users/{account_id}/roles"),
                        hx_target="#form-drawer-body",
                        hx_swap="innerHTML",
                    )
                )
                if user["status"] == "inactive":
                    action_buttons.append(
                        Button(
                            "Reactivate account",
                            variant="outline-primary",
                            size="md",
                            data_bs_toggle="modal",
                            data_bs_target="#confirm-modal",
                            hx_get=ctx.url_for(f"/people/users/{account_id}/reactivate"),
                            hx_target="#confirm-modal-body",
                            hx_swap="innerHTML",
                        )
                    )
                else:
                    action_buttons.append(
                        Button(
                            "Deactivate account",
                            variant="outline-danger",
                            size="md",
                            data_bs_toggle="modal",
                            data_bs_target="#confirm-modal",
                            hx_get=ctx.url_for(f"/people/users/{account_id}/deactivate"),
                            hx_target="#confirm-modal-body",
                            hx_swap="innerHTML",
                        )
                    )
            note = (
                "Approve or reject this request here before the worker starts using the admin tools."
                if user["approval_status"] == "pending"
                else "Live account controls now use the backend role and approval rules."
            )
            user_code = user.get("public_code") or user.get("phone") or "No Code"
            loc_display = user.get("location_display") or user.get("location") or "General Scope"
            return Div(
                H3(user["name"], cls="h5 fw-semibold"),
                P(f"{user_code} • {loc_display}", cls="text-muted"),
                Div(
                    Div(P("User Code", cls="small text-muted mb-1"), P(user_code, cls="fw-semibold mb-0")),
                    Div(P("Location", cls="small text-muted mb-1"), P(loc_display, cls="fw-semibold mb-0")),
                    Div(P("Phone", cls="small text-muted mb-1"), P(user["phone"], cls="fw-semibold mb-0")),
                    Div(P("Email", cls="small text-muted mb-1"), P(user.get("email") or "Not available", cls="fw-semibold mb-0")),
                    Div(P("Approval", cls="small text-muted mb-1"), status_badge(user["approval_status"])),
                    Div(P("Status", cls="small text-muted mb-1"), status_badge(user["status"])),
                    Div(P("Roles", cls="small text-muted mb-1"), Div(*[status_badge(role) for role in user["roles"]], cls="d-flex flex-wrap gap-2")),
                    Div(P("Linked worker", cls="small text-muted mb-1"), P(worker["name"] if worker else "No worker linked", cls="fw-semibold mb-0")),
                    Div(P("Review note", cls="small text-muted mb-1"), P(user.get("rejection_reason") or "No review note recorded", cls="fw-semibold mb-0")),
                    cls="drawer-meta-grid",
                ),
                Div(
                    *action_buttons,
                    P(note, cls="small text-muted mb-0"),
                    cls="d-grid gap-2 mt-3",
                ),
            )
        user_code = user.get("public_code") or user.get("phone") or "No Code"
        loc_display = user.get("location_display") or user.get("location") or "General Scope"
        return Div(
            H3(user["name"], cls="h5 fw-semibold"),
            P(f"{user_code} • {loc_display}", cls="text-muted"),
            Div(
                Div(P("User Code", cls="small text-muted mb-1"), P(user_code, cls="fw-semibold mb-0")),
                Div(P("Location", cls="small text-muted mb-1"), P(loc_display, cls="fw-semibold mb-0")),
                Div(P("Phone", cls="small text-muted mb-1"), P(user["phone"], cls="fw-semibold mb-0")),
                Div(P("Approval", cls="small text-muted mb-1"), status_badge(user["approval_status"])),
                Div(P("Status", cls="small text-muted mb-1"), status_badge(user["status"])),
                Div(P("Roles", cls="small text-muted mb-1"), Div(*[status_badge(role) for role in user["roles"]], cls="d-flex flex-wrap gap-2")),
                Div(P("Linked worker", cls="small text-muted mb-1"), P(worker["name"] if worker else "No worker linked", cls="fw-semibold mb-0")),
                cls="drawer-meta-grid",
            ),
            Div(
                Button(
                    "Assign roles",
                    variant="primary",
                    size="md",
                    data_bs_toggle="offcanvas",
                    data_bs_target="#form-drawer",
                    hx_get=ctx.url_for(f"/people/users/{account_id}/roles"),
                    hx_target="#form-drawer-body",
                    hx_swap="innerHTML",
                ),
                Button(
                    "Deactivate account",
                    variant="outline-danger",
                    size="md",
                    data_bs_toggle="modal",
                    data_bs_target="#confirm-modal",
                    hx_get=ctx.url_for(f"/people/users/{account_id}/deactivate"),
                    hx_target="#confirm-modal-body",
                    hx_swap="innerHTML",
                ),
                cls="d-grid gap-2 mt-3",
            ),
        )

    @app.get("/people/users/{account_id}/roles")
    async def assign_user_roles_drawer(request: Request, account_id: str):
        ctx = _people.build_context(request)
        if not _has_user_account_permission(ctx, "users:assign_roles"):
            return _user_account_access_refusal()
        if await PeopleService.live_enabled(request):
            try:
                user = await PeopleService.get_user(request, account_id)
                live_roles = await PeopleService.list_assignable_roles(request)
            except BackendClientError as exc:
                return P(f"Could not load role options right now: {exc}", cls="text-muted")
            if user is None:
                return P("User not found.", cls="text-muted")
            primary_role = str(user["role_ids"][0]) if user.get("role_ids") else ""
            secondary_role = str(user["role_ids"][1]) if len(user.get("role_ids") or []) > 1 else ""
            return Form(
                *hidden_context_inputs(ctx),
                H3("Assign roles", cls="h5 fw-semibold"),
                P(f"Update access for {user['name']} using available roles.", cls="text-muted"),
                Select(
                    *([Option("Select primary role", value="")] + [Option(role["role_name"], value=str(role["id"]), selected=str(role["id"]) == primary_role) for role in live_roles]),
                    name="role_primary",
                    cls="form-select mb-3",
                    required=True,
                ),
                Select(
                    *([Option("No support role", value="")] + [Option(role["role_name"], value=str(role["id"]), selected=str(role["id"]) == secondary_role) for role in live_roles]),
                    name="role_secondary",
                    cls="form-select mb-3",
                ),
                Button("Save roles", variant="primary", type="submit", cls="w-100"),
                hx_post=ctx.url_for(f"/people/users/{account_id}/roles"),
                hx_target="#form-drawer-body",
                hx_swap="innerHTML",
            )
        user = STORE.get_user(account_id)
        if user is None:
            return P("User not found.", cls="text-muted")
        role_options = []
        for role in ROLE_OPTIONS + user["roles"]:
            if role not in role_options:
                role_options.append(role)
        primary_role = user["roles"][0] if user["roles"] else ""
        secondary_role = user["roles"][1] if len(user["roles"]) > 1 else ""
        return Form(
            *hidden_context_inputs(ctx),
            H3("Assign roles", cls="h5 fw-semibold"),
            P(f"Update access for {user['name']} and keep the role names plain and easy to understand.", cls="text-muted"),
            Select(
                *([Option("Select primary role", value="")] + [Option(role, value=role, selected=role == primary_role) for role in role_options]),
                name="role_primary",
                cls="form-select mb-3",
                required=True,
            ),
            Select(
                *([Option("No support role", value="")] + [Option(role, value=role, selected=role == secondary_role) for role in role_options]),
                name="role_secondary",
                cls="form-select mb-3",
            ),
            Button("Save roles", variant="primary", type="submit", cls="w-100"),
            hx_post=ctx.url_for(f"/people/users/{account_id}/roles"),
            hx_target="#form-drawer-body",
            hx_swap="innerHTML",
        )

    @app.post("/people/users/{account_id}/roles")
    async def assign_user_roles(request: Request, account_id: str):
        ctx = _people.build_context(request)
        if not _has_user_account_permission(ctx, "users:assign_roles"):
            return _user_account_access_refusal()
        form = await request.form()
        data = {key: str(value) for key, value in form.items()}
        if await PeopleService.live_enabled(request):
            role_ids = []
            for raw_value in [data.get("role_primary", ""), data.get("role_secondary", "")]:
                cleaned = raw_value.strip()
                if cleaned and cleaned.isdigit() and int(cleaned) not in role_ids:
                    role_ids.append(int(cleaned))
            try:
                user = await PeopleService.update_user_roles(request, account_id, role_ids)
            except BackendClientError as exc:
                return P(f"Could not update user roles right now: {exc}", cls="text-muted")
        else:
            roles = [data.get("role_primary", ""), data.get("role_secondary", "")]
            user = STORE.update_user_roles(account_id, roles, actor_name=ctx.profile.user_name)
        if user is None:
            return P("User not found.", cls="text-muted")
        refreshed = await _people._users_table(request, ctx, oob=True)
        return simple_toast_response(
            content=(
                Div(
                    H3("Roles updated", cls="h5 fw-semibold"),
                    P(f"{user['name']} now has {', '.join(user['roles'])} access.", cls="mb-0"),
                ),
                refreshed,
            ),
            message="User roles updated.",
            variant="success",
        )

    @app.get("/people/users/{account_id}/review")
    async def user_review_confirm(request: Request, account_id: str, action: str = "approve"):
        ctx = _people.build_context(request)
        if not _has_user_account_permission(ctx, "users:approve"):
            return _user_account_access_refusal()
        if not await PeopleService.live_enabled(request):
            return P("Live user review is only available in backend mode.", cls="text-muted")
        try:
            user = await PeopleService.get_user(request, account_id)
        except BackendClientError as exc:
            return P(f"Could not load user right now: {exc}", cls="text-muted")
        if user is None:
            return P("User not found.", cls="text-muted")
        if action == "reject":
            return await _live_people_review_form(
                ctx,
                heading="Reject access request",
                subtitle=f"{user['name']} will remain without app access until a fresh request is submitted.",
                post_url=ctx.url_for(f"/people/users/{account_id}/review"),
                action="reject",
                submit_label="Reject access",
                require_reason=True,
            )
        return await _live_people_review_form(
            ctx,
            heading="Approve access request",
            subtitle=f"{user['name']} will become an approved app user immediately after this step.",
            post_url=ctx.url_for(f"/people/users/{account_id}/review"),
            action="approve",
            submit_label="Approve access",
        )

    @app.post("/people/users/{account_id}/review")
    async def user_review_action(request: Request, account_id: str):
        ctx = _people.build_context(request)
        if not _has_user_account_permission(ctx, "users:approve"):
            return _user_account_access_refusal()
        form = await request.form()
        data = {key: str(value) for key, value in form.items()}
        action = data.get("action", "approve")
        try:
            user = (
                await PeopleService.reject_user(request, account_id, data.get("reason", "").strip())
                if action == "reject"
                else await PeopleService.approve_user(request, account_id)
            )
        except BackendClientError as exc:
            return P(f"Could not save this access review right now: {exc}", cls="text-muted")
        except Exception:
            return P("Could not save this access review right now.", cls="text-muted")
        if user is None:
            return P("User not found.", cls="text-muted")
        refreshed = await _people._users_table(request, ctx, oob=True)
        title = "Access request rejected" if action == "reject" else "Access approved"
        body = (
            f"{user['name']} remains without app access."
            if action == "reject"
            else f"{user['name']} can now sign in with an approved account."
        )
        variant = "warning" if action == "reject" else "success"
        return simple_toast_response(
            content=(Div(H3(title, cls="h5 fw-semibold"), P(body, cls="mb-0")), refreshed),
            message="User review saved.",
            variant=variant,
        )

    @app.get("/people/users/{account_id}/deactivate")
    async def deactivate_user_confirm(request: Request, account_id: str):
        ctx = _people.build_context(request)
        if not _has_user_account_permission(ctx, "users:deactivate"):
            return _user_account_access_refusal()
        try:
            user = await PeopleService.get_user(request, account_id) if await PeopleService.live_enabled(request) else STORE.get_user(account_id)
        except BackendClientError as exc:
            return P(f"Could not load user right now: {exc}", cls="text-muted")
        if user is None:
            return P("User not found.", cls="text-muted")
        return Form(
            *hidden_context_inputs(ctx),
            H3("Deactivate account", cls="h5 fw-semibold"),
            P(user["name"], cls="text-muted"),
            Textarea(name="note", placeholder="Add a short reason for the record", cls="form-control mb-3", rows="4"),
            Button("Deactivate account", variant="danger", type="submit", cls="w-100"),
            hx_post=ctx.url_for(f"/people/users/{account_id}/deactivate"),
            hx_target="#confirm-modal-body",
            hx_swap="innerHTML",
        )

    @app.post("/people/users/{account_id}/deactivate")
    async def deactivate_user(request: Request, account_id: str):
        ctx = _people.build_context(request)
        if not _has_user_account_permission(ctx, "users:deactivate"):
            return _user_account_access_refusal()
        form = await request.form()
        data = {key: str(value) for key, value in form.items()}
        try:
            user = (
                await PeopleService.deactivate_user(request, account_id, data.get("note", "").strip())
                if await PeopleService.live_enabled(request)
                else STORE.deactivate_user(account_id, actor_name=ctx.profile.user_name, note=data.get("note", ""))
            )
        except BackendClientError as exc:
            return P(f"Could not deactivate this account right now: {exc}", cls="text-muted")
        if user is None:
            return P("User not found.", cls="text-muted")
        refreshed = await _people._users_table(request, ctx, oob=True)
        return simple_toast_response(
            content=(
                Div(
                    H3("Account deactivated", cls="h5 fw-semibold"),
                    P(f"{user['name']}'s access is now inactive.", cls="mb-0"),
                ),
                refreshed,
            ),
            message="User account deactivated.",
            variant="warning",
        )

    @app.get("/people/users/{account_id}/reactivate")
    async def reactivate_user_confirm(request: Request, account_id: str):
        ctx = _people.build_context(request)
        if not _has_user_account_permission(ctx, "users:deactivate"):
            return _user_account_access_refusal()
        try:
            user = await PeopleService.get_user(request, account_id) if await PeopleService.live_enabled(request) else None
        except BackendClientError as exc:
            return P(f"Could not load user right now: {exc}", cls="text-muted")
        if user is None:
            return P("User not found.", cls="text-muted")
        return Form(
            *hidden_context_inputs(ctx),
            H3("Reactivate account", cls="h5 fw-semibold"),
            P(user["name"], cls="text-muted"),
            Button("Reactivate account", variant="primary", type="submit", cls="w-100"),
            hx_post=ctx.url_for(f"/people/users/{account_id}/reactivate"),
            hx_target="#confirm-modal-body",
            hx_swap="innerHTML",
        )

    @app.post("/people/users/{account_id}/reactivate")
    async def reactivate_user(request: Request, account_id: str):
        ctx = _people.build_context(request)
        if not _has_user_account_permission(ctx, "users:deactivate"):
            return _user_account_access_refusal()
        try:
            user = await PeopleService.reactivate_user(request, account_id)
        except BackendClientError as exc:
            return P(f"Could not reactivate this account right now: {exc}", cls="text-muted")
        if user is None:
            return P("User not found.", cls="text-muted")
        refreshed = await _people._users_table(request, ctx, oob=True)
        return simple_toast_response(
            content=(
                Div(
                    H3("Account reactivated", cls="h5 fw-semibold"),
                    P(f"{user['name']}'s access is active again.", cls="mb-0"),
                ),
                refreshed,
            ),
            message="User account reactivated.",
            variant="success",
        )

