from __future__ import annotations

import asyncio
from html import escape
from typing import Any
from urllib.parse import quote

from fasthtml.common import A, Div, Form, H3, H4, Input as HtmlInput, Option, P, Select as HtmlSelect, Span, Textarea as HtmlTextarea
from starlette.requests import Request
from starlette.responses import RedirectResponse

from faststrap import Accordion, AccordionItem, Button, Card, FilterBar, Image, Input as FsInput, Select as FsSelect, PlaceholderCard, Spinner, TabPane, Tabs, ToggleGroup

from ..auth_context import build_context
from ..backend import BackendClientError
from ..communication import CommunicationService, OrganizationService
from ..components.feedback import simple_toast_response
from ..components.shell import hidden_context_inputs, shell_layout
from ..components.ui import empty_state, filter_field, page_intro, page_stack, responsive_table, section_card, stat_card, status_badge
from ..mock_data import STORE, in_scope


STATUS_FILTERS = [
    ("all", "All"),
    ("published", "Published"),
    ("draft", "Drafts"),
    ("archived", "Archived"),
]

MEETING_OPTIONS = [
    ("workers_meeting", "Workers Meeting"),
    ("leaders_briefing", "Leaders Briefing"),
    ("sunday_service", "Sunday Service"),
    ("special_notice", "Special Notice"),
]

MEDIA_VISIBILITY_OPTIONS = [
    ("all", "All visibility"),
    ("scope_only", "This scope only"),
    ("national_share", "Shared upward"),
    ("private_review", "Private review"),
]

MEDIA_TYPE_OPTIONS = [
    ("all", "All items"),
    ("photo", "Photos"),
    ("video", "Videos"),
]


async def _communication_live(request: Request) -> bool:
    return await CommunicationService.live_enabled(request)


async def _announcement_summary_data(request: Request, ctx) -> dict[str, int]:
    live_mode = await _communication_live(request)
    return (
        await CommunicationService.announcement_summary(request, ctx)
        if live_mode
        else STORE.announcement_summary(ctx.current_scope_path)
    )


async def _announcement_rows(request: Request, ctx, *, search: str = "", status: str = "all", meeting: str = "") -> list[dict[str, Any]]:
    live_mode = await _communication_live(request)
    return (
        await CommunicationService.list_announcements(request, ctx, search=search, status=status, meeting=meeting)
        if live_mode
        else STORE.list_announcements(ctx.current_scope_path, search=search, status=status, meeting=meeting)
    )


async def _announcement_row(request: Request, ctx, announcement_id: str) -> dict[str, Any] | None:
    live_mode = await _communication_live(request)
    row = (
        await CommunicationService.get_announcement(request, announcement_id)
        if live_mode
        else STORE.get_announcement(announcement_id)
    )
    if row is None:
        return None
    if not live_mode and not in_scope(row["path"], ctx.current_scope_path):
        return None
    return row


def _communication_section_nav(ctx, active_key: str) -> Div:
    return Div(
        Button(
            "Weekly Notes",
            href=ctx.url_for("/communication"),
            variant="primary" if active_key == "notes" else "outline-primary",
            size="md",
            pill=True,
            cls="admin-inline-btn",
            **({"aria_current": "page"} if active_key == "notes" else {}),
        ),
        Button(
            "Media Galleries",
            href=ctx.url_for("/communication/media"),
            variant="primary" if active_key == "media" else "outline-primary",
            size="md",
            pill=True,
            cls="admin-inline-btn",
            **({"aria_current": "page"} if active_key == "media" else {}),
        ),
        Button(
            "Downward Broadcasts",
            href=ctx.url_for("/communication/broadcasts"),
            variant="primary" if active_key == "broadcasts" else "outline-primary",
            size="md",
            pill=True,
            cls="admin-inline-btn",
            **({"aria_current": "page"} if active_key == "broadcasts" else {}),
        ),
        cls="workspace-tab-strip section-nav-strip mb-3",
    )


