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



from .communication import _communication_live, _communication_loading_shell, _communication_section_nav

async def _media_summary_data(request: Request, ctx) -> dict[str, int]:
    live_mode = await _communication_live(request)
    return (
        await CommunicationService.media_summary(request, ctx)
        if live_mode
        else STORE.media_gallery_summary(ctx.current_scope_path)
    )


async def _gallery_rows(request: Request, ctx, *, search: str = "", visibility: str = "all") -> list[dict[str, Any]]:
    live_mode = await _communication_live(request)
    return (
        await CommunicationService.list_galleries(request, ctx, search=search, visibility=visibility)
        if live_mode
        else STORE.list_media_galleries(ctx.current_scope_path, search=search, visibility=visibility)
    )


async def _gallery_row(request: Request, ctx, gallery_id: str) -> dict[str, Any] | None:
    live_mode = await _communication_live(request)
    row = (
        await CommunicationService.get_gallery(request, ctx, gallery_id)
        if live_mode
        else STORE.get_media_gallery(gallery_id)
    )
    if row is None:
        return None
    if not live_mode and not in_scope(row["path"], ctx.current_scope_path):
        return None
    return row


async def _media_items(request: Request, ctx, *, search: str = "", media_type: str = "all", gallery_id: str = "") -> list[dict[str, Any]]:
    live_mode = await _communication_live(request)
    return (
        await CommunicationService.list_media_items(request, ctx, search=search, media_type=media_type, gallery_id=gallery_id)
        if live_mode
        else STORE.list_media_items(ctx.current_scope_path, search=search, media_type=media_type, gallery_id=gallery_id)
    )


async def _media_item_row(request: Request, ctx, item_id: str) -> dict[str, Any] | None:
    live_mode = await _communication_live(request)
    row = (
        await CommunicationService.get_media_item(request, ctx, item_id)
        if live_mode
        else STORE.get_media_item(item_id)
    )
    if row is None:
        return None
    if not live_mode and not in_scope(row["path"], ctx.current_scope_path):
        return None
    return row



def _svg_placeholder(title: str, subtitle: str, accent: str) -> str:
    safe_title = escape(title)
    safe_subtitle = escape(subtitle)
    svg = f"""
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 800 420" role="img" aria-label="{safe_title}">
  <defs>
    <linearGradient id="bg" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="{accent}" />
      <stop offset="100%" stop-color="#0f172a" />
    </linearGradient>
  </defs>
  <rect width="800" height="420" rx="32" fill="url(#bg)" />
  <circle cx="680" cy="82" r="84" fill="rgba(255,255,255,0.12)" />
  <circle cx="120" cy="360" r="120" fill="rgba(255,255,255,0.10)" />
  <text x="56" y="248" fill="#ffffff" font-family="Inter,Segoe UI,Arial,sans-serif" font-size="42" font-weight="700">{safe_title}</text>
  <text x="56" y="298" fill="rgba(255,255,255,0.84)" font-family="Inter,Segoe UI,Arial,sans-serif" font-size="24">{safe_subtitle}</text>
</svg>
""".strip()
    return f"data:image/svg+xml;utf8,{quote(svg)}"


def _gallery_cover_src(row: dict[str, Any]) -> str:
    accents = {
        "scope_only": "#1d4ed8",
        "national_share": "#059669",
        "private_review": "#d97706",
    }
    return _svg_placeholder(row["title"], row["event_name"], accents.get(row["visibility"], "#1d4ed8"))


def _media_item_thumb_src(item: dict[str, Any]) -> str:
    accents = {"photo": "#1d4ed8", "video": "#7c3aed"}
    subtitle = item.get("gallery_title", item.get("file_label", ""))
    return _svg_placeholder(item["title"], subtitle, accents.get(item["media_type"], "#1d4ed8"))



async def _media_summary(request: Request, ctx, *, oob: bool = False) -> Div:
    summary = await _media_summary_data(request, ctx)
    attrs = {"id": "media-summary"}
    if oob:
        attrs["hx_swap_oob"] = "outerHTML:#media-summary"
    return Div(
        stat_card("Galleries", str(summary["galleries"]), "Media collections", "images", tone="primary"),
        stat_card("Uploaded items", str(summary["items"]), "Photos and clips already recorded", "card-image", tone="success"),
        stat_card("Video clips", str(summary["videos"]), "Short clips ready for review", "camera-video", tone="warning"),
        stat_card("Shared upward", str(summary["shared_upward"]), "Galleries marked for higher visibility", "share", tone="info"),
        cls="counts-stat-grid",
        **attrs,
    )


