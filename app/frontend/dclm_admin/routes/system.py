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


def _system_allowed(ctx, min_level: int = 7) -> bool:
    return min_level <= ctx.level <= 5 and (min_level != 2 or ctx.has_permission("rbac:read"))


def _system_guard(ctx, min_level: int, title: str, body_text: str) -> Div | None:
    if _system_allowed(ctx, min_level):
        return None
    return section_card(
        title,
        "This page is not available to the current role.",
        empty_state("shield-lock", "Access restricted", body_text),
    )


def _audit_allowed(ctx) -> bool:
    return 2 <= ctx.level <= 5 and ctx.has_permission("system:read_audit_logs")


async def _system_nav(ctx, active: str) -> Div:
    return Div(
        *[
            A(
                label,
                href=ctx.url_for(path),
                cls=f"btn {'btn-primary' if key == active else 'btn-outline-primary'} admin-inline-btn",
                **({"aria_current": "page"} if key == active else {}),
            )
            for key, label, path, min_level in SYSTEM_ITEMS
            if ((key == "audit" and _audit_allowed(ctx)) or (key != "audit" and ctx.level >= min_level and (key != "rbac" or ctx.level <= 5)))
        ],
        cls="workspace-tab-strip mb-4",
    )


async def _system_loading_section(target_id: str, *, hx_get: str, message: str) -> Div:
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


async def _system_overview_cards(request: Request, ctx) -> Div:
    summary = await SystemService.overview_summary(request, ctx)
    return Div(
        stat_card("Notifications", str(summary["notification_total"]), "System notification records", "bell", tone="primary"),
        stat_card("Unread", str(summary["notification_unread"]), "System items still waiting for review", "envelope", tone="warning"),
        stat_card(summary["api_label"], str(summary["api_value"]), "Backend status", "activity", tone="success"),
        stat_card(summary["support_label"], str(summary["support_value"]), "Support status", "gear", tone="info"),
        cls="counts-stat-grid",
    )


async def _integration_foundation_card(request: Request) -> Div:
    status = get_backend_status()
    auth_state = AuthService.session_snapshot(request)
    live_label = "Connected" if status["enabled"] else "Local"
    live_tone = "success" if status["enabled"] else "warning"
    return section_card(
        "Backend connection",
        "Connection status and available backend services.",
        Div(
            stat_card("Data source", live_label, "Active data source", "diagram-3", tone=live_tone),
            stat_card("Core admin families", str(status["core_admin_family_count"]), "Admin service groups", "shield-lock", tone="primary"),
            stat_card("Shared platform families", str(status["shared_platform_family_count"]), "Shared service groups", "share", tone="info"),
            stat_card("Total route families", str(status["total_family_count"]), "Available service groups", "stack", tone="success"),
            cls="counts-stat-grid",
        ),
        Div(
            Div(
                H4("API base", cls="h6 fw-semibold mb-2"),
                P(status["api_base_url"], cls="mb-0 text-muted"),
                cls="admin-info-block",
            ),
            Div(
                H4("Next target", cls="h6 fw-semibold mb-2"),
                P(str(status["next_target"]), cls="mb-0 text-muted"),
                cls="admin-info-block",
            ),
            Div(
                H4("Auth session", cls="h6 fw-semibold mb-2"),
                P(
                    auth_state["display_name"] if auth_state["authenticated"] else "No backend session is active in this browser session.",
                    cls="mb-1 text-muted",
                ),
                P(
                    f"Profile: {auth_state['profile_key']}" if auth_state["profile_key"] else f"Cookie: {status['session_cookie_name']}",
                    cls="small text-muted mb-0",
                ),
                cls="admin-info-block",
            ),
            Div(
                H4("Core admin route families", cls="h6 fw-semibold mb-2"),
                P(", ".join(name.replace("_", " ") for name in CORE_ADMIN_FAMILIES), cls="mb-0 text-muted"),
                cls="admin-info-block",
            ),
            Div(
                H4("Shared platform route families", cls="h6 fw-semibold mb-2"),
                P(", ".join(name.replace("_", " ") for name in SHARED_PLATFORM_FAMILIES), cls="mb-0 text-muted"),
                cls="admin-info-block",
            ),
            Div(
                H4("Backend-first notes", cls="h6 fw-semibold mb-2"),
                *[
                    P(f"{name.replace('_', ' ').title()}: {meta['notes']}", cls="small text-muted mb-2")
                    for name, meta in BACKEND_ROUTE_FAMILIES.items()
                    if meta["high_value"]
                ],
                cls="admin-info-block",
            ),
            cls="d-grid gap-3 mt-3",
        ),
    )