def _communication_loading_shell(
    ctx,
    *,
    active_key: str,
    title: str,
    subtitle: str,
    section_title: str,
    section_note: str,
    target_url: str,
) -> Div:
    return page_stack(
        _communication_section_nav(ctx, active_key),
        page_intro(
            title,
            subtitle,
            scope_label=ctx.current_scope_label,
            scope_kind=ctx.current_scope_kind,
        ),
        Div(
            Div(
                H3(section_title, cls="h5 fw-semibold mb-1"),
                P(section_note, cls="text-muted mb-0"),
                cls="d-grid gap-1",
            ),
            Div(P("Loading communication records...", cls="text-muted mb-0"), cls="d-flex align-items-center gap-2"),
            PlaceholderCard(animation="wave", show_image=False, cls="border-0 shadow-sm"),
            PlaceholderCard(animation="wave", show_image=False, cls="border-0 shadow-sm"),
            id="communication-page-content",
            hx_get=target_url,
            hx_trigger="load",
            hx_swap="innerHTML",
            cls="d-grid gap-3",
        ),
    )


async def _communication_summary(request: Request, ctx, *, oob: bool = False) -> Div:
    summary = await _announcement_summary_data(request, ctx)
    attrs = {"id": "communication-summary"}
    if oob:
        attrs["hx_swap_oob"] = "outerHTML:#communication-summary"
    return Div(
        stat_card("Notes", str(summary["total"]), "Communication entries", "megaphone", tone="primary"),
        stat_card("Published", str(summary["published"]), "Already ready to share", "check2-circle", tone="success"),
        stat_card("Drafts", str(summary["drafts"]), "Still waiting for final review", "pencil-square", tone="warning"),
        stat_card("Archived", str(summary["archived"]), "Older notes kept for reference", "archive", tone="info"),
        cls="counts-stat-grid",
        **attrs,
    )


def _communication_mobile_card(ctx, row: dict[str, Any], *, search: str = "", status: str = "all", meeting: str = "") -> Div:
    actions = [Button(
        "Open", variant="outline-primary", size="md", data_bs_toggle="offcanvas",
        data_bs_target="#detail-drawer",
        hx_get=ctx.url_for(f"/communication/{row['announcement_id']}/drawer", search_filter=search, status_filter=status, meeting_filter=meeting),
        hx_target="#detail-drawer-body", hx_swap="innerHTML", cls="w-100",
    )]
    if ctx.has_permission("announcements:manage"):
        actions.append(A("Edit", href=ctx.url_for(f"/communication/{row['announcement_id']}/edit"), cls="btn btn-primary"))
    return Div(
        Div(
            H4(row["title"], cls="h6 fw-semibold mb-1"),
            status_badge(row["status"]),
            cls="d-flex justify-content-between gap-3 mb-2",
        ),
        P(f"{row['meeting_label']} - {row['meeting_date']}", cls="text-muted mb-2"),
        P(row["summary"], cls="small text-muted mb-3"),
        Div(*actions, cls="d-grid gap-2"),
        cls="mobile-worker-card",
    )


