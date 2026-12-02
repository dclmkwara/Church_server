# Church_server — Independent Audit & Phase-by-Phase Implementation Fix Plan

> **Target App Scope:** Deeper Christian Life Ministry (DCLM) Operations & Governance Console for **Role Levels 2–5** (`Location Pastor/Admin`, `Group Pastor/Admin`, `Regional Pastor/Admin`, `State Overseer/Admin`).  
> **Companion Apps (Out of UI Scope, Integrated via API/Sync):**
> - **Level 1 (Field Utility App):** Worker registration intake, population counting, house fellowship recording, worker attendance capture, and convert/newcomer registration via `/api/v1/sync/*`, `/api/v1/attendance/*`, `/api/v1/counts/*`, and `/api/v1/programs/events/{id}/field-access`.
> - **Levels 6–9 (Zonal / National / Continental / Global):** Separate higher-level client sharing the backend; excluded from this web console.

---

## 1. Independent Audit Findings (Code + Live Browser Verification)

### A. Backend & Domain Bugs Found in Code
1. **Role Score Boundary Leak (Levels 1 & 6–9):**
   - `app/frontend/dclm_admin/backend/mappers.py` (`PROFILE_BY_SCORE`) maps score `1` → `"location_pastor"` and scores `6–9` → `"state_overseer"`.
   - `app/frontend/dclm_admin/auth_context.py` still defines `location_worker` (Level 1) in `PROFILE_CONFIGS`, `VISIBLE_MODULES` for `1` and `6–9`, and `DEMO_ROLE_PERMISSIONS` for `national_admin`, `continental_admin`, `global_admin`.
2. **Communication Sidebar Lockout Bug:**
   - `app/frontend/dclm_admin/components/shell.py` sets `"min_level": 4` on `"Messages"` (`/communication`), hiding the Regional Pastor's Saturday Weekly Information Sheet and State/Region downward broadcasts from **Location Pastors (Level 2)** and **Group Pastors (Level 3)**.
   - Additionally, `communication.py` asks pastors to manually type a raw `target_path` string (e.g. `org.234.kw.ilr`) instead of picking a Region/Group/Location from a scoped dropdown.
3. **Duplicate Transfer Workflows:**
   - Two parallel transfer models/APIs exist: `TransferRequest` (`app/models/approvals.py` + `app/api/v1/routes/approvals.py`) and `WorkerTransfer` (`app/models/transfers.py` + `app/api/v1/routes/transfers.py`, which generates `TRF-YYYY-NNNN` PDF letters).
4. **Duplicate Model Columns in `app/models/attendance.py`:**
   - `assignment_id` and `assignment` are declared twice on both `WorkerAttendance` (lines 33–34, 65–66) and `WorkerAttendanceSubmission` (lines 83–84, 105–106).
5. **Three Overlapping Communication Modules:**
   - `announcements.py`, `information.py` (an alias to `Announcement`), and `broadcasts.py` (`BroadcastMessage`) exist separately in `app/api/v1/routes/`.
6. **Active-Worker Denominator Gap:**
   - Attendance roster queries filter `Worker.approval_status == "approved"` without consistently requiring `Worker.status == "Active"` for live meetings (while historical `WorkerAttendanceSubmission` rows must preserve their saved `expected_worker_ids` snapshot).
7. **Dead Code, Route Monoliths & Mock Entanglement:**
   - `dashboard.py` (1,302 lines) delegates `/dashboard` to `analytics_dashboard.py` (`render_analytics_dashboard`), leaving most of `dashboard.py` unused on `/dashboard`.
   - Five route files are **60–118 KB** each (`people.py`, `programs.py`, `system.py`, `church_data.py`, `communication.py`) with **116 references** to `mock_data`/`STORE`, **21 sidebar items**, and **~104 KB of custom CSS** (`admin.css`, `analytics-dashboard.css`, `pastor-report.css`).

### B. Live Browser Findings on `/dashboard` (`state.overseer@admin.dclm.ng`, `Kwara State`)
1. **Top KPIs Look Empty Even When Data Exists:**
   - When the latest Sunday (`29 Nov 2026`) has `0` approved reports, all 3 reporting KPIs show `No counted report`, `0 of 40`, and `No approved collection`—even though **17 count groups**, **5 offerings**, and **42 worker registrations** are pending review and prior weeks (`11-08`, `11-15`) have data.
2. **Filter Bar Wrapping & Clipping:**
   - At `1280px`, `Service` wraps mid-word (`Servic/e`), `Window` wraps (`Windo/w`), and `Include reports awaiting review in totals` clips on the right (`total...`).
   - At `375px`, `Service` crushes vertically 1-letter-per-line (`S/e/r/v/i/c/e`) next to a clipped horizontal pill track.
3. **Desktop Table Overflow (`Your regions`):**
   - Inside its ~426px half-width grid card, the table renders at ~752px width, clipping `LATEST SUNDAY WORSHIP ATT...` and hiding `Compared with estimate` and `Review` behind horizontal scroll.
