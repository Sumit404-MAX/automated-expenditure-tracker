"""
main.py
Agile v2.0 Minimal Dark Fintech Shell & Hidden Dev Drawer (M0-L1).
- Option 1: 3-State Progress Chips (🟡 Built-in 0/N -> 🔵 Partial k/N -> 🟢 LIVE N/N)
- Option 2: Clickable Chips -> File-by-File Module Inspector Popup
- Payment App UX across Home, Scan & Pay, and Analytics tabs
"""

import os
import sys
import flet as ft
from src.contracts import (
    _try_import,
    build_signed_upi_uri,
    categorize_transaction,
    create_pending_txn,
    detect_spending_anomaly,
    ensure_db_ready,
    export_transactions_csv,
    get_dashboard_summary,
    get_detailed_module_registry,
    get_unresolved_pending,
    resolve_pending_txn,
    validate_upi_vpa,
)

DEV_TEST_QR_PRESETS = [
    (
        "Chai Point (Signed UPI 2.0)",
        "upi://pay?pa=chaipoint@icici&pn=Chai%20Point&mc=5411&tid=TXN102938&tr=TR998877&sign=MEYCIQC3x...&orgid=159981&mode=02",
    ),
    (
        "Delhi Metro DMRC",
        "upi://pay?pa=dmrc.metro@axis&pn=Delhi%20Metro%20DMRC&mc=4111&orgid=159002&mode=02",
    ),
    (
        "Zomato (Food)",
        "upi://pay?pa=zomato@icici&pn=Zomato&mc=5812&sign=ZOMATO_SIG&orgid=4001&mode=02",
    ),
    (
        "Gupta Kirana (First-Time VPA)",
        "upi://pay?pa=guptakirana@sbi&pn=Gupta%20Store&mc=5411&mode=02",
    ),
]

# ============================================================================
# 1. FLET MULTI-VERSION BULLETPROOF UI HELPERS (Flet 0.24, 0.80 & 1.0.4)
# ============================================================================
def pad(l: float = 0, t: float = 0, r: float = 0, b: float = 0, all_val: float = None):
    if all_val is not None:
        l = t = r = b = all_val
    if hasattr(ft, "Padding"):
        try:
            return ft.Padding(left=l, top=t, right=r, bottom=b)
        except Exception:
            pass
    if hasattr(ft.padding, "only"):
        try:
            return ft.padding.only(left=l, top=t, right=r, bottom=b)
        except Exception:
            pass
    return max(l, t, r, b)

def make_border(color: str = "#334155", width: float = 1.0):
    if hasattr(ft.border, "all"):
        try:
            return ft.border.all(width=width, color=color)
        except Exception:
            pass
    if hasattr(ft, "Border") and hasattr(ft, "BorderSide"):
        try:
            s = ft.BorderSide(width, color)
            return ft.Border(left=s, top=s, right=s, bottom=s)
        except Exception:
            pass
    return None

def border_bottom(color: str = "#1E293B", width: float = 1.0):
    if hasattr(ft.border, "only") and hasattr(ft, "BorderSide"):
        try:
            return ft.border.only(bottom=ft.BorderSide(width, color))
        except Exception:
            pass
    if hasattr(ft, "Border") and hasattr(ft, "BorderSide"):
        try:
            return ft.Border(bottom=ft.BorderSide(width, color))
        except Exception:
            pass
    return None

def safe_btn(label: str, on_click, bgcolor: str = "#2563EB", color: str = "#FFFFFF", expand: bool = False):
    """Version-proof interactive pill button container that works in all Flet versions."""
    return ft.Container(
        content=ft.Text(label, size=12, weight=ft.FontWeight.BOLD, color=color, text_align=ft.TextAlign.CENTER),
        bgcolor=bgcolor,
        padding=pad(l=12, r=12, t=9, b=9),
        border_radius=8,
        on_click=on_click,
        expand=expand,
        alignment=getattr(ft.alignment, "center", None),
    )

def safe_outlined_btn(label: str, on_click, border_color: str = "#475569", text_color: str = "#E2E8F0", expand: bool = False):
    return ft.Container(
        content=ft.Text(label, size=11, weight=ft.FontWeight.W_600, color=text_color, text_align=ft.TextAlign.CENTER),
        bgcolor="#0F172A",
        border=make_border(border_color, 1.0),
        padding=pad(l=10, r=10, t=7, b=7),
        border_radius=8,
        on_click=on_click,
        expand=expand,
    )

# ============================================================================
# 1B. ANDROID 13 HARDWARE BACK NAVIGATION STACK (Issue #86 / Epic #83)
# ============================================================================
ROUTE_HOME = "/"
ROUTE_SCAN = "/scan"
ROUTE_VERIFY = "/verify"
ROUTE_ANALYTICS = "/analytics"

TAB_TO_ROUTE = {
    0: ROUTE_HOME,
    1: ROUTE_SCAN,
    2: ROUTE_ANALYTICS,
}

ROUTE_TO_TAB = {
    ROUTE_HOME: 0,
    ROUTE_SCAN: 1,
    ROUTE_VERIFY: 1,
    ROUTE_ANALYTICS: 2,
}


