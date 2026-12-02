from app.frontend.dclm_admin.routes.analytics_dashboard import _line_chart, _location_history_table, _period_delta, _scope_dashboard_link, _waiting_on_decision
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit


def test_missing_weeks_break_the_population_line_instead_of_becoming_zero():
    import json
    from bs4 import BeautifulSoup
    from fasthtml.common import to_xml

    chart = _line_chart(
        [
            {"date": "2026-10-11", "average": None, "counted": 0, "expected": 1},
            {"date": "2026-10-18", "average": None, "counted": 0, "expected": 1},
            {"date": "2026-10-25", "average": None, "counted": 0, "expected": 1},
            {"date": "2026-11-01", "average": 166, "counted": 1, "expected": 1},
        ],
        4,
    )

    soup = BeautifulSoup(to_xml(chart), "html.parser")
    host = soup.select_one("[data-chartjs-config]")
    assert host is not None
    cfg = json.loads(host["data-chartjs-config"])
    line_ds = cfg["data"]["datasets"][0]
    assert line_ds["spanGaps"] is False
    assert line_ds["data"] == [None, None, None, 166]


def test_weekly_program_chart_uses_selected_program_in_accessible_label():
    from fasthtml.common import to_xml

    chart = _line_chart([{"date": "2026-11-12", "average": 25, "counted": 1, "expected": 2}], 4, "Thursday Revival")
    rendered = to_xml(chart)

    assert "Thursday Revival" in rendered
    assert 'aria-label="Avg Thursday Revival attendance"' in rendered


def test_an_approved_zero_is_plotted_as_zero_and_adjacent_weeks_connect():
    import json
    from bs4 import BeautifulSoup
    from fasthtml.common import to_xml

    chart = _line_chart(
        [
            {"date": "2026-10-25", "average": 0, "counted": 1, "expected": 1},
            {"date": "2026-11-01", "average": 20, "counted": 1, "expected": 1},
        ],
        4,
    )

    soup = BeautifulSoup(to_xml(chart), "html.parser")
    host = soup.select_one("[data-chartjs-config]")
    assert host is not None
    cfg = json.loads(host["data-chartjs-config"])
    assert cfg["data"]["datasets"][0]["data"] == [0, 20]


def test_population_points_bars_and_week_labels_share_the_same_x_centres():
    import json
    from bs4 import BeautifulSoup
    from fasthtml.common import to_xml

    chart = _line_chart(
        [
            {"date": "2026-10-25", "average": 100, "counted": 1, "expected": 4},
            {"date": "2026-11-01", "average": 120, "counted": 3, "expected": 4},
        ],
        4,
    )
    soup = BeautifulSoup(to_xml(chart), "html.parser")
    host = soup.select_one("[data-chartjs-config]")
    assert host is not None
    cfg = json.loads(host["data-chartjs-config"])
    assert cfg["data"]["labels"] == ["10-25", "11-01"]
    assert cfg["data"]["datasets"][0]["data"] == [100, 120]
    assert cfg["data"]["datasets"][1]["data"] == [25.0, 75.0]


def test_dashboard_link_preserves_scope_period_pending_and_weeks():
    from urllib.parse import urlencode

    def url_for(path, **overrides):
        return f"{path}?{urlencode(overrides)}" if overrides else path

    ctx = SimpleNamespace(
        url_for=url_for,
        current_scope_path="org.234.kw.region",
        query_extras={
            "scope_path": "org.234.kw.region",
            "period": "quarter",
            "include_pending": "true",
            "weeks": "8",
        },
    )

    full_url = _scope_dashboard_link(ctx, "org.234.kw.region.group")
    htmx_url = _scope_dashboard_link(ctx, "org.234.kw.region.group", fragment=True)
    query = parse_qs(urlsplit(full_url).query)

    assert urlsplit(full_url).path == "/dashboard"
    assert urlsplit(htmx_url).path == "/dashboard/content"
    assert query == {
        "scope_path": ["org.234.kw.region.group"],
        "period": ["quarter"],
        "include_pending": ["true"],
        "weeks": ["8"],
    }


