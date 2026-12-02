from __future__ import annotations

import asyncio
from typing import Any

from fasthtml.common import A, Div, Form, H3, H4, Input, Option, P, Select, Textarea
from starlette.requests import Request

from faststrap import Accordion, AccordionItem, Button, PlaceholderCard, Spinner, TabPane, Tabs, ToggleGroup

from ..auth_context import build_context
from ..backend import BACKEND_ROUTE_FAMILIES, CORE_ADMIN_FAMILIES, SHARED_PLATFORM_FAMILIES, get_backend_status
from ..communication import AuthService, SystemService
from ..components.feedback import simple_toast_response
from ..components.shell import hidden_context_inputs, primary_button, shell_layout
from ..components.ui import empty_state, filter_field, page_intro, page_stack, responsive_table, section_card, stat_card, status_badge
from ..mock_data import STORE, TODAY


SYSTEM_ITEMS = [
    ("overview", "Overview", "/system", 5),
    ("notifications", "Notifications", "/system/notifications", 5),
    ("public_intake", "Public Intake", "/system/public-intake", 5),
    ("versions", "App Versions", "/system/app-versions", 5),
    ("sync", "Sync Governance", "/system/sync", 5),
    ("health", "Health", "/system/health", 5),
    ("audit", "Audit Logs", "/system/audit-logs", 2),
    ("rbac", "Roles & Permissions", "/system/rbac", 5),
    ("utilities", "Utilities", "/system/utilities", 5),
]

NOTIFICATION_FILTERS = [
    ("all", "All"),
    ("unread", "Unread"),
    ("read", "Read"),
]



from .system import _system_allowed, _system_guard, _system_loading_section, _system_nav

async def _notification_summary_cards(request: Request, ctx, *, oob: bool = False) -> Div:
    summary = await SystemService.notification_summary(request, ctx)
    live_mode = await SystemService.live_enabled(request)
    attrs = {"id": "system-notification-summary"}
    if oob:
        attrs["hx_swap_oob"] = "outerHTML:#system-notification-summary"
    return Div(
        stat_card("Total", str(summary["total"]), "Visible notification records", "bell", tone="primary"),
        stat_card(
            "Unread" if not live_mode else "Live items",
            str(summary["unread"]),
            "Items still waiting for review" if not live_mode else "Latest notification items",
            "envelope",
            tone="warning",
        ),
        stat_card("High priority", str(summary["high_priority"]), "Urgent items", "exclamation-triangle", tone="danger"),
        stat_card(
            "Health items" if not live_mode else "Operational activity",
            str(summary["health_items"]),
            "Service-related notices" if not live_mode else "Counts, finance, and fellowship items",
            "heart-pulse",
            tone="info",
        ),
        cls="counts-stat-grid",
        **attrs,
    )


def _notification_status_action(row: dict[str, Any]) -> tuple[str, str]:
    if row["status"] == "unread":
        return ("read", "Mark read")
    return ("unread", "Mark unread")


async def _notification_drawer_content(ctx, row: dict[str, Any], *, status_filter: str = "all", kind_filter: str = "all", allow_status_actions: bool = True) -> Div:
    next_status, button_label = _notification_status_action(row)
    action_block: Any = ""
    if allow_status_actions:
        action_block = Div(
            Button(
                button_label,
                variant="outline-primary",
                size="md",
                data_bs_toggle="modal",
                data_bs_target="#confirm-modal",
                hx_get=ctx.url_for(
                    f"/system/notifications/{row['notification_id']}/status",
                    action=next_status,
                    status_filter=status_filter,
                    kind_filter=kind_filter,
                ),
                hx_target="#confirm-modal-body",
                hx_swap="innerHTML",
            ),
            cls="d-grid gap-2 d-md-flex mb-3",
        )
    else:
        action_block = Div(
            P(
                "Notification status changes are not available for this item.",
                cls="small text-muted mb-0",
            ),
            cls="drawer-note-box mb-3",
        )
    return Div(
        H3(row["title"], cls="h5 fw-semibold"),
        P(f"{row['kind'].title()} notification", cls="text-muted"),
        Div(
            status_badge(row["priority"]),
            status_badge(row["status"]),
            cls="d-flex flex-wrap gap-2 mb-3",
        ),
        action_block,
        Div(H4("Details", cls="h6 fw-semibold mb-2"), P(row["body"], cls="mb-0"), cls="drawer-note-box mb-3"),
        Div(
            Div(P("Time", cls="small text-muted mb-1"), P(row["time"], cls="fw-semibold mb-0")),
            Div(P("Kind", cls="small text-muted mb-1"), P(row["kind"].title(), cls="fw-semibold mb-0")),
            cls="drawer-meta-grid",
        ),
    )


async def _notifications_workspace(request: Request, ctx, *, status: str = "all", kind: str = "all", oob: bool = False) -> Div:
    rows = await SystemService.list_notifications(request, ctx, status=status, kind=kind)
    supports_status = await SystemService.supports_notification_status(request)
    kind_options = await SystemService.notification_kind_filters(request)
    active_index = next((index for index, item in enumerate(NOTIFICATION_FILTERS) if item[0] == status), 0)
    status_toggle: Any = ""
    if supports_status:
        status_toggle = ToggleGroup(
            *[
                Button(
                    label,
                    variant="outline-primary",
                    size="md",
                    hx_get=ctx.url_for("/system/notifications/list", status=key, kind=kind),
                    hx_target="#system-notifications-workspace",
                    hx_swap="outerHTML",
                    cls="inbox-filter-chip",
                )
                for key, label in NOTIFICATION_FILTERS
            ],
            active_index=active_index,
            active_cls="active",
            cls="filter-chip-row admin-toggle-group",
        )
    filter_form = Form(
        *hidden_context_inputs(ctx),
        Input(type="hidden", name="status", value=status),
        filter_field(
            "Notification kind",
            Select(
                *[Option(label, value=key, selected=kind == key) for key, label in kind_options],
                name="kind",
                cls="form-select",
            ),
            field_id="system-notification-kind",
        ),
        hx_get=ctx.url_for("/system/notifications/list"),
        hx_target="#system-notifications-workspace",
        hx_swap="outerHTML",
        hx_trigger="change from:select",
        cls="admin-filter-grid mb-3",
    )
    note = ""
    mode_note = await SystemService.notification_mode_note(request)
    if mode_note:
        note = Div(P(mode_note, cls="small text-muted mb-0"), cls="drawer-note-box mb-3")

    if not rows:
        results = empty_state("bell", "No notification entries here", "Try another filter or switch to a wider system role.")
    else:
        desktop_rows = []
        mobile_cards = [
            Div(
                H4(row["title"], cls="h6 fw-semibold mb-1"),
                P(row["body"], cls="text-muted mb-2"),
                Div(status_badge(row["priority"]), status_badge(row["status"]), cls="d-flex flex-wrap gap-2 mb-2"),
                P(f"{row['kind'].title()} - {row['time']}", cls="small text-muted mb-3"),
                Div(
                    Button(
                        "Open",
                        variant="outline-primary",
                        size="md",
                        data_bs_toggle="offcanvas",
                        data_bs_target="#detail-drawer",
                        hx_get=ctx.url_for(
                            f"/system/notifications/{row['notification_id']}/drawer",
                            status_filter=status,
                            kind_filter=kind,
                        ),
                        hx_target="#detail-drawer-body",
                        hx_swap="innerHTML",
                        cls="w-100",
                    ),
                    *(
                        [
                            Button(
                                _notification_status_action(row)[1],
                                variant="outline-primary",
                                size="md",
                                data_bs_toggle="modal",
                                data_bs_target="#confirm-modal",
                                hx_get=ctx.url_for(
                                    f"/system/notifications/{row['notification_id']}/status",
                                    action=_notification_status_action(row)[0],
                                    status_filter=status,
                                    kind_filter=kind,
                                ),
                                hx_target="#confirm-modal-body",
                                hx_swap="innerHTML",
                                cls="w-100",
                            )
                        ]
                        if supports_status
                        else []
                    ),
                    cls="d-grid gap-2",
                ),
                cls="mobile-worker-card",
            )
            for row in rows
        ]
        for row in rows:
            desktop_rows.append(
                [
                    row["time"],
                    row["title"],
                    row["kind"].title(),
                    status_badge(row["priority"]),
                    status_badge(row["status"]),
                    Div(
                        Button(
                            "Open",
                            variant="outline-primary",
                            size="md",
                            data_bs_toggle="offcanvas",
                            data_bs_target="#detail-drawer",
                            hx_get=ctx.url_for(
                                f"/system/notifications/{row['notification_id']}/drawer",
                                status_filter=status,
                                kind_filter=kind,
                            ),
                            hx_target="#detail-drawer-body",
                            hx_swap="innerHTML",
                        ),
                        *(
                            [
                                Button(
                                    _notification_status_action(row)[1],
                                    variant="outline-primary",
                                    size="md",
                                    data_bs_toggle="modal",
                                    data_bs_target="#confirm-modal",
                                    hx_get=ctx.url_for(
                                        f"/system/notifications/{row['notification_id']}/status",
                                        action=_notification_status_action(row)[0],
                                        status_filter=status,
                                        kind_filter=kind,
                                    ),
                                    hx_target="#confirm-modal-body",
                                    hx_swap="innerHTML",
                                )
                            ]
                            if supports_status
                            else []
                        ),
                        cls="d-grid gap-2",
                    ),
                ]
            )
        results = responsive_table(
            ["Time", "Title", "Kind", "Priority", "Status", "Action"],
            desktop_rows,
            mobile_cards,
            results_id="system-notifications-results",
        )
    attrs = {"id": "system-notifications-workspace"}
    if oob:
        attrs["hx_swap_oob"] = "outerHTML:#system-notifications-workspace"
    return Div(status_toggle, note, filter_form, results, **attrs)