4. **KPI `(i)` Popover Clipping & Mobile Icon Wrap:**
   - Card 1's `(i)` popover clips on its left edge; on mobile (`375px`), Card 1's `(i)` icon wraps onto a second line on the left while Cards 2–4 align top-right.
5. **Non-Actionable & Unscoped `Waiting on a decision` Card:**
   - Lists `42 / 17 / 5 / 1 / 1` with **no links/buttons** to open the items, leaves blank grid space to its right on desktop, and **does not re-scope** when drilling down into `Ilorin Region` (still shows state-wide counts).
6. **Inconsistent Program Switching & Breadcrumb State:**
   - Switching to `Monday Bible Study` or `Thursday Revival Hour` strips 3 of the 4 KPI cards (`Active church workers`, `Reporting coverage`, `Combined tithes and offerings`), leaving 1 narrow card in an empty grid.
   - Clicking `Kwara State` in the breadcrumb from `Ilorin Region` returns the main content to state scope, but leaves `scope_kind=region&scope_label=DCL-234-KW-ILR` in the URL/sidebar badge.
7. **Raw `<svg>` Chart Instead of Interactive Chart.js:**
   - `analytics_dashboard.py` builds a static `<svg>` string via `NotStr(svg)` with no hover tooltips or rich multi-series interaction, despite `chart.umd.min.js` + `components/chartjs.py` already being bundled.

---

## 2. Concrete Redesign Proposal: Making `/dashboard` Insight-Driven & Aesthetic

To move `/dashboard` beyond a sparse drill-down table into a **complete, pastor-first command center**:

1. **Full-Width Scope & Control Header (No Mid-Word Wrapping):**
   - Top row: Scope badge (`STATE` / `REGION` / `GROUP` / `LOCATION`), Scope Title (`Kwara State`), clean breadcrumb (`Kwara State › Ilorin Region`) that resets `scope_kind`/`scope_label` cleanly.
   - Second row: Faststrap `FilterBar` + `SegmentedControl` for `Sunday Worship | Monday Bible Study | Thursday Revival Hour` and `4 Weeks | 8 Weeks | Quarter`, plus a clean `Switch` for `Include pending review`.
2. **Complete 4-Card KPI Strip (Consistent Across All Services, Using Faststrap `StatCard`):**
   - Always keep all 4 cards visible when switching between Sunday, Monday, and Thursday:
     1. **Reported Attendance** (Latest occurrence + delta vs. prior period + *Last approved week fallback* if current week is still pending, e.g., `0 approved · 17 awaiting review`).
     2. **Combined Collection** (Approved tithes + offerings for that single occurrence, with pending amount noted as a secondary badge).
     3. **Reporting Coverage** (`X of Y` locations approved, plus `Z pending`, `W missing`—with a 1-click **"Remind Missing"** action).
     4. **Workforce & Action Pulse** (`145 Active Workers` + **Pending Approvals** count scoped to the current jurisdiction).
3. **Interactive Chart.js Visuals (Replacing Raw `<svg>`):**
   - **Primary Chart (Left 8 cols):** Dual-axis **Combo Bar + Line Chart** (`chartjs.py`) — Bars = Reporting Coverage (Approved vs. Pending vs. Missing), Line = Average Attendance per Location across 4–8 weeks, with interactive hover tooltips and tabular-numeral `<details>` fallback.
   - **Secondary Chart (Right 4 cols):** **Demographic Mix (Stacked Bar / Donut)** showing `Adults (M/F)`, `Youth (M/F)`, and `Children (M/F)` for the selected service, plus **Expected Population Ratio** (unclamped `>100%` allowed).
4. **Actionable 2-Column Command Grid (Desktop 7 / 5 split, Stacked on Mobile):**
   - **Left — Direct-Child Comparison (`DataTable` with `mobile_mode="cards"`):** Full-width enough for clean columns (`Unit`, `Coverage`, `Attendance`, `vs. Estimate`, `Status`, `Drill Down`) with **zero horizontal clipping** on desktop and automatic card layout on mobile.
   - **Right — Scoped Action & Attention Queue:** Combine `Needs attention` (silent/missing locations with 1-click Remind) and `Waiting on a decision` (Worker Registrations, Count Groups, Offerings, Transfers, Removals—**scoped to the active Region/Group/Location** and each row **clickable** directly to `/actions?tab=...`).
5. **Contextual Operations Strip (Bottom):**
   - Compact cards for **Latest Major Program** (Active Crusade Alpha vs. Satellite summary or Retreat progress) and **Latest Weekly Information Sheet** (quick-read link for L2–5).

---

## 3. Target Information Architecture (5-Hub Consolidation)

Replace the **21-item sidebar** with **5 primary hubs** + role-gated secondary utilities:

