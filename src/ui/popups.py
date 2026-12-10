"""
src/ui/popups.py
Saurabh Yadav (Frontend UI - M1 Cycle 1: Return / 1-Tap Confirm Popup)
Locked Moodboard Palette:
- BG #010a07 | Card #0D1915 | Border #1E332B | Text #e1fbf0
- Primary #7decba | Secondary #143d88 | Accent #3521de
Listens to AppLifecycleState RESUME, fetches live pending_transactions via src/contracts.py,
confirms/cancels strictly via resolve_pending_txn(internal_id), and triggers instant UI auto-refresh.
"""

import sys
import flet as ft
from src.contracts import (
    categorize_transaction,
    create_pending_txn,
    detect_spending_anomaly,
    ensure_db_ready,
    get_unresolved_pending,
    resolve_pending_txn,
    save_merchant_tag,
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
    if hasattr(ft, "Alignment"):
        try:
            return ft.Alignment(0, 0)
        except Exception:
            pass
    return getattr(ft.alignment, "center", None)


def _primary_btn(label: str, on_click, height: float = 46, expand: bool = True) -> ft.Container:
    return ft.Container(
        content=ft.Text(
            label,
            size=13,
            weight=ft.FontWeight.BOLD,
            color=BG,
            text_align=ft.TextAlign.CENTER,
            no_wrap=True,
        ),
        bgcolor=PRIMARY,
        height=height,
        padding=_pad(14, 0, 14, 0),
        border_radius=12,
        on_click=on_click,
        expand=expand,
        alignment=_center_align(),
    )


def _outlined_btn(
    label: str,
    on_click,
    border_color: str = BORDER,
    text_color: str = MUTED,
    height: float = 42,
    expand: bool = True,
) -> ft.Container:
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
        padding=_pad(12, 0, 12, 0),
        border_radius=10,
        on_click=on_click,
        expand=expand,
        alignment=_center_align(),
    )


def _open_dialog(page: ft.Page, dlg: ft.AlertDialog) -> None:
    if page is None:
        return
    if hasattr(page, "open"):
        try:
            page.open(dlg)
            return
        except Exception:
            pass
    try:
        if dlg not in page.overlay:
            page.overlay.append(dlg)
        dlg.open = True
        page.update()
    except Exception:
        pass


def _close_dialog(page: ft.Page, dlg: ft.AlertDialog) -> None:
    if page is None:
        return
    if hasattr(page, "close"):
        try:
            page.close(dlg)
            return
        except Exception:
            pass
    try:
        dlg.open = False
        page.update()
    except Exception:
        pass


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


def _refresh_main_shell(page: ft.Page) -> None:
    """Re-renders the active tab in main.py after resolving a pending payment (SafeArea-aware)."""
    if page is None:
        return
    try:
        root = page.controls[0]
        root_col = getattr(root, "content", root)
        nav_bar = root_col.controls[2]
        if callable(getattr(nav_bar, "on_change", None)):
            nav_bar.on_change(type("NavEvt", (), {"control": nav_bar})())
            return
    except Exception:
        pass
    try:
        page.update()
    except Exception:
        pass