class NavigationStack:
    """Pure-Python route stack backing Flet's page.views for Android 13 Back navigation.

    Guarantees:
    - Root is always '/' (Home), so len(page.views) == 1 on Home lets Android exit cleanly.
    - Pushing Scan -> Verify -> Analytics builds ['/', '/scan', '/verify', '/analytics'].
    - Repeated hardware Back pops strictly in reverse: Analytics -> Verify -> Scan -> Home.
    - Returning directly to Home resets the stack to ['/'] so no stale Back loops occur.
    """

    def __init__(self):
        self.routes: list[str] = [ROUTE_HOME]

    @property
    def current(self) -> str:
        return self.routes[-1]

    @property
    def can_pop(self) -> bool:
        return len(self.routes) > 1

    def tab_index(self, route: str = None) -> int:
        return ROUTE_TO_TAB.get(route or self.current, 0)

    def navigate_tab(self, tab_idx: int) -> str:
        target = TAB_TO_ROUTE.get(int(tab_idx), ROUTE_HOME)
        if target == ROUTE_HOME:
            self.routes = [ROUTE_HOME]
            return ROUTE_HOME
        if target == ROUTE_SCAN and self.current == ROUTE_VERIFY:
            return ROUTE_VERIFY
        if self.current == target:
            return target
        if target in self.routes:
            idx = self.routes.index(target)
            self.routes = self.routes[: idx + 1]
            return self.current
        self.routes.append(target)
        return target

    def enter_verify(self) -> str:
        if self.current == ROUTE_VERIFY:
            return ROUTE_VERIFY
        if ROUTE_SCAN not in self.routes:
            self.routes.append(ROUTE_SCAN)
        else:
            idx = self.routes.index(ROUTE_SCAN)
            self.routes = self.routes[: idx + 1]
        self.routes.append(ROUTE_VERIFY)
        return ROUTE_VERIFY

    def exit_verify(self) -> str:
        if self.current == ROUTE_VERIFY:
            self.routes.pop()
        elif ROUTE_VERIFY in self.routes:
            idx = self.routes.index(ROUTE_VERIFY)
            self.routes = self.routes[:idx]
            if not self.routes:
                self.routes = [ROUTE_HOME]
        return self.current

    def pop(self) -> tuple[str | None, str]:
        if len(self.routes) <= 1:
            return None, ROUTE_HOME
        popped = self.routes.pop()
        return popped, self.current


# ============================================================================
# 2. PRE-PR CLI GATEKEEPER AUDIT (`python main.py --check-integration`)
# ============================================================================
def run_cli_integration_audit() -> int:
    print("=" * 72)
    print(" AUTOMATED EXPENDITURE TRACKER - 6-POINT PRE-PR GATEKEEPER AUDIT")
    print("=" * 72)

    forbidden = {"pandas", "numpy", "scipy", "matplotlib", "plotly", "sklearn"}
    bad = sorted(forbidden.intersection(sys.modules.keys()))
    if bad:
        print(f"[FAIL] Forbidden heavy imports detected: {bad}")
        return 1
    print("[PASS] 1. Lean Stack Audit: Zero forbidden heavy imports.")

    ensure_db_ready()
    summary = get_dashboard_summary()
    assert validate_upi_vpa("merchant@okaxis") and not validate_upi_vpa("bad vpa"), "validate_upi_vpa contract failed"
    print(f"[PASS] 2. SQLite v1.1 Ready: {summary['transaction_count']} txns | Budget Rs.{summary['monthly_budget']:.0f} | Health {summary['health_score']}/100 ({summary['health_status']})")

    print("\n[INFO] 3. Team Module 3-State Auto-Discovery Registry:")
    reg = get_detailed_module_registry()
    for info in reg.values():
        print(f"  {info['chip_label']} — {info['member']} ({info['role']})")
        for f in info["files"]:
            print(f"     • {f['path'].ljust(28)} [{f['task'].ljust(13)}] -> {f['status_label']}")

    # 4. Android 13 Back-Button Navigation Stack Audit (Issue #86)
    ns = NavigationStack()
    assert ns.routes == [ROUTE_HOME] and not ns.can_pop, "Root Home stack invariant failed"
    ns.navigate_tab(1)
    ns.enter_verify()
    ns.navigate_tab(2)
    assert ns.routes == [ROUTE_HOME, ROUTE_SCAN, ROUTE_VERIFY, ROUTE_ANALYTICS], f"Unexpected stack: {ns.routes}"
    popped_1, top_1 = ns.pop()
    popped_2, top_2 = ns.pop()
    popped_3, top_3 = ns.pop()
    popped_4, top_4 = ns.pop()
    assert (popped_1, top_1) == (ROUTE_ANALYTICS, ROUTE_VERIFY), "Analytics -> Verify pop failed"
    assert (popped_2, top_2) == (ROUTE_VERIFY, ROUTE_SCAN), "Verify -> Scan pop failed"
    assert (popped_3, top_3) == (ROUTE_SCAN, ROUTE_HOME), "Scan -> Home pop failed"
    assert (popped_4, top_4) == (None, ROUTE_HOME) and not ns.can_pop, "Home clean-exit invariant failed"
    ns.navigate_tab(1)
    ns.navigate_tab(2)
    ns.navigate_tab(0)
    assert ns.routes == [ROUTE_HOME], "Home tab reset invariant failed"
    print("\n[PASS] 4. Android 13 Back-Stack Audit: Analytics -> Verify -> Scan -> Home verified.")

    print("=" * 72)
    print(" [GATEKEEPER RESULT]: ALL ARCHITECTURAL & CONTRACT CHECKS PASSED")
    print("=" * 72)
    return 0

