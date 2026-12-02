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

async def _scope_assignment_options(request: Request, ctx):
    options = [(ctx.current_scope_label, ctx.current_scope_path)]
    if await PeopleService.live_enabled(request):
        visible_locations = [
            {"location": row["location_name"], "path": row["path"]}
            for row in await PeopleService.list_locations(request, ctx)
        ]
    else:
        visible_locations = STORE.visible_locations(ctx.current_scope_path)
    for row in visible_locations:
        pair = (row["location"], row["path"])
        if pair not in options:
            options.append(pair)
    return options


async def _official_mobile_card(ctx, appointment):
    return Div(
        H3(appointment["worker_name"], cls="fw-bold mb-0 lh-sm"),
        P(appointment["appointed_role"], cls="text-body-emphasis mb-1"),
        P(appointment["assigned_scope"], cls="text-muted small mb-2"),
        Div(status_badge(appointment["status"]), cls="d-flex flex-wrap gap-1 mb-2"),
        Div(
            Button(
                "View details",
                variant="outline-primary",
                size="md",
                data_bs_toggle="offcanvas",
                data_bs_target="#detail-drawer",
                hx_get=ctx.url_for(f"/people/officials/{appointment['appointment_id']}/drawer"),
                hx_target="#detail-drawer-body",
                hx_swap="innerHTML",
                cls="w-100",
            ),
            cls="d-grid",
        ),
        cls="mobile-worker-card",
    )


async def _officials_table(request: Request, ctx, *, search: str = "", status: str = "", appointed_role: str = "", oob: bool = False) -> Div:
    rows = await PeopleService.list_official_appointments(request, ctx, search=search, status=status, appointed_role=appointed_role)
    if not rows:
        attrs = {"id": "officials-results"}
        if oob:
            attrs["hx_swap_oob"] = "outerHTML:#officials-results"
        return Div(empty_state("person-check", "No official appointments match this filter", "Try another role, status, or search term."), **attrs)

    desktop_rows = []
    mobile_cards = []
    for appointment in rows:
        desktop_rows.append(
            [
                appointment["worker_name"],
                appointment["appointed_role"],
                appointment["assigned_scope"],
                appointment["appointed_by"],
                appointment["appointment_date"],
                status_badge(appointment["status"]),
                Div(
                    Button(
                        "View",
                        variant="outline-primary",
                        size="sm",
                        data_bs_toggle="offcanvas",
                        data_bs_target="#detail-drawer",
                        hx_get=ctx.url_for(f"/people/officials/{appointment['appointment_id']}/drawer"),
                        hx_target="#detail-drawer-body",
                        hx_swap="innerHTML",
                    ),
                    cls="d-grid",
                ),
            ]
        )
        mobile_cards.append(await _official_mobile_card(ctx, appointment))
    return responsive_table(
        ["Worker", "Role", "Assigned Scope", "Appointed By", "Date", "Status", "Action"],
        desktop_rows,
        mobile_cards,
        results_id="officials-results",
        oob="outerHTML:#officials-results" if oob else None,
    )



async def _member_mobile_card(ctx, member):
    return Div(
        H3(member["name"], cls="fw-bold mb-0 lh-sm"),
        P(f"{member['fellowship_name'] or 'No fellowship'} • {member['location']}", cls="text-muted mb-3"),
        Div(status_badge(member["status"]), cls="d-flex flex-wrap gap-1 mb-2"),
        P(f"Joined {member['date_joined']}", cls="small text-muted mb-2"),
        Div(
            Button(
                "View details",
                variant="outline-primary",
                size="md",
                data_bs_toggle="offcanvas",
                data_bs_target="#detail-drawer",
                hx_get=ctx.url_for(f"/people/members/{member['member_id']}/drawer"),
                hx_target="#detail-drawer-body",
                hx_swap="innerHTML",
                cls="w-100",
            ),
            cls="d-grid",
        ),
        cls="mobile-worker-card",
    )