def _media_gallery_card(ctx, row: dict[str, Any]) -> Any:
    return Card(
        Div(
            Image(
                src=_gallery_cover_src(row),
                alt=row["title"],
                fluid=True,
                rounded=True,
                loading="lazy",
                cls="media-gallery-cover",
            ),
            Div(
                Div(
                    status_badge(row["visibility"]),
                    Span(f"{row['item_count']} items", cls="small text-muted fw-semibold"),
                    cls="d-flex flex-wrap align-items-center justify-content-between gap-2 mb-2",
                ),
                H4(row["title"], cls="h5 fw-semibold mb-1"),
                P(f"{row['event_name']} - {row['event_date']}", cls="text-muted mb-2"),
                P(row["description"], cls="small text-muted mb-3"),
                Div(
                    Span(f"{row['photo_count']} photos", cls="media-meta-chip"),
                    Span(f"{row['video_count']} videos", cls="media-meta-chip"),
                    Span(row["scope_label"], cls="media-meta-chip"),
                    cls="d-flex flex-wrap gap-2",
                ),
                cls="d-grid gap-1",
            ),
        ),
        footer=Div(
            Button(
                "Open gallery",
                variant="outline-primary",
                size="md",
                data_bs_toggle="offcanvas",
                data_bs_target="#detail-drawer",
                hx_get=ctx.url_for(f"/communication/media/galleries/{row['gallery_id']}/drawer"),
                hx_target="#detail-drawer-body",
                hx_swap="innerHTML",
            ),
            Button(
                "Upload item",
                variant="primary",
                size="md",
                data_bs_toggle="offcanvas",
                data_bs_target="#form-drawer",
                hx_get=ctx.url_for(f"/communication/media/galleries/{row['gallery_id']}/items/new"),
                hx_target="#form-drawer-body",
                hx_swap="innerHTML",
            ),
            Button(
                "Delete",
                variant="outline-danger",
                size="md",
                data_bs_toggle="modal",
                data_bs_target="#confirm-modal",
                hx_get=ctx.url_for(f"/communication/media/galleries/{row['gallery_id']}/delete"),
                hx_target="#confirm-modal-body",
                hx_swap="innerHTML",
            ),
            cls="d-grid gap-2 d-xl-flex",
        ),
        cls="media-gallery-card h-100 border-0 shadow-sm",
        body_cls="d-grid gap-3",
    )


async def _media_gallery_workspace(request: Request, ctx, *, search: str = "", visibility: str = "all", oob: bool = False) -> Div:
    rows = await _gallery_rows(request, ctx, search=search, visibility=visibility)
    filters = FilterBar(
        *hidden_context_inputs(ctx),
        Div(
            filter_field(
                "Search galleries",
                HtmlInput(type="search", name="search", value=search, placeholder="Search title, event, or scope", cls="form-control"),
                field_id="media-gallery-search",
            ),
            cls="media-filter-field",
        ),
        Div(
            filter_field(
                "Visibility",
                HtmlSelect(
                    *[Option(label, value=value, selected=visibility == value) for value, label in MEDIA_VISIBILITY_OPTIONS],
                    name="visibility",
                    cls="form-select",
                ),
                field_id="media-gallery-visibility",
            ),
            cls="media-filter-field",
        ),
        endpoint=ctx.url_for("/communication/media/galleries/list"),
        mode="auto",
        hx_target="#media-galleries-panel",
        hx_swap="outerHTML",
        filters_cls="w-100 gap-3",
        form_cls="d-grid gap-3 mb-3",
    )
    results = (
        Div(*[_media_gallery_card(ctx, row) for row in rows], cls="media-gallery-grid")
        if rows
        else empty_state("images", "No galleries match this view", "Try a different visibility filter or create a new gallery.")
    )
    attrs = {"id": "media-galleries-panel"}
    if oob:
        attrs["hx_swap_oob"] = "outerHTML:#media-galleries-panel"
    return Div(filters, results, **attrs)