1. **Overview (`/dashboard`)** — Scope pulse, 4 KPIs, interactive charts, direct-child comparison, scoped action queue.
2. **Services & Programs (`/programs`)** — Weekly Services & Giving (Sunday, Monday, Thursday separate + HCF), Worker & Leader Meetings (Tuesday Leaders, Saturday Workers — no offering), Major Programs (Crusades w/ Alpha vs. Satellite, Retreats w/ Group/Region host termination, Conferences), and 2-step **Alpha Worker Delegation**.
3. **People & Workforce (`/people`)** — Workers (Register, Approve L3+, Suspend L2+, Request Removal/Transfer), App Users (worker-before-user), Converts & Newcomers, Documented Population (L5).
4. **Action Center (`/actions`)** — Unified role-scoped approval queue (Worker Registrations, User Access, Removals & Escalations `L2→L3→L4→L5`, Transfers, Count & Offering Reviews).
5. **Communication (`/communication`)** — **Visible to Levels 2–5**: Weekly Information Sheet (L4+ publish, L2–5 read/print) + Targeted Notices (L3–5 send via scoped dropdowns, L2–5 read).
6. **Secondary Utilities** — Pastor Report & Exports (`/reports`), Organization Hierarchy (`/organization`, L3+), System/Audit/RBAC (`/system`, L5).

---

## 4. Phase-by-Phase Implementation Plan

### Phase 1 — Backend Cleanup, Role Boundaries & Data Integrity
1. Fix duplicate `assignment_id` and `assignment` declarations in `app/models/attendance.py`.
2. Consolidate `TransferRequest` (`approvals.py`) and `WorkerTransfer` (`transfers.py`) onto `WorkerTransfer` as the single canonical transfer workflow.
3. Enforce `Worker.status == "Active"` alongside `approval_status == "approved"` on live attendance roster/stats queries, preserving `expected_worker_ids` snapshots on historical submissions.
4. Enforce non-orphan metadata (`program_domain_id`, `program_type_id`, `program_level`, `path`, `date`) on all `Count`, `Record`, and `WorkerAttendanceSubmission` writes (including `/api/v1/sync/*`).
5. Lock frontend to **Levels 2–5**: update `mappers.py` (`PROFILE_BY_SCORE`) and `auth_context.py` so Level 1 is routed to a "Use Field Utility App" notice and Levels 6–9 to a "Use Executive Portal" notice.

### Phase 2 — Dashboard (`/dashboard`) Redesign & Browser Fix
1. Fix all 7 live browser bugs: filter bar wrapping/clipping, `Your regions` desktop horizontal overflow, `(i)` popover clipping & mobile card-1 icon wrap, `Waiting on a decision` scoping & clickability, Monday/Thursday 4-card consistency, and breadcrumb `scope_kind`/`scope_label` reset.
2. Rebuild `/dashboard` using Faststrap `0.10.2` (`StatCard`, `FilterBar`, `SegmentedControl`, `DataTable(mobile_mode="cards")`) + interactive Chart.js combo & demographic charts (`chartjs.py`), removing dead code in `dashboard.py` and the raw `<svg>` in `analytics_dashboard.py`.
3. Add pending-count visibility + last-approved-week fallback + scoped clickable action links.

### Phase 3 — Shell, 5-Hub Navigation & Communication Fix
1. Consolidate `NAV_GROUPS` in `shell.py` from 21 items to the 5 hubs + role-gated utilities; align mobile `BottomNav` (≤5 items).
2. Remove `min_level: 4` on `/communication` so **Levels 2–5** can read Weekly Information Sheets and downward notices.
3. Replace the manual `target_path` text input in `communication.py` broadcasts with a hierarchy-scoped dropdown (`Region` / `Group` / `Location`), and unify `announcements`/`information`/`broadcasts` into two clean tabs.

### Phase 4 — Services, Meetings & Major Programs (Alpha + Retreat Host)
1. Split `programs.py` (112 KB) and `church_data.py` (85 KB) into clean sub-modules.
2. Enforce separate Sunday/Monday/Thursday cards & collections, no offering on Tuesday Leaders'/Saturday Workers' meetings, and unclamped expected-population ratios.
3. Build a 2-step **Crusade / Retreat Setup & Alpha Delegation** wizard using Faststrap `Stepper` / `FormWizard`, and ensure Retreat reporting terminates at its configured **Group** or **Region** host scope.

### Phase 5 — People, Workforce & Unified Action Center
1. Split `people.py` (118 KB) and consolidate `/inbox`, `/workflows`, and `/church-data/count-review` into `/actions` (keeping old URLs as redirects during transition).
2. Use Faststrap `Timeline` / `TimelineItem` for `WorkerRemovalRequest` escalation (`L2 → L3 → L4 → L5`) and `WorkerTransfer` progress, and `ConfirmDialog` + `toast_response` for approvals/suspensions.

### Phase 6 — Mock Removal, CSS Cleanup & Verification Loop
1. Remove the 116 `mock_data` / `STORE` references from production routes and trim redundant rules in `admin.css` / `analytics-dashboard.css` in favor of Faststrap 0.10.2 tokens.
2. Run `faststrap-app-builder` verify scripts (`check_signatures.py`, `smoke_render.py`, `browser_check.py` at `375px` / `768px` / `1280px`) and full `pytest` suite.