async def _app_version_drawer_content(ctx, row: dict[str, Any], *, platform_filter: str = "", status_filter: str = "all") -> Div:
    activate_button = ""
    if row["status"] != "active":
        activate_button = Button(
            "Make current version",
            variant="primary",
            size="md",
            data_bs_toggle="modal",
            data_bs_target="#confirm-modal",
            hx_get=ctx.url_for(
                f"/system/app-versions/{row['version_id']}/activate",
                platform_filter=platform_filter,
                status_filter=status_filter,
            ),
            hx_target="#confirm-modal-body",
            hx_swap="innerHTML",
        )
    return Div(
        H3(f"{row['platform']} {row['version_number']}", cls="h5 fw-semibold"),
        P(row["app_name"], cls="text-muted"),
        Div(status_badge(row["status"]), status_badge(row["force_update"]), cls="d-flex flex-wrap gap-2 mb-3"),
        Div(
            Div(P("Release date", cls="small text-muted mb-1"), P(row["release_date"], cls="fw-semibold mb-0")),
            Div(P("Minimum OS", cls="small text-muted mb-1"), P(row["min_os_version"], cls="fw-semibold mb-0")),
            cls="drawer-meta-grid mb-3",
        ),
        Div(H4("Release note", cls="h6 fw-semibold mb-2"), P(row["notes"] or "No release note added.", cls="mb-0"), cls="drawer-note-box mb-3"),
        Div(activate_button, cls="d-grid gap-2"),
    )


async def _app_versions_table(request: Request, ctx, *, platform: str = "", status: str = "", oob: bool = False) -> Div:
    rows = await SystemService.list_app_versions(request, platform=platform, status=status)
    content: Any
    attrs = {"id": "system-app-versions-table"}
    if oob:
        attrs["hx_swap_oob"] = "outerHTML:#system-app-versions-table"
    if not rows:
        content = empty_state("phone", "No app versions match this filter", "Try another platform or status.")
        return Div(content, **attrs)
    desktop_rows = []
    mobile_cards = []
    for row in rows:
        action_button = Button(
            "Open",
            variant="outline-primary",
            size="md",
            data_bs_toggle="offcanvas",
            data_bs_target="#detail-drawer",
            hx_get=ctx.url_for(
                f"/system/app-versions/{row['version_id']}/drawer",
                platform_filter=platform,
                status_filter=status,
            ),
            hx_target="#detail-drawer-body",
            hx_swap="innerHTML",
        )
        desktop_actions = [action_button]
        mobile_actions = [action_button]
        if row["status"] != "active":
            activate_btn = Button(
                "Make current",
                variant="primary",
                size="md",
                data_bs_toggle="modal",
                data_bs_target="#confirm-modal",
                hx_get=ctx.url_for(
                    f"/system/app-versions/{row['version_id']}/activate",
                    platform_filter=platform,
                    status_filter=status,
                ),
                hx_target="#confirm-modal-body",
                hx_swap="innerHTML",
            )
            desktop_actions.append(activate_btn)
            mobile_actions.append(activate_btn)
        desktop_rows.append(
            [
                row["app_name"],
                row["platform"],
                row["version_number"],
                row["release_date"],
                status_badge(row["status"]),
                row["force_update"],
                Div(*desktop_actions, cls="d-grid gap-2"),
            ]
        )
        mobile_cards.append(
            Div(
                H4(f"{row['platform']} {row['version_number']}", cls="h6 fw-semibold mb-1"),
                P(row["notes"], cls="text-muted mb-2"),
                Div(status_badge(row["status"]), status_badge(row["force_update"]), cls="d-flex flex-wrap gap-2 mb-2"),
                P(f"Release date: {row['release_date']}", cls="small text-muted mb-3"),
                Div(*mobile_actions, cls="d-grid gap-2"),
                cls="mobile-worker-card",
            )
        )
    content = responsive_table(
        ["App", "Platform", "Version", "Release Date", "Status", "Force Update", "Action"],
        desktop_rows,
        mobile_cards,
        results_id="system-app-versions-results",
    )
    return Div(content, **attrs)


async def _sync_summary_cards(request: Request, *, oob: bool = False) -> Div:
    summary = await SystemService.sync_conflict_summary(request)
    changes = await SystemService.sync_changes_snapshot(request)
    attrs = {"id": "system-sync-summary"}
    if oob:
        attrs["hx_swap_oob"] = "outerHTML:#system-sync-summary"
    return Div(
        stat_card("Total conflicts", str(summary["total"]), "Visible sync collisions currently awaiting review", "exclamation-octagon", tone="danger"),
        stat_card("Client ID duplicates", str(summary["client_id"]), "Repeated client-generated identifiers", "phone", tone="warning"),
        stat_card("Key collisions", str(summary["key"]), "Same record keys appearing more than once", "diagram-3", tone="primary"),
        stat_card("Last 24h changes", str(changes["total_changes"]), "Recent offline-to-server change volume from the sync endpoint", "arrow-repeat", tone="info"),
        cls="counts-stat-grid",
        **attrs,
    )