def _media_item_mobile_card(ctx, item: dict[str, Any]) -> Div:
    return Div(
        Image(
            src=_media_item_thumb_src(item),
            alt=item["title"],
            fluid=True,
            rounded=True,
            loading="lazy",
            cls="media-item-thumb mb-3",
        ),
        H4(item["title"], cls="h6 fw-semibold mb-1"),
        P(item["gallery_title"], cls="text-muted mb-2"),
        Div(status_badge(item["media_type"]), status_badge(item["gallery_visibility"]), cls="d-flex flex-wrap gap-2 mb-2"),
        P(item["caption"], cls="small text-muted mb-2"),
        P(f"{item['uploaded_at']} - {item['uploaded_by']}", cls="small text-muted mb-3"),
        Div(
            Button(
                "Open gallery",
                variant="outline-primary",
                size="md",
                data_bs_toggle="offcanvas",
                data_bs_target="#detail-drawer",
                hx_get=ctx.url_for(f"/communication/media/galleries/{item['gallery_id']}/drawer"),
                hx_target="#detail-drawer-body",
                hx_swap="innerHTML",
                cls="w-100",
            ),
            Button(
                "Delete item",
                variant="outline-danger",
                size="md",
                data_bs_toggle="modal",
                data_bs_target="#confirm-modal",
                hx_get=ctx.url_for(f"/communication/media/items/{item['item_id']}/delete"),
                hx_target="#confirm-modal-body",
                hx_swap="innerHTML",
                cls="w-100",
            ),
            cls="d-grid gap-2",
        ),
        cls="mobile-count-card",
    )


async def _media_items_workspace(request: Request, ctx, *, search: str = "", media_type: str = "all", oob: bool = False) -> Div:
    items = await _media_items(request, ctx, search=search, media_type=media_type)
    filters = FilterBar(
        *hidden_context_inputs(ctx),
        Div(
            P("Search", cls="small text-muted mb-1"),
            HtmlInput(type="search", name="search", value=search, placeholder="Search title, caption, or file label", cls="form-control"),
            cls="media-filter-field",
        ),
        Div(
            P("Item type", cls="small text-muted mb-1"),
            HtmlSelect(
                *[Option(label, value=value, selected=media_type == value) for value, label in MEDIA_TYPE_OPTIONS],
                name="media_type",
                cls="form-select",
            ),
            cls="media-filter-field",
        ),
        endpoint=ctx.url_for("/communication/media/items/list"),
        mode="auto",
        hx_target="#media-items-panel",
        hx_swap="outerHTML",
        filters_cls="w-100 gap-3",
        form_cls="d-grid gap-3 mb-3",
    )

    if items:
        desktop_rows = []
        mobile_cards = []
        for item in items:
            desktop_rows.append(
                [
                    Div(P(item["title"], cls="fw-semibold mb-1"), P(item["caption"], cls="small text-muted mb-0")),
                    item["gallery_title"],
                    status_badge(item["media_type"]),
                    status_badge(item["gallery_visibility"]),
                    item["uploaded_at"],
                    item["uploaded_by"],
                    Div(
                        Button(
                            "Open gallery",
                            variant="outline-primary",
                            size="md",
                            data_bs_toggle="offcanvas",
                            data_bs_target="#detail-drawer",
                            hx_get=ctx.url_for(f"/communication/media/galleries/{item['gallery_id']}/drawer"),
                            hx_target="#detail-drawer-body",
                            hx_swap="innerHTML",
                        ),
                        Button(
                            "Delete item",
                            variant="outline-danger",
                            size="md",
                            data_bs_toggle="modal",
                            data_bs_target="#confirm-modal",
                            hx_get=ctx.url_for(f"/communication/media/items/{item['item_id']}/delete"),
                            hx_target="#confirm-modal-body",
                            hx_swap="innerHTML",
                        ),
                        cls="d-grid gap-2",
                    ),
                ]
            )
            mobile_cards.append(_media_item_mobile_card(ctx, item))
        results = responsive_table(
            ["Title", "Gallery", "Type", "Visibility", "Uploaded", "By", "Action"],
            desktop_rows,
            mobile_cards,
            results_id="media-items-results",
        )
    else:
        results = empty_state("card-image", "No media items", "No gallery items match the filters.")

    attrs = {"id": "media-items-panel"}
    if oob:
        attrs["hx_swap_oob"] = "outerHTML:#media-items-panel"
    return Div(filters, results, **attrs)


