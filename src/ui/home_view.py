"""
src/ui/home_view.py
Saurabh Yadav (Frontend UI - M1 Cycle 2: Compact JioFinance-Style Home Screen)
Locked Moodboard Palette:
- BG #010a07 | Card #0D1915 | Border #1E332B | Text #e1fbf0
- Primary #7decba | Secondary #143d88 | Accent #3521de
Option A: 2-Card Switchable Mini-Dashboard + 4-Icon Quick Actions + Compact 4-Item Recent Activity.
"""

import os
import sqlite3
from datetime import datetime
import flet as ft
from src.db.seed_mock_data import DB_FILE
from src.contracts import (
    _try_import,
    ensure_db_ready,
    export_transactions_csv,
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

CATEGORY_OPTIONS = [
    (1, "Food & Dining"),
    (2, "Travel"),
    (3, "Groceries"),
    (4, "Fuel"),
    (5, "Utilities"),
    (6, "Uncategorized"),
]


def _pad(left: float = 0, top: float = 0, right: float = 0, bottom: float = 0) -> ft.Padding:
    return ft.Padding(left=left, top=top, right=right, bottom=bottom)


def _border(color: str = BORDER, width: float = 1.0) -> ft.Border:
    side = ft.BorderSide(width=width, color=color)
    return ft.Border(left=side, top=side, right=side, bottom=side)


def _center_align():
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


def _open_dlg(page: ft.Page, dlg: ft.AlertDialog) -> None:
    if page is None:
        return
    if hasattr(page, "open"):
        try:
            page.open(dlg)
            return
        except Exception:
            pass
    if dlg not in page.overlay:
        page.overlay.append(dlg)
    dlg.open = True
    page.update()


def _close_dlg(page: ft.Page, dlg: ft.AlertDialog) -> None:
    if page is None:
        return
    if hasattr(page, "close"):
        try:
            page.close(dlg)
            return
        except Exception:
            pass
    dlg.open = False
    page.update()


def _switch_main_tab(page: ft.Page, tab_index: int) -> None:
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


def _insert_manual_expense(amount: float, payee_name: str, category_id: int, notes: str = "", db_path: str = DB_FILE) -> None:
    ensure_db_ready(db_path)
    txn_id = f"CASH_{int(datetime.now().timestamp() * 1000)}"
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "INSERT OR REPLACE INTO transactions VALUES (?, ?, ?, ?, ?, ?, 0, ?)",
            (txn_id, float(amount), "cash@manual", payee_name.strip() or "Cash Expense", ts, int(category_id), notes.strip() or "Manual Cash Entry"),
        )