def test_deferred_dashboard_panel_url_preserves_weekly_service_selection():
    def url_for(path, **overrides):
        from urllib.parse import urlencode

        return f"{path}?{urlencode(overrides)}" if overrides else path

    ctx = SimpleNamespace(
        url_for=url_for,
        current_scope_path="org.234.kw",
        query_extras={
            "scope_path": "org.234.kw",
            "home_path": "org.234.kw",
            "weeks": "8",
            "include_pending": "false",
            "program": "monday_bible_study",
        },
    )
    from app.frontend.dclm_admin.routes.analytics_dashboard import _dashboard_panels_url

    query = parse_qs(urlsplit(_dashboard_panels_url(ctx, "/dashboard/panels")).query)
    assert query["program"] == ["monday_bible_study"]
    assert query["weeks"] == ["8"]


def test_deferred_panel_selector_accepts_only_weekly_services():
    from app.frontend.dclm_admin.routes.analytics_dashboard import _DASHBOARD_PROGRAM_WEEKDAYS

    assert set(_DASHBOARD_PROGRAM_WEEKDAYS) == {
        "sunday_worship_service",
        "monday_bible_study",
        "thursday_revival_hour",
    }


def test_location_history_keeps_missing_zero_pending_and_combined_distinct():
    from datetime import date

    history = [
        {"total": None, "coverage": {"approved": 0, "pending": 0, "returned": 0, "missing": 1}},
        {"total": 0, "coverage": {"approved": 1, "pending": 0, "returned": 0, "combined": 0}},
        {"total": None, "coverage": {"approved": 1, "pending": 0, "returned": 0, "combined": 1}},
        {"total": None, "coverage": {"approved": 0, "pending": 1, "returned": 0, "combined": 0}},
    ]
    table = _location_history_table(history, [date(2026, 10, 11) + __import__("datetime").timedelta(weeks=i) for i in range(4)])
    rendered = str(table)

    assert "Not reported" in rendered
    assert "Reported 0" in rendered
    assert "Included in combined report" in rendered
    assert "No separate location total" in rendered
    assert "Awaiting approval" in rendered


def test_non_sunday_history_uses_selected_service_and_hides_sunday_estimate_columns():
    from datetime import date

    table = _location_history_table(
        [{"total": 25, "coverage": {"approved": 1}}],
        [date(2026, 11, 12)],
        program_label="Thursday Revival",
    )
    rendered = str(table)

    assert "Last 8 Thursday Revival records" in rendered
    assert "Thursday Revival" in rendered
    assert "Documented population" not in rendered
    assert "% of documented population" not in rendered


def test_dashboard_period_delta_handles_zero_and_no_comparison_without_nan():
    assert _period_delta(120, 100, previous_records=2, noun="4 Sundays") == "Up 20% vs previous 4 Sundays"
    assert _period_delta(0, 100, previous_records=1, noun="4 Sundays") == "Down 100% vs previous 4 Sundays"
    assert _period_delta(10, 0, previous_records=0, noun="4 Sundays") == "New this period · 4 Sundays"
    assert _period_delta(0, 0, previous_records=0, noun="4 Sundays") == "No prior-period records to compare"


def test_waiting_on_decision_shows_category_count_and_oldest_age():
    panel = _waiting_on_decision({"pending_approvals": [{"label": "Count reports", "count": 3, "oldest_age_hours": 26}]}, 4)
    rendered = str(panel)
    assert "Waiting on a decision" in rendered
    assert "Count reports" in rendered and "3" in rendered and "oldest waiting 26 hours" in rendered
    old = str(_waiting_on_decision({"pending_approvals": [{"label": "Old request", "count": 1, "oldest_age_hours": 61 * 24}]}, 4))
    assert "oldest waiting 1464 hours" in old
    empty = str(_waiting_on_decision({"pending_approvals": []}, 8))
    assert "No requests waiting for a decision." in empty
