"""
src/ui/home_view.py
Saurabh Yadav (Frontend UI - M1 Cycle 1: Minimal Dark Fintech Home Screen)
Locked Moodboard Palette:
- BG #010a07 | Card #0D1915 | Border #1E332B | Text #e1fbf0
- Primary #7decba | Secondary #143d88 | Accent #3521de
1-Screen-1-Action: Monthly Budget Hero Card + Clean Recent Passbook + Single Bottom Scan & Pay CTA.
"""

import sqlite3
import flet as ft
from src.db.seed_mock_data import DB_FILE
from src.contracts import (
    _try_import,
    ensure_db_ready,
    get_dashboard_summary,
    get_unresolved_pending,
)

# ============================================================================
# 1. LOCKED M1 DARK FINTECH PALETTE & FLET 1.0+ HELPERS
# ============================================================================
BG = "#010a07"
CARD = "#0D1915"
BORDER = "#1E332B"
TEXT = "#e1fbf0"
MUTED = "#7FA396"
PRIMARY = "#7decba"
SECONDARY = "#143d88"
ACCENT = "#3521de"
WARN = "#F59E0B"
DANGER = "#EF4444"


def _pad(left: float = 0, top: float = 0, right: float = 0, bottom: float = 0) -> ft.Padding:
    """Returns Flet 1.0+ ft.Padding without deprecated ft.padding.only."""
    return ft.Padding(left=left, top=top, right=right, bottom=bottom)


def _border(color: str = BORDER, width: float = 1.0) -> ft.Border:
    """Returns Flet 1.0+ 4-sided ft.Border without deprecated ft.border.all."""
    side = ft.BorderSide(width=width, color=color)
    return ft.Border(left=side, top=side, right=side, bottom=side)


def _center_align():
    """Version-safe center alignment across Flet 0.80+ and 1.0+."""
    if hasattr(ft, "Alignment"):
        try:
            return ft.Alignment(0, 0)
        except Exception:
            pass
    return getattr(ft.alignment, "center", None)


def _notify(page: ft.Page, message: str, bgcolor: str = CARD) -> None:
    if page is None:
        return
    snack = ft.SnackBar(
        content=ft.Text(message, color=TEXT, size=12, weight=ft.FontWeight.W_600),
        bgcolor=bgcolor,
        open=True,
    )
    try:
        page.overlay.append(snack)
        page.update()
    except Exception:
        if hasattr(page, "open"):
            page.open(snack)


def _switch_main_tab(page: ft.Page, tab_index: int) -> None:
    """Switches bottom navigation tab inside main.py shell (SafeArea-aware)."""
    if page is None:
        return
    try:
        root = page.controls[0]
        root_col = getattr(root, "content", root)
        nav_bar = root_col.controls[2]
        nav_bar.selected_index = tab_index
        if callable(getattr(nav_bar, "on_change", None)):
            nav_bar.on_change(type("NavEvt", (), {"control": nav_bar})())
        else:
            page.update()
    except Exception:
        pass


def _save_monthly_budget(new_budget: float, db_path: str = DB_FILE) -> None:
    live_update = _try_import("src.db.database", "update_monthly_budget")
    if live_update:
        try:
            live_update(new_budget, db_path=db_path)
            return
        except Exception:
            pass
    ensure_db_ready(db_path)
    with sqlite3.connect(db_path) as conn:
        conn.execute("UPDATE user_profile SET monthly_budget = ?", (float(new_budget),))


def _primary_btn(label: str, on_click, icon=None, height: float = 48, expand: bool = True) -> ft.Container:
    row_items = []
    if icon is not None:
        row_items.append(ft.Icon(icon, size=18, color=BG))
    row_items.append(
        ft.Text(
            label,
            size=14,
            weight=ft.FontWeight.BOLD,
            color=BG,
            no_wrap=True,
        )
    )
    return ft.Container(
        content=ft.Row(
            row_items,
            spacing=8,
            alignment=ft.MainAxisAlignment.CENTER,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        ),
        bgcolor=PRIMARY,
        height=height,
        padding=_pad(16, 0, 16, 0),
        border_radius=12,
        on_click=on_click,
        expand=expand,
        alignment=_center_align(),
    )


def _outlined_btn(label: str, on_click, border_color: str = BORDER, text_color: str = TEXT, height: float = 40) -> ft.Container:
    return ft.Container(
        content=ft.Text(
            label,
            size=12,
            weight=ft.FontWeight.W_600,
            color=text_color,
            text_align=ft.TextAlign.CENTER,
            no_wrap=True,
        ),
        bgcolor=BG,
        border=_border(border_color, 1.0),
        height=height,
        padding=_pad(14, 0, 14, 0),
        border_radius=10,
        on_click=on_click,
        alignment=_center_align(),
    )


