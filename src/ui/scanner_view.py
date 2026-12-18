"""
src/ui/scanner_view.py
Saurabh Yadav (Frontend UI - M1 Cycle 2: Live Camera QR + Async Gallery Picker + Bottom Sheet + Verify Category Picker)
Locked Moodboard Palette:
- BG #010a07 | Card #0D1915 | Border #1E332B | Text #e1fbf0
- Primary #7decba | Secondary #143d88 | Accent #3521de
Option A:
- Step 1 (SCAN): Live Camera Viewfinder (top ~55%) + floating Flash/Gallery/UPI ID pills + Expandable Saved Payees Bottom Sheet
- Step 2 (VERIFY): Merchant Card + Inline Horizontal Scrollable Category Chips + Giant Amount + Pay via UPI App CTA
"""

import inspect
import sqlite3
import urllib.parse
import flet as ft
from src.db.seed_mock_data import DB_FILE
from src.contracts import (
    _try_import,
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

CATEGORY_CHIPS = [
    (1, "Food & Dining"),
    (2, "Travel"),
    (3, "Groceries"),
    (4, "Fuel"),
    (5, "Utilities"),
    (6, "Uncategorized"),
]

# Kept exported for Dev Drawer / self-test compatibility (removed from main consumer UI)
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
    return ft.Padding(left=left, top=top, right=right, bottom=bottom)


def _border(color: str = BORDER, width: float = 1.0) -> ft.Border:
    side = ft.BorderSide(width=width, color=color)
    return ft.Border(left=side, top=side, right=side, bottom=side)


def _corner_bracket(top: bool, left: bool) -> ft.Container:
    stroke = ft.BorderSide(width=3.0, color=PRIMARY)
    none_side = ft.BorderSide(width=0, color="transparent")
    return ft.Container(
        width=24,
        height=24,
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


def _primary_btn(label: str, on_click, icon=None, height: float = 46, expand: bool = True) -> ft.Container:
    row_items = []
    if icon is not None:
        row_items.append(ft.Icon(icon, size=16, color=BG))
    row_items.append(
        ft.Text(
            label,
            size=13,
            weight=ft.FontWeight.BOLD,
            color=BG,
            text_align=ft.TextAlign.CENTER,
            no_wrap=True,
        )
    )
    return ft.Container(
        content=ft.Row(
            row_items,
            spacing=6,
            alignment=ft.MainAxisAlignment.CENTER,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        ),
        bgcolor=PRIMARY,
        height=height,
        padding=_pad(14, 0, 14, 0),
        border_radius=12,
        on_click=on_click,
        expand=expand,
        alignment=_center_align(),
    )


def _action_pill(icon, label: str, on_click, active: bool = False) -> ft.Container:
    return ft.Container(
        content=ft.Row(
            [
                ft.Icon(icon, size=15, color=TEXT if active else PRIMARY),
                ft.Text(label, size=11, weight=ft.FontWeight.W_600, color=TEXT, no_wrap=True),
            ],
            spacing=5,
            alignment=ft.MainAxisAlignment.CENTER,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        ),
        height=36,
        padding=_pad(10, 0, 10, 0),
        bgcolor=SECONDARY if active else CARD,
        border=_border(ACCENT if active else BORDER, 1.0),
        border_radius=10,
        on_click=on_click,
        expand=True,
        alignment=_center_align(),
    )


def _fetch_saved_payees(db_path: str = DB_FILE, limit: int = 8) -> list:
    ensure_db_ready(db_path)
    with sqlite3.connect(db_path) as conn:
        rows = conn.execute(
            """
            SELECT payee_vpa, MAX(payee_name)
            FROM transactions
            WHERE payee_vpa != 'cash@manual'
            GROUP BY LOWER(payee_vpa)
            ORDER BY MAX(timestamp) DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
    return [{"vpa": r[0], "name": r[1] or r[0]} for r in rows]


# ============================================================================
# 2. PRIMARY VIEW BUILDER: build_scanner_view(page=None) -> ft.Control
# ============================================================================
def build_scanner_view(page: ft.Page = None) -> ft.Control:
    ensure_db_ready()
    root_holder = ft.Container(expand=True, bgcolor=BG, padding=_pad(14, 12, 14, 10))

    state = {
        "step": "SCAN",  # "SCAN" | "VERIFY"
        "flash_on": False,
        "show_manual": False,
        "sheet_expanded": False,
        "raw_qr": "",
        "payee_vpa": "",
        "payee_name": "",
        "is_signed": False,
        "amount_str": "",
        "note": "",
        "selected_cat_id": 6,
    }

    def _enter_verify_from_qr(raw_input: str, preset_name: str = None) -> None:
        raw_clean = (raw_input or "").strip()
        if not raw_clean:
            _notify(page, "Scan a UPI QR or enter a valid UPI ID.", DANGER)
            return
        parsed = parse_upi_uri(raw_clean)
        vpa = str(parsed.get("pa") or "").strip()
        if "@" not in vpa or len(vpa.split("@")[0]) < 2 or len(vpa.split("@")[-1]) < 2:
            _notify(page, "Invalid UPI ID format. Expected name@bank (e.g. merchant@okaxis).", DANGER)
            return
        name = preset_name or urllib.parse.unquote(str(parsed.get("pn") or "Merchant")).strip() or "Merchant"
        am_val = float(parsed.get("am") or 0.0)
        has_sig = bool(parsed.get("sign") or parsed.get("orgid"))

        tag_info = categorize_transaction(vpa, name)
        state["raw_qr"] = (
            raw_clean
            if "://" in raw_clean
            else f"upi://pay?pa={vpa}&pn={urllib.parse.quote(name)}&mc=0000&mode=02"
        )
        state["payee_vpa"] = vpa
        state["payee_name"] = name
        state["is_signed"] = has_sig
        state["amount_str"] = f"{am_val:.2f}" if am_val > 0 else ""
        state["note"] = ""
        state["selected_cat_id"] = int(tag_info.get("category_id", 6))
        state["step"] = "VERIFY"
        state["show_manual"] = False
        render_step()

    def _decode_qr_from_image(file_path: str) -> str:
        # 1. Backend hook (if Anuj exposes decode_qr_image in upi_bridge.py)
        live_decoder = _try_import("src.backend.upi_bridge", "decode_qr_image")
        if callable(live_decoder):
            try:
                return str(live_decoder(file_path) or "").strip()
            except Exception:
                pass
        # 2. Optional local decoder fallback (if Pillow + pyzbar are installed)
        try:
            from PIL import Image
            from pyzbar.pyzbar import decode as zbar_decode

            decoded = zbar_decode(Image.open(file_path))
            if decoded:
                return decoded[0].data.decode("utf-8", errors="ignore").strip()
        except Exception:
            pass
        return ""

    def _on_gallery_file_picked(e):
        files = getattr(e, "files", None) or []
        if not files:
            return
        file_path = getattr(files[0], "path", None)
        file_name = getattr(files[0], "name", "QR Image")
        if not file_path:
            _notify(page, f"Selected '{file_name}', but local file path was unavailable.", DANGER)
            return

        decoded_uri = _decode_qr_from_image(file_path)
        if decoded_uri:
            _enter_verify_from_qr(decoded_uri)
        else:
            _notify(
                page,
                f"Selected '{file_name}', but no QR code could be decoded from the image.",
                WARN,
            )

    # Cache single FilePicker instance on page to prevent duplicate services/overlay entries
    gallery_picker = getattr(page, "_exptracker_gallery_picker", None) if page is not None else None
    if gallery_picker is None:
        try:
            gallery_picker = ft.FilePicker(on_result=_on_gallery_file_picked)
        except TypeError:
            gallery_picker = ft.FilePicker()

        if page is not None:
            setattr(page, "_exptracker_gallery_picker", gallery_picker)
            if hasattr(page, "services"):
                try:
                    if gallery_picker not in page.services:
                        page.services.append(gallery_picker)
                except Exception:
                    if gallery_picker not in page.overlay:
                        page.overlay.append(gallery_picker)
            elif gallery_picker not in page.overlay:
                page.overlay.append(gallery_picker)
    else:
        try:
            gallery_picker.on_result = _on_gallery_file_picked
        except Exception:
            pass

    # Hoist Android Camera creation & initialization out of _build_scan_step()
    # so Flash / Sheet toggles never re-instantiate or re-initialize the camera
    camera_control = None
    fc_mod = None
    cam_state = {"init_started": False, "capturing": False}
    try:
        import flet_camera as fc

        fc_mod = fc
        camera_control = fc.Camera(expand=True)
    except Exception:
        camera_control = None

    async def _init_android_camera():
        if camera_control is None or fc_mod is None or page is None or cam_state["init_started"]:
            return
        cam_state["init_started"] = True
        try:
            cams = await camera_control.get_available_cameras()
            if cams:
                await camera_control.initialize(
                    description=cams[0],
                    resolution_preset=getattr(fc_mod.ResolutionPreset, "HIGH", None),
                )
                page.update()
        except Exception:
            cam_state["init_started"] = False

    if camera_control is not None and page is not None and hasattr(page, "run_task"):
        try:
            page.run_task(_init_android_camera)
        except Exception:
            pass

    async def _capture_and_decode_camera(e=None):
        if camera_control is None or cam_state["capturing"]:
            return
        cam_state["capturing"] = True
        try:
            pic = await camera_control.take_picture()
            pic_path = getattr(pic, "path", pic) if pic is not None else ""
            decoded_uri = _decode_qr_from_image(str(pic_path)) if pic_path else ""
            if decoded_uri:
                _enter_verify_from_qr(decoded_uri)
            else:
                _notify(
                    page,
                    "No UPI QR detected in camera capture. Align QR inside frame and try again.",
                    WARN,
                )
        except Exception as exc:
            _notify(page, f"Camera capture error: {exc}", DANGER)
        finally:
            cam_state["capturing"] = False

    # ------------------------------------------------------------------------
    # STEP 1: LIVE CAMERA QR VIEWFINDER + EXPANDABLE SAVED PAYEES SHEET
    # ------------------------------------------------------------------------
    def _build_scan_step() -> ft.Control:
        manual_tf = ft.TextField(
            label="Enter UPI ID (e.g. name@okaxis) or Paste QR URI",
            value="",
            text_size=12,
            height=46,
            color=TEXT,
            bgcolor=BG,
            border_color=BORDER,
            focused_border_color=ACCENT,
        )

        viewfinder_inner = (
            camera_control
            if camera_control is not None
            else ft.Column(
                [
                    ft.Row(
                        [_corner_bracket(True, True), _corner_bracket(True, False)],
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    ),
                    ft.Column(
                        [
                            ft.Icon(ft.Icons.QR_CODE_SCANNER, size=48, color=PRIMARY),
                            ft.Text("Align UPI QR inside frame", size=12, weight=ft.FontWeight.W_600, color=TEXT),
                            ft.Text(
                                "Flash ON • Live Camera Ready" if state["flash_on"] else "Point camera at any UPI QR",
                                size=10,
                                color=PRIMARY if state["flash_on"] else MUTED,
                            ),
                        ],
                        spacing=5,
                        horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                    ),
                    ft.Row(
                        [_corner_bracket(False, True), _corner_bracket(False, False)],
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    ),
                ],
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                expand=True,
            )
        )

        viewfinder_frame = ft.Container(
            width=205,
            height=205 if not state["sheet_expanded"] else 135,
            bgcolor=BG,
            border=_border(BORDER, 1.0),
            border_radius=16,
            padding=_pad(12, 12, 12, 12),
            on_click=_capture_and_decode_camera if camera_control is not None else None,
            content=viewfinder_inner,
        )

        async def toggle_flash(e):
            state["flash_on"] = not state["flash_on"]
            if camera_control is not None and fc_mod is not None:
                try:
                    mode = fc_mod.FlashMode.TORCH if state["flash_on"] else fc_mod.FlashMode.OFF
                    await camera_control.set_flash_mode(mode)
                except Exception:
                    pass
            render_step()

        def toggle_manual(e):
            state["show_manual"] = not state["show_manual"]
            render_step()

        async def on_gallery_qr(e):
            if page is None:
                return
            try:
                res = gallery_picker.pick_files(
                    dialog_title="Select UPI QR Image",
                    allowed_extensions=["png", "jpg", "jpeg", "webp"],
                    allow_multiple=False,
                )
                if inspect.isawaitable(res):
                    files = await res
                    if files:
                        _on_gallery_file_picked(type("PickEvt", (), {"files": files})())
            except Exception as exc:
                _notify(page, f"Gallery picker error: {exc}", DANGER)

        floating_controls = ft.Row(
            [
                _action_pill(
                    ft.Icons.FLASHLIGHT_ON if state["flash_on"] else ft.Icons.FLASHLIGHT_OFF,
                    "Flash",
                    toggle_flash,
                    active=state["flash_on"],
                ),
                _action_pill(ft.Icons.PHOTO_LIBRARY_OUTLINED, "Gallery", on_gallery_qr),
                _action_pill(ft.Icons.KEYBOARD, "UPI ID", toggle_manual, active=state["show_manual"]),
            ],
            spacing=8,
        )

        card_items = [viewfinder_frame]
        if camera_control is not None:
            card_items.append(
                _primary_btn(
                    "Capture & Scan QR",
                    _capture_and_decode_camera,
                    icon=ft.Icons.CAMERA_ALT_OUTLINED,
                    height=40,
                    expand=False,
                )
            )
        card_items.append(floating_controls)

        viewfinder_card = ft.Container(
            expand=not state["sheet_expanded"],
            bgcolor=CARD,
            border=_border(BORDER, 1.0),
            border_radius=16,
            alignment=_center_align(),
            padding=_pad(14, 14, 14, 14),
            content=ft.Column(
                card_items,
                spacing=10,
                alignment=ft.MainAxisAlignment.CENTER,
                horizontal_alignment=ft.CrossAxisAlignment.CENTER,
            ),
        )

        manual_panel = (
            ft.Container(
                padding=_pad(12, 10, 12, 10),
                bgcolor=CARD,
                border=_border(ACCENT, 1.0),
                border_radius=12,
                content=ft.Column(
                    [
                        manual_tf,
                        _primary_btn("Verify & Continue", lambda e: _enter_verify_from_qr(manual_tf.value), height=42),
                    ],
                    spacing=8,
                ),
            )
            if state["show_manual"]
            else ft.Container()
        )

        # --- Expandable Bottom Sheet: Saved Payees (1-Tap Repeat Pay) ---
        payees = _fetch_saved_payees()
        payee_avatars = []
        for p in payees:
            p_name = p["name"]
            short_name = p_name.split()[0][:9]
            payee_avatars.append(
                ft.Container(
                    width=66,
                    on_click=lambda e, item=p: _enter_verify_from_qr(item["vpa"], preset_name=item["name"]),
                    content=ft.Column(
                        [
                            ft.Container(
                                width=42,
                                height=42,
                                bgcolor=SECONDARY,
                                border=_border(BORDER, 1.0),
                                border_radius=21,
                                alignment=_center_align(),
                                content=ft.Text(p_name[:1].upper(), size=15, weight=ft.FontWeight.BOLD, color=TEXT),
                            ),
                            ft.Text(short_name, size=10, color=TEXT, text_align=ft.TextAlign.CENTER, max_lines=1),
                        ],
                        spacing=4,
                        horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                    ),
                )
            )

        def toggle_sheet(e):
            state["sheet_expanded"] = not state["sheet_expanded"]
            render_step()

        bottom_sheet = ft.Container(
            padding=_pad(12, 8, 12, 10),
            bgcolor=CARD,
            border=_border(BORDER, 1.0),
            border_radius=16,
            expand=state["sheet_expanded"],
            content=ft.Column(
                [
                    ft.Container(
                        alignment=_center_align(),
                        on_click=toggle_sheet,
                        content=ft.Container(width=38, height=4, bgcolor=BORDER, border_radius=2),
                    ),
                    ft.Row(
                        [
                            ft.Text("Saved Payees & Merchants", size=12, weight=ft.FontWeight.BOLD, color=TEXT, expand=True),
                            ft.Container(
                                content=ft.Text(
                                    "Collapse" if state["sheet_expanded"] else "Expand",
                                    size=10,
                                    color=PRIMARY,
                                    weight=ft.FontWeight.W_600,
                                ),
                                on_click=toggle_sheet,
                            ),
                        ],
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    ),
                    ft.Row(controls=payee_avatars, spacing=8, scroll=ft.ScrollMode.AUTO),
                ],
                spacing=8,
            ),
        )

        return ft.Column(
            [
                ft.Row(
                    [
                        ft.Text("Scan & Pay", size=18, weight=ft.FontWeight.BOLD, color=TEXT, expand=True),
                        ft.Text("Step 1 of 2", size=11, color=MUTED),
                    ],
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                ),
                viewfinder_card,
                manual_panel,
                bottom_sheet,
            ],
            spacing=10,
            expand=True,
        )

    # ------------------------------------------------------------------------
    # STEP 2: MERCHANT VERIFY + INLINE CATEGORY PICKER + AMOUNT
    # ------------------------------------------------------------------------
    def _build_verify_step() -> ft.Control:
        vpa = state["payee_vpa"]
        name = state["payee_name"]
        cat_id = state["selected_cat_id"]
        cat_name = next((cname for cid, cname in CATEGORY_CHIPS if cid == cat_id), "Uncategorized")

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
                anom = detect_spending_anomaly(state["selected_cat_id"], amt_val)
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

        def _select_category(new_cid: int, new_cname: str):
            # Keep category choice in memory + page override until payment is confirmed
            state["selected_cat_id"] = new_cid
            if page is not None:
                setattr(page, "_pending_category_override", (vpa.lower(), new_cid, new_cname))
            _notify(page, f"Category set to {new_cname}", CARD)
            render_step()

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
            height=42,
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
            if page is not None and hasattr(page, "_pending_category_override"):
                setattr(page, "_pending_category_override", None)
            state["step"] = "SCAN"
            render_step()

        def on_pay_via_upi(e):
            amt_val = _parse_amt(amt_tf.value)
            if amt_val <= 0:
                _notify(page, "Enter a valid amount greater than ₹0.", DANGER)
                return
            if page is not None:
                setattr(page, "_pending_category_override", (vpa.lower(), state["selected_cat_id"], cat_name))
            try:
                flow = initiate_upi_intent_flow(state["raw_qr"], amt_val)
                launch_upi_intent(flow["intent_uri"], page=page)
            except Exception as exc:
                _notify(page, f"Could not launch UPI intent: {exc}", DANGER)
                return

            _notify(page, f"Launching UPI app for ₹{amt_val:,.2f} to {name}.", CARD)
            state["step"] = "SCAN"
            state["amount_str"] = ""
            _switch_main_tab(page, 0)

        _on_amount_change()

        overflow_ellipsis = getattr(ft.TextOverflow, "ELLIPSIS", None)
        verified_badge = (
            ft.Icon(ft.Icons.VERIFIED, size=15, color=PRIMARY, tooltip="NPCI Signed UPI 2.0 QR")
            if state["is_signed"]
            else ft.Container()
        )

        merchant_card = ft.Container(
            padding=_pad(14, 12, 14, 12),
            bgcolor=CARD,
            border=_border(BORDER, 1.0),
            border_radius=14,
            content=ft.Row(
                [
                    ft.Container(
                        width=40,
                        height=40,
                        bgcolor=SECONDARY,
                        border_radius=20,
                        alignment=_center_align(),
                        content=ft.Text(name[:1].upper() if name else "M", size=15, weight=ft.FontWeight.BOLD, color=TEXT),
                    ),
                    ft.Column(
                        [
                            ft.Row(
                                [
                                    ft.Text(
                                        name,
                                        size=14,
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
                            ft.Text(vpa, size=11, color=MUTED, max_lines=1, overflow=overflow_ellipsis),
                        ],
                        spacing=2,
                        expand=True,
                    ),
                    ft.Container(
                        content=ft.Text(cat_name, size=10, weight=ft.FontWeight.W_600, color=TEXT, no_wrap=True),
                        bgcolor=SECONDARY,
                        padding=_pad(8, 4, 8, 4),
                        border_radius=8,
                    ),
                ],
                spacing=10,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            ),
        )

        # --- Inline Horizontal Scrollable Category Picker (Option A) ---
        chip_controls = []
        for cid, cname in CATEGORY_CHIPS:
            is_sel = cid == cat_id
            chip_controls.append(
                ft.Container(
                    padding=_pad(11, 6, 11, 6),
                    bgcolor=PRIMARY if is_sel else CARD,
                    border=_border(PRIMARY if is_sel else BORDER, 1.0),
                    border_radius=16,
                    on_click=lambda e, c_id=cid, c_name=cname: _select_category(c_id, c_name),
                    content=ft.Text(
                        cname,
                        size=11,
                        weight=ft.FontWeight.BOLD if is_sel else ft.FontWeight.W_600,
                        color=BG if is_sel else TEXT,
                        no_wrap=True,
                    ),
                )
            )

        category_picker_strip = ft.Column(
            [
                ft.Text("SELECT CATEGORY (TAP TO CHANGE)", size=10, weight=ft.FontWeight.W_600, color=MUTED),
                ft.Row(controls=chip_controls, spacing=6, scroll=ft.ScrollMode.AUTO),
            ],
            spacing=6,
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
                spacing=10,
                alignment=ft.MainAxisAlignment.CENTER,
                horizontal_alignment=ft.CrossAxisAlignment.CENTER,
            ),
        )

        pay_cta = ft.Container(
            content=cta_label,
            bgcolor=PRIMARY,
            height=50,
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
                category_picker_strip,
                amount_stage,
                pay_cta,
            ],
            spacing=10,
            expand=True,
        )

    def render_step() -> None:
        root_holder.content = _build_scan_step() if state["step"] == "SCAN" else _build_verify_step()
        if page is not None:
            page.update()

    # Handle prefilled VPA from Home Saved Payees after render_step is bound
    if page is not None and getattr(page, "_prefill_scanner_vpa", None):
        pre_vpa = getattr(page, "_prefill_scanner_vpa")
        pre_name = getattr(page, "_prefill_scanner_name", None)
        setattr(page, "_prefill_scanner_vpa", None)
        setattr(page, "_prefill_scanner_name", None)
        _enter_verify_from_qr(pre_vpa, preset_name=pre_name)
    else:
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

    print(f"[PASS] M1-C2 Scanner & Verify View Verified! Signed URI={built_uri}")