async def _members_table(
    request: Request,
    ctx,
    *,
    search: str = "",
    location: str = "",
    status: str = "",
    fellowship_id: str = "",
    oob: bool = False,
) -> Div:
    ctx = _people.active_scope_context(request, ctx)
    rows = await PeopleService.list_members(
        request,
        ctx,
        search=search,
        location_id=location,
        status=status,
        fellowship_id=fellowship_id,
    )
    if not rows:
        attrs = {"id": "members-results"}
        if oob:
            attrs["hx_swap_oob"] = "outerHTML:#members-results"
        return Div(
            empty_state("person-vcard", "No members match this filter", "Try another location, fellowship, or search term."),
            **attrs,
        )

    desktop_rows = []
    mobile_cards = []
    for member in rows:
        desktop_rows.append(
            [
                Div(P(member["name"], cls="fw-semibold mb-1"), P(member["phone"], cls="small text-muted mb-0")),
                member["location"],
                member["fellowship_name"] or "Not assigned",
                status_badge(member["status"]),
                member["date_joined"],
                Button(
                    "View",
                    variant="outline-primary",
                    size="sm",
                    data_bs_toggle="offcanvas",
                    data_bs_target="#detail-drawer",
                    hx_get=ctx.url_for(f"/people/members/{member['member_id']}/drawer"),
                    hx_target="#detail-drawer-body",
                    hx_swap="innerHTML",
                ),
            ]
        )
        mobile_cards.append(await _member_mobile_card(ctx, member))
    return responsive_table(
        ["Member", "Location", "Fellowship", "Status", "Joined", "Action"],
        desktop_rows,
        mobile_cards,
        results_id="members-results",
        oob="outerHTML:#members-results" if oob else None,
    )