async def _health_view(request: Request) -> Div:
    health = await SystemService.health_snapshot(request)
    services = Accordion(
        *[
            AccordionItem(
                P(service["note"], cls="mb-0"),
                title=f"{service['name']} - {service['status'].title()}",
                expanded=index == 0,
            )
            for index, service in enumerate(health["services"])
        ]
    )
    live_mode = await SystemService.live_enabled(request)
    return Div(
        Div(
            stat_card("System status", health["status"].title(), "Overall health picture", "heart-pulse", tone="success"),
            stat_card(
                "API latency" if not live_mode else "API version",
                f"{health['api_latency_ms']} ms" if not live_mode else str(health.get("api_version") or "Live"),
                "Current request latency" if not live_mode else "Backend release currently responding",
                "activity",
                tone="primary",
            ),
            stat_card(
                "Queue wait" if not live_mode else "Known endpoints",
                f"{health['queue_wait_seconds']} sec" if not live_mode else str(health.get("endpoint_count") or 0),
                "Approximate background delay" if not live_mode else "Available backend endpoints",
                "hourglass-split",
                tone="warning",
            ),
            stat_card(
                "DB connections" if not live_mode else "Workers table",
                str(health["db_connections"]) if not live_mode else str(health.get("tables", {}).get("workers", 0)),
                "Current database usage" if not live_mode else "Live worker records currently stored",
                "database",
                tone="info",
            ),
            cls="counts-stat-grid",
        ),
        section_card(
            "Service health",
            "Each system area stays readable as an accordion so phone users are not overwhelmed.",
            services,
        ),
    )


async def _audit_workspace(request: Request, ctx, *, search: str = "", status: str = "all") -> Div:
    rows = await SystemService.list_audit_logs(request, ctx, search=search, status=status)
    filter_form = Form(
        *hidden_context_inputs(ctx),
        filter_field(
            "Search audit logs",
            Input(type="search", name="search", value=search, placeholder="Search actor, action, target, or scope", cls="form-control"),
            field_id="system-audit-search",
        ),
        filter_field(
            "Audit status",
            Select(
                Option("All status", value="all"),
                Option("Success", value="success", selected=status == "success"),
                Option("Warning", value="warning", selected=status == "warning"),
                Option("Info", value="info", selected=status == "info"),
                name="status",
                cls="form-select",
            ),
            field_id="system-audit-status",
        ),
        hx_get=ctx.url_for("/system/audit-logs/list"),
        hx_target="#system-audit-workspace",
        hx_swap="outerHTML",
        hx_trigger="keyup changed delay:350ms from:input, change from:select",
        cls="admin-filter-grid mb-3",
    )
    if not rows:
        results = empty_state("journal-text", "No audit logs match this view", "Try a different status or search term.")
    else:
        desktop_rows = [
            [row["time"], f"{row['actor']} ({row.get('role') or 'role not recorded'})", row["action"], row["target"], row["scope_label"], status_badge(row["status"])]
            for row in rows
        ]
        mobile_cards = [
            Div(
                H4(row["actor"], cls="h6 fw-semibold mb-1"),
                P(row.get("role") or "Role not recorded", cls="small text-muted mb-1"),
                P(row["action"], cls="text-body-emphasis mb-1"),
                P(row["target"], cls="text-muted mb-2"),
                P(", ".join(sorted((row.get("changes") or {}).keys())) or "No field detail recorded", cls="small text-muted mb-2"),
                Div(status_badge(row["status"]), cls="mb-2"),
                P(f"{row['scope_label']} - {row['time']}", cls="small text-muted mb-0"),
                cls="mobile-worker-card",
            )
            for row in rows
        ]
        results = responsive_table(
            ["Time", "Actor", "Action", "Target", "Scope", "Status"],
            desktop_rows,
            mobile_cards,
            results_id="system-audit-results",
        )
    return Div(filter_form, results, id="system-audit-workspace")