async def _gallery_detail_items(request: Request, ctx, gallery_id: str, *, oob: bool = False) -> Div:
    items = await _media_items(request, ctx, gallery_id=gallery_id)
    attrs = {"id": "media-detail-gallery-items"}
    if oob:
        attrs["hx_swap_oob"] = "outerHTML:#media-detail-gallery-items"
    if not items:
        return Div(
            empty_state("camera", "No gallery items", "No photos or clips are attached to this gallery."),
            **attrs,
        )
    return Div(
        *[
            Div(
                Image(
                    src=_media_item_thumb_src(item),
                    alt=item["title"],
                    fluid=True,
                    rounded=True,
                    loading="lazy",
                    cls="media-detail-thumb",
                ),
                Div(
                    H4(item["title"], cls="h6 fw-semibold mb-1"),
                    P(item["caption"], cls="small text-muted mb-2"),
                    Div(status_badge(item["media_type"]), cls="d-flex flex-wrap gap-2 mb-2"),
                    P(f"{item['uploaded_at']} - {item['uploaded_by']}", cls="small text-muted mb-0"),
                    cls="flex-grow-1",
                ),
                Button(
                    "Delete",
                    variant="outline-danger",
                    size="md",
                    data_bs_toggle="modal",
                    data_bs_target="#confirm-modal",
                    hx_get=ctx.url_for(f"/communication/media/items/{item['item_id']}/delete"),
                    hx_target="#confirm-modal-body",
                    hx_swap="innerHTML",
                ),
                cls="media-detail-item",
            )
            for item in items
        ],
        cls="d-grid gap-3",
        **attrs,
    )