async def _sync_resolution_actions(ctx, row: dict[str, Any]) -> Div:
    buttons = [
        Button(
            "Keep server",
            variant="outline-primary",
            size="md",
            data_bs_toggle="modal",
            data_bs_target="#confirm-modal",
            hx_get=ctx.url_for(f"/system/sync/conflicts/{row['conflict_id']}/resolve", resolution="keep_server"),
            hx_target="#confirm-modal-body",
            hx_swap="innerHTML",
        ),
        Button(
            "Keep client",
            variant="outline-primary",
            size="md",
            data_bs_toggle="modal",
            data_bs_target="#confirm-modal",
            hx_get=ctx.url_for(f"/system/sync/conflicts/{row['conflict_id']}/resolve", resolution="keep_client"),
            hx_target="#confirm-modal-body",
            hx_swap="innerHTML",
        ),
    ]
    if row["merge_allowed"]:
        buttons.append(
            Button(
                "Merge",
                variant="primary",
                size="md",
                data_bs_toggle="modal",
                data_bs_target="#confirm-modal",
                hx_get=ctx.url_for(f"/system/sync/conflicts/{row['conflict_id']}/resolve", resolution="merge"),
                hx_target="#confirm-modal-body",
                hx_swap="innerHTML",
            )
        )
    return Div(*buttons, cls="d-grid gap-2")


async def _sync_conflict_drawer_content(ctx, row: dict[str, Any]) -> Div:
    return Div(
        H3(row["title"], cls="h5 fw-semibold"),
        P("Sync governance detail", cls="text-muted"),
        Div(
            status_badge("danger" if row["kind"] == "key" else "warning"),
            status_badge(row["model"]),
            cls="d-flex flex-wrap gap-2 mb-3",
        ),
        Div(
            Div(P("Conflict ID", cls="small text-muted mb-1"), P(row["conflict_id"], cls="fw-semibold mb-0")),
            Div(P("Duplicate count", cls="small text-muted mb-1"), P(str(row["count"]), cls="fw-semibold mb-0")),
            cls="drawer-meta-grid mb-3",
        ),
        Div(H4("Record detail", cls="h6 fw-semibold mb-2"), P(row["detail"], cls="mb-0"), cls="drawer-note-box mb-3"),
        Div(
            P(
                "Choose a resolution that matches the record truth. Merge is available only where the backend supports it safely.",
                cls="small text-muted mb-3",
            ),
            _sync_resolution_actions(ctx, row),
            cls="d-grid gap-2",
        ),
    )


async def _sync_workspace(request: Request, ctx, *, oob: bool = False) -> Div:
    note = await SystemService.sync_mode_note(request)
    attrs = {"id": "system-sync-workspace"}
    if oob:
        attrs["hx_swap_oob"] = "outerHTML:#system-sync-workspace"
    if note:
        return Div(
            Div(P(note, cls="small text-muted mb-0"), cls="drawer-note-box mb-3"),
            empty_state("arrow-repeat", "Backend connection required", "Sign in to review sync conflicts."),
            **attrs,
        )
    rows = await SystemService.list_sync_conflicts(request)
    if not rows:
        return Div(
            empty_state("check-circle", "No sync conflicts", "No duplicate sync records are waiting for review."),
            **attrs,
        )
    desktop_rows = []
    mobile_cards = []
    for row in rows:
        open_btn = Button(
            "Open",
            variant="outline-primary",
            size="md",
            data_bs_toggle="offcanvas",
            data_bs_target="#detail-drawer",
            hx_get=ctx.url_for(f"/system/sync/conflicts/{row['conflict_id']}/drawer"),
            hx_target="#detail-drawer-body",
            hx_swap="innerHTML",
        )
        desktop_rows.append(
            [
                row["model"].replace("_", " ").title(),
                row["kind"].replace("_", " ").title(),
                row["detail"],
                str(row["count"]),
                Div(open_btn, cls="d-grid gap-2"),
            ]
        )
        mobile_cards.append(
            Div(
                H4(row["title"], cls="h6 fw-semibold mb-1"),
                P(row["detail"], cls="text-muted mb-2"),
                Div(status_badge(row["model"]), status_badge(row["kind"]), cls="d-flex flex-wrap gap-2 mb-2"),
                P(f"{row['count']} duplicate record(s) detected.", cls="small text-muted mb-3"),
                Div(open_btn, cls="d-grid gap-2"),
                cls="mobile-worker-card",
            )
        )
    return Div(
        responsive_table(
            ["Model", "Conflict", "Detail", "Count", "Action"],
            desktop_rows,
            mobile_cards,
            results_id="system-sync-results",
        ),
        **attrs,
    )



async def _public_contact_drawer_content(ctx, row: dict[str, Any], *, status_filter: str = "all", search: str = "") -> Div:
    return Div(
        H3(row["name"], cls="h5 fw-semibold"),
        P(row["subject"], cls="text-muted"),
        Div(
            status_badge(row["status"]),
            cls="d-flex flex-wrap gap-2 mb-3",
        ),
        Div(
            Div(P("Email", cls="small text-muted mb-1"), P(row["email"] or "Not supplied", cls="fw-semibold mb-0")),
            Div(P("Phone", cls="small text-muted mb-1"), P(row["phone"] or "Not supplied", cls="fw-semibold mb-0")),
            cls="drawer-meta-grid mb-3",
        ),
        Div(H4("Message", cls="h6 fw-semibold mb-2"), P(row["message"], cls="mb-0"), cls="drawer-note-box mb-3"),
        Div(
            P(f"Submitted: {row['created_at']}", cls="small text-muted mb-1"),
            P(f"Reviewed: {row['reviewed_at'] or 'Not yet reviewed'}", cls="small text-muted mb-0"),
            cls="drawer-note-box mb-3",
        ),
        Div(
            Button(
                "Review submission",
                variant="primary",
                size="md",
                data_bs_toggle="modal",
                data_bs_target="#confirm-modal",
                hx_get=ctx.url_for(f"/system/public-intake/contact/{row['submission_id']}/review", status_filter=status_filter, search=search),
                hx_target="#confirm-modal-body",
                hx_swap="innerHTML",
            ),
            cls="d-grid gap-2",
        ),
    )


async def _public_prayer_drawer_content(ctx, row: dict[str, Any], *, status_filter: str = "all", urgent_filter: str = "all", search: str = "") -> Div:
    return Div(
        H3(row["name"], cls="h5 fw-semibold"),
        P("Public prayer request", cls="text-muted"),
        Div(
            status_badge(row["status"]),
            status_badge("urgent" if row["is_urgent"] else "regular"),
            cls="d-flex flex-wrap gap-2 mb-3",
        ),
        Div(
            Div(P("Email", cls="small text-muted mb-1"), P(row["email"] or "Not supplied", cls="fw-semibold mb-0")),
            Div(P("Phone", cls="small text-muted mb-1"), P(row["phone"] or "Not supplied", cls="fw-semibold mb-0")),
            cls="drawer-meta-grid mb-3",
        ),
        Div(H4("Prayer request", cls="h6 fw-semibold mb-2"), P(row["request"], cls="mb-0"), cls="drawer-note-box mb-3"),
        Div(
            P(f"Submitted: {row['created_at']}", cls="small text-muted mb-1"),
            P(f"Reviewed: {row['reviewed_at'] or 'Not yet reviewed'}", cls="small text-muted mb-0"),
            cls="drawer-note-box mb-3",
        ),
        Div(
            Button(
                "Review request",
                variant="primary",
                size="md",
                data_bs_toggle="modal",
                data_bs_target="#confirm-modal",
                hx_get=ctx.url_for(f"/system/public-intake/prayer/{row['submission_id']}/review", status_filter=status_filter, urgent_filter=urgent_filter, search=search),
                hx_target="#confirm-modal-body",
                hx_swap="innerHTML",
            ),
            cls="d-grid gap-2",
        ),
    )