async def _rbac_view(request: Request, ctx, *, family: str = "all", search: str = "", oob: bool = False) -> Div:
    roles = await SystemService.list_rbac_roles(request) if await SystemService.live_enabled(request) else STORE.list_rbac_roles()
    roles = [row for row in roles if 1 <= row["level"] <= 5]
    permissions = await SystemService.list_rbac_permissions(request, family=family, search=search) if await SystemService.live_enabled(request) else STORE.list_rbac_permissions(family=family, search=search)
    roles_rows = []
    roles_cards = [
        Div(
            H4(row["name"], cls="h6 fw-semibold mb-1"),
            P(f"Level {row['level']}", cls="text-muted mb-2"),
            P(f"Permissions: {row['permission_count']}", cls="small text-body-emphasis mb-2"),
            Div(
                Button(
                    "Open",
                    variant="outline-primary",
                    size="md",
                    data_bs_toggle="offcanvas",
                    data_bs_target="#detail-drawer",
                    hx_get=ctx.url_for(f"/system/rbac/roles/{row['role_id']}/drawer", family=family, search=search),
                    hx_target="#detail-drawer-body",
                    hx_swap="innerHTML",
                    cls="w-100",
                ),
                cls="d-grid gap-2",
            ),
            cls="mobile-worker-card",
        )
        for row in roles
    ]
    permission_filter = Form(
        *hidden_context_inputs(ctx),
        filter_field(
            "Search permissions",
            Input(type="search", name="search", value=search, placeholder="Search family or permission key", cls="form-control"),
            field_id="rbac-permission-search",
        ),
        filter_field(
            "Permission family",
            Select(
                Option("All families", value="all"),
                Option("Announcements", value="announcements", selected=family == "announcements"),
                Option("Media", value="media", selected=family == "media"),
                Option("Reports", value="reports", selected=family == "reports"),
                Option("Notifications", value="notifications", selected=family == "notifications"),
                Option("System", value="system", selected=family == "system"),
                Option("RBAC", value="rbac", selected=family == "rbac"),
                name="family",
                cls="form-select",
            ),
            field_id="rbac-permission-family",
        ),
        action=ctx.url_for("/system/rbac"),
        method="get",
        cls="admin-filter-grid mb-3",
    )
    permission_rows = []
    permission_cards = [
        Div(
            H4(row["key"], cls="h6 fw-semibold mb-1"),
            P(f"Family: {row['family'].title()}", cls="text-muted mb-1"),
            P(f"Scope: {row['scope']}", cls="small text-muted mb-2"),
            Button(
                "Open",
                variant="outline-primary",
                size="md",
                data_bs_toggle="offcanvas",
                data_bs_target="#detail-drawer",
                hx_get=ctx.url_for(f"/system/rbac/permissions/{row['permission_id']}/drawer", family=family, search=search),
                hx_target="#detail-drawer-body",
                hx_swap="innerHTML",
                cls="w-100",
            ),
            cls="mobile-worker-card",
        )
        for row in permissions
    ]
    for row in roles:
        roles_rows.append(
            [
                row["name"],
                f"Level {row['level']}",
                row["permission_count"],
                status_badge(row["status"]),
                Div(
                    Button(
                        "Open",
                        variant="outline-primary",
                        size="md",
                        data_bs_toggle="offcanvas",
                        data_bs_target="#detail-drawer",
                        hx_get=ctx.url_for(f"/system/rbac/roles/{row['role_id']}/drawer", family=family, search=search),
                        hx_target="#detail-drawer-body",
                        hx_swap="innerHTML",
                    ),
                    cls="d-grid gap-2",
                ),
            ]
        )
    for row in permissions:
        permission_rows.append(
            [
                row["family"].title(),
                row["key"],
                row["scope"],
                Div(
                    Button(
                        "Open",
                        variant="outline-primary",
                        size="md",
                        data_bs_toggle="offcanvas",
                        data_bs_target="#detail-drawer",
                        hx_get=ctx.url_for(f"/system/rbac/permissions/{row['permission_id']}/drawer", family=family, search=search),
                        hx_target="#detail-drawer-body",
                        hx_swap="innerHTML",
                    ),
                    cls="d-grid gap-2",
                ),
            ]
        )
    attrs = {"id": "system-rbac-workspace"}
    if oob:
        attrs["hx_swap_oob"] = "outerHTML:#system-rbac-workspace"
    return Div(
        Tabs(
            ("system-rbac-roles", "Roles", True),
            ("system-rbac-permissions", "Permissions"),
            variant="pills",
            cls="mb-3",
        ),
        Div(
            TabPane(
                responsive_table(
                    ["Role", "Level", "Permissions", "Status", "Action"],
                    roles_rows,
                    roles_cards,
                    results_id="system-rbac-roles-table",
                ),
                tab_id="system-rbac-roles",
                active=True,
            ),
            TabPane(
                Div(
                    permission_filter,
                    responsive_table(
                        ["Family", "Permission", "Scope", "Action"],
                        permission_rows,
                        permission_cards,
                        results_id="system-rbac-permissions-table",
                    ),
                ),
                tab_id="system-rbac-permissions",
            ),
            cls="tab-content",
        ),
        **attrs,
    )