async def _communication_workspace(request: Request, ctx, *, search: str = "", status: str = "all", meeting: str = "", oob: bool = False) -> Div:
    rows = await _announcement_rows(request, ctx, search=search, status=status, meeting=meeting)
    active_index = next((index for index, row in enumerate(STATUS_FILTERS) if row[0] == status), 0)
    status_toggle = ToggleGroup(
        *[
            Button(
                label,
                variant="outline-primary",
                size="md",
                hx_get=ctx.url_for("/communication/list", search=search, status=key, meeting=meeting),
                hx_target="#communication-workspace",
                hx_swap="outerHTML",
                cls="inbox-filter-chip",
            )
            for key, label in STATUS_FILTERS
        ],
        active_index=active_index,
        active_cls="active",
        cls="filter-chip-row admin-toggle-group",
    )

    filter_form = Form(
        *hidden_context_inputs(ctx),
        HtmlInput(type="hidden", name="status", value=status),
        filter_field(
            "Search communication",
            HtmlInput(
                type="search",
                name="search",
                value=search,
                placeholder="Search title, meeting, audience, or summary",
                cls="form-control",
            ),
            field_id="communication-search",
        ),
        filter_field(
            "Meeting",
            HtmlSelect(
                Option("All meetings", value=""),
                *[Option(label, value=key, selected=meeting == key) for key, label in MEETING_OPTIONS],
                name="meeting",
                cls="form-select",
            ),
            field_id="communication-meeting",
        ),
        hx_get=ctx.url_for("/communication/list"),
        hx_target="#communication-workspace",
        hx_swap="outerHTML",
        hx_trigger="keyup changed delay:350ms from:input, change from:select",
        cls="admin-filter-grid",
    )

    if rows:
        desktop_rows = []
        mobile_cards = []
        for row in rows:
            row_actions = [Button(
                "Open", variant="outline-primary", size="md", data_bs_toggle="offcanvas",
                data_bs_target="#detail-drawer",
                hx_get=ctx.url_for(f"/communication/{row['announcement_id']}/drawer", search_filter=search, status_filter=status, meeting_filter=meeting),
                hx_target="#detail-drawer-body", hx_swap="innerHTML",
            )]
            if ctx.has_permission("announcements:manage"):
                row_actions.append(A("Edit", href=ctx.url_for(f"/communication/{row['announcement_id']}/edit"), cls="btn btn-primary btn-sm"))
            desktop_rows.append(
                [
                    Div(P(row["title"], cls="fw-semibold mb-1"), P(row["summary"], cls="small text-muted mb-0")),
                    row["meeting_label"],
                    row["meeting_date"],
                    row["audience"],
                    status_badge(row["status"]),
                    Div(*row_actions, cls="d-grid gap-2"),
                ]
            )
            mobile_cards.append(_communication_mobile_card(ctx, row, search=search, status=status, meeting=meeting))
        results = responsive_table(
            ["Title", "Meeting", "Date", "Audience", "Status", "Action"],
            desktop_rows,
            mobile_cards,
            results_id="communication-results",
        )
    else:
        results = empty_state(
            "megaphone",
            "No communication entries match this view",
            "Adjust the filters or create a fresh weekly note.",
        )

    attrs = {"id": "communication-workspace"}
    if oob:
        attrs["hx_swap_oob"] = "outerHTML:#communication-workspace"
    return Div(status_toggle, filter_form, results, **attrs)


def _communication_status_action(row: dict[str, Any]) -> tuple[str, str, str, str]:
    if row["status"] == "draft":
        return ("publish", "Publish now", "success", "Publish note")
    if row["status"] == "published":
        return ("archive", "Archive note", "outline-warning", "Archive note")
    return ("draft", "Return to draft", "outline-primary", "Return note to draft")


async def _communication_drawer_content(
    ctx,
    row: dict[str, Any],
    *,
    search_filter: str = "",
    status_filter: str = "all",
    meeting_filter: str = "",
) -> Div:
    items = row["items"] or ["No extra reminders were added."]
    action_key, action_label, action_variant, action_title = _communication_status_action(row)
    return Div(
        H3(row["title"], cls="h5 fw-semibold"),
        P(f"{row['meeting_label']} - {row['meeting_date']}", cls="text-muted"),
        Div(
            status_badge(row["status"]),
            P(row["audience"], cls="small text-muted mb-0"),
            cls="d-flex flex-wrap gap-2 align-items-center mb-3",
        ),
        Div(
            *([Button(
                "Edit note", href=ctx.url_for(f"/communication/{row['announcement_id']}/edit"), variant="primary", size="md",
            ), Button(
                action_label, variant=action_variant, size="md", data_bs_toggle="modal", data_bs_target="#confirm-modal",
                hx_get=ctx.url_for(f"/communication/{row['announcement_id']}/status", action=action_key, title=action_title,
                                   search_filter=search_filter, status_filter=status_filter, meeting_filter=meeting_filter),
                hx_target="#confirm-modal-body", hx_swap="innerHTML",
            )] if ctx.has_permission("announcements:manage") else []),
            cls="d-grid gap-2 d-md-flex mb-3" if ctx.has_permission("announcements:manage") else "d-none",
        ),
        Div(
            H4("Summary", cls="h6 fw-semibold mb-2"),
            P(row["summary"], cls="mb-0"),
            cls="drawer-note-box mb-3",
        ),
        Div(
            H4("Main message", cls="h6 fw-semibold mb-2"),
            P(row["body"], cls="mb-0"),
            cls="drawer-note-box mb-3",
        ),
        Div(
            H4("Extra points", cls="h6 fw-semibold mb-2"),
            *[P(f"{index}. {item}", cls="mb-2") for index, item in enumerate(items, start=1)],
            cls="drawer-note-box",
        ),
    )