def register_people_member_routes(app) -> None:
    @app.get("/people/members")
    async def members_page(request: Request, search: str = "", location: str = "", status: str = "", fellowship_id: str = ""):
        ctx = _people.active_scope_context(request, _people.build_context(request))
        locations = await PeopleService.list_locations(request, ctx) if await PeopleService.live_enabled(request) else [row["location"] for row in STORE.visible_locations(ctx.current_scope_path)]
        fellowships = await PeopleService.list_fellowships(request, location_id=location or None) if await PeopleService.live_enabled(request) else STORE.list_fellowships(ctx.current_scope_path, location=location)
        summary = await PeopleService.member_summary(request, ctx) if await PeopleService.live_enabled(request) else STORE.church_member_summary(ctx.current_scope_path)
        filter_form = Form(
            *hidden_context_inputs(ctx),
            _filter_field(
                "Search members",
                "members-filter-search",
                Input(type="search", id="members-filter-search", name="search", value=search, placeholder="Search members", cls="form-control"),
            ),
            _filter_field(
                "Location",
                "members-filter-location",
                Select(
                    *(
                        [Option("All locations", value="")]
                        + (
                            [Option(row["location_name"], value=row["location_id"], selected=row["location_id"] == location) for row in locations]
                            if await PeopleService.live_enabled(request)
                            else [Option(name, value=name, selected=name == location) for name in locations]
                        )
                    ),
                    id="members-filter-location",
                    name="location",
                    cls="form-select",
                ),
            ),
            _filter_field(
                "Fellowship",
                "members-filter-fellowship",
                Select(
                    *([Option("All fellowships", value="")] + [Option(row["name"], value=row["fellowship_id"], selected=row["fellowship_id"] == fellowship_id) for row in fellowships]),
                    id="members-filter-fellowship",
                    name="fellowship_id",
                    cls="form-select",
                ),
            ),
            _filter_field(
                "Member status",
                "members-filter-status",
                Select(
                    Option("All status", value=""),
                    *[Option(value.replace("_", " ").title(), value=value, selected=value == status) for value in MEMBER_STATUS_OPTIONS],
                    id="members-filter-status",
                    name="status",
                    cls="form-select",
                ),
            ),
            hx_get=ctx.url_for("/people/members/list"),
            hx_target="#members-results",
            hx_swap="outerHTML",
            hx_trigger="keyup changed delay:350ms from:input, change from:select",
            cls="admin-filter-grid",
        )
        body = page_stack(
            source_intake_notice("Church member registrations"),
            section_card(
                "Member registry",
                f"{summary['total']} members, {summary['active']} active and {summary['fellowships']} fellowships represented.",
                filter_form,
                await _members_table(request, ctx, search=search, location=location, status=status, fellowship_id=fellowship_id),
            ),
        )
        return shell_layout(
            ctx,
            request_path=request.url.path,
            active_key="members",
            title="Members",
            subtitle="Church member records.",
            primary_action=None,
            content=body,
            show_shell_intro=False,
        )

    @app.get("/people/members/list")
    async def members_list(request: Request, search: str = "", location: str = "", status: str = "", fellowship_id: str = ""):
        ctx = _people.active_scope_context(request, _people.build_context(request))
        return await _members_table(request, ctx, search=search, location=location, status=status, fellowship_id=fellowship_id)

    @app.get("/people/members/new")
    async def new_member_drawer(request: Request):
        return source_intake_notice("Church member registrations")

    @app.post("/people/members/create")
    async def create_member(request: Request):
        return reject_source_submission()

    @app.get("/people/members/{member_id}/drawer")
    async def member_drawer(request: Request, member_id: str):
        member = await PeopleService.get_member(request, member_id) if await PeopleService.live_enabled(request) else STORE.get_church_member(member_id)
        if member is None:
            return P("Member not found.", cls="text-muted")
        return Div(
            H3(member["name"], cls="h5 fw-semibold"),
            P(member["location"], cls="text-muted"),
            Div(
                Div(P("Phone", cls="small text-muted mb-1"), P(member["phone"], cls="fw-semibold mb-0")),
                Div(P("Gender", cls="small text-muted mb-1"), P(member["gender"], cls="fw-semibold mb-0")),
                Div(P("Marital status", cls="small text-muted mb-1"), P(member["marital_status"], cls="fw-semibold mb-0")),
                Div(P("Fellowship", cls="small text-muted mb-1"), P(member["fellowship_name"] or "Not assigned", cls="fw-semibold mb-0")),
                Div(P("Status", cls="small text-muted mb-1"), status_badge(member["status"])),
                Div(P("Joined", cls="small text-muted mb-1"), P(member["date_joined"], cls="fw-semibold mb-0")),
                cls="drawer-meta-grid",
            ),
        )

    @app.get("/people/officials")
    async def officials_page(request: Request, search: str = "", status: str = "", appointed_role: str = ""):
        ctx = _people.build_context(request)
        if ctx.level < 3:
            body = section_card(
                "Officials",
                "Officials and appointments open from Group level upward.",
                empty_state("person-check", "Officials unavailable", "This role cannot appoint or revoke officials."),
            )
            return shell_layout(
                ctx,
                request_path=request.url.path,
                active_key="officials",
                title="Officials",
                subtitle="Junior official appointments within your jurisdiction.",
                primary_action=None,
                content=body,
            )

        try:
            summary = await PeopleService.official_appointment_summary(request, ctx)
        except BackendClientError as exc:
            summary = {"total": 0, "active": 0, "revoked": 0, "scopes": 0}
            results = Div(
                empty_state("cloud-slash", "Officials are unavailable", str(exc)),
                id="officials-results",
            )
        else:
            results = await _people._loading_results(
                "officials-results",
                hx_get=ctx.url_for("/people/officials/list", search=search, status=status, appointed_role=appointed_role),
                message="Loading official appointments.",
            )
        filter_form = Form(
            *hidden_context_inputs(ctx),
            _filter_field(
                "Search officials",
                "officials-filter-search",
                Input(type="search", id="officials-filter-search", name="search", value=search, placeholder="Search officials", cls="form-control"),
            ),
            _filter_field(
                "Appointment status",
                "officials-filter-status",
                Select(
                    Option("All status", value=""),
                    Option("Active", value="active", selected=status == "active"),
                    Option("Revoked", value="revoked", selected=status == "revoked"),
                    id="officials-filter-status",
                    name="status",
                    cls="form-select",
                ),
            ),
            _filter_field(
                "Official role",
                "officials-filter-role",
                Select(
                    Option("All roles", value=""),
                    *[Option(role, value=role, selected=appointed_role == role) for role in OFFICIAL_ROLE_OPTIONS],
                    id="officials-filter-role",
                    name="appointed_role",
                    cls="form-select",
                ),
            ),
            hx_get=ctx.url_for("/people/officials/list"),
            hx_target="#officials-results",
            hx_swap="outerHTML",
            hx_trigger="keyup changed delay:350ms from:input, change from:select",
            cls="admin-filter-grid",
        )
        body = page_stack(
            section_card(
                "Officials & appointments",
                "Official appointments and assigned scopes.",
                Div(
                    stat_card("Appointments", str(summary["total"]), "Official appointments", "person-check", tone="primary"),
                    stat_card("Active", str(summary["active"]), "Current appointments in force", "check2-circle", tone="success"),
                    stat_card("Revoked", str(summary["revoked"]), "Appointments no longer active", "x-circle", tone="warning"),
                    stat_card("Scopes", str(summary["scopes"]), "Assigned scopes", "geo-alt", tone="info"),
                    cls="counts-stat-grid",
                ),
                filter_form,
                results,
            ),
        )
        return shell_layout(
            ctx,
            request_path=request.url.path,
            active_key="officials",
            title="Officials",
            subtitle="Junior official appointments within your jurisdiction.",
            primary_action=primary_button(
                "Appoint Official",
                href="#",
                data_bs_toggle="offcanvas",
                data_bs_target="#form-drawer",
                hx_get=ctx.url_for("/people/officials/new"),
                hx_target="#form-drawer-body",
                hx_swap="innerHTML",
            ),
            content=body,
            show_shell_intro=False,
        )

    @app.get("/people/officials/list")
    async def officials_list(request: Request, search: str = "", status: str = "", appointed_role: str = ""):
        ctx = _people.active_scope_context(request, _people.build_context(request))
        try:
            return await _officials_table(request, ctx, search=search, status=status, appointed_role=appointed_role)
        except BackendClientError as exc:
            return Div(
                empty_state(
                    "cloud-slash",
                    "Officials are unavailable",
                    str(exc),
                ),
                id="officials-results",
            )

    @app.get("/people/officials/new")
    async def new_official_drawer(request: Request):
        ctx = _people.build_context(request)
        if ctx.level < 3:
            return P("This form is not available at the current level.", cls="text-muted")
        workers = await PeopleService.list_workers(request, ctx, approval="approved")
        scope_options = await _scope_assignment_options(request, ctx)
        return Form(
            *hidden_context_inputs(ctx),
            H3("Appoint official", cls="h5 fw-semibold"),
            P("Choose a worker and assign the official role.", cls="text-muted"),
            Select(
                Option("Select worker", value=""),
                *[Option(f"{worker['name']} - {worker['unit']} - {worker['location']}", value=worker["worker_id"]) for worker in workers],
                name="worker_id",
                cls="form-select mb-3",
                required=True,
            ),
            Div(
                Select(
                    Option("Select appointed role", value=""),
                    *[Option(role, value=role) for role in OFFICIAL_ROLE_OPTIONS],
                    name="appointed_role",
                    cls="form-select",
                    required=True,
                ),
                Input(type="date", name="appointment_date", value=TODAY.isoformat(), cls="form-control", required=True),
                cls="drawer-two-up mb-3",
            ),
            Div(
                Select(
                    *[Option(label, value=label) for label, _path in scope_options],
                    name="assigned_scope",
                    cls="form-select",
                    required=True,
                ),
                Select(
                    *[Option(label, value=path) for label, path in scope_options],
                    name="assigned_scope_path",
                    cls="form-select",
                    required=True,
                ),
                cls="drawer-two-up mb-3",
            ),
            Select(
                Option("Active", value="active"),
                Option("Revoked", value="revoked"),
                name="status",
                cls="form-select mb-3",
                required=True,
            ),
            Button("Save appointment", variant="success", type="submit", cls="w-100"),
            hx_post=ctx.url_for("/people/officials/create"),
            hx_target="#form-drawer-body",
            hx_swap="innerHTML",
        )

    @app.post("/people/officials/create")
    async def create_official(request: Request):
        form = await request.form()
        data = {key: str(value) for key, value in form.items()}
        ctx = _people.build_context(request)
        if ctx.level < 3:
            return P("This action is not available at the current level.", cls="text-muted")
        appointment = (
            await PeopleService.create_official_appointment(
                request,
                {
                    "worker_id": data.get("worker_id", ""),
                    "appointed_role": data.get("appointed_role", ""),
                    "assigned_scope_label": data.get("assigned_scope", ""),
                    "assigned_scope_path": data.get("assigned_scope_path", ""),
                    "appointment_date": data.get("appointment_date", ""),
                    "status": data.get("status", "active"),
                    "note": data.get("note") or None,
                },
            )
            if await PeopleService.live_enabled(request)
            else STORE.add_official_appointment(data, actor_name=ctx.profile.user_name)
        )
        refreshed = await _officials_table(request, ctx, oob=True)
        return simple_toast_response(
            content=(
                Div(
                    H3("Appointment saved", cls="h5 fw-semibold"),
                    P(f"{appointment['worker_name']} is now assigned as {appointment['appointed_role']}.", cls="mb-0"),
                ),
                refreshed,
            ),
            message="Official appointment saved.",
            variant="success",
        )

    @app.get("/people/officials/{appointment_id}/drawer")
    async def official_drawer(request: Request, appointment_id: str):
        ctx = _people.build_context(request)
        appointment = await PeopleService.get_official_appointment(request, appointment_id)
        if appointment is None:
            return P("Official appointment not found.", cls="text-muted")
        return Div(
            H3(appointment["worker_name"], cls="h5 fw-semibold"),
            P(f"{appointment['appointed_role']} - {appointment['assigned_scope']}", cls="text-muted"),
            Div(
                Div(P("Location", cls="small text-muted mb-1"), P(appointment["location"], cls="fw-semibold mb-0")),
                Div(P("Appointed by", cls="small text-muted mb-1"), P(appointment["appointed_by"], cls="fw-semibold mb-0")),
                Div(P("Date", cls="small text-muted mb-1"), P(appointment["appointment_date"], cls="fw-semibold mb-0")),
                Div(P("Status", cls="small text-muted mb-1"), status_badge(appointment["status"])),
                cls="drawer-meta-grid",
            ),
            Div(
                Button(
                    "Edit appointment",
                    variant="outline-primary",
                    size="md",
                    data_bs_toggle="offcanvas",
                    data_bs_target="#form-drawer",
                    hx_get=ctx.url_for(f"/people/officials/{appointment_id}/edit"),
                    hx_target="#form-drawer-body",
                    hx_swap="innerHTML",
                    cls="w-100",
                ),
                Button(
                    "Revoke appointment",
                    variant="outline-danger",
                    size="md",
                    data_bs_toggle="modal",
                    data_bs_target="#confirm-modal",
                    hx_get=ctx.url_for(f"/people/officials/{appointment_id}/revoke"),
                    hx_target="#confirm-modal-body",
                    hx_swap="innerHTML",
                    cls="w-100",
                ),
                cls="d-grid gap-2 mt-3",
            ),
        )

    @app.get("/people/officials/{appointment_id}/edit")
    async def edit_official_drawer(request: Request, appointment_id: str):
        ctx = _people.build_context(request)
        appointment = await PeopleService.get_official_appointment(request, appointment_id)
        if appointment is None:
            return P("Official appointment not found.", cls="text-muted")
        scope_options = await _scope_assignment_options(request, ctx)
        return Form(
            *hidden_context_inputs(ctx),
            H3("Edit appointment", cls="h5 fw-semibold"),
            P("Adjust the role, scope, or status without recreating the appointment.", cls="text-muted"),
            Input(type="text", value=appointment["worker_name"], cls="form-control mb-3", disabled=True),
            Div(
                Select(
                    *[Option(role, value=role, selected=role == appointment["appointed_role"]) for role in OFFICIAL_ROLE_OPTIONS],
                    name="appointed_role",
                    cls="form-select",
                    required=True,
                ),
                Input(type="date", name="appointment_date", value=appointment["appointment_date"], cls="form-control", required=True),
                cls="drawer-two-up mb-3",
            ),
            Div(
                Select(
                    *[Option(label, value=label, selected=label == appointment["assigned_scope"]) for label, _path in scope_options],
                    name="assigned_scope",
                    cls="form-select",
                    required=True,
                ),
                Select(
                    *[Option(label, value=path, selected=path == appointment["assigned_scope_path"]) for label, path in scope_options],
                    name="assigned_scope_path",
                    cls="form-select",
                    required=True,
                ),
                cls="drawer-two-up mb-3",
            ),
            Select(
                Option("Active", value="active", selected=appointment["status"] == "active"),
                Option("Revoked", value="revoked", selected=appointment["status"] == "revoked"),
                name="status",
                cls="form-select mb-3",
                required=True,
            ),
            Button("Save changes", variant="success", type="submit", cls="w-100"),
            hx_post=ctx.url_for(f"/people/officials/{appointment_id}/update"),
            hx_target="#form-drawer-body",
            hx_swap="innerHTML",
        )

    @app.post("/people/officials/{appointment_id}/update")
    async def update_official(request: Request, appointment_id: str):
        form = await request.form()
        data = {key: str(value) for key, value in form.items()}
        ctx = _people.build_context(request)
        appointment = (
            await PeopleService.update_official_appointment(
                request,
                appointment_id,
                {
                    "appointed_role": data.get("appointed_role", ""),
                    "assigned_scope_label": data.get("assigned_scope", ""),
                    "assigned_scope_path": data.get("assigned_scope_path", ""),
                    "appointment_date": data.get("appointment_date", ""),
                    "status": data.get("status", "active"),
                    "note": data.get("note") or None,
                },
            )
            if await PeopleService.live_enabled(request)
            else STORE.update_official_appointment(appointment_id, data, actor_name=ctx.profile.user_name)
        )
        if appointment is None:
            return P("Official appointment not found.", cls="text-muted")
        refreshed = await _officials_table(request, ctx, oob=True)
        return simple_toast_response(
            content=(
                Div(H3("Appointment updated", cls="h5 fw-semibold"), P(f"{appointment['worker_name']}'s appointment was updated.", cls="mb-0")),
                refreshed,
            ),
            message="Official appointment updated.",
            variant="success",
        )

    @app.get("/people/officials/{appointment_id}/revoke")
    async def revoke_official_confirm(request: Request, appointment_id: str):
        ctx = _people.build_context(request)
        appointment = await PeopleService.get_official_appointment(request, appointment_id)
        if appointment is None:
            return P("Official appointment not found.", cls="text-muted")
        return Form(
            *hidden_context_inputs(ctx),
            H3("Revoke appointment", cls="h5 fw-semibold"),
            P(f"{appointment['worker_name']} - {appointment['appointed_role']}", cls="text-muted"),
            Textarea(name="note", placeholder="Add a short reason for the record", cls="form-control mb-3", rows="4"),
            Button("Confirm revoke", variant="danger", type="submit", cls="w-100"),
            hx_post=ctx.url_for(f"/people/officials/{appointment_id}/revoke"),
            hx_target="#confirm-modal-body",
            hx_swap="innerHTML",
        )

    @app.post("/people/officials/{appointment_id}/revoke")
    async def revoke_official(request: Request, appointment_id: str):
        form = await request.form()
        data = {key: str(value) for key, value in form.items()}
        ctx = _people.build_context(request)
        appointment = (
            await PeopleService.revoke_official_appointment(request, appointment_id, note=data.get("note", ""))
            if await PeopleService.live_enabled(request)
            else STORE.revoke_official_appointment(appointment_id, actor_name=ctx.profile.user_name, note=data.get("note", ""))
        )
        if appointment is None:
            return P("Official appointment not found.", cls="text-muted")
        refreshed = await _officials_table(request, ctx, oob=True)
        return simple_toast_response(
            content=(
                Div(H3("Appointment revoked", cls="h5 fw-semibold"), P(f"{appointment['worker_name']}'s appointment is now revoked.", cls="mb-0")),
                refreshed,
            ),
            message="Official appointment revoked.",
            variant="warning",
        )