# ============================================================================
# 2. SCREEN 4: RETURN / 1-TAP CONFIRM POPUP
# ============================================================================
def show_resume_verification_popup(
    page: ft.Page = None,
    pending_txn: dict = None,
    on_resolved=None,
) -> ft.AlertDialog | None:
    """
    M1 Cycle 1 Return / Confirm Popup (Option A):
    - Opens cleanly over dimmed dark backdrop when returning from UPI app
    - Displays live Merchant, VPA, Amount, and auto-detected category
    - 1-Tap 'Yes, Paid & Save' (#7decba) + subtle 'Not Paid / Cancel'
    - Resolves strictly via resolve_pending_txn(internal_id) & auto-refreshes UI
    """
    ensure_db_ready()

    if page is not None and not getattr(page, "_exptracker_resume_hooked", False):
        register_lifecycle_resume_listener(page, on_resolved=on_resolved)

    target_txn = pending_txn
    if target_txn is None:
        unresolved = get_unresolved_pending()
        if not unresolved:
            return None
        target_txn = unresolved[0]

    internal_id = int(target_txn.get("internal_id", 0))
    if page is not None and getattr(page, "_active_confirm_popup_id", None) == internal_id:
        return None

    amount = float(target_txn.get("amount", 0.0))
    payee_name = str(target_txn.get("payee_name", "Merchant"))
    payee_vpa = str(target_txn.get("payee_vpa", "merchant@upi"))

    tag_info = categorize_transaction(payee_vpa, payee_name)
    cat_id = int(tag_info.get("category_id", 6))
    cat_name = str(tag_info.get("category_name", "Uncategorized"))

    anom_info = detect_spending_anomaly(cat_id, amount)
    is_anom = bool(anom_info.get("is_anomaly", False))
    anom_reason = str(anom_info.get("reason", ""))

    notes_tf = ft.TextField(
        hint_text="Add a note (optional)",
        value="",
        text_size=12,
        height=42,
        color=TEXT,
        bgcolor=BG,
        border_color=BORDER,
        focused_border_color=ACCENT,
        border_radius=10,
    )

    def _clear_active_guard() -> None:
        if page is not None:
            setattr(page, "_active_confirm_popup_id", None)

    def _handle_resolution(status_str: str) -> None:
        user_note = (notes_tf.value or "").strip() or (
            "1-Tap Resume Confirmed" if status_str == "RESOLVED" else "Cancelled on Return"
        )
        result = resolve_pending_txn(
            internal_id=internal_id,
            status=status_str,
            category_id=cat_id,
            is_anomaly=is_anom,
            notes=user_note,
        )
        _clear_active_guard()
        _close_dialog(page, dlg)

        if status_str == "RESOLVED":
            _notify(page, f"Saved ₹{amount:,.2f} to {payee_name} ({cat_name})", CARD)
        else:
            _notify(page, f"Marked payment to {payee_name} as cancelled.", CARD)

        if callable(on_resolved):
            try:
                on_resolved(result)
            except Exception:
                pass
        _refresh_main_shell(page)

    anom_row = (
        ft.Container(
            padding=_pad(10, 6, 10, 6),
            bgcolor=BG,
            border=_border(DANGER, 1.0),
            border_radius=8,
            content=ft.Row(
                [
                    ft.Icon(ft.Icons.WARNING_AMBER_ROUNDED, size=15, color=DANGER),
                    ft.Text(
                        f"Spike Alert: {anom_reason}",
                        size=11,
                        weight=ft.FontWeight.W_600,
                        color=TEXT,
                        expand=True,
                    ),
                ],
                spacing=6,
            ),
        )
        if is_anom
        else ft.Container()
    )

    overflow_ellipsis = getattr(ft.TextOverflow, "ELLIPSIS", None)

    dlg = ft.AlertDialog(
        modal=True,
        bgcolor=CARD,
        shape=ft.RoundedRectangleBorder(radius=16),
        title=ft.Row(
            [
                ft.Text(
                    "Confirm UPI Payment",
                    size=16,
                    weight=ft.FontWeight.BOLD,
                    color=TEXT,
                    expand=True,
                ),
                ft.Container(
                    content=ft.Text(f"#{internal_id}", size=10, weight=ft.FontWeight.W_600, color=MUTED),
                    bgcolor=BG,
                    border=_border(BORDER, 1.0),
                    padding=_pad(7, 3, 7, 3),
                    border_radius=6,
                ),
            ],
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        ),
        content=ft.Container(
            width=330,
            content=ft.Column(
                [
                    ft.Text(
                        "Did your UPI payment go through?",
                        size=12,
                        color=MUTED,
                    ),
                    ft.Container(
                        padding=_pad(14, 14, 14, 14),
                        bgcolor=BG,
                        border=_border(BORDER, 1.0),
                        border_radius=12,
                        content=ft.Column(
                            [
                                ft.Text(
                                    f"₹{amount:,.2f}",
                                    size=28,
                                    weight=ft.FontWeight.BOLD,
                                    color=TEXT,
                                    text_align=ft.TextAlign.CENTER,
                                ),
                                ft.Text(
                                    payee_name,
                                    size=14,
                                    weight=ft.FontWeight.W_600,
                                    color=PRIMARY,
                                    max_lines=1,
                                    overflow=overflow_ellipsis,
                                    text_align=ft.TextAlign.CENTER,
                                ),
                                ft.Text(
                                    payee_vpa,
                                    size=11,
                                    color=MUTED,
                                    max_lines=1,
                                    overflow=overflow_ellipsis,
                                    text_align=ft.TextAlign.CENTER,
                                ),
                                ft.Container(
                                    content=ft.Text(
                                        cat_name,
                                        size=10,
                                        weight=ft.FontWeight.W_600,
                                        color=TEXT,
                                        no_wrap=True,
                                    ),
                                    bgcolor=SECONDARY,
                                    padding=_pad(10, 4, 10, 4),
                                    border_radius=8,
                                ),
                            ],
                            spacing=5,
                            horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                        ),
                    ),
                    anom_row,
                    notes_tf,
                ],
                spacing=10,
                tight=True,
            ),
        ),
        actions=[
            ft.Column(
                [
                    _primary_btn(
                        "Yes, Paid & Save",
                        lambda e: _handle_resolution("RESOLVED"),
                        height=46,
                        expand=False,
                    ),
                    _outlined_btn(
                        "Not Paid / Cancel",
                        lambda e: _handle_resolution("CANCELLED"),
                        border_color=BORDER,
                        text_color=DANGER,
                        height=40,
                        expand=False,
                    ),
                ],
                spacing=8,
                tight=True,
                horizontal_alignment=ft.CrossAxisAlignment.STRETCH,
            )
        ],
    )

    if page is not None:
        setattr(page, "_active_confirm_popup_id", internal_id)
    _open_dialog(page, dlg)
    return dlg