async def _rbac_role_drawer_content(request: Request, ctx, role: dict[str, Any], *, family: str = "all", search: str = "") -> Div:
    permissions = role.get("permissions") if await SystemService.live_enabled(request) else STORE.list_role_permissions(role["role_id"])
    families = sorted({permission["family"].title() for permission in permissions})
    permission_preview = [P(permission["key"], cls="mb-2") for permission in permissions] or [P("No permissions are attached.", cls="text-muted mb-0")]
    return Div(
        H3(role["name"], cls="h5 fw-semibold"),
        P(f"Level {role['level']} role", cls="text-muted"),
        Div(
            status_badge(role["status"]),
            P(f"Scope: {role['scope']}", cls="small text-muted mb-0"),
            cls="d-flex flex-wrap gap-2 align-items-center mb-3",
        ),
        P("Permission changes follow the approved governance workflow.", cls="small text-muted mb-3"),
        Div(H4("Description", cls="h6 fw-semibold mb-2"), P(role["description"], cls="mb-0"), cls="drawer-note-box mb-3"),
        Div(
            Div(P("Assigned permissions", cls="small text-muted mb-1"), P(str(role["permission_count"]), cls="fw-semibold mb-0")),
            Div(P("Families", cls="small text-muted mb-1"), P(", ".join(families) or "None", cls="fw-semibold mb-0")),
            cls="drawer-meta-grid mb-3",
        ),
        Div(
            H4("Permission preview", cls="h6 fw-semibold mb-2"),
            *permission_preview,
            cls="drawer-note-box",
        ),
    )


async def _rbac_permission_drawer_content(permission: dict[str, Any]) -> Div:
    return Div(
        H3(permission["key"], cls="h5 fw-semibold"),
        P(permission["family"].title(), cls="text-muted"),
        Div(status_badge(permission["scope"]), cls="mb-3"),
        Div(
            Div(P("Family", cls="small text-muted mb-1"), P(permission["family"].title(), cls="fw-semibold mb-0")),
            Div(P("Scope", cls="small text-muted mb-1"), P(permission["scope"], cls="fw-semibold mb-0")),
            cls="drawer-meta-grid mb-3",
        ),
        Div(
            H4("Backend vocabulary", cls="h6 fw-semibold mb-2"),
            P("This permission key follows the normalized backend family naming used by the API and RBAC seed scripts.", cls="mb-0"),
            cls="drawer-note-box",
        ),
    )