async def _public_contact_workspace(request: Request, ctx, *, status: str = "all", search: str = "", oob: bool = False) -> Div:
    rows = await SystemService.list_public_contacts(request, status=status, search=search)
    attrs = {"id": "system-public-contact-workspace"}
    if oob:
        attrs["hx_swap_oob"] = "outerHTML:#system-public-contact-workspace"
    filter_form = Form(
        *hidden_context_inputs(ctx),
        filter_field(
            "Contact status",
            Select(
                Option("All status", value="all"),
                Option("New", value="new", selected=status == "new"),
                Option("Reviewed", value="reviewed", selected=status == "reviewed"),
                Option("Closed", value="closed", selected=status == "closed"),
                Option("Routed", value="routed", selected=status == "routed"),
                name="status",
                cls="form-select",
            ),
            field_id="public-contact-status",
        ),
        filter_field(
            "Search contact submissions",
            Input(type="search", name="search", value=search, placeholder="Search name, email, or subject", cls="form-control"),
            field_id="public-contact-search",
        ),
        hx_get=ctx.url_for("/system/public-intake/contact/list"),
        hx_target="#system-public-contact-workspace",
        hx_swap="outerHTML",
        hx_trigger="change from:select, keyup changed delay:350ms from:input",
        cls="admin-filter-grid mb-3",
    )
    if not rows:
        content = empty_state("envelope", "No public contact submissions", "No public contact requests are available.")
    else:
        desktop_rows = [
            [
                row["created_at"],
                row["name"],
                row["subject"],
                row["email"],
                status_badge(row["status"]),
                Div(
                    Button(
                        "Open",
                        variant="outline-primary",
                        size="md",
                        data_bs_toggle="offcanvas",
                        data_bs_target="#detail-drawer",
                        hx_get=ctx.url_for(f"/system/public-intake/contact/{row['submission_id']}/drawer", status_filter=status, search=search),
                        hx_target="#detail-drawer-body",
                        hx_swap="innerHTML",
                    ),
                    Button(
                        "Review",
                        variant="primary",
                        size="md",
                        data_bs_toggle="modal",
                        data_bs_target="#confirm-modal",
                        hx_get=ctx.url_for(f"/system/public-intake/contact/{row['submission_id']}/review", status_filter=status, search=search),
                        hx_target="#confirm-modal-body",
                        hx_swap="innerHTML",
                    ),
                    cls="d-grid gap-2",
                ),
            ]
            for row in rows
        ]
        mobile_cards = [
            Div(
                H4(row["name"], cls="h6 fw-semibold mb-1"),
                P(row["subject"], cls="text-body-emphasis mb-1"),
                P(row["email"], cls="text-muted mb-2"),
                Div(status_badge(row["status"]), cls="mb-2"),
                P(f"Submitted: {row['created_at']}", cls="small text-muted mb-3"),
                Div(
                    Button(
                        "Open",
                        variant="outline-primary",
                        size="md",
                        data_bs_toggle="offcanvas",
                        data_bs_target="#detail-drawer",
                        hx_get=ctx.url_for(f"/system/public-intake/contact/{row['submission_id']}/drawer", status_filter=status, search=search),
                        hx_target="#detail-drawer-body",
                        hx_swap="innerHTML",
                        cls="w-100",
                    ),
                    Button(
                        "Review",
                        variant="primary",
                        size="md",
                        data_bs_toggle="modal",
                        data_bs_target="#confirm-modal",
                        hx_get=ctx.url_for(f"/system/public-intake/contact/{row['submission_id']}/review", status_filter=status, search=search),
                        hx_target="#confirm-modal-body",
                        hx_swap="innerHTML",
                        cls="w-100",
                    ),
                    cls="d-grid gap-2",
                ),
                cls="mobile-worker-card",
            )
            for row in rows
        ]
        content = responsive_table(
            ["Submitted", "Name", "Subject", "Email", "Status", "Action"],
            desktop_rows,
            mobile_cards,
            results_id="system-public-contact-results",
        )
    return Div(filter_form, content, **attrs)


async def _public_prayer_workspace(request: Request, ctx, *, status: str = "all", urgent: str = "all", search: str = "", oob: bool = False) -> Div:
    rows = await SystemService.list_public_prayers(request, status=status, urgent=urgent, search=search)
    attrs = {"id": "system-public-prayer-workspace"}
    if oob:
        attrs["hx_swap_oob"] = "outerHTML:#system-public-prayer-workspace"
    filter_form = Form(
        *hidden_context_inputs(ctx),
        filter_field(
            "Prayer status",
            Select(
                Option("All status", value="all"),
                Option("New", value="new", selected=status == "new"),
                Option("Reviewed", value="reviewed", selected=status == "reviewed"),
                Option("Closed", value="closed", selected=status == "closed"),
                Option("Routed", value="routed", selected=status == "routed"),
                name="status",
                cls="form-select",
            ),
            field_id="public-prayer-status",
        ),
        filter_field(
            "Urgency",
            Select(
                Option("All urgency", value="all"),
                Option("Urgent", value="urgent", selected=urgent == "urgent"),
                Option("Regular", value="regular", selected=urgent == "regular"),
                name="urgent",
                cls="form-select",
            ),
            field_id="public-prayer-urgency",
        ),
        filter_field(
            "Search prayer requests",
            Input(type="search", name="search", value=search, placeholder="Search name, email, or request", cls="form-control"),
            field_id="public-prayer-search",
        ),
        hx_get=ctx.url_for("/system/public-intake/prayer/list"),
        hx_target="#system-public-prayer-workspace",
        hx_swap="outerHTML",
        hx_trigger="change from:select, keyup changed delay:350ms from:input",
        cls="admin-filter-grid mb-3",
    )
    if not rows:
        content = empty_state("heart", "No public prayer submissions", "No public prayer requests are available.")
    else:
        desktop_rows = [
            [
                row["created_at"],
                row["name"],
                "Urgent" if row["is_urgent"] else "Regular",
                row["email"] or row["phone"] or "Not supplied",
                status_badge(row["status"]),
                Div(
                    Button(
                        "Open",
                        variant="outline-primary",
                        size="md",
                        data_bs_toggle="offcanvas",
                        data_bs_target="#detail-drawer",
                        hx_get=ctx.url_for(f"/system/public-intake/prayer/{row['submission_id']}/drawer", status_filter=status, urgent_filter=urgent, search=search),
                        hx_target="#detail-drawer-body",
                        hx_swap="innerHTML",
                    ),
                    Button(
                        "Review",
                        variant="primary",
                        size="md",
                        data_bs_toggle="modal",
                        data_bs_target="#confirm-modal",
                        hx_get=ctx.url_for(f"/system/public-intake/prayer/{row['submission_id']}/review", status_filter=status, urgent_filter=urgent, search=search),
                        hx_target="#confirm-modal-body",
                        hx_swap="innerHTML",
                    ),
                    cls="d-grid gap-2",
                ),
            ]
            for row in rows
        ]
        mobile_cards = [
            Div(
                H4(row["name"], cls="h6 fw-semibold mb-1"),
                P(row["request"], cls="text-body-emphasis mb-2"),
                Div(status_badge(row["status"]), status_badge("urgent" if row["is_urgent"] else "regular"), cls="d-flex flex-wrap gap-2 mb-2"),
                P(f"Submitted: {row['created_at']}", cls="small text-muted mb-3"),
                Div(
                    Button(
                        "Open",
                        variant="outline-primary",
                        size="md",
                        data_bs_toggle="offcanvas",
                        data_bs_target="#detail-drawer",
                        hx_get=ctx.url_for(f"/system/public-intake/prayer/{row['submission_id']}/drawer", status_filter=status, urgent_filter=urgent, search=search),
                        hx_target="#detail-drawer-body",
                        hx_swap="innerHTML",
                        cls="w-100",
                    ),
                    Button(
                        "Review",
                        variant="primary",
                        size="md",
                        data_bs_toggle="modal",
                        data_bs_target="#confirm-modal",
                        hx_get=ctx.url_for(f"/system/public-intake/prayer/{row['submission_id']}/review", status_filter=status, urgent_filter=urgent, search=search),
                        hx_target="#confirm-modal-body",
                        hx_swap="innerHTML",
                        cls="w-100",
                    ),
                    cls="d-grid gap-2",
                ),
                cls="mobile-worker-card",
            )
            for row in rows
        ]
        content = responsive_table(
            ["Submitted", "Name", "Urgency", "Contact", "Status", "Action"],
            desktop_rows,
            mobile_cards,
            results_id="system-public-prayer-results",
        )
    return Div(filter_form, content, **attrs)