def _items_values(source: dict[str, str], item_count: int) -> list[str]:
    return [source.get(f"item_{index}", "").strip() for index in range(1, item_count + 1)]


def _editor_items_block(ctx, item_count: int, values: list[str]) -> Div:
    limited_count = max(2, min(item_count, 8))
    fields = [
        HtmlInput(
            type="text",
            name=f"item_{index}",
            value=values[index - 1] if index - 1 < len(values) else "",
            placeholder=f"Additional point {index}",
            cls="form-control mb-3",
        )
        for index in range(1, limited_count + 1)
    ]
    add_button = ""
    if limited_count < 8:
        add_button = Button(
            "Add another point",
            variant="outline-primary",
            size="md",
            type="button",
            hx_get=ctx.url_for("/communication/editor/items", item_count=str(limited_count + 1)),
            hx_target="#communication-items-block",
            hx_swap="outerHTML",
            hx_include="closest form",
            cls="w-100",
        )
    return Div(
        H4("Additional points", cls="h6 fw-semibold mb-2"),
        P("Add short points for the message body.", cls="text-muted mb-3"),
        *fields,
        add_button,
        id="communication-items-block",
    )


def _editor_help(row: dict[str, Any] | None) -> Div:
    outline = row["items"] if row else []
    outline_body = (
        Div(*[P(f"{index}. {item}", cls="mb-2") for index, item in enumerate(outline, start=1)])
        if outline
        else P("Add a few short points to make the message easier to scan.", cls="text-muted mb-0")
    )
    return Accordion(
        AccordionItem(
            P("Keep the note plain, short, and practical."),
            title="Guidance",
            expanded=True,
        ),
        AccordionItem(outline_body, title="Outline"),
    )