def register_communication_media_routes(app) -> None:
    @app.get("/communication/media")
    async def communication_media_page(request: Request, gallery_search: str = "", visibility: str = "all", item_search: str = "", media_type: str = "all"):
        ctx = build_context(request)
        if ctx.level < 5:
            body = section_card(
                "Communication Media",
                "Media galleries open from Level 5 upward.",
                empty_state("images", "Communication media unavailable", "This role cannot manage media galleries."),
            )
            return shell_layout(
                ctx,
                request_path=request.url.path,
                active_key="communication",
                title="Communication Media",
                subtitle="Scoped media galleries and uploads.",
                primary_action=None,
                content=body,
            )

        body = _communication_loading_shell(
            ctx,
            active_key="media",
            title="Communication Media",
            subtitle="Media galleries and uploads.",
            section_title="Media galleries",
            section_note="Gallery records and media items.",
            target_url=ctx.url_for("/communication/media/content", gallery_search=gallery_search, visibility=visibility, item_search=item_search, media_type=media_type),
        )
        return shell_layout(
            ctx,
            request_path=request.url.path,
            active_key="communication",
            title="Communication Media",
            subtitle="Galleries, uploads, and scoped sharing.",
            primary_action=Div(
                Button("Weekly Notes", href=ctx.url_for("/communication"), variant="outline-primary", size="md"),
                Button(
                    "New Gallery",
                    variant="primary",
                    size="md",
                    data_bs_toggle="offcanvas",
                    data_bs_target="#form-drawer",
                    hx_get=ctx.url_for("/communication/media/galleries/new"),
                    hx_target="#form-drawer-body",
                    hx_swap="innerHTML",
                ),
                cls="d-grid d-sm-flex gap-2",
            ),
            content=body,
        )

    @app.get("/communication/media/content")
    async def communication_media_content(request: Request, gallery_search: str = "", visibility: str = "all", item_search: str = "", media_type: str = "all"):
        ctx = build_context(request)
        gallery_ws, items_ws, summary_div = await asyncio.gather(
            _media_gallery_workspace(request, ctx, search=gallery_search, visibility=visibility),
            _media_items_workspace(request, ctx, search=item_search, media_type=media_type),
            _media_summary(request, ctx),
        )
        tabs = Div(
            Tabs(
                ("media-galleries-tab", "Galleries", True),
                ("media-items-tab", "Recent Uploads"),
                variant="pills",
                cls="mb-3",
            ),
            Div(
                TabPane(gallery_ws, tab_id="media-galleries-tab", active=True),
                TabPane(items_ws, tab_id="media-items-tab"),
                cls="tab-content",
            ),
        )
        return Div(
            summary_div,
            tabs,
        )

    @app.get("/communication/media/galleries/list")
    async def communication_media_galleries_list(request: Request, search: str = "", visibility: str = "all"):
        ctx = build_context(request)
        return await _media_gallery_workspace(request, ctx, search=search, visibility=visibility)

    @app.get("/communication/media/items/list")
    async def communication_media_items_list(request: Request, search: str = "", media_type: str = "all"):
        ctx = build_context(request)
        return await _media_items_workspace(request, ctx, search=search, media_type=media_type)

    @app.get("/communication/media/galleries/new")
    async def communication_media_new_gallery(request: Request):
        ctx = build_context(request)
        return Form(
            *hidden_context_inputs(ctx),
            H3("Create gallery", cls="h5 fw-semibold"),
            P("Enter the gallery name and event details.", cls="text-muted"),
            HtmlInput(type="text", name="title", placeholder="Gallery title", cls="form-control mb-3", required=True),
            Div(
                HtmlInput(type="text", name="event_name", placeholder="Event or meeting name", cls="form-control", required=True),
                HtmlInput(type="date", name="event_date", cls="form-control", required=True),
                cls="drawer-two-up mb-3",
            ),
            HtmlSelect(
                Option("Select visibility", value=""),
                *[Option(label, value=value) for value, label in MEDIA_VISIBILITY_OPTIONS if value != "all"],
                name="visibility",
                cls="form-select mb-3",
                required=True,
            ),
            HtmlTextarea("", name="description", placeholder="Short description of what this gallery contains", cls="form-control mb-3", rows="4"),
            Button("Create gallery", variant="primary", type="submit", cls="w-100"),
            hx_post=ctx.url_for("/communication/media/galleries/create"),
            hx_target="#form-drawer-body",
            hx_swap="innerHTML",
        )

    @app.post("/communication/media/galleries/create")
    async def communication_media_create_gallery(request: Request):
        form = await request.form()
        data = {key: str(value) for key, value in form.items()}
        ctx = build_context(request)
        try:
            gallery = await CommunicationService.create_gallery(request, ctx, data) if await _communication_live(request) else STORE.add_media_gallery(
                data,
                scope_path=ctx.current_scope_path,
                scope_label=ctx.current_scope_label,
                actor_name=ctx.profile.user_name,
            )
        except BackendClientError as exc:
            return P(f"Could not create this gallery: {exc}", cls="text-muted")
        if gallery is None:
            return P("Gallery was not created.", cls="text-muted")
        return simple_toast_response(
            content=(
                Div(H3("Gallery created", cls="h5 fw-semibold"), P(f"{gallery['title']} is now available for uploads.", cls="mb-0")),
                await _media_summary(request, ctx, oob=True),
                await _media_gallery_workspace(request, ctx, oob=True),
            ),
            message="Media gallery created.",
            variant="success",
        )

    @app.get("/communication/media/galleries/{gallery_id}/drawer")
    async def communication_media_gallery_drawer(request: Request, gallery_id: str):
        ctx = build_context(request)
        gallery = await _gallery_row(request, ctx, gallery_id)
        if gallery is None:
            return P("Gallery not found.", cls="text-muted")
        return Div(
            H3(gallery["title"], cls="h5 fw-semibold"),
            P(f"{gallery['event_name']} - {gallery['event_date']}", cls="text-muted"),
            Image(src=_gallery_cover_src(gallery), alt=gallery["title"], fluid=True, rounded=True, loading="lazy", cls="media-gallery-cover mb-3"),
            Div(
                status_badge(gallery["visibility"]),
                Span(gallery["scope_label"], cls="small text-muted"),
                Span(f"Created by {gallery['created_by']}", cls="small text-muted"),
                cls="d-flex flex-wrap gap-2 align-items-center mb-3",
            ),
            Div(H4("Description", cls="h6 fw-semibold mb-2"), P(gallery["description"] or "No description added.", cls="mb-0"), cls="drawer-note-box mb-3"),
            Div(
                H4("At a glance", cls="h6 fw-semibold mb-2"),
                Div(
                    Span(f"{gallery['item_count']} items", cls="media-meta-chip"),
                    Span(f"{gallery['photo_count']} photos", cls="media-meta-chip"),
                    Span(f"{gallery['video_count']} videos", cls="media-meta-chip"),
                    cls="d-flex flex-wrap gap-2",
                ),
                cls="drawer-note-box mb-3",
            ),
            Div(
                Button(
                    "Upload item",
                    variant="primary",
                    size="md",
                    data_bs_toggle="offcanvas",
                    data_bs_target="#form-drawer",
                    hx_get=ctx.url_for(f"/communication/media/galleries/{gallery_id}/items/new"),
                    hx_target="#form-drawer-body",
                    hx_swap="innerHTML",
                ),
                Button(
                    "Delete gallery",
                    variant="outline-danger",
                    size="md",
                    data_bs_toggle="modal",
                    data_bs_target="#confirm-modal",
                    hx_get=ctx.url_for(f"/communication/media/galleries/{gallery_id}/delete"),
                    hx_target="#confirm-modal-body",
                    hx_swap="innerHTML",
                ),
                cls="d-grid gap-2 d-md-flex mb-3",
            ),
            Div(H4("Gallery items", cls="h6 fw-semibold mb-3"), _gallery_detail_items(request, ctx, gallery_id)),
        )

    @app.get("/communication/media/galleries/{gallery_id}/items/new")
    async def communication_media_new_item(request: Request, gallery_id: str):
        ctx = build_context(request)
        gallery = await _gallery_row(request, ctx, gallery_id)
        if gallery is None:
            return P("Gallery not found.", cls="text-muted")
        return Form(
            *hidden_context_inputs(ctx),
            H3("Upload media item", cls="h5 fw-semibold"),
            P(f"{gallery['title']} - {gallery['event_name']}", cls="text-muted"),
            HtmlInput(type="text", name="title", placeholder="Item title", cls="form-control mb-3", required=True),
            Div(
                HtmlSelect(
                    Option("Select type", value=""),
                    *[Option(label, value=value) for value, label in MEDIA_TYPE_OPTIONS if value != "all"],
                    name="media_type",
                    cls="form-select",
                    required=True,
                ),
                HtmlInput(type="text", name="file_label", placeholder="File label or storage note", cls="form-control", required=True),
                cls="drawer-two-up mb-3",
            ),
            HtmlInput(type="text", name="duration", placeholder="Video duration, if any", cls="form-control mb-3"),
            HtmlTextarea("", name="caption", placeholder="Short caption", cls="form-control mb-3", rows="4"),
            Button("Save item", variant="primary", type="submit", cls="w-100"),
            hx_post=ctx.url_for(f"/communication/media/galleries/{gallery_id}/items/create"),
            hx_target="#form-drawer-body",
            hx_swap="innerHTML",
        )

    @app.post("/communication/media/galleries/{gallery_id}/items/create")
    async def communication_media_create_item(request: Request, gallery_id: str):
        form = await request.form()
        data = {key: str(value) for key, value in form.items()}
        ctx = build_context(request)
        gallery = await _gallery_row(request, ctx, gallery_id)
        if gallery is None:
            return P("Gallery not found.", cls="text-muted")
        try:
            item = await CommunicationService.create_media_item(request, ctx, gallery_id, data) if await _communication_live(request) else STORE.add_media_item(gallery_id, data, actor_name=ctx.profile.user_name)
        except BackendClientError as exc:
            return P(f"Could not save this media item: {exc}", cls="text-muted")
        if item is None:
            return P("Media item was not saved.", cls="text-muted")
        if item is None:
            return P("Unable to save media item.", cls="text-muted")
        return simple_toast_response(
            content=(
                Div(H3("Media item saved", cls="h5 fw-semibold"), P(f"{item['title']} was added to {item['gallery_title']}.", cls="mb-0")),
                await _media_summary(request, ctx, oob=True),
                await _media_gallery_workspace(request, ctx, oob=True),
                await _media_items_workspace(request, ctx, oob=True),
                _gallery_detail_items(request, ctx, gallery_id, oob=True),
            ),
            message="Media item saved.",
            variant="success",
        )

    @app.get("/communication/media/galleries/{gallery_id}/delete")
    async def communication_media_delete_gallery_confirm(request: Request, gallery_id: str):
        ctx = build_context(request)
        gallery = await _gallery_row(request, ctx, gallery_id)
        if gallery is None:
            return P("Gallery not found.", cls="text-muted")
        return Form(
            *hidden_context_inputs(ctx),
            H3("Delete gallery", cls="h5 fw-semibold"),
            P(gallery["title"], cls="text-muted"),
            P("This will remove the gallery and every media item inside it.", cls="small text-muted mb-3"),
            Button("Delete gallery", variant="danger", type="submit", cls="w-100"),
            hx_post=ctx.url_for(f"/communication/media/galleries/{gallery_id}/delete"),
            hx_target="#confirm-modal-body",
            hx_swap="innerHTML",
        )

    @app.post("/communication/media/galleries/{gallery_id}/delete")
    async def communication_media_delete_gallery(request: Request, gallery_id: str):
        form = await request.form()
        data = {key: str(value) for key, value in form.items()}
        ctx = build_context(request)
        gallery = await _gallery_row(request, ctx, gallery_id)
        if gallery is None:
            return P("Gallery not found.", cls="text-muted")
        try:
            removed = await CommunicationService.delete_gallery(request, ctx, gallery_id) if await _communication_live(request) else STORE.delete_media_gallery(gallery_id, actor_name=ctx.profile.user_name)
        except BackendClientError as exc:
            return P(f"Could not delete this gallery: {exc}", cls="text-muted")
        if removed is None:
            return P("Gallery not found.", cls="text-muted")
        return simple_toast_response(
            content=(
                Div(H3("Gallery deleted", cls="h5 fw-semibold"), P(f"{removed['title']} and its items were removed.", cls="mb-0")),
                await _media_summary(request, ctx, oob=True),
                await _media_gallery_workspace(request, ctx, oob=True),
                await _media_items_workspace(request, ctx, oob=True),
                Div(P("Select a record.", cls="text-muted"), id="detail-drawer-body", hx_swap_oob="innerHTML:#detail-drawer-body"),
            ),
            message="Gallery deleted.",
            variant="warning",
        )

    @app.get("/communication/media/items/{item_id}/delete")
    async def communication_media_delete_item_confirm(request: Request, item_id: str):
        ctx = build_context(request)
        item = await _media_item_row(request, ctx, item_id)
        if item is None:
            return P("Media item not found.", cls="text-muted")
        gallery = await _gallery_row(request, ctx, item["gallery_id"])
        gallery_label = gallery["title"] if gallery else "Unknown gallery"
        return Form(
            *hidden_context_inputs(ctx),
            H3("Delete media item", cls="h5 fw-semibold"),
            P(f"{item['title']} - {gallery_label}", cls="text-muted"),
            P("This removes the recorded item from the gallery.", cls="small text-muted mb-3"),
            Button("Delete item", variant="danger", type="submit", cls="w-100"),
            hx_post=ctx.url_for(f"/communication/media/items/{item_id}/delete"),
            hx_target="#confirm-modal-body",
            hx_swap="innerHTML",
        )

    @app.post("/communication/media/items/{item_id}/delete")
    async def communication_media_delete_item(request: Request, item_id: str):
        form = await request.form()
        data = {key: str(value) for key, value in form.items()}
        ctx = build_context(request)
        item = await _media_item_row(request, ctx, item_id)
        if item is None:
            return P("Media item not found.", cls="text-muted")
        gallery_id = item["gallery_id"]
        try:
            removed = await CommunicationService.delete_media_item(request, ctx, item_id) if await _communication_live(request) else STORE.delete_media_item(item_id, actor_name=ctx.profile.user_name)
        except BackendClientError as exc:
            return P(f"Could not delete this media item: {exc}", cls="text-muted")
        if removed is None:
            return P("Media item not found.", cls="text-muted")
        return simple_toast_response(
            content=(
                Div(H3("Media item deleted", cls="h5 fw-semibold"), P(f"{removed['title']} was removed from the gallery.", cls="mb-0")),
                await _media_summary(request, ctx, oob=True),
                await _media_gallery_workspace(request, ctx, oob=True),
                await _media_items_workspace(request, ctx, oob=True),
                _gallery_detail_items(request, ctx, gallery_id, oob=True),
            ),
            message="Media item deleted.",
            variant="warning",
        )