# ============================================================================
# 3. FLET MOBILE PAYMENT APP SHELL (`python main.py`)
# ============================================================================
def launch_flet_app(page: ft.Page):
    page.title = "ExpTracker UPI — Smart Payment & Expense Analyzer"
    try:
        page.window.width = 435
        page.window.height = 860
        page.window.resizable = False
    except Exception:
        pass

    page.bgcolor = "#010a07"
    page.theme_mode = ft.ThemeMode.DARK
    page.padding = 0

    ensure_db_ready()
    nav_stack = NavigationStack()
    active_tab = [0]
    selected_upi_app = ["GPay"]
    scanner_state = {"ctrl": None, "back_to_scan": None, "building": False, "pending_verify": None}
    view_entries: dict[str, dict] = {}
    from src.db.seed_mock_data import DB_FILE as ACTIVE_DB_FILE
    body_container = ft.Container(expand=True)
    dev_drawer_body = ft.Column(spacing=10, scroll=ft.ScrollMode.AUTO)

    def notify(msg: str, color: str = "#0D1915"):
        page.overlay.append(ft.SnackBar(content=ft.Text(msg, color="#e1fbf0", size=12), bgcolor=color, open=True))
        page.update()

    # --- OPTION 2: FILE-BY-FILE MODULE INSPECTOR POPUP ---
    def open_member_inspector_popup(member_key: str):
        info = get_detailed_module_registry()[member_key]
        file_cards = []
        for f in info["files"]:
            border_col = "#10B981" if f["is_live"] else "#334155"
            file_cards.append(
                ft.Container(
                    content=ft.Column([
                        ft.Row([
                            ft.Text(f["path"], size=12, weight=ft.FontWeight.BOLD, color="#F8FAFC", expand=True),
                            ft.Text(f["status_label"], size=10, weight=ft.FontWeight.BOLD, color="#10B981" if f["is_live"] else "#F59E0B"),
                        ]),
                        ft.Text(f"Task: {f['task']}  •  Entry: {f['func']}", size=11, color="#38BDF8"),
                        ft.Text(f["desc"], size=10, color="#94A3B8"),
                    ], spacing=3),
                    padding=pad(all_val=10),
                    bgcolor="#1E293B",
                    border=make_border(border_col, 1.0),
                    border_radius=8,
                )
            )

        dlg = ft.AlertDialog(
            bgcolor="#0F172A",
            title=ft.Column([
                ft.Text(f"{info['icon']} {info['member']}", size=16, weight=ft.FontWeight.BOLD, color="#FFFFFF"),
                ft.Text(f"{info['role']}  •  {info['live_count']}/{info['total_count']} Modules Live", size=11, color=info["color"]),
            ], spacing=2),
            content=ft.Container(
                width=360,
                content=ft.Column(controls=file_cards, spacing=8, tight=True),
            ),
            actions=[
                safe_btn("Close Inspector", lambda e: close_dlg(dlg), bgcolor="#334155"),
            ],
        )

        def close_dlg(d):
            if hasattr(page, "close"):
                page.close(d)
            else:
                d.open = False
                page.update()

        if hasattr(page, "open"):
            page.open(dlg)
        else:
            page.overlay.append(dlg)
            dlg.open = True
            page.update()

    # --- HIDDEN DEV DRAWER (Agile v2.0: Zero Dev Clutter on Consumer Screens) ---
    def build_dev_drawer_contents() -> list:
        reg = get_detailed_module_registry()
        controls = [
            ft.Container(
                content=ft.Column([
                    ft.Text("Dev Drawer", size=16, weight=ft.FontWeight.BOLD, color="#F8FAFC"),
                    ft.Text("Agile v2.0 Module & Storage Inspector", size=11, color="#94A3B8"),
                ], spacing=2),
                padding=pad(l=14, r=14, t=16, b=10),
                border=border_bottom("#1E293B", 1.0),
            ),
            ft.Container(
                content=ft.Column([
                    ft.Text("SQLITE STORAGE PATH", size=10, weight=ft.FontWeight.BOLD, color="#64748B"),
                    ft.Text(str(ACTIVE_DB_FILE), size=11, color="#38BDF8", selectable=True),
                ], spacing=3),
                margin=pad(l=14, r=14, t=8, b=4),
                padding=pad(all_val=10),
                bgcolor="#151B28",
                border=make_border("#1E293B", 1.0),
                border_radius=8,
            ),
        ]
        for key in ("anuj", "saurabh", "uday"):
            info = reg[key]
            controls.append(
                ft.Container(
                    content=ft.Row([
                        ft.Column([
                            ft.Text(f"{info['member']}", size=13, weight=ft.FontWeight.W_600, color="#F8FAFC"),
                            ft.Text(f"{info['role']} • {info['live_count']}/{info['total_count']} Live", size=11, color="#94A3B8"),
                        ], spacing=2, expand=True),
                        ft.Text(info["chip_label"], size=10, weight=ft.FontWeight.BOLD, color=info["color"]),
                    ], alignment=ft.MainAxisAlignment.SPACE_BETWEEN),
                    margin=pad(l=14, r=14, t=2, b=2),
                    padding=pad(all_val=10),
                    bgcolor="#151B28",
                    border=make_border(info["color"], 1.0),
                    border_radius=8,
                    on_click=lambda e, k=key: open_member_inspector_popup(k),
                )
            )
        # --- Hidden QA / Viva Test QR Presets (moved from consumer Scanner UI in M1-C2 #78) ---
        presets = _try_import("src.ui.scanner_view", "TEST_QR_PRESETS") or DEV_TEST_QR_PRESETS
        preset_btns = []
        for label, qr_uri in presets:
            async def _launch_preset(ev, uri=qr_uri, lbl=label):
                setattr(page, "_prefill_scanner_vpa", uri)
                setattr(page, "_prefill_scanner_name", lbl.split(" (")[0])
                await close_dev_drawer()
                switch_tab(1)

            preset_btns.append(
                safe_outlined_btn(f"QR: {label}", _launch_preset, border_color="#1E332B", text_color="#7decba")
            )

        controls.append(
            ft.Container(
                content=ft.Column(
                    [
                        ft.Text("QA / VIVA TEST QR PRESETS", size=10, weight=ft.FontWeight.BOLD, color="#7FA396"),
                        *preset_btns,
                    ],
                    spacing=6,
                ),
                margin=pad(l=14, r=14, t=6, b=4),
                padding=pad(all_val=10),
                bgcolor="#0D1915",
                border=make_border("#1E332B", 1.0),
                border_radius=8,
            )
        )

        controls.append(
            ft.Container(
                content=safe_outlined_btn("Refresh Active View", lambda e: (render_active_tab(), notify("View refreshed")), border_color="#1E332B"),
                margin=pad(l=14, r=14, t=6, b=14),
            )
        )
        return controls

    dev_drawer = ft.NavigationDrawer(
        bgcolor="#0D1915",
        controls=[dev_drawer_body],
    )
    page.end_drawer = dev_drawer

    def _attach_drawer_to_top_view():
        if not page.views:
            return None
        top_v = page.views[-1]
        for entry in view_entries.values():
            v = entry["view"]
            if v is not top_v and getattr(v, "end_drawer", None) is dev_drawer:
                v.end_drawer = None
        top_v.end_drawer = dev_drawer
        return top_v

    async def close_dev_drawer(e=None):
        top_v = page.views[-1] if page.views else None
        if top_v is not None and hasattr(top_v, "close_end_drawer"):
            try:
                await top_v.close_end_drawer()
                return
            except Exception:
                pass
        if hasattr(page, "close_end_drawer"):
            try:
                await page.close_end_drawer()
                return
            except Exception:
                pass
        if hasattr(page, "close"):
            try:
                page.close(dev_drawer)
                return
            except Exception:
                pass
        dev_drawer.open = False
        page.update()

    async def open_dev_drawer(e=None):
        dev_drawer_body.controls = build_dev_drawer_contents()
        top_v = _attach_drawer_to_top_view()
        page.update()
        if top_v is not None and hasattr(top_v, "show_end_drawer"):
            try:
                await top_v.show_end_drawer()
                return
            except Exception:
                pass
        if hasattr(page, "show_end_drawer"):
            await page.show_end_drawer()
        elif hasattr(page, "open"):
            page.open(dev_drawer)
        else:
            dev_drawer.open = True
            page.update()

    # ========================================================================
    # TAB 1: HOME (UPI WALLET, QUICK ACTIONS, 1-TAP RESUME & PASSBOOK FEED)
    # ========================================================================
    def fallback_home(summary: dict) -> ft.Control:
        pending = get_unresolved_pending()
        items = []

        # 1. UPI Wallet & Monthly Budget Hero Card
        ratio = min(1.0, summary["spent_this_month"] / max(1.0, summary["monthly_budget"]))
        items.append(
            ft.Container(
                content=ft.Column([
                    ft.Row([
                        ft.Column([
                            ft.Text("Sumit Kushwaha", size=14, weight=ft.FontWeight.BOLD, color="#FFFFFF"),
                            ft.Text("UPI ID: sumit@okaxis • GPay Primary", size=11, color="#94A3B8"),
                        ], spacing=1, expand=True),
                        ft.Container(
                            content=ft.Text(f"Health {summary['health_score']}/100", size=11, weight=ft.FontWeight.BOLD, color="#0B0F19"),
                            bgcolor=summary["health_color"],
                            padding=pad(l=8, r=8, t=4, b=4),
                            border_radius=6,
                        ),
                    ]),
                    ft.Container(height=4),
                    ft.Text("TOTAL SPENT THIS MONTH", size=10, color="#38BDF8", weight=ft.FontWeight.BOLD),
                    ft.Row([
                        ft.Text(f"Rs. {summary['spent_this_month']:,.2f}", size=26, weight=ft.FontWeight.BOLD, color="#FFFFFF"),
                        ft.Text(f"/ Rs. {summary['monthly_budget']:,.0f}", size=13, color="#94A3B8"),
                    ], vertical_alignment=ft.CrossAxisAlignment.END),
                    ft.ProgressBar(value=ratio, color=summary["health_color"], bgcolor="#0F172A", height=7),
                    ft.Row([
                        ft.Text(f"Left: Rs.{summary['remaining_budget']:,.0f}", size=11, color="#10B981", weight=ft.FontWeight.W_600),
                        ft.Text(f"Safe Pace: Rs.{summary['daily_safe_spend']:,.0f}/day", size=11, color="#E2E8F0"),
                        ft.Text(f"Anomalies: {summary['anomaly_count']}", size=11, color="#EF4444" if summary["anomaly_count"] else "#94A3B8"),
                    ], alignment=ft.MainAxisAlignment.SPACE_BETWEEN),
                ], spacing=6),
                padding=pad(all_val=14),
                bgcolor="#1E293B",
                border=make_border("#334155", 1.2),
                border_radius=12,
            )
        )

        # 2. Payment App Quick Action Strip
        items.append(
            ft.Row([
                safe_btn("📷 Scan & Pay", lambda e: switch_tab(1), bgcolor="#2563EB", expand=True),
                safe_outlined_btn(f"🤝 Split Bill ({summary['splits_count']})", lambda e: notify("Bill Split (SRS REQ-15): Rs.1400 pending from Anuj"), border_color="#38BDF8", text_color="#38BDF8", expand=True),
                safe_outlined_btn("📥 Export CSV", lambda e: notify(f"Exported {os.path.basename(export_transactions_csv())}"), expand=True),
            ], spacing=8)
        )

        # 3. 1-Tap In-Flight Pending Verification Banner (SRS Fallback Mechanism)
        if pending:
            p = pending[0]
            items.append(
                ft.Container(
                    content=ft.Column([
                        ft.Row([
                            ft.Text("⚡ 1-Tap Resume Verification (Unresolved UPI Intent)", size=11, weight=ft.FontWeight.BOLD, color="#F59E0B", expand=True),
                            ft.Text(f"ID #{p['internal_id']}", size=10, color="#94A3B8"),
                        ]),
                        ft.Text(f"Did your payment of Rs.{p['amount']:.2f} to {p['payee_name']} ({p['payee_vpa']}) succeed?", size=12, color="#FFFFFF"),
                        ft.Row([
                            safe_btn("✓ Yes, Confirm Paid", lambda e: (resolve_pending_txn(p["internal_id"], "RESOLVED"), notify(f"Logged Rs.{p['amount']:.0f} to {p['payee_name']}!"), render_active_tab()), bgcolor="#10B981", expand=True),
                            safe_outlined_btn("✕ Failed / Cancel", lambda e: (resolve_pending_txn(p["internal_id"], "CANCELLED"), notify("Marked Cancelled", "#F59E0B"), render_active_tab()), border_color="#EF4444", text_color="#EF4444", expand=True),
                        ], spacing=8),
                    ], spacing=6),
                    padding=pad(all_val=12),
                    bgcolor="#1E293B",
                    border=make_border("#F59E0B", 1.5),
                    border_radius=10,
                )
            )

        # 4. Recent UPI Passbook Transactions
        items.append(
            ft.Row([
                ft.Text("Recent UPI Passbook", size=14, weight=ft.FontWeight.BOLD, color="#F8FAFC"),
                ft.Text(f"Showing {len(summary['recent_transactions'])} of {summary['transaction_count']}", size=11, color="#94A3B8"),
            ], alignment=ft.MainAxisAlignment.SPACE_BETWEEN)
        )

        for t in summary["recent_transactions"][:7]:
            anom_badge = (
                ft.Container(
                    content=ft.Text("⚠️ Z-Spike", size=9, weight=ft.FontWeight.BOLD, color="#FFFFFF"),
                    bgcolor="#EF4444", padding=pad(l=5, r=5, t=2, b=2), border_radius=4,
                ) if t["anomaly"] else ft.Container()
            )
            items.append(
                ft.Container(
                    content=ft.Row([
                        ft.Container(
                            content=ft.Text(t["name"][:1].upper(), size=13, weight=ft.FontWeight.BOLD, color="#38BDF8"),
                            width=34, height=34, bgcolor="#0F172A", border_radius=17,
                            alignment=getattr(ft.alignment, "center", None),
                            border=make_border("#334155"),
                        ),
                        ft.Column([
                            ft.Row([ft.Text(t["name"], size=13, weight=ft.FontWeight.BOLD, color="#FFFFFF"), anom_badge], spacing=6),
                            ft.Text(f"{t['category']} • {t['vpa']} • {t['date'][:10]}", size=10, color="#94A3B8"),
                        ], spacing=2, expand=True),
                        ft.Text(f"-Rs.{t['amount']:,.0f}", size=13, weight=ft.FontWeight.BOLD, color="#EF4444" if t["anomaly"] else "#F8FAFC"),
                    ], spacing=10),
                    padding=pad(l=10, r=10, t=9, b=9),
                    bgcolor="#1E293B",
                    border_radius=8,
                    border=make_border("#EF4444" if t["anomaly"] else "#1E293B"),
                )
            )
        return ft.ListView(controls=items, spacing=10, padding=pad(all_val=14))

    # ========================================================================
    # TAB 2: SCAN & PAY (QR VIEWFINDER, PRESETS, LIVE PREVIEW & INTENT LAUNCH)
    # ========================================================================
    def fallback_scanner() -> ft.Control:
        vpa_tf = ft.TextField(label="Merchant / Payee VPA", value="chaipoint@icici", text_size=12, height=45)
        name_tf = ft.TextField(label="Payee Name", value="Chai Point", text_size=12, height=45)
        amt_tf = ft.TextField(label="Amount (INR)", value="250.00", text_size=14, height=45)
        raw_qr_state = ["upi://pay?pa=chaipoint@icici&pn=Chai%20Point&mc=5411&tid=TXN102938&tr=TR998877&sign=MEYCIQC3x...&orgid=159981&mode=02"]

        preview_tag_txt = ft.Text("", size=11, color="#10B981", weight=ft.FontWeight.BOLD)
        preview_anom_txt = ft.Text("", size=11, color="#94A3B8")
        uri_txt = ft.Text("", size=10, color="#38BDF8", selectable=True)
        app_chips_row = ft.Row(spacing=6)

        def refresh_live_preview(*_):
            try:
                amt = float(amt_tf.value or 0.0)
            except ValueError:
                amt = 0.0
            vpa = vpa_tf.value.strip() or "merchant@upi"
            name = name_tf.value.strip() or "Merchant"

            # Build Signed URI (Anuj's contract)
            base_qr = raw_qr_state[0] if "pa=" in raw_qr_state[0] else f"upi://pay?pa={vpa}&pn={urllib.parse.quote(name)}&mc=0000"
            uri_txt.value = build_signed_upi_uri(base_qr, amt)

            # Live 3-Tier Categorization & Z-Score Preview (Uday's contracts)
            tag = categorize_transaction(vpa, name)
            anom = detect_spending_anomaly(tag["category_id"], amt)
            preview_tag_txt.value = f"Auto-Tag: {tag['category_name']} ({tag.get('tier', 'Matched')})"
            preview_tag_txt.color = "#F59E0B" if tag["needs_user_tag"] else "#10B981"
            preview_anom_txt.value = (
                f"⚠️ ANOMALY ALERT: {anom['reason']} (Z={anom['z_score']})"
                if anom["is_anomaly"]
                else f"✓ Normal Spend Pace ({anom['reason']})"
            )
            preview_anom_txt.color = "#EF4444" if anom["is_anomaly"] else "#94A3B8"
            page.update()

        def apply_preset(vpa: str, name: str, amt: str, raw_qr: str):
            vpa_tf.value, name_tf.value, amt_tf.value = vpa, name, amt
            raw_qr_state[0] = raw_qr
            refresh_live_preview()

        vpa_tf.on_change = lambda e: refresh_live_preview()
        name_tf.on_change = lambda e: refresh_live_preview()
        amt_tf.on_change = lambda e: refresh_live_preview()

        def select_app(app_name: str):
            selected_upi_app[0] = app_name
            build_app_selector()
            page.update()

        def build_app_selector():
            app_chips_row.controls.clear()
            for app_name in ("GPay", "PhonePe", "Paytm", "BHIM"):
                active = selected_upi_app[0] == app_name
                app_chips_row.controls.append(
                    ft.Container(
                        content=ft.Text(f"{'✓ ' if active else ''}{app_name}", size=11, weight=ft.FontWeight.BOLD, color="#FFFFFF" if active else "#94A3B8"),
                        bgcolor="#2563EB" if active else "#0F172A",
                        border=make_border("#38BDF8" if active else "#334155"),
                        padding=pad(l=10, r=10, t=5, b=5),
                        border_radius=6,
                        on_click=lambda e, a=app_name: select_app(a),
                    )
                )

        def on_launch_pending(e):
            amt = float(amt_tf.value or 250.0)
            pid = create_pending_txn(amt, vpa_tf.value.strip(), name_tf.value.strip(), uri_txt.value)
            notify(f"Saved Pending #{pid} & Launched {selected_upi_app[0]}! Check Home tab for 1-Tap Verify.")
            switch_tab(0)

        def on_instant_pay(e):
            amt = float(amt_tf.value or 250.0)
            pid = create_pending_txn(amt, vpa_tf.value.strip(), name_tf.value.strip(), uri_txt.value)
            resolve_pending_txn(pid, "RESOLVED", notes=f"Paid via {selected_upi_app[0]}")
            notify(f"Paid Rs.{amt:.0f} to {name_tf.value} via {selected_upi_app[0]}!")
            switch_tab(0)

        build_app_selector()
        refresh_live_preview()

        return ft.ListView(
            controls=[
                # Simulated QR Camera Viewfinder Card
                ft.Container(
                    content=ft.Column([
                        ft.Row([
                            ft.Text("📷 UPI 2.0 Signed QR Viewfinder", size=13, weight=ft.FontWeight.BOLD, color="#38BDF8"),
                            ft.Text("NPCI Cryptographic Mode", size=10, color="#10B981"),
                        ], alignment=ft.MainAxisAlignment.SPACE_BETWEEN),
                        ft.Text("Tap a preset QR below to simulate scanning different merchants:", size=11, color="#94A3B8"),
                        ft.Row([
                            safe_outlined_btn("☕ Chai Point (Signed)", lambda e: apply_preset("chaipoint@icici", "Chai Point", "250.00", "upi://pay?pa=chaipoint@icici&pn=Chai%20Point&mc=5411&tid=TXN102938&tr=TR998877&sign=MEYCIQC3x...&orgid=159981&mode=02"), border_color="#10B981", text_color="#10B981", expand=True),
                            safe_outlined_btn("🍔 Zomato (Spike)", lambda e: apply_preset("zomato@icici", "Zomato", "3800.00", "upi://pay?pa=zomato@icici&pn=Zomato&mc=5812&sign=ZOMATO_SIG&orgid=4001"), border_color="#EF4444", text_color="#EF4444", expand=True),
                        ], spacing=6),
                        ft.Row([
                            safe_outlined_btn("🚇 DMRC Metro", lambda e: apply_preset("dmrc.metro@axis", "Delhi Metro DMRC", "60.00", "upi://pay?pa=dmrc.metro@axis&pn=Delhi%20Metro&mc=4111"), expand=True),
                            safe_outlined_btn("🆕 Gupta Kirana (Tier 3)", lambda e: apply_preset("guptakirana@sbi", "Gupta Store XYZ", "340.00", "upi://pay?pa=guptakirana@sbi&pn=Gupta%20Store"), border_color="#F59E0B", text_color="#F59E0B", expand=True),
                        ], spacing=6),
                    ], spacing=8),
                    padding=pad(all_val=12), bgcolor="#1E293B", border=make_border("#38BDF8", 1.2), border_radius=10,
                ),

                # Payment Input Form
                ft.Container(
                    content=ft.Column([
                        ft.Row([vpa_tf, name_tf], spacing=8),
                        amt_tf,
                        ft.Text("Select Preferred UPI App:", size=11, color="#94A3B8"),
                        app_chips_row,
                    ], spacing=8),
                    padding=pad(all_val=12), bgcolor="#1E293B", border=make_border("#334155"), border_radius=10,
                ),

                # Live Analytics & Signed URI Inspector
                ft.Container(
                    content=ft.Column([
                        ft.Text("🔍 Pre-Payment Intelligence & Signed URI Check", size=12, weight=ft.FontWeight.BOLD, color="#F8FAFC"),
                        preview_tag_txt,
                        preview_anom_txt,
                        ft.Container(content=uri_txt, padding=pad(all_val=8), bgcolor="#0F172A", border_radius=6, border=make_border("#334155")),
                    ], spacing=4),
                    padding=pad(all_val=12), bgcolor="#1E293B", border=make_border("#334155"), border_radius=10,
                ),

                # Dual Payment Action Buttons
                ft.Row([
                    safe_btn("🚀 Launch UPI (Save Pending)", on_launch_pending, bgcolor="#F59E0B", color="#0B0F19", expand=True),
                    safe_btn("⚡ Instant Pay & Verify", on_instant_pay, bgcolor="#10B981", color="#0B0F19", expand=True),
                ], spacing=8),
            ],
            spacing=10,
            padding=pad(all_val=14),
        )

    # ========================================================================
    # TAB 3: ANALYTICS (HEALTH GAUGE, CATEGORY BUDGET BARS & CSV EXPORT)
    # ========================================================================
    def fallback_dashboard(summary: dict) -> ft.Control:
        rows = [
            # 1. Financial Health & Mid-Month Pace Card
            ft.Container(
                content=ft.Column([
                    ft.Row([
                        ft.Column([
                            ft.Text("Financial Health Score", size=14, weight=ft.FontWeight.BOLD, color="#FFFFFF"),
                            ft.Text(f"Ideal Mid-Month Pace: Rs.{summary['ideal_spend']:,.0f}", size=11, color="#94A3B8"),
                        ], expand=True),
                        ft.Container(
                            content=ft.Text(f"{summary['health_score']} / 100 ({summary['health_status']})", size=13, weight=ft.FontWeight.BOLD, color="#0B0F19"),
                            bgcolor=summary["health_color"], padding=pad(l=10, r=10, t=6, b=6), border_radius=8,
                        ),
                    ]),
                    ft.Text(
                        f"Total Spend: Rs.{summary['spent_this_month']:,.0f} across {summary['transaction_count']} UPI payments ({summary['anomaly_count']} Z-Score spike detected).",
                        size=11, color="#E2E8F0",
                    ),
                ], spacing=6),
                padding=pad(all_val=14), bgcolor="#1E293B", border=make_border(summary["health_color"], 1.2), border_radius=10,
            ),

            # 2. Section Header + Export CSV Button
            ft.Row([
                ft.Text("Category Budget Utilization", size=14, weight=ft.FontWeight.BOLD, color="#F8FAFC"),
                safe_btn("📥 Export CSV", lambda e: notify(f"Saved {os.path.basename(export_transactions_csv())}"), bgcolor="#2563EB"),
            ], alignment=ft.MainAxisAlignment.SPACE_BETWEEN),
        ]

        # 3. Category Spend vs Limit Progress Cards
        for c in summary["category_breakdown"]:
            limit = max(1.0, c["limit"])
            pct = (c["spent"] / limit) * 100.0
            bar_col = "#EF4444" if pct >= 100 else ("#F59E0B" if pct >= 80 else "#38BDF8")
            rows.append(
                ft.Container(
                    content=ft.Column([
                        ft.Row([
                            ft.Text(c["name"], size=13, weight=ft.FontWeight.BOLD, color="#FFFFFF", expand=True),
                            ft.Text(f"Rs.{c['spent']:,.0f} / Rs.{c['limit']:,.0f} ({pct:.0f}%)", size=11, weight=ft.FontWeight.BOLD, color=bar_col),
                        ]),
                        ft.ProgressBar(value=min(1.0, pct / 100.0), color=bar_col, bgcolor="#0F172A", height=6),
                    ], spacing=5),
                    padding=pad(all_val=12), bgcolor="#1E293B", border_radius=8, border=make_border("#334155"),
                )
            )
        return ft.ListView(controls=rows, spacing=9, padding=pad(all_val=14))

    def _make_nav_bar(selected_idx: int) -> ft.NavigationBar:
        return ft.NavigationBar(
            selected_index=selected_idx,
            bgcolor="#0D1915",
            on_change=lambda e: switch_tab(e.control.selected_index),
            destinations=[
                ft.NavigationBarDestination(icon=ft.Icons.ACCOUNT_BALANCE_WALLET, label="Home"),
                ft.NavigationBarDestination(icon=ft.Icons.QR_CODE_SCANNER, label="Scan & Pay"),
                ft.NavigationBarDestination(icon=ft.Icons.PIE_CHART, label="Analytics"),
            ],
        )

    def _make_top_bar(show_back: bool) -> ft.Container:
        back_icon = ft.IconButton(
            icon=ft.Icons.ARROW_BACK,
            icon_color="#e1fbf0",
            icon_size=18,
            tooltip="Back",
            visible=show_back,
            on_click=lambda e: handle_android_back(e),
        )
        return ft.Container(
            content=ft.Row([
                ft.Row([back_icon, ft.Text("ExpTracker", size=18, weight=ft.FontWeight.BOLD, color="#e1fbf0")], spacing=2, vertical_alignment=ft.CrossAxisAlignment.CENTER),
                ft.IconButton(
                    icon=ft.Icons.TUNE,
                    icon_color="#7FA396",
                    icon_size=18,
                    tooltip="Dev Drawer",
                    on_click=open_dev_drawer,
                ),
            ], alignment=ft.MainAxisAlignment.SPACE_BETWEEN, vertical_alignment=ft.CrossAxisAlignment.CENTER),
            padding=pad(l=12, r=8, t=6, b=6),
            bgcolor="#010a07",
            border=border_bottom("#1E332B", 1.0),
        )

    def _ensure_view_entry(route: str) -> dict:
        if route in view_entries:
            return view_entries[route]
        tab_idx = nav_stack.tab_index(route)
        v_body = ft.Container(expand=True)
        v_nav = _make_nav_bar(tab_idx)
        v_top = _make_top_bar(show_back=(route != ROUTE_HOME))
        v_safe = ft.SafeArea(
            content=ft.Column([v_top, v_body, v_nav], expand=True, spacing=0),
            expand=True,
        )
        v = ft.View(
            route=route,
            bgcolor="#010a07",
            padding=0,
            controls=[v_safe],
        )
        entry = {"view": v, "body": v_body, "nav": v_nav}
        view_entries[route] = entry
        return entry

    def _mount_scanner_to(target_route: str) -> None:
        ctrl = scanner_state["ctrl"]
        if ctrl is None:
            return
        for r in (ROUTE_SCAN, ROUTE_VERIFY):
            if r != target_route and r in view_entries and view_entries[r]["body"].content is ctrl:
                view_entries[r]["body"].content = None
        target_entry = _ensure_view_entry(target_route)
        target_entry["body"].content = ctrl

    def _sync_page_views() -> None:
        desired_views = [_ensure_view_entry(r)["view"] for r in nav_stack.routes]
        common = 0
        while common < len(page.views) and common < len(desired_views) and page.views[common] is desired_views[common]:
            common += 1
        while len(page.views) > common:
            page.views.pop()
        for v in desired_views[common:]:
            page.views.append(v)
        cur_tab = nav_stack.tab_index()
        active_tab[0] = cur_tab
        nav.selected_index = cur_tab
        for r in nav_stack.routes:
            if r in view_entries:
                view_entries[r]["nav"].selected_index = cur_tab
        _attach_drawer_to_top_view()
        try:
            if page.route != nav_stack.current:
                page.route = nav_stack.current
        except Exception:
            pass

    def _render_route_content(route: str) -> None:
        dev_drawer_body.controls = build_dev_drawer_contents()
        if route == ROUTE_HOME:
            summary = get_dashboard_summary()
            live_home = _try_import("src.ui.home_view", "build_home_view")
            body_container.content = live_home(page, summary) if live_home else fallback_home(summary)
        elif route == ROUTE_SCAN:
            if scanner_state["ctrl"] is None:
                live_scan = _try_import("src.ui.scanner_view", "build_scanner_view")
                scanner_state["building"] = True
                scanner_state["pending_verify"] = None
                try:
                    ctrl = live_scan(page) if live_scan else fallback_scanner()
                finally:
                    scanner_state["building"] = False
                scanner_state["ctrl"] = ctrl
                if scanner_state["pending_verify"] is not None:
                    cb = scanner_state["pending_verify"]
                    scanner_state["pending_verify"] = None
                    scanner_state["back_to_scan"] = cb
                    nav_stack.enter_verify()
                    _mount_scanner_to(ROUTE_VERIFY)
                else:
                    _mount_scanner_to(ROUTE_SCAN)
            else:
                _mount_scanner_to(ROUTE_SCAN)
        elif route == ROUTE_VERIFY:
            if scanner_state["ctrl"] is None:
                _render_route_content(ROUTE_SCAN)
            else:
                _mount_scanner_to(ROUTE_VERIFY)
        elif route == ROUTE_ANALYTICS:
            summary = get_dashboard_summary()
            live_dash = _try_import("src.ui.dashboard_view", "build_dashboard_view")
            entry = _ensure_view_entry(ROUTE_ANALYTICS)
            entry["body"].content = live_dash(page, summary) if live_dash else fallback_dashboard(summary)

    def render_active_tab():
        _render_route_content(nav_stack.current)
        _sync_page_views()
        page.update()

    def switch_tab(idx: int, record_history: bool = True):
        target_idx = int(idx)
        prev_routes = list(nav_stack.routes)
        has_prefill = target_idx == 1 and bool(getattr(page, "_prefill_scanner_vpa", None))
        if has_prefill:
            scanner_state["ctrl"] = None
            scanner_state["back_to_scan"] = None
            nav_stack.exit_verify()
        new_route = nav_stack.navigate_tab(target_idx)
        if new_route == ROUTE_HOME:
            scanner_state["ctrl"] = None
            scanner_state["back_to_scan"] = None
            for r in (ROUTE_SCAN, ROUTE_VERIFY):
                if r in view_entries:
                    view_entries[r]["body"].content = None
        elif new_route == ROUTE_SCAN and ROUTE_VERIFY in prev_routes and ROUTE_VERIFY not in nav_stack.routes and not has_prefill:
            back_cb = scanner_state.get("back_to_scan")
            if callable(back_cb):
                try:
                    back_cb(notify_shell=False)
                except TypeError:
                    back_cb()
        _render_route_content(new_route)
        _sync_page_views()
        page.update()

    def _handle_scanner_step(step: str, on_back_to_scan=None, control=None):
        step_upper = str(step or "").upper()
        if step_upper == "VERIFY":
            if scanner_state["building"]:
                scanner_state["pending_verify"] = on_back_to_scan
                if control is not None:
                    scanner_state["ctrl"] = control
                return
            if control is not None:
                scanner_state["ctrl"] = control
            if callable(on_back_to_scan):
                scanner_state["back_to_scan"] = on_back_to_scan
            nav_stack.enter_verify()
            _mount_scanner_to(ROUTE_VERIFY)
            _sync_page_views()
            page.update()
        elif step_upper == "SCAN":
            if nav_stack.current == ROUTE_VERIFY:
                nav_stack.exit_verify()
                _mount_scanner_to(ROUTE_SCAN)
                _sync_page_views()
                page.update()

    def handle_android_back(e=None) -> bool:
        if e is None and getattr(dev_drawer, "open", False):
            dev_drawer.open = False
            page.update()
            return True

        popped, new_top = nav_stack.pop()
        if popped is None:
            return False

        if popped == ROUTE_VERIFY and new_top == ROUTE_SCAN:
            back_cb = scanner_state.get("back_to_scan")
            if callable(back_cb):
                try:
                    back_cb(notify_shell=False)
                except TypeError:
                    back_cb()
            _mount_scanner_to(ROUTE_SCAN)
        elif new_top == ROUTE_HOME:
            scanner_state["ctrl"] = None
            scanner_state["back_to_scan"] = None
            for r in (ROUTE_SCAN, ROUTE_VERIFY):
                if r in view_entries:
                    view_entries[r]["body"].content = None
            _render_route_content(ROUTE_HOME)
        elif new_top == ROUTE_VERIFY:
            _mount_scanner_to(ROUTE_VERIFY)
        elif new_top == ROUTE_SCAN:
            if scanner_state["ctrl"] is None:
                _render_route_content(ROUTE_SCAN)
            else:
                _mount_scanner_to(ROUTE_SCAN)
        elif new_top == ROUTE_ANALYTICS:
            _render_route_content(ROUTE_ANALYTICS)

        _sync_page_views()
        page.update()
        return True

    setattr(page, "_exptracker_go_back", handle_android_back)
    setattr(page, "_exptracker_on_scanner_step", _handle_scanner_step)

    nav = _make_nav_bar(0)
    top_bar = _make_top_bar(show_back=False)

    # Wire Android 13 Back-button / view-pop handler on real page.views stack
    try:
        page.on_view_pop = lambda e: handle_android_back(e)
    except Exception:
        pass

    # Wire Android/Desktop lifecycle resume verification popup if available
    register_resume = _try_import("src.ui.popups", "register_lifecycle_resume_listener")
    if register_resume:
        try:
            register_resume(page, on_resolved=lambda *args, **kwargs: render_active_tab())
        except Exception:
            pass

    root_safe_area = ft.SafeArea(
        content=ft.Column([
            top_bar,
            body_container,
            nav,
        ], expand=True, spacing=0),
        expand=True,
    )
    page.add(root_safe_area)
    if page.views:
        root_view = page.views[0]
        root_view.route = ROUTE_HOME
        root_view.bgcolor = "#010a07"
        root_view.padding = 0
        view_entries[ROUTE_HOME] = {"view": root_view, "body": body_container, "nav": nav}
    render_active_tab()

if __name__ == "__main__":
    if "--check-integration" in sys.argv:
        sys.exit(run_cli_integration_audit())
    runner = getattr(ft, "run", getattr(ft, "app", None))
    runner(launch_flet_app)