# ============================================================================
# 2. PRIMARY VIEW BUILDER: build_home_view(page, summary=None) -> ft.Control
# ============================================================================
def build_home_view(page: ft.Page, summary: dict = None) -> ft.Control:
    """
    M1 Cycle 1 Home Screen (Option A — Pure 1-Screen-1-Action):
    - Minimal greeting header + tappable pending badge (only when pending > 0)
    - Monthly Budget Hero Card bound strictly to get_dashboard_summary()
    - Clean Recent Passbook Feed (zero dev banners, zero fake numbers)
    - Pinned bottom Scan & Pay primary CTA (#7decba)
    """
    ensure_db_ready()
    root_holder = ft.Container(expand=True, bgcolor=BG, padding=_pad(14, 14, 14, 14))

    popup_fn = _try_import("src.ui.popups", "show_resume_verification_popup")
    listener_fn = _try_import("src.ui.popups", "register_lifecycle_resume_listener")

    def open_confirm_popup(target_pending: dict = None) -> None:
        if page is None or not callable(popup_fn):
            return
        rows = get_unresolved_pending()
        target = target_pending or (rows[0] if rows else None)
        if target is None:
            _notify(page, "No pending UPI payments to verify.", CARD)
            return
        popup_fn(
            page,
            pending_txn=target,
            on_resolved=lambda _: render_home_content(get_dashboard_summary()),
        )

    if page is not None and callable(listener_fn) and not getattr(page, "_exptracker_resume_hooked", False):
        listener_fn(page, on_resolved=lambda _: render_home_content(get_dashboard_summary()))

    def render_home_content(curr_summary: dict = None) -> None:
        data = curr_summary if isinstance(curr_summary, dict) else get_dashboard_summary()

        spent = float(data.get("spent_this_month", data.get("total_spent", 0.0)))
        budget = float(data.get("monthly_budget", 0.0))
        remaining = float(data.get("remaining_budget", max(0.0, budget - spent)))
        daily_safe = float(data.get("daily_safe_spend", 0.0))
        txn_count = int(data.get("transaction_count", 0))
        health_score = int(data.get("health_score", 0))
        health_status = str(data.get("health_status", "GREEN"))
        recent_txns = list(data.get("recent_transactions", []))
        pending_list = get_unresolved_pending()

        safe_budget = max(1.0, budget)
        ratio = min(1.0, max(0.0, spent / safe_budget))
        is_over = budget > 0 and spent > budget

        if is_over or health_status == "RED":
            bar_color = DANGER
            health_pill_bg = DANGER
            health_pill_fg = TEXT
        elif ratio >= 0.80 or health_status == "YELLOW":
            bar_color = WARN
            health_pill_bg = WARN
            health_pill_fg = BG
        else:
            bar_color = PRIMARY
            health_pill_bg = SECONDARY
            health_pill_fg = TEXT

        # --- Budget Edit Dialog (Clean M1 Palette) ---
        def open_budget_dialog(e):
            if page is None:
                return
            budget_tf = ft.TextField(
                label="Monthly Budget (INR)",
                value=f"{budget:.0f}" if budget > 0 else "",
                text_size=14,
                color=TEXT,
                bgcolor=BG,
                border_color=BORDER,
                focused_border_color=ACCENT,
                keyboard_type=getattr(ft.KeyboardType, "NUMBER", None),
            )

            def close_dlg(d):
                if hasattr(page, "close"):
                    page.close(d)
                else:
                    d.open = False
                    page.update()

            def on_save(ev):
                try:
                    val = float((budget_tf.value or "").strip())
                    if val <= 0:
                        raise ValueError
                except ValueError:
                    _notify(page, "Enter a valid budget greater than 0.", DANGER)
                    return
                _save_monthly_budget(val)
                close_dlg(dlg)
                render_home_content(get_dashboard_summary())
                _notify(page, f"Monthly budget updated to ₹{val:,.0f}", CARD)

            dlg = ft.AlertDialog(
                bgcolor=CARD,
                title=ft.Text("Monthly Budget", size=16, weight=ft.FontWeight.BOLD, color=TEXT),
                content=ft.Container(
                    width=320,
                    content=ft.Column(
                        [
                            ft.Text(
                                "Set your monthly spending cap to track remaining balance and daily safe pace.",
                                size=12,
                                color=MUTED,
                            ),
                            budget_tf,
                        ],
                        spacing=10,
                        tight=True,
                    ),
                ),
                actions=[
                    _outlined_btn("Cancel", lambda ev: close_dlg(dlg)),
                    _primary_btn("Save", on_save, height=40, expand=False),
                ],
            )
            if hasattr(page, "open"):
                page.open(dlg)
            else:
                page.overlay.append(dlg)
                dlg.open = True
                page.update()

        # --- 1. Minimal Header (Greeting + Pending Indicator Dot/Pill) ---
        header_right = []
        if pending_list:
            header_right.append(
                ft.Container(
                    content=ft.Row(
                        [
                            ft.Container(width=7, height=7, bgcolor=WARN, border_radius=4),
                            ft.Text(
                                f"{len(pending_list)} Pending",
                                size=11,
                                weight=ft.FontWeight.W_600,
                                color=WARN,
                                no_wrap=True,
                            ),
                        ],
                        spacing=6,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    ),
                    padding=_pad(10, 5, 10, 5),
                    bgcolor=CARD,
                    border=_border(WARN, 1.0),
                    border_radius=14,
                    on_click=lambda e: open_confirm_popup(pending_list[0]),
                )
            )
        header_right.append(
            ft.IconButton(
                icon=ft.Icons.EDIT_OUTLINED,
                icon_color=MUTED,
                icon_size=18,
                tooltip="Edit Monthly Budget",
                on_click=open_budget_dialog,
            )
        )

        header_row = ft.Row(
            [
                ft.Column(
                    [
                        ft.Text("Overview", size=18, weight=ft.FontWeight.BOLD, color=TEXT),
                        ft.Text("UPI Expense Tracker", size=11, color=MUTED),
                    ],
                    spacing=1,
                    expand=True,
                ),
                ft.Row(header_right, spacing=4, vertical_alignment=ft.CrossAxisAlignment.CENTER),
            ],
            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        )

        # --- 2. Monthly Budget Hero Card ---
        hero_card = ft.Container(
            padding=_pad(16, 16, 16, 16),
            bgcolor=CARD,
            border=_border(DANGER if is_over else BORDER, 1.0),
            border_radius=14,
            content=ft.Column(
                [
                    ft.Row(
                        [
                            ft.Text("MONTHLY SPENT", size=10, weight=ft.FontWeight.W_600, color=MUTED, expand=True),
                            ft.Container(
                                content=ft.Text(
                                    f"Health {health_score}/100",
                                    size=10,
                                    weight=ft.FontWeight.BOLD,
                                    color=health_pill_fg,
                                    no_wrap=True,
                                ),
                                bgcolor=health_pill_bg,
                                padding=_pad(8, 3, 8, 3),
                                border_radius=8,
                            ),
                        ],
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    ),
                    ft.Row(
                        [
                            ft.Text(
                                f"₹{spent:,.2f}",
                                size=28,
                                weight=ft.FontWeight.BOLD,
                                color=TEXT,
                                no_wrap=True,
                            ),
                            ft.Text(
                                f"/ ₹{budget:,.0f}",
                                size=13,
                                color=MUTED,
                                no_wrap=True,
                            ),
                        ],
                        spacing=6,
                        vertical_alignment=ft.CrossAxisAlignment.END,
                    ),
                    ft.ProgressBar(
                        value=ratio,
                        color=bar_color,
                        bgcolor=BG,
                        height=6,
                        border_radius=4,
                    ),
                    ft.Row(
                        [
                            ft.Text(
                                f"Left: ₹{remaining:,.0f}",
                                size=11,
                                weight=ft.FontWeight.W_600,
                                color=DANGER if is_over else PRIMARY,
                                no_wrap=True,
                            ),
                            ft.Text(
                                f"Safe Pace: ₹{daily_safe:,.0f}/day",
                                size=11,
                                color=MUTED,
                                no_wrap=True,
                            ),
                        ],
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    ),
                ],
                spacing=10,
            ),
        )

        # --- 3. Clean Recent Activity Feed ---
        feed_controls = [
            header_row,
            hero_card,
            ft.Row(
                [
                    ft.Text("Recent Activity", size=14, weight=ft.FontWeight.BOLD, color=TEXT),
                    ft.Text(f"{len(recent_txns)} of {txn_count}", size=11, color=MUTED),
                ],
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
            ),
        ]

        if not recent_txns:
            feed_controls.append(
                ft.Container(
                    padding=_pad(16, 20, 16, 20),
                    bgcolor=CARD,
                    border=_border(BORDER, 1.0),
                    border_radius=12,
                    alignment=_center_align(),
                    content=ft.Text(
                        "No transactions yet. Tap Scan & Pay to log your first UPI payment.",
                        size=12,
                        color=MUTED,
                        text_align=ft.TextAlign.CENTER,
                    ),
                )
            )
        else:
            overflow_ellipsis = getattr(ft.TextOverflow, "ELLIPSIS", None)
            for txn in recent_txns[:6]:
                t_name = str(txn.get("name") or txn.get("payee_name") or "Merchant")
                t_amt = float(txn.get("amount", 0.0))
                t_cat = str(txn.get("category") or "Uncategorized")
                t_date = str(txn.get("date") or txn.get("timestamp") or "")[:10]
                is_anom = bool(txn.get("anomaly", txn.get("is_anomaly", False)))

                feed_controls.append(
                    ft.Container(
                        padding=_pad(12, 10, 12, 10),
                        bgcolor=CARD,
                        border=_border(DANGER if is_anom else BORDER, 1.0),
                        border_radius=12,
                        content=ft.Row(
                            [
                                ft.Container(
                                    width=36,
                                    height=36,
                                    bgcolor=BG,
                                    border=_border(BORDER, 1.0),
                                    border_radius=18,
                                    alignment=_center_align(),
                                    content=ft.Text(
                                        t_name[:1].upper() if t_name else "U",
                                        size=13,
                                        weight=ft.FontWeight.BOLD,
                                        color=PRIMARY,
                                    ),
                                ),
                                ft.Column(
                                    [
                                        ft.Text(
                                            t_name,
                                            size=13,
                                            weight=ft.FontWeight.W_600,
                                            color=TEXT,
                                            max_lines=1,
                                            overflow=overflow_ellipsis,
                                        ),
                                        ft.Text(
                                            f"{t_cat}  •  {t_date}",
                                            size=10,
                                            color=MUTED,
                                            max_lines=1,
                                            overflow=overflow_ellipsis,
                                        ),
                                    ],
                                    spacing=2,
                                    expand=True,
                                ),
                                ft.Column(
                                    [
                                        ft.Text(
                                            f"-₹{t_amt:,.0f}",
                                            size=13,
                                            weight=ft.FontWeight.BOLD,
                                            color=DANGER if is_anom else TEXT,
                                            no_wrap=True,
                                        ),
                                        ft.Text(
                                            "Spike" if is_anom else "UPI",
                                            size=9,
                                            color=DANGER if is_anom else MUTED,
                                            no_wrap=True,
                                        ),
                                    ],
                                    spacing=1,
                                    horizontal_alignment=ft.CrossAxisAlignment.END,
                                ),
                            ],
                            spacing=10,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        ),
                    )
                )

        # --- 4. Pinned Bottom Single Primary CTA (1-Screen-1-Action) ---
        bottom_cta = ft.Container(
            padding=_pad(0, 10, 0, 0),
            content=ft.Row(
                [
                    _primary_btn(
                        "Scan & Pay",
                        lambda e: _switch_main_tab(page, 1),
                        icon=ft.Icons.QR_CODE_SCANNER,
                        height=50,
                        expand=True,
                    )
                ]
            ),
        )

        root_holder.content = ft.Column(
            [
                ft.ListView(controls=feed_controls, spacing=10, expand=True),
                bottom_cta,
            ],
            spacing=0,
            expand=True,
        )
        if page is not None:
            page.update()

    render_home_content(summary)
    return root_holder


# ============================================================================
# 3. MANDATORY VALUE-VALIDATING SELF-TEST FOOTER
# ============================================================================
if __name__ == "__main__":
    ensure_db_ready()
    live_summary = get_dashboard_summary()

    assert live_summary.get("spent_this_month", 0.0) > 0.0, "spent_this_month must be > 0 from SQLite!"
    assert live_summary.get("monthly_budget", 0.0) > 1.0, "monthly_budget must be > 1.0!"
    assert len(live_summary.get("recent_transactions", [])) > 0, "recent_transactions must not be empty!"

    view_ctrl = build_home_view(None, live_summary)
    assert isinstance(view_ctrl, ft.Control), "build_home_view must return an ft.Control!"

    print(
        f"[PASS] M1 Home View Verified! "
        f"Spent=Rs.{live_summary['spent_this_month']:,.2f} / Budget=Rs.{live_summary['monthly_budget']:,.0f} "
        f"| Health={live_summary['health_score']}/100 | Recent={len(live_summary['recent_transactions'])} txns"
    )