async def _communication_editor_page(request: Request, row: dict[str, Any] | None = None):
    ctx = build_context(request)
    if not ctx.has_permission("announcements:manage"):
        body = page_stack(section_card(
                "Communication",
                "This account can read scoped announcements but cannot edit or publish them.",
                empty_state("megaphone", "Read-only access", "Ask the pastor at this level to edit or publish weekly information."),
        ))
        return shell_layout(
            ctx,
            request_path=request.url.path,
            active_key="communication",
            title="Communication",
            subtitle="Weekly notes and announcements.",
            primary_action=None,
            content=body,
        )

    item_count = max(2, len(row["items"]) if row else 3)
    item_values = row["items"] if row else []
    action = ctx.url_for("/communication/create") if row is None else ctx.url_for(f"/communication/{row['announcement_id']}/update")
    subtitle = "Create a clear weekly note."
    if row is not None:
        subtitle = "Edit the note, keep the message plain, and publish only when it is ready to share."

    form = Form(
        *hidden_context_inputs(ctx),
        section_card(
            "Basic details",
            "Begin with the meeting, date, and who needs to receive this note.",
            Div(
                HtmlInput(type="text", name="title", value=row["title"] if row else "", placeholder="Communication title", cls="form-control", required=True),
                HtmlSelect(
                    Option("Select meeting", value=""),
                    *[Option(label, value=key, selected=row is not None and row["meeting"] == key) for key, label in MEETING_OPTIONS],
                    name="meeting",
                    cls="form-select",
                    required=True,
                ),
                cls="drawer-two-up mb-3",
            ),
            Div(
                HtmlInput(type="date", name="meeting_date", value=row["meeting_date"] if row else "", cls="form-control", required=True),
                HtmlInput(type="text", name="audience", value=row["audience"] if row else "", placeholder="Audience", cls="form-control", required=True),
                cls="drawer-two-up",
            ),
        ),
        section_card(
            "Weekly information sheet",
            "Add the readings, hymn, topics, and notices that workers need for the coming week.",
            Div(
                FsInput("sws_bible_reading", input_type="text", label="Sunday Bible reading", value=row["sws_bible_reading"] if row else "", placeholder="Book and passage", cls="mb-3"),
                FsInput("sws_hymn", input_type="text", label="Sunday hymn", value=row["sws_hymn"] if row else "", placeholder="Hymn number or title", cls="mb-3"),
                FsInput("sws_topic", input_type="text", label="Sunday service topic", value=row["sws_topic"] if row else "", placeholder="Service topic", cls="mb-3"),
                FsInput("mbs_bible_reading", input_type="text", label="Monday Bible study reading", value=row["mbs_bible_reading"] if row else "", placeholder="Book and passage", cls="mb-3"),
                FsInput("mbs_topic", input_type="text", label="Monday Bible study topic", value=row["mbs_topic"] if row else "", placeholder="Study topic", cls="mb-3"),
                FsInput("revival_topic", input_type="text", label="Thursday revival topic", value=row["revival_topic"] if row else "", placeholder="Revival topic", cls="mb-3"),
                FsInput("sts_study", input_type="text", label="Thursday study or training", value=row["sts_study"] if row else "", placeholder="Study or training information", cls="mb-3"),
                HtmlTextarea(row["revival_info"] if row else "", name="revival_info", placeholder="Additional revival hour details", cls="form-control mb-3", rows="3"),
                HtmlTextarea(row["wedding_announcements"] if row else "", name="wedding_announcements", placeholder="Wedding announcements", cls="form-control mb-3", rows="3"),
                HtmlTextarea(row["general_announcements"] if row else "", name="general_announcements", placeholder="General announcements", cls="form-control", rows="4"),
                cls="d-grid gap-2",
            ),
        ),
        section_card(
            "Main message",
            "Lead with the action people should take, then give only the details needed to act.",
            HtmlTextarea(
                row["summary"] if row else "",
                name="summary",
                placeholder="Short summary",
                cls="form-control mb-3",
                rows="3",
                required=True,
            ),
            HtmlTextarea(
                row["body"] if row else "",
                name="body",
                placeholder="Full message body",
                cls="form-control",
                rows="8",
                required=True,
            ),
        ),
        section_card(
            "Extra reminders",
            "Keep supporting points short and practical.",
            _editor_items_block(ctx, item_count, item_values),
        ),
        section_card(
            "Editor help",
            "Keep the note clear and concise.",
            _editor_help(row),
        ),
        Div(
            Button("Save Draft", variant="outline-primary", size="md", type="submit", name="submit_action", value="draft"),
            Button("Publish Now", variant="primary", size="md", type="submit", name="submit_action", value="publish"),
            cls="editor-action-bar d-grid d-md-flex gap-2",
        ),
        method="post",
        action=action,
        cls="d-grid gap-4",
    )

    title = "New Communication" if row is None else "Edit Communication"
    body = page_stack(
        _communication_section_nav(ctx, "notes"),
        A("Back to communication list", href=ctx.url_for("/communication"), cls="btn btn-outline-primary admin-inline-btn mb-3"),
        page_intro(
            title,
            subtitle,
            scope_label=ctx.current_scope_label,
            scope_kind=ctx.current_scope_kind,
        ),
        form,
    )
    return shell_layout(
        ctx,
        request_path=request.url.path,
        active_key="communication",
        title=title,
        subtitle="Weekly information and announcement editor.",
        primary_action=Button("Media Galleries", href=ctx.url_for("/communication/media"), variant="outline-primary", size="md"),
        content=body,
    )