async def _rbac_role_form(request: Request, ctx, role: dict[str, Any], *, family: str = "all", search: str = "") -> Form:
    permissions = await SystemService.list_rbac_permissions(request) if await SystemService.live_enabled(request) else STORE.list_rbac_permissions()
    assigned = set(role.get("permission_ids", []))
    permission_fields = []
    for permission in permissions:
        permission_fields.append(
            Div(
                Input(
                    type="checkbox",
                    name=f"perm_{permission['permission_id']}",
                    checked=permission["permission_id"] in assigned,
                    cls="form-check-input mt-1",
                ),
                Div(
                    P(permission["key"], cls="fw-semibold mb-1"),
                    P(f"{permission['family'].title()} - {permission['scope']}", cls="small text-muted mb-0"),
                ),
                cls="form-check d-flex gap-3 align-items-start border rounded-3 p-3 mb-2",
            )
        )
    return Form(
        *hidden_context_inputs(ctx),
        Input(type="hidden", name="family", value=family),
        Input(type="hidden", name="search", value=search),
        H3("Edit RBAC role", cls="h5 fw-semibold"),
        P(f"Update {role['name']} using the same permission family language used by the backend.", cls="text-muted"),
        Textarea(role["description"], name="description", cls="form-control mb-3", rows="4"),
        *(
            []
            if await SystemService.live_enabled(request)
            else [
                Div(
                    Input(type="text", name="scope", value=role["scope"], cls="form-control", required=True),
                    Select(
                        Option("Active", value="active", selected=role["status"] == "active"),
                        Option("Suspended", value="suspended", selected=role["status"] == "suspended"),
                        name="status",
                        cls="form-select",
                        required=True,
                    ),
                    cls="drawer-two-up mb-3",
                )
            ]
        ),
        section_card(
            "Permission preview set",
            "Permission keys assigned to this role.",
            Div(*permission_fields, cls="d-grid gap-2"),
        ),
        Button("Save role", variant="primary", type="submit", cls="w-100"),
        hx_post=ctx.url_for(f"/system/rbac/roles/{role['role_id']}/update"),
        hx_target="#form-drawer-body",
        hx_swap="innerHTML",
    )