show_fallback_verify_popup = show_resume_verification_popup


# ============================================================================
# 3. LIFECYCLE RESUME LISTENER (Flet 1.0+ Guard)
# ============================================================================
def register_lifecycle_resume_listener(page: ft.Page, on_resolved=None):
    """
    Listens to page.on_app_lifecycle_state_change for RESUME/RESUMED state.
    Opens the Return / Confirm Popup automatically if an unresolved pending row exists.
    """
    prev_handler = getattr(page, "on_app_lifecycle_state_change", None) if page is not None else None

    def _on_lifecycle_change(e):
        if callable(prev_handler):
            try:
                prev_handler(e)
            except Exception:
                pass

        state_str = str(getattr(e, "state", getattr(e, "data", e))).upper()
        if "RESUME" in state_str:
            unresolved = get_unresolved_pending()
            if unresolved:
                show_resume_verification_popup(page, unresolved[0], on_resolved=on_resolved)

    if page is not None:
        page.on_app_lifecycle_state_change = _on_lifecycle_change
        setattr(page, "_exptracker_resume_hooked", True)

    return _on_lifecycle_change


# ============================================================================
# 4. FORWARD-COMPATIBLE FIRST-TIME TAG MODAL (S2-03 Hook)
# ============================================================================
def show_first_time_tag_dialog(page: ft.Page, payee_vpa: str, payee_name: str, on_saved=None) -> ft.AlertDialog:
    selected_cat = [1]
    dd = ft.Dropdown(
        label="Category",
        value="1",
        bgcolor=BG,
        border_color=BORDER,
        focused_border_color=ACCENT,
        color=TEXT,
        options=[
            ft.dropdown.Option("1", "Food & Dining"),
            ft.dropdown.Option("2", "Travel"),
            ft.dropdown.Option("3", "Groceries"),
            ft.dropdown.Option("4", "Fuel"),
            ft.dropdown.Option("5", "Utilities"),
            ft.dropdown.Option("6", "Uncategorized"),
        ],
    )

    def _on_dd_change(e):
        try:
            selected_cat[0] = int(dd.value or 1)
        except ValueError:
            selected_cat[0] = 1

    dd.on_change = _on_dd_change

    def _save_tag(e):
        save_merchant_tag(payee_vpa, selected_cat[0])
        _close_dialog(page, dlg)
        _notify(page, f"Saved default category for {payee_name}.", CARD)
        if callable(on_saved):
            on_saved(selected_cat[0])

    dlg = ft.AlertDialog(
        bgcolor=CARD,
        shape=ft.RoundedRectangleBorder(radius=16),
        title=ft.Text("Tag Merchant", size=16, weight=ft.FontWeight.BOLD, color=TEXT),
        content=ft.Container(
            width=320,
            content=ft.Column(
                [
                    ft.Text(f"Choose a category for {payee_name} ({payee_vpa}):", size=12, color=MUTED),
                    dd,
                ],
                spacing=10,
                tight=True,
            ),
        ),
        actions=[
            _outlined_btn("Skip", lambda e: _close_dialog(page, dlg), expand=False),
            _primary_btn("Save Tag", _save_tag, height=40, expand=False),
        ],
    )
    _open_dialog(page, dlg)
    return dlg


