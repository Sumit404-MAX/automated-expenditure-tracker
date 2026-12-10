"""
src/ui/scanner_view.py
Saurabh Yadav (Frontend UI - M1 Cycle 1: Camera QR Scan + Merchant Verify & Amount)
Locked Moodboard Palette:
- BG #010a07 | Card #0D1915 | Border #1E332B | Text #e1fbf0
- Primary #7decba | Secondary #143d88 | Accent #3521de
Option A Linear 2-Step Flow (1-Screen-1-Action):
- Step 1 (SCAN): Dark QR Viewfinder with minimal mint corner brackets + compact bottom action bar
- Step 2 (VERIFY): Verified Merchant Card + Giant Centered Amount Input + Single Pay via UPI App CTA
"""

import urllib.parse
import flet as ft
from src.contracts import (
    build_signed_upi_uri,
    categorize_transaction,
    detect_spending_anomaly,
    ensure_db_ready,
    initiate_upi_intent_flow,
    launch_upi_intent,
    parse_upi_uri,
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

TEST_QR_PRESETS = [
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


def _pad(left: float = 0, top: float = 0, right: float = 0, bottom: float = 0) -> ft.Padding:
    """Returns Flet 1.0+ ft.Padding without deprecated ft.padding.only."""
    return ft.Padding(left=left, top=top, right=right, bottom=bottom)


def _border(color: str = BORDER, width: float = 1.0) -> ft.Border:
    """Returns Flet 1.0+ 4-sided ft.Border without deprecated ft.border.all."""
    side = ft.BorderSide(width=width, color=color)
    return ft.Border(left=side, top=side, right=side, bottom=side)


def _corner_bracket(top: bool, left: bool) -> ft.Container:
    """Builds a minimal mint-teal QR viewfinder corner bracket using Flet 1.0+ ft.Border."""
    stroke = ft.BorderSide(width=3.0, color=PRIMARY)
    none_side = ft.BorderSide(width=0, color="transparent")
    return ft.Container(
        width=26,
        height=26,
        border=ft.Border(
            top=stroke if top else none_side,
            bottom=stroke if not top else none_side,
            left=stroke if left else none_side,
            right=stroke if not left else none_side,
        ),
    )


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


def _primary_btn(label: str, on_click, height: float = 50, expand: bool = True) -> ft.Container:
    return ft.Container(
        content=ft.Text(
            label,
            size=14,
            weight=ft.FontWeight.BOLD,
            color=BG,
            text_align=ft.TextAlign.CENTER,
            no_wrap=True,
        ),
        bgcolor=PRIMARY,
        height=height,
        padding=_pad(16, 0, 16, 0),
        border_radius=12,
        on_click=on_click,
        expand=expand,
        alignment=_center_align(),
    )


def _action_pill(icon, label: str, on_click, active: bool = False) -> ft.Container:
    return ft.Container(
        content=ft.Row(
            [
                ft.Icon(icon, size=16, color=TEXT if active else PRIMARY),
                ft.Text(
                    label,
                    size=11,
                    weight=ft.FontWeight.W_600,
                    color=TEXT,
                    no_wrap=True,
                ),
            ],
            spacing=6,
            alignment=ft.MainAxisAlignment.CENTER,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        ),
        height=40,
        padding=_pad(12, 0, 12, 0),
        bgcolor=SECONDARY if active else CARD,
        border=_border(ACCENT if active else BORDER, 1.0),
        border_radius=10,
        on_click=on_click,
        expand=True,
        alignment=_center_align(),
    )


# ============================================================================
# 2. PRIMARY VIEW BUILDER: build_scanner_view(page=None) -> ft.Control
# ============================================================================
def build_scanner_view(page: ft.Page = None) -> ft.Control:
    """
    M1 Cycle 1 Two-Step Payment Flow (Option A — 1-Screen-1-Action):
    - Step 1 ('SCAN'): Camera QR Scan Viewfinder + compact bottom strip (Flash, Enter UPI ID, Test QR)
    - Step 2 ('VERIFY'): Merchant Verify Card + Giant Centered Amount + Pay via UPI App CTA
    """
    ensure_db_ready()
    root_holder = ft.Container(expand=True, bgcolor=BG, padding=_pad(14, 14, 14, 14))

    state = {
        "step": "SCAN",  # "SCAN" | "VERIFY"
        "flash_on": False,
        "show_manual": False,
        "show_test_qr": False,
        "raw_qr": "",
        "payee_vpa": "",
        "payee_name": "",
        "is_signed": False,
        "amount_str": "",
        "note": "",
    }

    def _enter_verify_from_qr(raw_input: str) -> None:
        raw_clean = (raw_input or "").strip()
        if not raw_clean:
            _notify(page, "Scan a UPI QR or enter a valid UPI ID.", DANGER)
            return
        parsed = parse_upi_uri(raw_clean)
        vpa = str(parsed.get("pa") or "").strip()
        if "@" not in vpa:
            _notify(page, "Invalid UPI ID. Expected format like merchant@upi.", DANGER)
            return
        name = urllib.parse.unquote(str(parsed.get("pn") or "Merchant")).strip() or "Merchant"
        am_val = float(parsed.get("am") or 0.0)
        has_sig = bool(parsed.get("sign") or parsed.get("orgid"))

        state["raw_qr"] = raw_clean if "://" in raw_clean else f"upi://pay?pa={vpa}&pn={urllib.parse.quote(name)}&mc=0000&mode=02"
        state["payee_vpa"] = vpa
        state["payee_name"] = name
        state["is_signed"] = has_sig
        state["amount_str"] = f"{am_val:.2f}" if am_val > 0 else ""
        state["note"] = ""
        state["step"] = "VERIFY"
        state["show_manual"] = False
        state["show_test_qr"] = False
        render_step()

    # ------------------------------------------------------------------------
    # SCREEN 2: CAMERA QR SCAN (Step 1)
    # ------------------------------------------------------------------------
    def _build_scan_step() -> ft.Control:
        manual_tf = ft.TextField(
            label="Paste UPI QR URI or Enter UPI ID (e.g. name@okaxis)",
            value="",
            text_size=12,
            height=46,
            color=TEXT,
            bgcolor=BG,
            border_color=BORDER,
            focused_border_color=ACCENT,
        )

        # Minimal Dark QR Viewfinder with Corner Brackets
        viewfinder_frame = ft.Container(
            width=220,
            height=220,
            bgcolor=BG,
            border=_border(BORDER, 1.0),
            border_radius=16,
            padding=_pad(12, 12, 12, 12),
            content=ft.Column(
                [
                    ft.Row(
                        [_corner_bracket(True, True), _corner_bracket(True, False)],
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    ),
                    ft.Column(
                        [
                            ft.Icon(ft.Icons.QR_CODE_SCANNER, size=56, color=PRIMARY),
                            ft.Text(
                                "Align UPI QR inside frame",
                                size=12,
                                weight=ft.FontWeight.W_600,
                                color=TEXT,
                                text_align=ft.TextAlign.CENTER,
                            ),
                            ft.Text(
                                "Flash ON" if state["flash_on"] else "Ready to scan",
                                size=10,
                                color=PRIMARY if state["flash_on"] else MUTED,
                                text_align=ft.TextAlign.CENTER,
                            ),
                        ],
                        spacing=6,
                        horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                    ),
                    ft.Row(
                        [_corner_bracket(False, True), _corner_bracket(False, False)],
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    ),
                ],
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                expand=True,
            ),
        )

        viewfinder_card = ft.Container(
            expand=True,
            bgcolor=CARD,
            border=_border(BORDER, 1.0),
            border_radius=16,
            alignment=_center_align(),
            padding=_pad(16, 20, 16, 20),
            content=ft.Column(
                [
                    viewfinder_frame,
                    ft.Text(
                        "Supports signed NPCI UPI 2.0 merchant QRs",
                        size=11,
                        color=MUTED,
                        text_align=ft.TextAlign.CENTER,
                    ),
                ],
                spacing=14,
                alignment=ft.MainAxisAlignment.CENTER,
                horizontal_alignment=ft.CrossAxisAlignment.CENTER,
            ),
        )

        def toggle_flash(e):
            state["flash_on"] = not state["flash_on"]
            render_step()

        def toggle_manual(e):
            state["show_manual"] = not state["show_manual"]
            if state["show_manual"]:
                state["show_test_qr"] = False
            render_step()

        def toggle_test_qr(e):
            state["show_test_qr"] = not state["show_test_qr"]
            if state["show_test_qr"]:
                state["show_manual"] = False
            render_step()

        extra_panel = ft.Container()
        if state["show_manual"]:
            extra_panel = ft.Container(
                padding=_pad(12, 12, 12, 12),
                bgcolor=CARD,
                border=_border(ACCENT, 1.0),
                border_radius=12,
                content=ft.Column(
                    [
                        manual_tf,
                        _primary_btn("Verify Merchant", lambda e: _enter_verify_from_qr(manual_tf.value), height=44),
                    ],
                    spacing=10,
                ),
            )
        elif state["show_test_qr"]:
            preset_tiles = [
                ft.Container(
                    padding=_pad(12, 9, 12, 9),
                    bgcolor=BG,
                    border=_border(BORDER, 1.0),
                    border_radius=10,
                    on_click=lambda e, qr=qr_uri: _enter_verify_from_qr(qr),
                    content=ft.Row(
                        [
                            ft.Icon(ft.Icons.QR_CODE_SCANNER, size=16, color=PRIMARY),
                            ft.Text(label, size=12, weight=ft.FontWeight.W_600, color=TEXT, expand=True, no_wrap=True),
                        ],
                        spacing=8,
                    ),
                )
                for label, qr_uri in TEST_QR_PRESETS
            ]
            extra_panel = ft.Container(
                padding=_pad(12, 10, 12, 10),
                bgcolor=CARD,
                border=_border(BORDER, 1.0),
                border_radius=12,
                content=ft.Column(
                    [
                        ft.Text("Select Sample UPI QR (Desktop / Playtest)", size=11, color=MUTED),
                        *preset_tiles,
                    ],
                    spacing=6,
                ),
            )

        return ft.Column(
            [
                ft.Row(
                    [
                        ft.Text("Scan UPI QR", size=18, weight=ft.FontWeight.BOLD, color=TEXT, expand=True),
                        ft.Text("Step 1 of 2", size=11, color=MUTED),
                    ],
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                ),
                viewfinder_card,
                extra_panel,
                ft.Row(
                    [
                        _action_pill(
                            ft.Icons.FLASHLIGHT_ON if state["flash_on"] else ft.Icons.FLASHLIGHT_OFF,
                            "Flash",
                            toggle_flash,
                            active=state["flash_on"],
                        ),
                        _action_pill(
                            ft.Icons.KEYBOARD,
                            "UPI ID",
                            toggle_manual,
                            active=state["show_manual"],
                        ),
                        _action_pill(
                            ft.Icons.SCIENCE_OUTLINED,
                            "Test QR",
                            toggle_test_qr,
                            active=state["show_test_qr"],
                        ),
                    ],
                    spacing=8,
                ),
            ],
            spacing=12,
            expand=True,
        )

    # ------------------------------------------------------------------------
    # SCREEN 3: MERCHANT VERIFY & AMOUNT (Step 2)
    # ------------------------------------------------------------------------
    def _build_verify_step() -> ft.Control:
        vpa = state["payee_vpa"]
        name = state["payee_name"]
        tag_info = categorize_transaction(vpa, name)
        cat_id = int(tag_info.get("category_id", 6))
        cat_name = str(tag_info.get("category_name", "Uncategorized"))

        anomaly_banner = ft.Container(visible=False)
        cta_label = ft.Text(
            "Pay via UPI App",
            size=14,
            weight=ft.FontWeight.BOLD,
            color=BG,
            text_align=ft.TextAlign.CENTER,
            no_wrap=True,
        )

        def _parse_amt(val_str: str) -> float:
            try:
                return max(0.0, float((val_str or "").strip()))
            except ValueError:
                return 0.0

        def _on_amount_change(e=None):
            amt_val = _parse_amt(amt_tf.value)
            state["amount_str"] = amt_tf.value or ""
            cta_label.value = f"Pay ₹{amt_val:,.2f} via UPI App" if amt_val > 0 else "Pay via UPI App"

            if amt_val > 0:
                anom = detect_spending_anomaly(cat_id, amt_val)
                if anom.get("is_anomaly"):
                    anomaly_banner.visible = True
                    anomaly_banner.content = ft.Row(
                        [
                            ft.Icon(ft.Icons.WARNING_AMBER_ROUNDED, size=16, color=DANGER),
                            ft.Text(
                                f"Unusual spend: {anom.get('reason', 'High amount')}",
                                size=11,
                                weight=ft.FontWeight.W_600,
                                color=TEXT,
                                expand=True,
                            ),
                        ],
                        spacing=8,
                    )
                else:
                    anomaly_banner.visible = False
            else:
                anomaly_banner.visible = False

            if page is not None:
                page.update()

        amt_tf = ft.TextField(
            value=state["amount_str"],
            hint_text="0",
            text_size=36,
            text_align=ft.TextAlign.CENTER,
            color=TEXT,
            bgcolor="transparent",
            border_color="transparent",
            focused_border_color=ACCENT,
            cursor_color=PRIMARY,
            keyboard_type=getattr(ft.KeyboardType, "NUMBER", None),
            on_change=_on_amount_change,
            width=220,
        )

        note_tf = ft.TextField(
            value=state["note"],
            hint_text="Add a note (optional)",
            text_size=12,
            height=44,
            color=TEXT,
            bgcolor=CARD,
            border_color=BORDER,
            focused_border_color=ACCENT,
            border_radius=10,
            on_change=lambda e: state.__setitem__("note", e.control.value or ""),
        )

        anomaly_banner.padding = _pad(12, 8, 12, 8)
        anomaly_banner.bgcolor = CARD
        anomaly_banner.border = _border(DANGER, 1.0)
        anomaly_banner.border_radius = 10

        def on_back(e):
            state["step"] = "SCAN"
            render_step()

        def on_pay_via_upi(e):
            amt_val = _parse_amt(amt_tf.value)
            if amt_val <= 0:
                _notify(page, "Enter a valid amount greater than ₹0.", DANGER)
                return
            try:
                flow = initiate_upi_intent_flow(state["raw_qr"], amt_val)
                launch_upi_intent(flow["intent_uri"], page=page)
            except Exception as exc:
                _notify(page, f"Could not launch UPI intent: {exc}", DANGER)
                return

            _notify(
                page,
                f"Launching UPI app for ₹{amt_val:,.2f} to {name}. Confirm on return.",
                CARD,
            )
            state["step"] = "SCAN"
            state["amount_str"] = ""
            _switch_main_tab(page, 0)

        # Initialize CTA label & anomaly state if QR pre-filled an amount
        _on_amount_change()

        overflow_ellipsis = getattr(ft.TextOverflow, "ELLIPSIS", None)
        verified_badge = (
            ft.Icon(ft.Icons.VERIFIED, size=15, color=PRIMARY, tooltip="NPCI Signed UPI 2.0 QR")
            if state["is_signed"]
            else ft.Container()
        )

        merchant_card = ft.Container(
            padding=_pad(14, 14, 14, 14),
            bgcolor=CARD,
            border=_border(BORDER, 1.0),
            border_radius=14,
            content=ft.Row(
                [
                    ft.Container(
                        width=42,
                        height=42,
                        bgcolor=SECONDARY,
                        border_radius=21,
                        alignment=_center_align(),
                        content=ft.Text(
                            name[:1].upper() if name else "M",
                            size=16,
                            weight=ft.FontWeight.BOLD,
                            color=TEXT,
                        ),
                    ),
                    ft.Column(
                        [
                            ft.Row(
                                [
                                    ft.Text(
                                        name,
                                        size=15,
                                        weight=ft.FontWeight.BOLD,
                                        color=TEXT,
                                        max_lines=1,
                                        overflow=overflow_ellipsis,
                                        expand=True,
                                    ),
                                    verified_badge,
                                ],
                                spacing=6,
                                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            ),
                            ft.Text(
                                vpa,
                                size=11,
                                color=MUTED,
                                max_lines=1,
                                overflow=overflow_ellipsis,
                            ),
                        ],
                        spacing=2,
                        expand=True,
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
                        padding=_pad(8, 4, 8, 4),
                        border_radius=8,
                    ),
                ],
                spacing=10,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            ),
        )

        amount_stage = ft.Container(
            expand=True,
            alignment=_center_align(),
            content=ft.Column(
                [
                    ft.Text("ENTER AMOUNT", size=10, weight=ft.FontWeight.W_600, color=MUTED),
                    ft.Row(
                        [
                            ft.Text("₹", size=34, weight=ft.FontWeight.BOLD, color=PRIMARY),
                            amt_tf,
                        ],
                        spacing=4,
                        alignment=ft.MainAxisAlignment.CENTER,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    ),
                    ft.Container(width=280, content=note_tf),
                    ft.Container(width=320, content=anomaly_banner),
                ],
                spacing=12,
                alignment=ft.MainAxisAlignment.CENTER,
                horizontal_alignment=ft.CrossAxisAlignment.CENTER,
            ),
        )

        pay_cta = ft.Container(
            content=cta_label,
            bgcolor=PRIMARY,
            height=52,
            padding=_pad(16, 0, 16, 0),
            border_radius=12,
            on_click=on_pay_via_upi,
            alignment=_center_align(),
        )

        return ft.Column(
            [
                ft.Row(
                    [
                        ft.IconButton(
                            icon=ft.Icons.ARROW_BACK,
                            icon_color=TEXT,
                            icon_size=20,
                            tooltip="Back to Scanner",
                            on_click=on_back,
                        ),
                        ft.Text("Verify & Pay", size=17, weight=ft.FontWeight.BOLD, color=TEXT, expand=True),
                        ft.Text("Step 2 of 2", size=11, color=MUTED),
                    ],
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                ),
                merchant_card,
                amount_stage,
                pay_cta,
            ],
            spacing=12,
            expand=True,
        )

    def render_step() -> None:
        root_holder.content = _build_scan_step() if state["step"] == "SCAN" else _build_verify_step()
        if page is not None:
            page.update()

    render_step()
    return root_holder


# ============================================================================
# 3. MANDATORY VALUE-VALIDATING SELF-TEST FOOTER
# ============================================================================
if __name__ == "__main__":
    ensure_db_ready()

    sample_qr = TEST_QR_PRESETS[0][1]
    parsed = parse_upi_uri(sample_qr)
    assert parsed.get("pa") == "chaipoint@icici", f"parse_upi_uri failed: {parsed}"

    built_uri = build_signed_upi_uri(sample_qr, 250.0)
    assert "mc=5411" in built_uri and "sign=MEYCIQC3x..." in built_uri, "Signed QR params must be preserved!"
    assert "am=250.00" in built_uri and "cu=INR" in built_uri, "Amount and INR currency must be injected!"

    scanner_ctrl = build_scanner_view(None)
    assert isinstance(scanner_ctrl, ft.Control), "build_scanner_view must return an ft.Control!"

    print(f"[PASS] M1 Scanner & Verify View Verified! Signed URI={built_uri}")