def register_system_routes(app) -> None:
    @app.get("/system")
    async def system_home(request: Request):
        ctx = build_context(request)
        blocked = _system_guard(ctx, 5, "System", "System tools open to the state-level administration in this app.")
        if blocked is not None:
            return shell_layout(
                ctx,
                request_path=request.url.path,
                active_key="system",
                title="System",
                subtitle="Governance, audit, health, and utilities.",
                primary_action=None,
                content=page_stack(blocked),
            )

        cards = [
            {"title": label, "path": path}
            for key, label, path, min_level in SYSTEM_ITEMS
            if key != "overview" and ctx.level >= min_level and (key != "rbac" or ctx.level <= 5)
        ]
        body = page_stack(
            page_intro(
                "System",
                "System tools for releases, audit, health, and permissions.",
                scope_label=ctx.current_scope_label,
                scope_kind=ctx.current_scope_kind,
            ),
            await _system_nav(ctx, "overview"),
            section_card(
                "System overview",
                "Health, notifications, and tools available to this role.",
                await _system_overview_cards(request, ctx),
                Div(
                    *[
                        A(
                            card["title"],
                            href=ctx.url_for(card["path"]),
                            cls="quick-action",
                        )
                        for card in cards
                    ],
                    cls="quick-actions-grid",
                ),
            ),
            await _integration_foundation_card(request),
        )
        return shell_layout(
            ctx,
            request_path=request.url.path,
            active_key="system",
            title="System",
            subtitle="Governance, audit, health, and utilities.",
            primary_action=None,
            content=body,
        )

    @app.get("/system/health")
    async def system_health_page(request: Request):
        ctx = build_context(request)
        blocked = _system_guard(ctx, 5, "System Health", "Health monitoring opens to state-level administration and above.")
        body = page_stack(
            page_intro("System", "Review the current health picture without turning this into a dense operations console.", scope_label=ctx.current_scope_label, scope_kind=ctx.current_scope_kind),
            _system_nav(ctx, "health"),
            blocked if blocked is not None else await _health_view(request),
        )
        return shell_layout(
            ctx,
            request_path=request.url.path,
            active_key="system",
            title="System Health",
            subtitle="Operational health and service status.",
            primary_action=None,
            content=body,
        )

    @app.get("/system/audit-logs")
    async def system_audit_logs_page(request: Request, search: str = "", status: str = "all"):
        ctx = build_context(request)
        blocked = None if _audit_allowed(ctx) else section_card(
            "Audit Logs", "Pastor-only governance history.",
            empty_state("shield-lock", "Access restricted", "This read-only audit view is available to pastors in their assigned scope."),
        )
        body = page_stack(
            page_intro("System", "Inspect governance actions and important system events in plain language.", scope_label=ctx.current_scope_label, scope_kind=ctx.current_scope_kind),
            _system_nav(ctx, "audit"),
            blocked
            if blocked is not None
            else _system_loading_section(
                "system-audit-content",
                hx_get=ctx.url_for("/system/audit-logs/content", search=search, status=status),
                message="Loading audit logs.",
            ),
        )
        return shell_layout(
            ctx,
            request_path=request.url.path,
            active_key="system",
            title="Audit Logs",
            subtitle="Governance event history.",
            primary_action=None,
            content=body,
        )

    @app.get("/system/audit-logs/content")
    async def system_audit_logs_content(request: Request, search: str = "", status: str = "all"):
        ctx = build_context(request)
        if not _audit_allowed(ctx):
            return Div(
                section_card(
                    "Audit Logs",
                    "Pastor-only governance history.",
                    empty_state("shield-lock", "Access restricted", "This read-only audit view is available to pastors in their assigned scope."),
                ),
                id="system-audit-content",
            )
        return Div(
            section_card(
                "Audit Logs",
                "Search by actor, action, target, or scope to narrow the log list quickly.",
                await _audit_workspace(request, ctx, search=search, status=status),
            ),
            id="system-audit-content",
        )

    @app.get("/system/audit-logs/list")
    async def system_audit_logs_list(request: Request, search: str = "", status: str = "all"):
        ctx = build_context(request)
        if not _audit_allowed(ctx):
            return Div(P("Audit log access is restricted to pastors in their assigned scope.", cls="text-muted"))
        return await _audit_workspace(request, ctx, search=search, status=status)

    @app.get("/system/rbac")
    async def system_rbac_page(request: Request, family: str = "all", search: str = ""):
        ctx = build_context(request)
        blocked = _system_guard(ctx, 5, "RBAC Studio", "The permission catalogue is available to State-level administration in this application.")
        body = page_stack(
            page_intro("System", "Read roles and permission families using the same backend vocabulary already normalized in the API.", scope_label=ctx.current_scope_label, scope_kind=ctx.current_scope_kind),
            _system_nav(ctx, "rbac"),
            blocked
            if blocked is not None
            else section_card(
                "RBAC Studio",
                "Roles and permission families.",
                await _rbac_view(request, ctx, family=family, search=search),
            ),
        )
        return shell_layout(
            ctx,
            request_path=request.url.path,
            active_key="system",
            title="RBAC Studio",
            subtitle="Roles, permission families, and governance visibility.",
            primary_action=None,
            content=body,
        )

    @app.get("/system/rbac/roles/{role_id}/drawer")
    async def system_rbac_role_drawer(request: Request, role_id: str, family: str = "all", search: str = ""):
        ctx = build_context(request)
        if not _system_allowed(ctx, 5):
            return P("This detail view is not available for the current level.", cls="text-muted")
        role = await SystemService.get_rbac_role(request, role_id) if await SystemService.live_enabled(request) else STORE.get_rbac_role(role_id)
        if role is None:
            return P("Role not found.", cls="text-muted")
        return await _rbac_role_drawer_content(request, ctx, role, family=family, search=search)

    @app.get("/system/rbac/permissions/{permission_id}/drawer")
    async def system_rbac_permission_drawer(request: Request, permission_id: str):
        ctx = build_context(request)
        if not _system_allowed(ctx, 5):
            return P("This detail view is not available for the current level.", cls="text-muted")
        permission = await SystemService.get_rbac_permission(request, permission_id) if await SystemService.live_enabled(request) else STORE.get_rbac_permission(permission_id)
        if permission is None:
            return P("Permission not found.", cls="text-muted")
        return await _rbac_permission_drawer_content(permission)

    @app.get("/system/rbac/roles/{role_id}/edit")
    async def system_rbac_role_edit(request: Request, role_id: str, family: str = "all", search: str = ""):
        return P("Role permission changes require the approved governance workflow.", cls="text-muted")

    @app.post("/system/rbac/roles/{role_id}/update")
    async def system_rbac_role_update(request: Request, role_id: str):
        return P("Role permission changes require the approved governance workflow.", cls="text-muted")


    from .system_ops import register_system_ops_routes
    register_system_ops_routes(app)