def register_communication_routes(app) -> None:
    @app.get("/communication/broadcasts")
    async def communication_broadcasts_page(request: Request):
        ctx = build_context(request)
        if ctx.level < 3:
            return RedirectResponse(ctx.url_for("/communication"), status_code=303)
        rows = []
        error = ""
        try:
            rows = await CommunicationService.list_broadcasts(request)
        except BackendClientError as exc:
            error = str(exc)
        current_level = {3: "group", 4: "region", 5: "state"}.get(ctx.level, "state")
        target_options: list[tuple[str, str, bool]] = []
        try:
            tree_nodes = await OrganizationService.list_hierarchy_tree(request, ctx)
            seen_paths: set[str] = set()
            for node in tree_nodes:
                node_path = str(node.get("path") or "").strip()
                node_kind = str(node.get("kind") or "").lower()
                if not node_path or node_path in seen_paths or node_kind not in {"state", "region", "group", "location"}:
                    continue
                seen_paths.add(node_path)
                label = str(node.get("name") or node.get("label") or node_path)
                target_options.append((node_path, f"{node_kind.title()}: {label}", node_path == ctx.current_scope_path))
        except Exception:
            target_options = []
        if not target_options:
            target_options = [(ctx.current_scope_path, f"{ctx.current_scope_kind.title()}: {ctx.current_scope_label}", True)]
        form = Form(
            *hidden_context_inputs(ctx),
            FsInput("title", input_type="text", label="Message title", required=True, placeholder="Message title"),
            Div(
                FsSelect("target_level", ("state", "State", current_level == "state"), ("region", "Region", current_level == "region"), ("group", "Group", current_level == "group"), ("location", "Location"), label="Target level", required=True),
                FsSelect("audience", ("all_users", "All app users", True), ("pastors", "Pastors and administrators"), label="Audience", required=True),
                cls="drawer-two-up my-3",
            ),
            FsSelect("target_path", *target_options, label="Target jurisdiction", required=True, help_text="Select the state, region, group, or location within your jurisdiction."),
            HtmlTextarea("", name="content", placeholder="Write the message", cls="form-control my-3", rows="5", required=True),
            FsSelect("priority", ("normal", "Normal priority", True), ("high", "High priority"), ("low", "Low priority"), label="Priority", required=True),
            Button("Send broadcast", variant="primary", type="submit"),
            method="post", action=ctx.url_for("/communication/broadcasts/create"), cls="d-grid gap-2",
        )
        cards = [Card(
            H4(row["title"], cls="h6 fw-semibold mb-1"),
            P(row["content"], cls="mb-2"),
            P(f"{row['target_level'].title()} · {row['audience'].replace('_', ' ').title()} · {row['recipient_count'] or 0} recipients · {row['sent_at']}", cls="small text-muted mb-0"),
            cls="p-3",
        ) for row in rows]
        content = page_stack(
            _communication_section_nav(ctx, "broadcasts"),
            page_intro("Downward Broadcasts", "Send a scoped message to app users or church pastors under your jurisdiction.", scope_label=ctx.current_scope_label, scope_kind=ctx.current_scope_kind),
            section_card("Compose a broadcast", "Targets are checked against your live hierarchy permissions before sending.", form),
            section_card("Recent broadcasts", error or "Messages appear only to recipients in the target hierarchy.", *(cards or [empty_state("megaphone", "No broadcasts yet", "Sent messages will appear here." )])),
        )
        return shell_layout(ctx, request_path=request.url.path, active_key="communication", title="Downward Broadcasts", subtitle="Scoped leadership messages.", primary_action=None, content=content)

    @app.post("/communication/broadcasts/create")
    async def create_communication_broadcast(request: Request):
        form_data = await request.form()
        data = {key: str(value) for key, value in form_data.items()}
        ctx = build_context(request)
        if ctx.level < 3:
            return RedirectResponse(ctx.url_for("/communication"), status_code=303)
        try:
            await CommunicationService.create_broadcast(request, {
                "target_level": data.get("target_level", "group"),
                "target_path": data.get("target_path", ""),
                "audience": data.get("audience", "all_users"),
                "title": data.get("title", ""),
                "content": data.get("content", ""),
                "priority": data.get("priority", "normal"),
            })
        except BackendClientError as exc:
            return P(f"Could not send broadcast: {exc}", cls="text-danger")
        return RedirectResponse(ctx.url_for("/communication/broadcasts"), status_code=303)

    @app.get("/communication")
    async def communication_page(request: Request, search: str = "", status: str = "all", meeting: str = ""):
        ctx = build_context(request)
        if not ctx.has_permission("announcements:read"):
            body = page_stack(section_card(
                "Communication",
                "Weekly information is outside this account's permissions.",
                empty_state("megaphone", "Communication unavailable", "This role cannot read scoped announcements."),
            ))
            return shell_layout(
                ctx,
                request_path=request.url.path,
                active_key="communication",
                title="Communication",
                subtitle="Weekly notes and announcements.",
                primary_action=None,
                content=body,
            )

        body = _communication_loading_shell(
            ctx,
            active_key="notes",
            title="Communication",
            subtitle="Weekly notes and announcements.",
            section_title="Weekly communication list",
            section_note="Filtered weekly notes and announcements.",
            target_url=ctx.url_for("/communication/content", search=search, status=status, meeting=meeting),
        )
        return shell_layout(
            ctx,
            request_path=request.url.path,
            active_key="communication",
            title="Communication",
            subtitle="Weekly notes and scoped announcements.",
            primary_action=Div(
                Button("Media Galleries", href=ctx.url_for("/communication/media"), variant="outline-primary", size="md"),
                *([Button("New Communication", href=ctx.url_for("/communication/new"), variant="primary", size="md")] if ctx.has_permission("announcements:manage") else []),
                cls="d-grid d-sm-flex gap-2",
            ),
            content=body,
        )

    @app.get("/communication/content")
    async def communication_content(request: Request, search: str = "", status: str = "all", meeting: str = ""):
        ctx = build_context(request)
        summary_div, workspace = await asyncio.gather(
            _communication_summary(request, ctx),
            _communication_workspace(request, ctx, search=search, status=status, meeting=meeting),
        )
        return Div(summary_div, workspace)

    @app.get("/communication/list")
    async def communication_list(request: Request, search: str = "", status: str = "all", meeting: str = ""):
        ctx = build_context(request)
        return await _communication_workspace(request, ctx, search=search, status=status, meeting=meeting)

    @app.get("/communication/{announcement_id}/drawer")
    async def communication_drawer(request: Request, announcement_id: str):
        ctx = build_context(request)
        row = await _announcement_row(request, ctx, announcement_id)
        if row is None:
            return P("Communication entry not found.", cls="text-muted")
        return await _communication_drawer_content(
            ctx,
            row,
            search_filter=str(request.query_params.get("search_filter", "")),
            status_filter=str(request.query_params.get("status_filter", "all")),
            meeting_filter=str(request.query_params.get("meeting_filter", "")),
        )

    @app.get("/communication/new")
    async def new_communication_page(request: Request):
        return await _communication_editor_page(request)

    @app.get("/communication/{announcement_id}/edit")
    async def edit_communication_page(request: Request, announcement_id: str):
        ctx = build_context(request)
        row = await _announcement_row(request, ctx, announcement_id)
        if row is None:
            return RedirectResponse(ctx.url_for("/communication"))
        return await _communication_editor_page(request, row)

    @app.get("/communication/editor/items")
    async def communication_editor_items(request: Request, item_count: int = 3):
        ctx = build_context(request)
        values = _items_values(dict(request.query_params), item_count)
        return _editor_items_block(ctx, item_count, values)

    @app.post("/communication/create")
    async def create_communication(request: Request):
        form = await request.form()
        data = {key: str(value) for key, value in form.items()}
        ctx = build_context(request)
        if not ctx.has_permission("announcements:manage"):
            return RedirectResponse(ctx.url_for("/communication"), status_code=303)
        try:
            created = (
                await CommunicationService.create_announcement(request, ctx, data)
                if await _communication_live(request)
                else STORE.add_announcement(data, scope_path=ctx.current_scope_path, author_name=ctx.profile.user_name)
            )
        except BackendClientError as exc:
            return P(f"Could not create the announcement: {exc}", cls="text-muted")
        if created is None:
            return P("Announcement was not created.", cls="text-muted")
        return RedirectResponse(ctx.url_for("/communication"), status_code=303)

    @app.post("/communication/{announcement_id}/update")
    async def update_communication(request: Request, announcement_id: str):
        form = await request.form()
        data = {key: str(value) for key, value in form.items()}
        ctx = build_context(request)
        row = await _announcement_row(request, ctx, announcement_id)
        if not ctx.has_permission("announcements:manage") or row is None:
            return RedirectResponse(ctx.url_for("/communication"), status_code=303)
        try:
            updated = (
                await CommunicationService.update_announcement(request, ctx, announcement_id, data)
                if await _communication_live(request)
                else STORE.update_announcement(announcement_id, data, actor_name=ctx.profile.user_name)
            )
        except BackendClientError as exc:
            return P(f"Could not update the announcement: {exc}", cls="text-muted")
        if updated is None:
            return P("Announcement was not updated.", cls="text-muted")
        return RedirectResponse(ctx.url_for("/communication"), status_code=303)

    @app.get("/communication/{announcement_id}/status")
    async def communication_status_confirm(request: Request, announcement_id: str, action: str = "publish", title: str = ""):
        ctx = build_context(request)
        if not ctx.has_permission("announcements:manage"):
            return P("Only the pastor at this level can publish or change announcement status.", cls="text-muted")
        row = await _announcement_row(request, ctx, announcement_id)
        if row is None:
            return P("Communication entry not found.", cls="text-muted")
        title = title or {
            "publish": "Publish note",
            "archive": "Archive note",
            "draft": "Return note to draft",
        }.get(action, "Update note")
        button_variant = "success" if action == "publish" else "warning" if action == "archive" else "primary"
        help_text = {
            "publish": "This note becomes visible as a ready-to-share communication.",
            "archive": "This note leaves the active list but stays available for record purposes.",
            "draft": "This moves the note back to draft so it can be edited again.",
        }.get(action, "Confirm the update for this note.")
        return Form(
            *hidden_context_inputs(ctx),
            HtmlInput(type="hidden", name="action", value=action),
            HtmlInput(type="hidden", name="search_filter", value=str(request.query_params.get("search_filter", ""))),
            HtmlInput(type="hidden", name="status_filter", value=str(request.query_params.get("status_filter", "all"))),
            HtmlInput(type="hidden", name="meeting_filter", value=str(request.query_params.get("meeting_filter", ""))),
            H3(title, cls="h5 fw-semibold"),
            P(row["title"], cls="text-muted"),
            P(help_text, cls="small text-muted mb-3"),
            HtmlTextarea(name="note", placeholder="Add a short record note if needed", cls="form-control mb-3", rows="4"),
            Button(title, variant=button_variant, type="submit", cls="w-100"),
            hx_post=ctx.url_for(f"/communication/{announcement_id}/status"),
            hx_target="#confirm-modal-body",
            hx_swap="innerHTML",
        )

    @app.post("/communication/{announcement_id}/status")
    async def communication_status_update(request: Request, announcement_id: str):
        form = await request.form()
        data = {key: str(value) for key, value in form.items()}
        ctx = build_context(request)
        if not ctx.has_permission("announcements:manage"):
            return P("Only the pastor at this level can publish or change announcement status.", cls="text-muted")
        row = await _announcement_row(request, ctx, announcement_id)
        if row is None:
            return P("Communication entry not found.", cls="text-muted")
        try:
            updated = (
                await CommunicationService.set_announcement_status(request, announcement_id, action=data.get("action", "publish"))
                if await _communication_live(request)
                else STORE.set_announcement_status(
                    announcement_id,
                    action=data.get("action", "publish"),
                    actor_name=ctx.profile.user_name,
                    note=data.get("note", ""),
                )
            )
        except BackendClientError as exc:
            return P(f"Could not update announcement status: {exc}", cls="text-muted")
        if updated is None:
            return P("Communication entry not found.", cls="text-muted")
        search_filter = data.get("search_filter", "")
        status_filter = data.get("status_filter", "all")
        meeting_filter = data.get("meeting_filter", "")
        message_map = {
            "publish": "Communication published.",
            "archive": "Communication archived.",
            "draft": "Communication returned to draft.",
        }
        action = data.get("action", "publish")
        variant = "success" if action == "publish" else "warning" if action == "archive" else "info"
        return simple_toast_response(
            content=(
                Div(
                    H3("Communication updated", cls="h5 fw-semibold"),
                    P(message_map.get(action, "Communication updated."), cls="mb-0"),
                ),
                await _communication_summary(request, ctx, oob=True),
                await _communication_workspace(
                    request,
                    ctx,
                    search=search_filter,
                    status=status_filter,
                    meeting=meeting_filter,
                    oob=True,
                ),
                Div(
                    await _communication_drawer_content(
                        ctx,
                        updated,
                        search_filter=search_filter,
                        status_filter=status_filter,
                        meeting_filter=meeting_filter,
                    ),
                    id="detail-drawer-body",
                    hx_swap_oob="innerHTML:#detail-drawer-body",
                ),
            ),
            message=message_map.get(action, "Communication updated."),
            variant=variant,
        )


    from .communication_media import register_communication_media_routes
    register_communication_media_routes(app)