def register_system_ops_routes(app) -> None:
    @app.get("/system/notifications")
    async def system_notifications_page(request: Request, status: str = "all", kind: str = "all"):
        ctx = build_context(request)
        blocked = _system_guard(ctx, 5, "Notification Center", "Notification history opens to state-level administration and above.")
        if blocked is not None:
            body = page_stack(page_intro("System", "System notifications and governance alerts.", scope_label=ctx.current_scope_label, scope_kind=ctx.current_scope_kind), blocked)
        else:
            body = page_stack(
                page_intro("System", "Review notification history, release alerts, RBAC reminders, and health notices in one page.", scope_label=ctx.current_scope_label, scope_kind=ctx.current_scope_kind),
                _system_nav(ctx, "notifications"),
                _system_loading_section(
                    "system-notifications-content",
                    hx_get=ctx.url_for("/system/notifications/content", status=status, kind=kind),
                    message="Loading notification history.",
                ),
            )
        return shell_layout(
            ctx,
            request_path=request.url.path,
            active_key="system",
            title="Notification Center",
            subtitle="System alerts and history.",
            primary_action=None,
            content=body,
        )

    @app.get("/system/notifications/content")
    async def system_notifications_content(request: Request, status: str = "all", kind: str = "all"):
        ctx = build_context(request)
        if not _system_allowed(ctx, 5):
            return Div(
                section_card(
                    "Notification Center",
                    "Notification history opens from national-level roles upward.",
                    empty_state("shield-lock", "Notification Center", "Notification history opens from national-level roles upward."),
                ),
                id="system-notifications-content",
            )
        summary_cards, workspace = await asyncio.gather(
            _notification_summary_cards(request, ctx),
            _notifications_workspace(request, ctx, status=status, kind=kind),
        )
        return Div(
            section_card(
                "Notification Center",
                "Notification history and status.",
                summary_cards,
                workspace,
            ),
            id="system-notifications-content",
        )

    @app.get("/system/notifications/list")
    async def system_notifications_list(request: Request, status: str = "all", kind: str = "all"):
        ctx = build_context(request)
        return await _notifications_workspace(request, ctx, status=status, kind=kind)

    @app.get("/system/notifications/{notification_id}/drawer")
    async def system_notification_drawer(request: Request, notification_id: str, status_filter: str = "all", kind_filter: str = "all"):
        ctx = build_context(request)
        row = await SystemService.get_notification(request, ctx, notification_id, status=status_filter, kind=kind_filter)
        if row is None:
            return P("Notification not found.", cls="text-muted")
        return await _notification_drawer_content(
            ctx,
            row,
            status_filter=status_filter,
            kind_filter=kind_filter,
            allow_status_actions=await SystemService.supports_notification_status(request),
        )

    @app.get("/system/notifications/{notification_id}/status")
    async def system_notification_status_confirm(
        request: Request,
        notification_id: str,
        action: str = "read",
        status_filter: str = "all",
        kind_filter: str = "all",
    ):
        ctx = build_context(request)
        if not await SystemService.supports_notification_status(request):
            return P("Notification status changes are not available.", cls="text-muted")
        row = await SystemService.get_notification(request, ctx, notification_id, status=status_filter, kind=kind_filter)
        if row is None:
            return P("Notification not found.", cls="text-muted")
        label = "Mark as read" if action == "read" else "Mark as unread"
        return Form(
            *hidden_context_inputs(ctx),
            Input(type="hidden", name="action", value=action),
            Input(type="hidden", name="status_filter", value=status_filter),
            Input(type="hidden", name="kind_filter", value=kind_filter),
            H3(label, cls="h5 fw-semibold"),
            P(row["title"], cls="text-muted"),
            P("Update this notification status.", cls="small text-muted mb-3"),
            Button(label, variant="primary", type="submit", cls="w-100"),
            hx_post=ctx.url_for(f"/system/notifications/{notification_id}/status"),
            hx_target="#confirm-modal-body",
            hx_swap="innerHTML",
        )

    @app.post("/system/notifications/{notification_id}/status")
    async def system_notification_status_update(request: Request, notification_id: str):
        form = await request.form()
        data = {key: str(value) for key, value in form.items()}
        ctx = build_context(request)
        if not _system_allowed(ctx, 5):
            return P("This action is not available for the current level.", cls="text-muted")
        status_filter = data.get("status_filter", "all")
        kind_filter = data.get("kind_filter", "all")
        if await SystemService.live_enabled(request):
            updated = await SystemService.set_notification_status(request, notification_id, status=data.get("action", "read"))
            if updated is None:
                return P("Notification not found.", cls="text-muted")
            row = await SystemService.get_notification(request, ctx, notification_id, status=status_filter, kind=kind_filter)
            if row is None:
                return P("Notification not found.", cls="text-muted")
        else:
            row = STORE.set_system_notification_status(
                notification_id,
                status=data.get("action", "read"),
                actor_name=ctx.profile.user_name,
            )
            if row is None or row["path"] != "global" and not row["path"].startswith(ctx.current_scope_path):
                return P("Notification not found.", cls="text-muted")
        message = "Notification marked as read." if data.get("action", "read") == "read" else "Notification marked as unread."
        return simple_toast_response(
            content=(
                Div(H3("Notification updated", cls="h5 fw-semibold"), P(message, cls="mb-0")),
                await _notification_summary_cards(request, ctx, oob=True),
                await _notifications_workspace(request, ctx, status=status_filter, kind=kind_filter, oob=True),
                Div(
                    await _notification_drawer_content(ctx, row, status_filter=status_filter, kind_filter=kind_filter),
                    id="detail-drawer-body",
                    hx_swap_oob="innerHTML:#detail-drawer-body",
                ),
            ),
            message=message,
            variant="success",
        )

    @app.get("/system/public-intake")
    async def system_public_intake_page(request: Request, contact_status: str = "all", contact_search: str = "", prayer_status: str = "all", prayer_urgent: str = "all", prayer_search: str = ""):
        ctx = build_context(request)
        blocked = _system_guard(ctx, 5, "Public Intake", "Public website submissions open to state-level administration and above.")
        if blocked is not None:
            body = page_stack(page_intro("System", "Review public website submissions.", scope_label=ctx.current_scope_label, scope_kind=ctx.current_scope_kind), blocked)
        elif not await SystemService.live_enabled(request):
            body = page_stack(
                page_intro("System", "Review public website submissions.", scope_label=ctx.current_scope_label, scope_kind=ctx.current_scope_kind),
                _system_nav(ctx, "public_intake"),
                section_card(
                    "Public Intake",
                    "Backend connection required.",
                    empty_state("globe", "Backend connection required", "Public website submissions require backend access."),
                ),
            )
        else:
            contact_ws, prayer_ws = await asyncio.gather(
                _public_contact_workspace(request, ctx, status=contact_status, search=contact_search),
                _public_prayer_workspace(request, ctx, status=prayer_status, urgent=prayer_urgent, search=prayer_search),
            )
            body = page_stack(
                page_intro("System", "Review contact and prayer submissions from the public website without leaving the governance shell.", scope_label=ctx.current_scope_label, scope_kind=ctx.current_scope_kind),
                _system_nav(ctx, "public_intake"),
                section_card(
                    "Public Contact Submissions",
                    "Follow up on general enquiries sent from the public website.",
                    contact_ws,
                ),
                section_card(
                    "Public Prayer Submissions",
                    "Track and route prayer requests sent from the public website.",
                    prayer_ws,
                ),
            )
        return shell_layout(
            ctx,
            request_path=request.url.path,
            active_key="system",
            title="Public Intake",
            subtitle="Public website submissions and review actions.",
            primary_action=None,
            content=body,
        )

    @app.get("/system/public-intake/contact/list")
    async def system_public_contact_list(request: Request, status: str = "all", search: str = ""):
        ctx = build_context(request)
        return await _public_contact_workspace(request, ctx, status=status, search=search)

    @app.get("/system/public-intake/prayer/list")
    async def system_public_prayer_list(request: Request, status: str = "all", urgent: str = "all", search: str = ""):
        ctx = build_context(request)
        return await _public_prayer_workspace(request, ctx, status=status, urgent=urgent, search=search)

    @app.get("/system/public-intake/contact/{submission_id}/drawer")
    async def system_public_contact_drawer(request: Request, submission_id: str, status_filter: str = "all", search: str = ""):
        ctx = build_context(request)
        rows = await SystemService.list_public_contacts(request, status=status_filter, search=search)
        row = next((item for item in rows if item["submission_id"] == submission_id), None)
        if row is None:
            return P("Public contact submission not found.", cls="text-muted")
        return await _public_contact_drawer_content(ctx, row, status_filter=status_filter, search=search)

    @app.get("/system/public-intake/prayer/{submission_id}/drawer")
    async def system_public_prayer_drawer(request: Request, submission_id: str, status_filter: str = "all", urgent_filter: str = "all", search: str = ""):
        ctx = build_context(request)
        rows = await SystemService.list_public_prayers(request, status=status_filter, urgent=urgent_filter, search=search)
        row = next((item for item in rows if item["submission_id"] == submission_id), None)
        if row is None:
            return P("Public prayer submission not found.", cls="text-muted")
        return await _public_prayer_drawer_content(ctx, row, status_filter=status_filter, urgent_filter=urgent_filter, search=search)

    @app.get("/system/public-intake/contact/{submission_id}/review")
    async def system_public_contact_review_form(request: Request, submission_id: str, status_filter: str = "all", search: str = ""):
        rows = await SystemService.list_public_contacts(request, status=status_filter, search=search)
        row = next((item for item in rows if item["submission_id"] == submission_id), None)
        if row is None:
            return P("Public contact submission not found.", cls="text-muted")
        ctx = build_context(request)
        return Form(
            *hidden_context_inputs(ctx),
            Input(type="hidden", name="status_filter", value=status_filter),
            Input(type="hidden", name="search", value=search),
            H3("Review contact submission", cls="h5 fw-semibold"),
            P(f"{row['name']} - {row['subject']}", cls="text-muted"),
            Select(
                Option("Reviewed", value="reviewed"),
                Option("Routed", value="routed"),
                Option("Closed", value="closed"),
                name="status",
                cls="form-select mb-3",
                required=True,
            ),
            Textarea(name="review_note", placeholder="Add a follow-up note", cls="form-control mb-3", rows="4"),
            Button("Save review", variant="primary", type="submit", cls="w-100"),
            hx_post=f"/system/public-intake/contact/{submission_id}/review",
            hx_target="#confirm-modal-body",
            hx_swap="innerHTML",
        )

    @app.post("/system/public-intake/contact/{submission_id}/review")
    async def system_public_contact_review_submit(request: Request, submission_id: str):
        form = await request.form()
        data = {key: str(value) for key, value in form.items()}
        ctx = build_context(request)
        if not _system_allowed(ctx, 5):
            return P("This action is not available for the current level.", cls="text-muted")
        row = await SystemService.review_public_contact(request, submission_id, status=data.get("status", "reviewed"), review_note=data.get("review_note", ""))
        if row is None:
            return P("Public contact submission not found.", cls="text-muted")
        status_filter = data.get("status_filter", "all")
        search = data.get("search", "")
        return simple_toast_response(
            content=(
                Div(H3("Contact submission updated", cls="h5 fw-semibold"), P(f"{row['name']} was marked as {row['status']}.", cls="mb-0")),
                await _public_contact_workspace(request, ctx, status=status_filter, search=search, oob=True),
                Div(
                    await _public_contact_drawer_content(ctx, row, status_filter=status_filter, search=search),
                    id="detail-drawer-body",
                    hx_swap_oob="innerHTML:#detail-drawer-body",
                ),
            ),
            message="Public contact submission updated.",
            variant="success",
        )

    @app.get("/system/public-intake/prayer/{submission_id}/review")
    async def system_public_prayer_review_form(request: Request, submission_id: str, status_filter: str = "all", urgent_filter: str = "all", search: str = ""):
        rows = await SystemService.list_public_prayers(request, status=status_filter, urgent=urgent_filter, search=search)
        row = next((item for item in rows if item["submission_id"] == submission_id), None)
        if row is None:
            return P("Public prayer submission not found.", cls="text-muted")
        ctx = build_context(request)
        return Form(
            *hidden_context_inputs(ctx),
            Input(type="hidden", name="status_filter", value=status_filter),
            Input(type="hidden", name="urgent_filter", value=urgent_filter),
            Input(type="hidden", name="search", value=search),
            H3("Review prayer submission", cls="h5 fw-semibold"),
            P(row["name"], cls="text-muted"),
            Select(
                Option("Reviewed", value="reviewed"),
                Option("Routed", value="routed"),
                Option("Closed", value="closed"),
                name="status",
                cls="form-select mb-3",
                required=True,
            ),
            Textarea(name="review_note", placeholder="Add a prayer follow-up note", cls="form-control mb-3", rows="4"),
            Button("Save review", variant="primary", type="submit", cls="w-100"),
            hx_post=f"/system/public-intake/prayer/{submission_id}/review",
            hx_target="#confirm-modal-body",
            hx_swap="innerHTML",
        )

    @app.post("/system/public-intake/prayer/{submission_id}/review")
    async def system_public_prayer_review_submit(request: Request, submission_id: str):
        form = await request.form()
        data = {key: str(value) for key, value in form.items()}
        ctx = build_context(request)
        if not _system_allowed(ctx, 5):
            return P("This action is not available for the current level.", cls="text-muted")
        row = await SystemService.review_public_prayer(request, submission_id, status=data.get("status", "reviewed"), review_note=data.get("review_note", ""))
        if row is None:
            return P("Public prayer submission not found.", cls="text-muted")
        status_filter = data.get("status_filter", "all")
        urgent_filter = data.get("urgent_filter", "all")
        search = data.get("search", "")
        return simple_toast_response(
            content=(
                Div(H3("Prayer submission updated", cls="h5 fw-semibold"), P(f"{row['name']} was marked as {row['status']}.", cls="mb-0")),
                await _public_prayer_workspace(request, ctx, status=status_filter, urgent=urgent_filter, search=search, oob=True),
                Div(
                    await _public_prayer_drawer_content(ctx, row, status_filter=status_filter, urgent_filter=urgent_filter, search=search),
                    id="detail-drawer-body",
                    hx_swap_oob="innerHTML:#detail-drawer-body",
                ),
            ),
            message="Public prayer submission updated.",
            variant="success",
        )

    @app.get("/system/sync")
    async def system_sync_page(request: Request):
        ctx = build_context(request)
        blocked = _system_guard(ctx, 5, "Sync Governance", "Sync governance opens to state-level administration and above.")
        if blocked is not None:
            body = page_stack(page_intro("System", "Review sync conflicts and recent offline activity.", scope_label=ctx.current_scope_label, scope_kind=ctx.current_scope_kind), blocked)
        else:
            body = page_stack(
                page_intro("System", "Review duplicate sync records and recent offline-to-server movement without leaving the admin shell.", scope_label=ctx.current_scope_label, scope_kind=ctx.current_scope_kind),
                _system_nav(ctx, "sync"),
                section_card(
                    "Sync Governance",
                    "Resolve duplicate sync records and review recent sync activity.",
                    Div(
                        await _sync_summary_cards(request),
                        await _sync_workspace(request, ctx),
                        cls="d-grid gap-3",
                    ),
                ),
            )
        return shell_layout(
            ctx,
            request_path=request.url.path,
            active_key="system",
            title="Sync Governance",
            subtitle="Conflict review and offline sync oversight.",
            primary_action=None,
            content=body,
        )

    @app.get("/system/sync/list")
    async def system_sync_list(request: Request):
        ctx = build_context(request)
        return await _sync_workspace(request, ctx)

    @app.get("/system/sync/conflicts/{conflict_id}/drawer")
    async def system_sync_conflict_drawer(request: Request, conflict_id: str):
        ctx = build_context(request)
        row = await SystemService.get_sync_conflict(request, conflict_id)
        if row is None:
            return P("Sync conflict not found.", cls="text-muted")
        return await _sync_conflict_drawer_content(ctx, row)

    @app.get("/system/sync/conflicts/{conflict_id}/resolve")
    async def system_sync_conflict_resolve_confirm(request: Request, conflict_id: str, resolution: str = "keep_server"):
        ctx = build_context(request)
        row = await SystemService.get_sync_conflict(request, conflict_id)
        if row is None:
            return P("Sync conflict not found.", cls="text-muted")
        labels = {
            "keep_server": "Keep server copy",
            "keep_client": "Keep client copy",
            "merge": "Merge records",
        }
        if resolution == "merge" and not row["merge_allowed"]:
            return P("Merge is not supported for this conflict.", cls="text-muted")
        return Form(
            *hidden_context_inputs(ctx),
            H3(labels.get(resolution, "Resolve conflict"), cls="h5 fw-semibold"),
            P(row["title"], cls="text-muted"),
            P(
                "Apply the selected sync resolution.",
                cls="small text-muted mb-3",
            ),
            Input(type="hidden", name="resolution", value=resolution),
            Button(labels.get(resolution, "Resolve conflict"), variant="primary", type="submit", cls="w-100"),
            hx_post=ctx.url_for(f"/system/sync/conflicts/{conflict_id}/resolve"),
            hx_target="#confirm-modal-body",
            hx_swap="innerHTML",
        )

    @app.post("/system/sync/conflicts/{conflict_id}/resolve")
    async def system_sync_conflict_resolve_submit(request: Request, conflict_id: str):
        form = await request.form()
        data = {key: str(value) for key, value in form.items()}
        ctx = build_context(request)
        if not _system_allowed(ctx, 5):
            return P("This action is not available for the current level.", cls="text-muted")
        resolution = data.get("resolution", "keep_server")
        result = await SystemService.resolve_sync_conflict(request, conflict_id, resolution=resolution)
        if result is None:
            return P("Live sync conflict resolution requires backend mode.", cls="text-muted")
        return simple_toast_response(
            content=(
                Div(
                    H3("Sync conflict resolved", cls="h5 fw-semibold"),
                    P(str(result.get("message") or "The sync conflict was resolved successfully."), cls="mb-0"),
                ),
                await _sync_summary_cards(request, oob=True),
                await _sync_workspace(request, ctx, oob=True),
                Div(
                    P("This conflict has been removed if the resolution completed successfully.", cls="mb-0"),
                    id="detail-drawer-body",
                    hx_swap_oob="innerHTML:#detail-drawer-body",
                ),
            ),
            message="Sync conflict resolved.",
            variant="success",
        )

    @app.get("/system/app-versions")
    async def system_app_versions_page(request: Request, platform: str = "", status: str = "all"):
        ctx = build_context(request)
        blocked = _system_guard(ctx, 5, "App Version Management", "App version management opens to state-level administration and above.")
        if blocked is not None:
            body = page_stack(page_intro("System", "Manage app release records.", scope_label=ctx.current_scope_label, scope_kind=ctx.current_scope_kind), blocked)
        else:
            rows = await SystemService.list_app_versions(request, platform=platform, status=status)
            body = page_stack(
                page_intro("System", "Track release versions, draft builds, and force-update settings without leaving the admin shell.", scope_label=ctx.current_scope_label, scope_kind=ctx.current_scope_kind),
                _system_nav(ctx, "versions"),
                section_card(
                    "App Version Management",
                    f"{len(rows)} version record(s) are available.",
                    Form(
                        *hidden_context_inputs(ctx),
                        Select(
                            Option("All platforms", value=""),
                            Option("Android", value="Android", selected=platform == "Android"),
                            Option("iOS", value="iOS", selected=platform == "iOS"),
                            name="platform",
                            cls="form-select",
                        ),
                        Select(
                            Option("All status", value="all"),
                            Option("Active", value="active", selected=status == "active"),
                            Option("Draft", value="draft", selected=status == "draft"),
                            name="status",
                            cls="form-select",
                        ),
                        action=ctx.url_for("/system/app-versions"),
                        method="get",
                        cls="admin-filter-grid mb-3",
                    ),
                    await _app_versions_table(request, ctx, platform=platform, status=status),
                ),
            )
        primary = None
        if _system_allowed(ctx, 5):
            primary = primary_button(
                "Add Version",
                href="#",
                data_bs_toggle="offcanvas",
                data_bs_target="#form-drawer",
                hx_get=ctx.url_for("/system/app-versions/new"),
                hx_target="#form-drawer-body",
                hx_swap="innerHTML",
            )
        return shell_layout(
            ctx,
            request_path=request.url.path,
            active_key="system",
            title="App Versions",
            subtitle="Release management and rollout records.",
            primary_action=primary,
            content=body,
        )

    @app.get("/system/app-versions/new")
    async def new_app_version_form(request: Request):
        ctx = build_context(request)
        if not _system_allowed(ctx, 5):
            return P("This form is not available for the current level.", cls="text-muted")
        live_mode = await SystemService.live_enabled(request)
        return Form(
            *hidden_context_inputs(ctx),
            H3("Add app version", cls="h5 fw-semibold"),
            P(
                "Keep release records simple and easy to review on mobile."
                if not live_mode
                else "This backend-backed form stores the core release fields the server already supports.",
                cls="text-muted",
            ),
            Div(
                Input(type="text", name="app_name", value="DCLM Admin", cls="form-control", required=True),
                Select(
                    Option("Android", value="Android"),
                    Option("iOS", value="iOS"),
                    name="platform",
                    cls="form-select",
                    required=True,
                ),
                cls="drawer-two-up mb-3",
            ),
            Div(
                Input(type="text", name="version_number", placeholder="Version number", cls="form-control", required=True),
                Input(type="text", name="min_os_version", placeholder="Minimum OS version", cls="form-control", required=True),
                cls="drawer-two-up mb-3",
            ),
            Div(
                Input(type="date", name="release_date", value=TODAY.isoformat(), cls="form-control", required=True),
                Select(
                    Option("Draft", value="draft"),
                    Option("Active", value="active"),
                    name="status",
                    cls="form-select",
                    required=True,
                ),
                cls="drawer-two-up mb-3",
            ),
            *(
                [
                    Select(
                        Option("No", value="No"),
                        Option("Yes", value="Yes"),
                        name="force_update",
                        cls="form-select mb-3",
                        required=True,
                    )
                ]
                if not live_mode
                else []
            ),
            Textarea(name="notes", placeholder="Release note", cls="form-control mb-3", rows="4"),
            Button("Save version", variant="success", size="md", type="submit", cls="w-100"),
            hx_post=ctx.url_for("/system/app-versions/create"),
            hx_target="#form-drawer-body",
            hx_swap="innerHTML",
        )

    @app.post("/system/app-versions/create")
    async def create_app_version(request: Request):
        form = await request.form()
        data = {key: str(value) for key, value in form.items()}
        ctx = build_context(request)
        if not _system_allowed(ctx, 7):
            return P("This action is not available for the current level.", cls="text-muted")
        row = await SystemService.create_app_version(request, data) if await SystemService.live_enabled(request) else STORE.add_app_version(data, actor_name=ctx.profile.user_name)
        return simple_toast_response(
            content=Div(H3("Version saved", cls="h5 fw-semibold"), P(f"{row['platform']} {row['version_number']} is now in the release list.", cls="mb-0")),
            message="App version saved.",
            variant="success",
        )

    @app.get("/system/app-versions/{version_id}/drawer")
    async def system_app_version_drawer(request: Request, version_id: str, platform_filter: str = "", status_filter: str = "all"):
        ctx = build_context(request)
        row = await SystemService.get_app_version(request, version_id)
        if row is None:
            return P("App version not found.", cls="text-muted")
        return await _app_version_drawer_content(ctx, row, platform_filter=platform_filter, status_filter=status_filter)

    @app.get("/system/app-versions/{version_id}/activate")
    async def system_activate_app_version_confirm(request: Request, version_id: str, platform_filter: str = "", status_filter: str = "all"):
        ctx = build_context(request)
        row = await SystemService.get_app_version(request, version_id)
        if row is None:
            return P("App version not found.", cls="text-muted")
        live_mode = await SystemService.live_enabled(request)
        return Form(
            *hidden_context_inputs(ctx),
            Input(type="hidden", name="platform_filter", value=platform_filter),
            Input(type="hidden", name="status_filter", value=status_filter),
            H3("Make current version", cls="h5 fw-semibold"),
            P(f"{row['platform']} {row['version_number']}", cls="text-muted"),
            P(
                "This version becomes the active release record for its platform."
                if not live_mode
                else "This will mark the selected version active and retire other active siblings for the same app and platform.",
                cls="small text-muted mb-3",
            ),
            *(
                [
                    Select(
                        Option("Keep current force update setting", value=""),
                        Option("Yes", value="Yes"),
                        Option("No", value="No"),
                        name="force_update",
                        cls="form-select mb-3",
                    )
                ]
                if not live_mode
                else []
            ),
            Button("Make current version", variant="primary", type="submit", cls="w-100"),
            hx_post=ctx.url_for(f"/system/app-versions/{version_id}/activate"),
            hx_target="#confirm-modal-body",
            hx_swap="innerHTML",
        )

    @app.post("/system/app-versions/{version_id}/activate")
    async def system_activate_app_version(request: Request, version_id: str):
        form = await request.form()
        data = {key: str(value) for key, value in form.items()}
        ctx = build_context(request)
        if not _system_allowed(ctx, 5):
            return P("This action is not available for the current level.", cls="text-muted")
        row = (
            await SystemService.activate_app_version(request, version_id)
            if await SystemService.live_enabled(request)
            else STORE.activate_app_version(
                version_id,
                actor_name=ctx.profile.user_name,
                force_update=data.get("force_update", ""),
            )
        )
        if row is None:
            return P("App version not found.", cls="text-muted")
        platform_filter = data.get("platform_filter", "")
        status_filter = data.get("status_filter", "all")
        return simple_toast_response(
            content=(
                Div(H3("Current version updated", cls="h5 fw-semibold"), P(f"{row['platform']} {row['version_number']} is now the active release.", cls="mb-0")),
                await _app_versions_table(request, ctx, platform=platform_filter, status=status_filter, oob=True),
                Div(
                    await _app_version_drawer_content(ctx, row, platform_filter=platform_filter, status_filter=status_filter),
                    id="detail-drawer-body",
                    hx_swap_oob="innerHTML:#detail-drawer-body",
                ),
            ),
            message="Current app version updated.",
            variant="success",
        )


    @app.get("/system/utilities")
    async def system_utilities_page(request: Request):
        ctx = build_context(request)
        blocked = _system_guard(ctx, 5, "Utilities", "Utilities open to state-level administration and above.")
        body = page_stack(
            page_intro("System", "Keep administrative utilities explicit and separated from day-to-day operations.", scope_label=ctx.current_scope_label, scope_kind=ctx.current_scope_kind),
            _system_nav(ctx, "utilities"),
            blocked
            if blocked is not None
            else section_card(
                "Seed & Utilities",
                "These actions stay aligned to the backend `system:seed` and related governance flows.",
                Div(
                    section_card(
                        "Program data seed",
                        "Refresh core program references used across the admin."
                        if not await SystemService.live_enabled(request)
                        else "This is the live utility already backed by the backend seed endpoint.",
                        Button(
                            "Run seed",
                            variant="outline-primary",
                            size="md",
                            type="button",
                            hx_post=ctx.url_for("/system/utilities/run", action="seed_programs"),
                            hx_target="#system-utility-feedback",
                            hx_swap="innerHTML",
                        ),
                    ),
                    section_card(
                        "Notification refresh",
                        "Refresh notification records."
                        if not await SystemService.live_enabled(request)
                        else "Notification administration is not available yet.",
                        Button(
                            "Refresh notifications",
                            variant="outline-primary",
                            size="md",
                            type="button",
                            hx_post=ctx.url_for("/system/utilities/run", action="refresh_notifications"),
                            hx_target="#system-utility-feedback",
                            hx_swap="innerHTML",
                            disabled=await SystemService.live_enabled(request),
                        ),
                    ),
                    section_card(
                        "Report rebuild",
                        "Queue a fresh report rebuild."
                        if not await SystemService.live_enabled(request)
                        else "Use Reports to refresh report data.",
                        Button(
                            "Rebuild reports",
                            variant="outline-primary",
                            size="md",
                            type="button",
                            hx_post=ctx.url_for("/system/utilities/run", action="rebuild_reports"),
                            hx_target="#system-utility-feedback",
                            hx_swap="innerHTML",
                            disabled=await SystemService.live_enabled(request),
                        ),
                    ),
                    cls="d-grid gap-3",
                ),
                Div(id="system-utility-feedback"),
            ),
        )
        return shell_layout(
            ctx,
            request_path=request.url.path,
            active_key="system",
            title="Utilities",
            subtitle="Restricted system tools and seed actions.",
            primary_action=None,
            content=body,
        )

    @app.post("/system/utilities/run")
    async def run_system_utility(request: Request, action: str = ""):
        ctx = build_context(request)
        if not _system_allowed(ctx, 5):
            return P("This utility is not available for the current level.", cls="text-muted")
        result = (
            await SystemService.run_utility(request, action)
            if await SystemService.live_enabled(request)
            else STORE.run_system_utility(action, actor_name=ctx.profile.user_name)
        )
        return simple_toast_response(
            content=Div(P(result["message"], cls="mb-0"), id="system-utility-feedback"),
            message=result["message"],
            variant="success" if result.get("ok", True) else "warning",
        )