show_first_time_tag_popup = show_first_time_tag_dialog


# ============================================================================
# 5. INTERACTIVE LIVE SANDBOX (`python -m src.ui.popups --live`)
# ============================================================================
def _launch_popup_sandbox(page: ft.Page) -> None:
    page.title = "M1 Return / Confirm Popup Sandbox"
    try:
        page.window.width = 435
        page.window.height = 860
    except Exception:
        pass
    page.bgcolor = BG
    page.theme_mode = ft.ThemeMode.DARK
    page.padding = 0

    ensure_db_ready()
    status_txt = ft.Text("", size=12, color=PRIMARY, weight=ft.FontWeight.W_600)

    def refresh_status(*_):
        rows = get_unresolved_pending()
        status_txt.value = f"Unresolved pending rows in SQLite: {len(rows)}"
        page.update()

    def trigger_popup(e=None):
        rows = get_unresolved_pending()
        if not rows:
            create_pending_txn(
                250.0,
                "chaipoint@icici",
                "Chai Point",
                "upi://pay?pa=chaipoint@icici&pn=Chai%20Point&mc=5411&am=250.00&cu=INR",
            )
        show_resume_verification_popup(page, on_resolved=refresh_status)
        refresh_status()

    register_lifecycle_resume_listener(page, on_resolved=refresh_status)
    refresh_status()

    page.add(
        ft.Container(
            expand=True,
            bgcolor=BG,
            padding=_pad(14, 14, 14, 14),
            content=ft.Column(
                [
                    ft.Container(
                        padding=_pad(14, 14, 14, 14),
                        bgcolor=CARD,
                        border=_border(BORDER, 1.0),
                        border_radius=12,
                        content=ft.Column(
                            [
                                ft.Text("Return / Confirm Popup Tester", size=15, weight=ft.FontWeight.BOLD, color=TEXT),
                                status_txt,
                            ],
                            spacing=6,
                        ),
                    ),
                    _primary_btn("Open Return / Confirm Popup", trigger_popup, height=48, expand=False),
                ],
                spacing=12,
            ),
        )
    )
    trigger_popup()


# ============================================================================
# 6. MANDATORY VALUE-VALIDATING SELF-TEST FOOTER
# ============================================================================
if __name__ == "__main__":
    if "--live" in sys.argv:
        runner = getattr(ft, "run", getattr(ft, "app", None))
        runner(_launch_popup_sandbox)
        sys.exit(0)

    ensure_db_ready()

    pending_rows = get_unresolved_pending()
    created_temp_id = None
    if not pending_rows:
        created_temp_id = create_pending_txn(
            185.0,
            "testchai@okaxis",
            "Test Chai Corner",
            "upi://pay?pa=testchai@okaxis&pn=Test%20Chai&am=185.00&cu=INR",
        )
        pending_rows = get_unresolved_pending()

    assert len(pending_rows) > 0, "pending_transactions must have at least 1 PENDING row!"
    sample_pending = pending_rows[0]
    assert int(sample_pending.get("internal_id", 0)) > 0, "internal_id must be > 0!"
    assert float(sample_pending.get("amount", 0.0)) > 0.0, "Pending amount must be > 0.0!"

    popup_dlg = show_resume_verification_popup(None, sample_pending)
    assert isinstance(popup_dlg, ft.AlertDialog), "show_resume_verification_popup must return an ft.AlertDialog!"

    handler = register_lifecycle_resume_listener(None)
    fake_resume_evt = type("LifecycleEvt", (), {"state": "AppLifecycleState.RESUMED"})()
    assert "RESUME" in str(getattr(fake_resume_evt, "state", fake_resume_evt)).upper()
    handler(fake_resume_evt)

    if created_temp_id is not None:
        resolve_pending_txn(created_temp_id, status="CANCELLED", notes="Self-test cleanup")

    print(
        f"[PASS] M1 Return / Confirm Popup Verified! "
        f"Pending ID=#{sample_pending['internal_id']} | Payee={sample_pending['payee_name']} "
        f"| Amount=Rs.{sample_pending['amount']:.2f}"
    )