def _get_saved_payees(db_path: str = DB_FILE, limit: int = 12) -> list:
    ensure_db_ready(db_path)
    with sqlite3.connect(db_path) as conn:
        rows = conn.execute(
            """
            SELECT t.payee_vpa, MAX(t.payee_name), COALESCE(c.name, 'Uncategorized'), COUNT(*) as cnt
            FROM transactions t
            LEFT JOIN merchant_tags m ON LOWER(t.payee_vpa) = LOWER(m.vpa_pattern)
            LEFT JOIN categories c ON COALESCE(m.category_id, t.category_id) = c.category_id
            WHERE t.payee_vpa != 'cash@manual'
            GROUP BY LOWER(t.payee_vpa)
            ORDER BY MAX(t.timestamp) DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
    return [{"vpa": r[0], "name": r[1] or r[0], "category": r[2], "count": r[3]} for r in rows]


def _primary_btn(label: str, on_click, icon=None, height: float = 44, expand: bool = True) -> ft.Container:
    row_items = []
    if icon is not None:
        row_items.append(ft.Icon(icon, size=17, color=BG))
    row_items.append(ft.Text(label, size=13, weight=ft.FontWeight.BOLD, color=BG, no_wrap=True))
    return ft.Container(
        content=ft.Row(row_items, spacing=6, alignment=ft.MainAxisAlignment.CENTER, vertical_alignment=ft.CrossAxisAlignment.CENTER),
        bgcolor=PRIMARY,
        height=height,
        padding=_pad(14, 0, 14, 0),
        border_radius=12,
        on_click=on_click,
        expand=expand,
        alignment=_center_align(),
    )


def _outlined_btn(label: str, on_click, border_color: str = BORDER, text_color: str = TEXT, height: float = 40) -> ft.Container:
    return ft.Container(
        content=ft.Text(label, size=12, weight=ft.FontWeight.W_600, color=text_color, text_align=ft.TextAlign.CENTER, no_wrap=True),
        bgcolor=BG,
        border=_border(border_color, 1.0),
        height=height,
        padding=_pad(14, 0, 14, 0),
        border_radius=10,
        on_click=on_click,
        alignment=_center_align(),
    )


def _quick_action_btn(icon, label: str, on_click) -> ft.Container:
    return ft.Container(
        expand=True,
        on_click=on_click,
        content=ft.Column(
            [
                ft.Container(
                    width=46,
                    height=46,
                    bgcolor=CARD,
                    border=_border(BORDER, 1.0),
                    border_radius=23,
                    alignment=_center_align(),
                    content=ft.Icon(icon, size=20, color=PRIMARY),
                ),
                ft.Text(label, size=10, weight=ft.FontWeight.W_600, color=TEXT, text_align=ft.TextAlign.CENTER, no_wrap=True),
            ],
            spacing=5,
            horizontal_alignment=ft.CrossAxisAlignment.CENTER,
        ),
    )


# ============================================================================
# 2. PRIMARY VIEW BUILDER: build_home_view(page, summary=None) -> ft.Control
# ============================================================================
def build_home_view(page: ft.Page, summary: dict = None) -> ft.Control:
    ensure_db_ready()
    root_holder = ft.Container(expand=True, bgcolor=BG, padding=_pad(14, 12, 14, 8))
    view_state = {"hero_idx": 0, "show_all_recent": False}

    popup_fn = _try_import("src.ui.popups", "show_resume_verification_popup")
    listener_fn = _try_import("src.ui.popups", "register_lifecycle_resume_listener")
    tag_dlg_fn = _try_import("src.ui.popups", "show_first_time_tag_dialog")

    def open_confirm_popup(target_pending: dict = None) -> None:
        if page is None or not callable(popup_fn):
            return
        rows = get_unresolved_pending()
        target = target_pending or (rows[0] if rows else None)
        if target is None:
            _notify(page, "No pending UPI payments to verify.", CARD)
            return
        popup_fn(page, pending_txn=target, on_resolved=lambda _: render_home_content(get_dashboard_summary()))

    if page is not None and callable(listener_fn) and not getattr(page, "_exptracker_resume_hooked", False):
        listener_fn(page, on_resolved=lambda _: render_home_content(get_dashboard_summary()))

    def render_home_content(curr_summary: dict = None) -> None:
        data = curr_summary if isinstance(curr_summary, dict) else get_dashboard_summary()

        spent = float(data.get("spent_this_month", data.get("total_spent", 0.0)))
        budget = float(data.get("monthly_budget", 0.0))
        remaining = float(data.get("remaining_budget", max(0.0, budget - spent)))
        daily_safe = float(data.get("daily_safe_spend", 0.0))
        txn_count = int(data.get("transaction_count", 0))
        anomaly_count = int(data.get("anomaly_count", 0))
        health_score = int(data.get("health_score", 0))
        health_status = str(data.get("health_status", "GREEN")).upper()
        cat_breakdown = list(data.get("category_breakdown", []))
        recent_txns = list(data.get("recent_transactions", []))
        pending_list = get_unresolved_pending()

        safe_budget = max(1.0, budget)
        ratio = min(1.0, max(0.0, spent / safe_budget))
        is_over = budget > 0 and spent > budget

        # Align health pill strictly to health_status / score thresholds
        if health_status == "RED" or health_score <= 44:
            health_pill_bg, health_pill_fg = DANGER, TEXT
        elif health_status == "YELLOW" or health_score < 75:
            health_pill_bg, health_pill_fg = WARN, BG
        else:
            health_pill_bg, health_pill_fg = SECONDARY, TEXT

        bar_color = DANGER if is_over else (WARN if ratio >= 0.80 else PRIMARY)

        # --- Dialogs ---
        def open_budget_dialog(e=None):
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

            def on_save(ev):
                try:
                    val = float((budget_tf.value or "").strip())
                    if val <= 0:
                        raise ValueError
                except ValueError:
                    _notify(page, "Enter a valid budget greater than 0.", DANGER)
                    return
                _save_monthly_budget(val)
                _close_dlg(page, dlg)
                render_home_content(get_dashboard_summary())
                _notify(page, f"Monthly budget updated to ₹{val:,.0f}", CARD)

            dlg = ft.AlertDialog(
                bgcolor=CARD,
                title=ft.Text("Monthly Budget", size=16, weight=ft.FontWeight.BOLD, color=TEXT),
                content=ft.Container(
                    width=320,
                    content=ft.Column(
                        [
                            ft.Text("Set your monthly spending cap to track remaining balance and daily safe pace.", size=12, color=MUTED),
                            budget_tf,
                        ],
                        spacing=10,
                        tight=True,
                    ),
                ),
                actions=[
                    _outlined_btn("Cancel", lambda ev: _close_dlg(page, dlg)),
                    _primary_btn("Save", on_save, height=40, expand=False),
                ],
            )
            _open_dlg(page, dlg)

        def open_manual_expense_dialog(e=None):
            if page is None:
                return
            name_tf = ft.TextField(label="Merchant / Description", hint_text="e.g. Auto Rickshaw / Tea", text_size=13, color=TEXT, bgcolor=BG, border_color=BORDER, focused_border_color=ACCENT)
            amt_tf = ft.TextField(label="Amount (INR)", hint_text="e.g. 50", text_size=13, color=TEXT, bgcolor=BG, border_color=BORDER, focused_border_color=ACCENT, keyboard_type=getattr(ft.KeyboardType, "NUMBER", None))
            cat_dd = ft.Dropdown(
                label="Category",
                value="1",
                bgcolor=BG,
                border_color=BORDER,
                focused_border_color=ACCENT,
                color=TEXT,
                options=[ft.dropdown.Option(str(cid), cname) for cid, cname in CATEGORY_OPTIONS],
            )

            def on_log(ev):
                try:
                    val = float((amt_tf.value or "").strip())
                    if val <= 0:
                        raise ValueError
                except ValueError:
                    _notify(page, "Enter a valid amount > ₹0.", DANGER)
                    return
                _insert_manual_expense(val, name_tf.value or "Cash Expense", int(cat_dd.value or 6))
                _close_dlg(page, dlg)
                render_home_content(get_dashboard_summary())
                _notify(page, f"Logged ₹{val:,.0f} cash expense.", CARD)

            dlg = ft.AlertDialog(
                bgcolor=CARD,
                title=ft.Text("Log Cash / Manual Expense", size=15, weight=ft.FontWeight.BOLD, color=TEXT),
                content=ft.Container(width=320, content=ft.Column([name_tf, amt_tf, cat_dd], spacing=10, tight=True)),
                actions=[
                    _outlined_btn("Cancel", lambda ev: _close_dlg(page, dlg)),
                    _primary_btn("Save", on_log, height=40, expand=False),
                ],
            )
            _open_dlg(page, dlg)

        def open_saved_payees_dialog(e=None):
            if page is None:
                return
            payees = _get_saved_payees()
            rows = []
            for p in payees[:8]:
                def _pay_again(ev, item=p):
                    setattr(page, "_prefill_scanner_vpa", item["vpa"])
                    setattr(page, "_prefill_scanner_name", item["name"])
                    _close_dlg(page, dlg)
                    _switch_main_tab(page, 1)

                rows.append(
                    ft.Container(
                        padding=_pad(10, 8, 10, 8),
                        bgcolor=BG,
                        border=_border(BORDER, 1.0),
                        border_radius=10,
                        on_click=_pay_again,
                        content=ft.Row(
                            [
                                ft.Container(
                                    width=32,
                                    height=32,
                                    bgcolor=SECONDARY,
                                    border_radius=16,
                                    alignment=_center_align(),
                                    content=ft.Text(p["name"][:1].upper(), size=12, weight=ft.FontWeight.BOLD, color=TEXT),
                                ),
                                ft.Column(
                                    [
                                        ft.Text(p["name"], size=12, weight=ft.FontWeight.W_600, color=TEXT, max_lines=1),
                                        ft.Text(f"{p['vpa']} • {p['category']}", size=10, color=MUTED, max_lines=1),
                                    ],
                                    spacing=1,
                                    expand=True,
                                ),
                                ft.Icon(ft.Icons.ARROW_FORWARD_IOS, size=12, color=PRIMARY),
                            ],
                            spacing=8,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        ),
                    )
                )
            if not rows:
                rows.append(ft.Text("No saved UPI payees yet.", size=12, color=MUTED))
            dlg = ft.AlertDialog(
                bgcolor=CARD,
                title=ft.Text("Saved Payees (1-Tap Pay)", size=15, weight=ft.FontWeight.BOLD, color=TEXT),
                content=ft.Container(width=330, height=300, content=ft.ListView(controls=rows, spacing=6)),
                actions=[_outlined_btn("Close", lambda ev: _close_dlg(page, dlg))],
            )
            _open_dlg(page, dlg)

        def on_export_csv(e=None):
            try:
                out_path = export_transactions_csv()
                _notify(page, f"Exported {os.path.basename(out_path)}", CARD)
            except Exception as exc:
                _notify(page, f"Export failed: {exc}", DANGER)

        # --- 1. Minimal Header ---
        header_right = []
        if pending_list:
            header_right.append(
                ft.Container(
                    content=ft.Row(
                        [
                            ft.Container(width=7, height=7, bgcolor=WARN, border_radius=4),
                            ft.Text(f"{len(pending_list)} Pending", size=11, weight=ft.FontWeight.W_600, color=WARN, no_wrap=True),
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

        # --- 2. 2-Card Switchable Mini-Dashboard (Option A) ---
        top_cat = cat_breakdown[0] if cat_breakdown else {"name": "None", "spent": 0.0, "limit": 1.0}

        def set_hero_card(idx: int):
            view_state["hero_idx"] = idx
            render_home_content(data)

        if view_state["hero_idx"] == 0:
            active_hero = ft.Container(
                padding=_pad(16, 14, 16, 14),
                bgcolor=CARD,
                border=_border(DANGER if is_over else BORDER, 1.0),
                border_radius=14,
                on_click=lambda e: set_hero_card(1),
                content=ft.Column(
                    [
                        ft.Row(
                            [
                                ft.Text("MONTHLY SPENT", size=10, weight=ft.FontWeight.W_600, color=MUTED, expand=True),
                                ft.Container(
                                    content=ft.Text(f"Health {health_score}/100", size=10, weight=ft.FontWeight.BOLD, color=health_pill_fg, no_wrap=True),
                                    bgcolor=health_pill_bg,
                                    padding=_pad(8, 3, 8, 3),
                                    border_radius=8,
                                ),
                            ],
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        ),
                        ft.Row(
                            [
                                ft.Text(f"₹{spent:,.2f}", size=26, weight=ft.FontWeight.BOLD, color=TEXT, no_wrap=True),
                                ft.Text(f"/ ₹{budget:,.0f}", size=13, color=MUTED, no_wrap=True),
                            ],
                            spacing=6,
                            vertical_alignment=ft.CrossAxisAlignment.END,
                        ),
                        ft.ProgressBar(value=ratio, color=bar_color, bgcolor=BG, height=6, border_radius=4),
                        ft.Row(
                            [
                                ft.Text(f"Left: ₹{remaining:,.0f}", size=11, weight=ft.FontWeight.W_600, color=DANGER if is_over else PRIMARY, no_wrap=True),
                                ft.Text(f"Safe Pace: ₹{daily_safe:,.0f}/day", size=11, color=MUTED, no_wrap=True),
                            ],
                            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        ),
                    ],
                    spacing=8,
                ),
            )
        else:
            active_hero = ft.Container(
                padding=_pad(16, 14, 16, 14),
                bgcolor=CARD,
                border=_border(BORDER, 1.0),
                border_radius=14,
                on_click=lambda e: set_hero_card(0),
                content=ft.Column(
                    [
                        ft.Row(
                            [
                                ft.Text("INSIGHTS & HEALTH", size=10, weight=ft.FontWeight.W_600, color=MUTED, expand=True),
                                ft.Container(
                                    content=ft.Text(f"{health_status}", size=10, weight=ft.FontWeight.BOLD, color=health_pill_fg, no_wrap=True),
                                    bgcolor=health_pill_bg,
                                    padding=_pad(8, 3, 8, 3),
                                    border_radius=8,
                                ),
                            ],
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        ),
                        ft.Row(
                            [
                                ft.Column(
                                    [
                                        ft.Text("Top Category", size=10, color=MUTED),
                                        ft.Text(str(top_cat.get("name", "None")), size=16, weight=ft.FontWeight.BOLD, color=TEXT),
                                        ft.Text(f"₹{float(top_cat.get('spent', 0.0)):,.0f} spent", size=11, color=PRIMARY),
                                    ],
                                    spacing=2,
                                    expand=True,
                                ),
                                ft.Column(
                                    [
                                        ft.Text("Score", size=10, color=MUTED),
                                        ft.Text(f"{health_score}/100", size=20, weight=ft.FontWeight.BOLD, color=TEXT),
                                        ft.Text(f"{anomaly_count} Spike(s)", size=11, color=DANGER if anomaly_count else MUTED),
                                    ],
                                    spacing=2,
                                    horizontal_alignment=ft.CrossAxisAlignment.END,
                                ),
                            ],
                            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        ),
                        ft.Text("Tap card to switch back to Budget Pace", size=10, color=MUTED),
                    ],
                    spacing=8,
                ),
            )

        dot_indicators = ft.Row(
            [
                ft.Container(
                    width=18 if view_state["hero_idx"] == 0 else 7,
                    height=6,
                    bgcolor=PRIMARY if view_state["hero_idx"] == 0 else BORDER,
                    border_radius=3,
                    on_click=lambda e: set_hero_card(0),
                ),
                ft.Container(
                    width=18 if view_state["hero_idx"] == 1 else 7,
                    height=6,
                    bgcolor=PRIMARY if view_state["hero_idx"] == 1 else BORDER,
                    border_radius=3,
                    on_click=lambda e: set_hero_card(1),
                ),
            ],
            spacing=6,
            alignment=ft.MainAxisAlignment.CENTER,
        )

        # --- 3. 4-Icon Circular Quick Actions Row ---
        quick_actions_row = ft.Row(
            [
                _quick_action_btn(ft.Icons.PEOPLE_OUTLINE, "Payees", open_saved_payees_dialog),
                _quick_action_btn(ft.Icons.ADD_CIRCLE_OUTLINE, "Add Cash", open_manual_expense_dialog),
                _quick_action_btn(ft.Icons.ACCOUNT_BALANCE_WALLET_OUTLINED, "Budget", open_budget_dialog),
                _quick_action_btn(ft.Icons.DOWNLOAD_OUTLINED, "Export", on_export_csv),
            ],
            spacing=6,
        )

        # --- 4. Compact Recent Activity (4 items default + Show More) ---
        display_limit = 10 if view_state["show_all_recent"] else 4
        visible_txns = recent_txns[:display_limit]

        def toggle_recent(e):
            view_state["show_all_recent"] = not view_state["show_all_recent"]
            render_home_content(data)

        feed_controls = [
            header_row,
            active_hero,
            dot_indicators,
            quick_actions_row,
            ft.Row(
                [
                    ft.Text("Recent Activity", size=14, weight=ft.FontWeight.BOLD, color=TEXT),
                    ft.Container(
                        content=ft.Text(
                            "Show Less" if view_state["show_all_recent"] else f"Show More ({txn_count})",
                            size=11,
                            weight=ft.FontWeight.W_600,
                            color=PRIMARY,
                        ),
                        on_click=toggle_recent,
                    ),
                ],
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
            ),
        ]

        if not visible_txns:
            feed_controls.append(
                ft.Container(
                    padding=_pad(16, 18, 16, 18),
                    bgcolor=CARD,
                    border=_border(BORDER, 1.0),
                    border_radius=12,
                    alignment=_center_align(),
                    content=ft.Text("No transactions yet. Use Scan & Pay tab below to log a UPI payment.", size=12, color=MUTED, text_align=ft.TextAlign.CENTER),
                )
            )
        else:
            overflow_ellipsis = getattr(ft.TextOverflow, "ELLIPSIS", None)
            for txn in visible_txns:
                t_name = str(txn.get("name") or txn.get("payee_name") or "Merchant")
                t_vpa = str(txn.get("vpa") or txn.get("payee_vpa") or "")
                t_amt = float(txn.get("amount", 0.0))
                t_cat = str(txn.get("category") or "Uncategorized")
                t_date = str(txn.get("date") or txn.get("timestamp") or "")[:10]
                is_anom = bool(txn.get("anomaly", txn.get("is_anomaly", False)))

                def _on_txn_tap(e, vpa_val=t_vpa, name_val=t_name, cat_val=t_cat):
                    if cat_val == "Uncategorized" and callable(tag_dlg_fn) and vpa_val:
                        tag_dlg_fn(page, vpa_val, name_val, on_saved=lambda _: render_home_content(get_dashboard_summary()))

                feed_controls.append(
                    ft.Container(
                        padding=_pad(12, 9, 12, 9),
                        bgcolor=CARD,
                        border=_border(DANGER if is_anom else BORDER, 1.0),
                        border_radius=12,
                        on_click=_on_txn_tap,
                        content=ft.Row(
                            [
                                ft.Container(
                                    width=34,
                                    height=34,
                                    bgcolor=BG,
                                    border=_border(BORDER, 1.0),
                                    border_radius=17,
                                    alignment=_center_align(),
                                    content=ft.Text(t_name[:1].upper() if t_name else "U", size=12, weight=ft.FontWeight.BOLD, color=PRIMARY),
                                ),
                                ft.Column(
                                    [
                                        ft.Text(t_name, size=13, weight=ft.FontWeight.W_600, color=TEXT, max_lines=1, overflow=overflow_ellipsis),
                                        ft.Text(
                                            f"{t_cat}  •  {t_date}" + (" (Tap to tag)" if t_cat == "Uncategorized" else ""),
                                            size=10,
                                            color=WARN if t_cat == "Uncategorized" else MUTED,
                                            max_lines=1,
                                            overflow=overflow_ellipsis,
                                        ),
                                    ],
                                    spacing=2,
                                    expand=True,
                                ),
                                ft.Column(
                                    [
                                        ft.Text(f"-₹{t_amt:,.0f}", size=13, weight=ft.FontWeight.BOLD, color=DANGER if is_anom else TEXT, no_wrap=True),
                                        ft.Text("Spike" if is_anom else "UPI", size=9, color=DANGER if is_anom else MUTED, no_wrap=True),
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

        root_holder.content = ft.ListView(controls=feed_controls, spacing=10, expand=True)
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
        f"[PASS] M1-C2 Home View Verified! "
        f"Spent=Rs.{live_summary['spent_this_month']:,.2f} / Budget=Rs.{live_summary['monthly_budget']:,.0f} "
        f"| Health={live_summary['health_score']}/100 | Recent={len(live_summary['recent_transactions'])} txns"
    )
