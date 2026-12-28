"""
src/ui/scanner_view.py
Saurabh Yadav (Frontend UI - M1 Cycle 3 Stabilization: #84)
- [P0] Strict VPA validation (no uncaught ValueError on bad@x / a..b@upi, zero silent @oksbi auto-append) + clean inline error
- [P1] Real-time QR auto-scan with aspect-ratio-correct 3:4 portrait preview (handles flet_camera take_picture() -> bytes directly),
       Flash blackout fix (in-place updates without detaching Camera), & multi-pass dark-theme/real QR decode with quiet-zone padding
Locked Moodboard Palette:
- BG #010a07 | Card #0D1915 | Border #1E332B | Text #e1fbf0
- Primary #7decba | Secondary #143d88 | Accent #3521de
"""

import asyncio
import inspect
import io
import os
import re
import sqlite3
import tempfile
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

_VPA_LOCAL_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9._-]{0,62}[A-Za-z0-9])?$")
_VPA_HANDLE_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9.-]{0,30}[A-Za-z0-9])?$")


def _validate_vpa_strict(vpa: str) -> tuple[bool, str]:
    """
    Validates a UPI VPA strictly on the client before calling backend URI builders.
    Never auto-appends '@oksbi' or any default PSP handle.
    Returns (is_valid, error_message).
    """
    cleaned = (vpa or "").strip()
    if not cleaned:
        return False, "Enter a UPI ID (e.g. name@okaxis)."
    if any(ch.isspace() for ch in cleaned):
        return False, "UPI ID cannot contain spaces."
    if cleaned.count("@") != 1:
        return False, "Include a valid @handle (e.g. name@okaxis)."

    local, handle = cleaned.split("@", 1)
    if len(local) < 2 or ".." in local or not _VPA_LOCAL_RE.match(local):
        return False, "Invalid UPI username before '@'. Avoid '..' or special symbols."
    if len(handle) < 2 or ".." in handle or not _VPA_HANDLE_RE.match(handle):
        return False, "Invalid bank handle after '@' (e.g. @okaxis, @ybl, @icici)."

    # Optional sync with backend validate_upi_vpa if exposed
    live_validator = _try_import("src.backend.upi_bridge", "validate_upi_vpa")
    if callable(live_validator):
        try:
            res = live_validator(cleaned)
            if res is False:
                return False, "Invalid UPI ID format. Expected name@bank."
        except ValueError as exc:
            return False, str(exc) or "Invalid UPI ID format. Expected name@bank."
        except Exception:
            pass

    return True, ""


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


def _is_scanner_tab_active(page: ft.Page) -> bool:
    if page is None:
        return False
    try:
        root = page.controls[0]
        root_col = getattr(root, "content", root)
        nav_bar = root_col.controls[2]
        return getattr(nav_bar, "selected_index", 1) == 1
    except Exception:
        return True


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


def _decode_qr_source(source) -> tuple[str, str]:
    """
    Multi-pass QR decoder supporting BOTH:
    - Raw image bytes (returned by flet_camera.Camera.take_picture() on Android/iOS)
    - Local file paths (returned by FilePicker Gallery upload)
    Handles EXIF rotation, RGBA transparency, dark-theme inverted QRs (e.g. SBI dark PNG),
    quiet-zone white padding (required by ZBar), binary thresholding, and center-cropping.
    Returns (decoded_text, diagnostic_error_if_failed).
    """
    if not source:
        return "", "Empty image source"

    is_bytes = isinstance(source, (bytes, bytearray, memoryview))
    file_path = "" if is_bytes else str(source)
    if not is_bytes and not os.path.exists(file_path):
        return "", "Image file path not accessible"

    # Pass 0: Try optional backend decoder hook if exposed
    live_decoder = _try_import("src.backend.upi_bridge", "decode_qr_image")

    def _try_live(path: str) -> str:
        if not callable(live_decoder) or not path:
            return ""
        try:
            return str(live_decoder(path) or "").strip()
        except Exception:
            return ""

    if file_path:
        direct = _try_live(file_path)
        if direct:
            return direct, ""

    # Import Pillow + pyzbar with explicit diagnostic reporting (no silent blind failures)
    try:
        from PIL import Image, ImageOps
    except Exception as exc:
        return "", f"Pillow missing in build ({type(exc).__name__})"

    try:
        from pyzbar.pyzbar import decode as zbar_decode
        from pyzbar.pyzbar import ZBarSymbol
    except Exception as exc:
        return "", f"QR decoder missing in build ({type(exc).__name__}: {exc})"

    def _zbar_read(img_obj) -> str:
        try:
            hits = zbar_decode(img_obj, symbols=[ZBarSymbol.QRCODE])
            if not hits:
                hits = zbar_decode(img_obj)
            for h in hits:
                txt = h.data.decode("utf-8", errors="ignore").strip()
                if txt:
                    return txt
        except Exception:
            pass
        return ""

    def _pad_white(gray_img):
        # ZBar requires a quiet zone around finder patterns; dark-theme QRs often lack one
        return ImageOps.expand(gray_img, border=40, fill=255)

    try:
        img_stream = io.BytesIO(bytes(source)) if is_bytes else file_path
        with Image.open(img_stream) as raw_img:
            img = ImageOps.exif_transpose(raw_img)

            # Scale huge phone photos down for fast & reliable ZBar detection
            max_side = max(img.width, img.height)
            if max_side > 1100:
                scale = 1100.0 / float(max_side)
                img = img.resize((max(1, int(img.width * scale)), max(1, int(img.height * scale))))

            # Handle RGBA/LA/Palette transparency safely (composite on both white & black)
            gray_variants = []
            if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
                rgba = img.convert("RGBA")
                bg_white = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
                bg_black = Image.new("RGBA", rgba.size, (0, 0, 0, 255))
                gray_variants.append(Image.alpha_composite(bg_white, rgba).convert("L"))
                gray_variants.append(Image.alpha_composite(bg_black, rgba).convert("L"))
            else:
                gray_variants.append(img.convert("L"))

            # Build multi-pass candidate list (normal, inverted dark-theme, padded, center-crop, thresholded)
            candidates = [img]
            for g in gray_variants:
                auto_g = ImageOps.autocontrast(g)
                inv_g = ImageOps.autocontrast(ImageOps.invert(g))

                candidates.append(_pad_white(auto_g))
                candidates.append(_pad_white(inv_g))  # Solves dark-theme SBI / GPay QR PNGs

                # Center 75% crop for live camera captures with surrounding clutter
                cw, ch = max(1, int(g.width * 0.75)), max(1, int(g.height * 0.75))
                cx, cy = (g.width - cw) // 2, (g.height - ch) // 2
                center_g = auto_g.crop((cx, cy, cx + cw, cy + ch))
                center_inv = inv_g.crop((cx, cy, cx + cw, cy + ch))
                candidates.append(_pad_white(center_g))
                candidates.append(_pad_white(center_inv))

                # Binary threshold passes for glare / low-contrast printed & screen QRs
                candidates.append(_pad_white(auto_g.point(lambda p: 255 if p > 128 else 0)))
                candidates.append(_pad_white(inv_g.point(lambda p: 255 if p > 128 else 0)))
                candidates.append(_pad_white(auto_g.point(lambda p: 255 if p > 165 else 0)))
                candidates.append(_pad_white(inv_g.point(lambda p: 255 if p > 165 else 0)))

            for cand in candidates:
                decoded = _zbar_read(cand)
                if decoded:
                    return decoded, ""

            # If backend live_decoder exists, also try passing inverted padded PNG to it
            if callable(live_decoder) and gray_variants:
                for variant in (_pad_white(ImageOps.invert(gray_variants[0])), _pad_white(gray_variants[0])):
                    tmp_path = None
                    try:
                        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tf:
                            tmp_path = tf.name
                        variant.save(tmp_path, format="PNG")
                        decoded = _try_live(tmp_path)
                        if decoded:
                            return decoded, ""
                    except Exception:
                        pass
                    finally:
                        if tmp_path:
                            try:
                                os.remove(tmp_path)
                            except Exception:
                                pass
    except Exception as exc:
        return "", f"Image decode error ({type(exc).__name__})"

    return "", ""


def _decode_qr_from_image(source) -> str:
    """Backward-compatible wrapper returning decoded QR string."""
    decoded, _ = _decode_qr_source(source)
    return decoded


# ============================================================================
# 2. PRIMARY VIEW BUILDER: build_scanner_view(page=None) -> ft.Control
# ============================================================================
def build_scanner_view(page: ft.Page = None) -> ft.Control:
    ensure_db_ready()
    root_holder = ft.Container(expand=True, bgcolor=BG, padding=_pad(14, 12, 14, 10))

    session_token = object()
    if page is not None:
        setattr(page, "_scanner_session_token", session_token)

    state = {
        "step": "SCAN",  # "SCAN" | "VERIFY"
        "flash_on": False,
        "show_manual": False,
        "sheet_expanded": False,
        "manual_vpa": "",
        "manual_error": "",
        "raw_qr": "",
        "payee_vpa": "",
        "payee_name": "",
        "is_signed": False,
        "psp_warning": "",
        "amount_str": "",
        "note": "",
        "selected_cat_id": 6,
    }

    # Persistent UI refs for in-place updates on Step 1 (prevents Camera detachment / Flash blackout)
    scan_refs = {
        "manual_tf": None,
        "manual_err_txt": None,
        "manual_panel": None,
        "flash_pill": None,
        "flash_icon": None,
        "flash_label": None,
        "upi_pill": None,
        "upi_icon": None,
        "upi_label": None,
        "viewfinder_frame": None,
        "viewfinder_card": None,
        "scan_status_txt": None,
        "bottom_sheet": None,
        "sheet_toggle_txt": None,
        "scan_step_root": None,
        "verify_step_holder": None,
    }

    def _sync_viewfinder_size() -> None:
        vf = scan_refs.get("viewfinder_frame")
        if vf is None:
            return
        compact = state["sheet_expanded"] or state["show_manual"]
        # Preserve exact 3:4 portrait aspect ratio in both normal and compact sizes
        vf.width = 135 if compact else 210
        vf.height = 180 if compact else 280

    def _set_manual_error(msg: str) -> None:
        state["manual_error"] = msg
        err_txt = scan_refs.get("manual_err_txt")
        tf = scan_refs.get("manual_tf")
        if err_txt is not None:
            err_txt.value = msg
            err_txt.visible = bool(msg)
        if tf is not None:
            tf.border_color = DANGER if msg else BORDER
            tf.focused_border_color = DANGER if msg else PRIMARY
        if page is not None:
            page.update()

    def _sync_manual_panel_ui(show: bool) -> None:
        state["show_manual"] = show
        if scan_refs.get("manual_panel") is not None:
            scan_refs["manual_panel"].visible = show
        if scan_refs.get("upi_icon") is not None:
            scan_refs["upi_icon"].color = BG if show else PRIMARY
        if scan_refs.get("upi_label") is not None:
            scan_refs["upi_label"].color = BG if show else TEXT
        if scan_refs.get("upi_pill") is not None:
            scan_refs["upi_pill"].bgcolor = PRIMARY if show else CARD
            scan_refs["upi_pill"].border = _border(PRIMARY if show else BORDER, 1.0)
        _sync_viewfinder_size()

    def _enter_verify_from_qr(raw_input: str, preset_name: str = None, from_manual: bool = False) -> bool:
        raw_clean = (raw_input or "").strip()
        if not raw_clean:
            msg = "Enter a UPI ID (e.g. name@okaxis) or scan a QR."
            if from_manual:
                _set_manual_error(msg)
            else:
                _notify(page, msg, DANGER)
            return False

        is_uri = "://" in raw_clean
        if not is_uri:
            # Strict VPA validation BEFORE parse_upi_uri (blocks silent @oksbi auto-append & ValueError crash)
            ok, err_msg = _validate_vpa_strict(raw_clean)
            if not ok:
                if from_manual:
                    _set_manual_error(err_msg)
                else:
                    _notify(page, err_msg, DANGER)
                return False
            safe_uri_input = (
                f"upi://pay?pa={raw_clean}&pn={urllib.parse.quote(preset_name or raw_clean.split('@')[0])}&mc=0000&mode=02"
            )
        else:
            safe_uri_input = raw_clean

        try:
            parsed = parse_upi_uri(safe_uri_input)
        except ValueError as exc:
            err_msg = str(exc) or "Invalid UPI ID or QR format."
            if from_manual:
                _set_manual_error(err_msg)
            else:
                _notify(page, err_msg, DANGER)
            return False
        except Exception:
            err_msg = "Could not read UPI ID or QR code. Please check format."
            if from_manual:
                _set_manual_error(err_msg)
            else:
                _notify(page, err_msg, DANGER)
            return False

        vpa = str(parsed.get("pa") or "").strip()
        ok, err_msg = _validate_vpa_strict(vpa)
        if not ok:
            if from_manual:
                _set_manual_error(err_msg)
            else:
                _notify(page, err_msg, DANGER)
            return False

        name = preset_name or urllib.parse.unquote(str(parsed.get("pn") or "")).strip() or vpa.split("@")[0]
        try:
            am_val = float(parsed.get("am") or 0.0)
        except (TypeError, ValueError):
            am_val = 0.0
        has_sig = bool(parsed.get("sign") or parsed.get("orgid"))

        tag_info = categorize_transaction(vpa, name)
        state["raw_qr"] = (
            raw_clean
            if is_uri
            else f"upi://pay?pa={vpa}&pn={urllib.parse.quote(name)}&mc=0000&mode=02"
        )
        state["payee_vpa"] = vpa
        state["payee_name"] = name
        state["is_signed"] = has_sig
        state["psp_warning"] = str(parsed.get("psp_warning") or "").strip()
        state["amount_str"] = f"{am_val:.2f}" if am_val > 0 else ""
        state["note"] = ""
        state["selected_cat_id"] = int(tag_info.get("category_id", 6))
        state["manual_error"] = ""
        _sync_manual_panel_ui(False)
        state["step"] = "VERIFY"
        render_step()
        hook = getattr(page, "_exptracker_on_scanner_step", None) if page is not None else None
        if callable(hook):
            hook("VERIFY", on_back_to_scan=_reset_to_scan, control=root_holder)
        return True

    def _on_gallery_file_picked(e):
        files = getattr(e, "files", None) or []
        if not files:
            return
        first = files[0]
        file_bytes = getattr(first, "bytes", None)
        file_path = getattr(first, "path", None)
        file_name = getattr(first, "name", "QR Image")
        source = file_bytes if file_bytes else file_path
        if not source:
            _notify(page, f"Selected '{file_name}', but image data was unavailable.", DANGER)
            return

        decoded_uri, diag_err = _decode_qr_source(source)
        if decoded_uri:
            _enter_verify_from_qr(decoded_uri)
        elif diag_err:
            _notify(page, f"QR scan issue ({file_name}): {diag_err}", DANGER)
        else:
            _notify(
                page,
                f"No UPI QR detected in '{file_name}'. Try a clearer screenshot or enter UPI ID.",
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

    # Hoist Android Camera creation & initialization so Flash / Sheet / Manual toggles
    # NEVER detach or re-create the native Camera preview (fixes Flash blackout)
    camera_control = None
    fc_mod = None
    cam_state = {
        "init_started": False,
        "initialized": False,
        "capturing": False,
        "toggling_flash": False,
        "autoscan_started": False,
    }
    try:
        import flet_camera as fc

        fc_mod = fc
        camera_control = fc.Camera(expand=True)
    except Exception:
        camera_control = None

    async def _decode_camera_frame(manual_trigger: bool = False) -> bool:
        if camera_control is None or not cam_state["initialized"]:
            return False
        if cam_state["capturing"] or cam_state["toggling_flash"]:
            return False
        cam_state["capturing"] = True
        pic_path_to_clean = ""
        try:
            pic = await camera_control.take_picture()
            if pic is None:
                return False

            # flet_camera.Camera.take_picture() returns encoded image bytes on Flet 1.0+
            if isinstance(pic, (bytes, bytearray, memoryview)):
                source = bytes(pic)
            elif getattr(pic, "bytes", None):
                source = bytes(pic.bytes)
            else:
                pic_path_to_clean = str(getattr(pic, "path", pic) or "")
                source = pic_path_to_clean

            if not source:
                return False

            decoded_uri, diag_err = await asyncio.to_thread(_decode_qr_source, source)
            if decoded_uri and state["step"] == "SCAN":
                if "upi://" in decoded_uri.lower() or "@" in decoded_uri:
                    return _enter_verify_from_qr(decoded_uri)
                elif manual_trigger:
                    _notify(page, "QR detected, but it is not a UPI payment QR.", WARN)
            elif manual_trigger:
                if diag_err:
                    _notify(page, f"Scanner diagnostic: {diag_err}", DANGER)
                else:
                    _notify(page, "No UPI QR detected. Align QR inside the emerald frame.", WARN)
            return False
        except Exception as exc:
            if manual_trigger:
                _notify(page, f"Camera capture error: {exc}", DANGER)
            return False
        finally:
            cam_state["capturing"] = False
            if pic_path_to_clean and os.path.exists(pic_path_to_clean):
                try:
                    os.remove(pic_path_to_clean)
                except Exception:
                    pass

    async def _auto_scan_loop():
        if cam_state["autoscan_started"]:
            return
        cam_state["autoscan_started"] = True
        try:
            while page is not None and getattr(page, "_scanner_session_token", None) is session_token:
                await asyncio.sleep(1.0)
                if getattr(page, "_scanner_session_token", None) is not session_token:
                    break
                if (
                    state["step"] == "SCAN"
                    and not state["show_manual"]
                    and not state["sheet_expanded"]
                    and cam_state["initialized"]
                    and not cam_state["capturing"]
                    and not cam_state["toggling_flash"]
                    and _is_scanner_tab_active(page)
                ):
                    await _decode_camera_frame(manual_trigger=False)
        finally:
            cam_state["autoscan_started"] = False

    async def _init_android_camera():
        if camera_control is None or fc_mod is None or page is None or cam_state["init_started"]:
            return
        cam_state["init_started"] = True
        try:
            cams = await camera_control.get_available_cameras()
            if cams:
                preset = getattr(fc_mod.ResolutionPreset, "MEDIUM", None) or getattr(
                    fc_mod.ResolutionPreset, "HIGH", None
                )
                await camera_control.initialize(
                    description=cams[0],
                    resolution_preset=preset,
                )
                cam_state["initialized"] = True
                if scan_refs.get("scan_status_txt") is not None:
                    scan_refs["scan_status_txt"].value = "Auto-scanning QR..."
                page.update()
                if hasattr(page, "run_task"):
                    page.run_task(_auto_scan_loop)
        except Exception:
            cam_state["init_started"] = False
            cam_state["initialized"] = False

    if camera_control is not None and page is not None and hasattr(page, "run_task"):
        try:
            page.run_task(_init_android_camera)
        except Exception:
            pass

    async def _capture_and_decode_camera(e=None):
        await _decode_camera_frame(manual_trigger=True)

    # ------------------------------------------------------------------------
    # STEP 1: PERSISTENT LIVE CAMERA VIEWFINDER + EXPANDABLE SAVED PAYEES SHEET
    # ------------------------------------------------------------------------
    def _build_scan_step_once() -> ft.Control:
        def _on_manual_change(e):
            state["manual_vpa"] = e.control.value or ""
            if state["manual_error"]:
                _set_manual_error("")

        manual_tf = ft.TextField(
            label="Enter UPI ID (e.g. name@okaxis)",
            value=state["manual_vpa"],
            text_size=13,
            height=46,
            color=TEXT,
            bgcolor=BG,
            border_color=BORDER,
            focused_border_color=PRIMARY,
            cursor_color=PRIMARY,
            on_change=_on_manual_change,
            on_submit=lambda e: _enter_verify_from_qr(manual_tf.value, from_manual=True),
        )
        manual_err_txt = ft.Text(
            "",
            size=11,
            color=DANGER,
            weight=ft.FontWeight.W_600,
            visible=False,
        )
        scan_refs["manual_tf"] = manual_tf
        scan_refs["manual_err_txt"] = manual_err_txt

        scan_status_txt = ft.Text(
            "Starting camera..." if camera_control is not None else "Point camera at any UPI QR",
            size=10,
            weight=ft.FontWeight.W_600,
            color=PRIMARY if camera_control is not None else MUTED,
        )
        scan_refs["scan_status_txt"] = scan_status_txt

        brackets_overlay = ft.Container(
            padding=_pad(12, 12, 12, 12),
            expand=True,
            content=ft.Column(
                [
                    ft.Row(
                        [_corner_bracket(True, True), _corner_bracket(True, False)],
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    ),
                    ft.Container(
                        padding=_pad(10, 4, 10, 4),
                        bgcolor="#AA010a07" if camera_control is not None else "transparent",
                        border_radius=12,
                        content=ft.Column(
                            (
                                [scan_status_txt]
                                if camera_control is not None
                                else [
                                    ft.Icon(ft.Icons.QR_CODE_SCANNER, size=44, color=PRIMARY),
                                    ft.Text("Align UPI QR inside frame", size=12, weight=ft.FontWeight.W_600, color=TEXT),
                                    scan_status_txt,
                                ]
                            ),
                            spacing=4,
                            horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                        ),
                    ),
                    ft.Row(
                        [_corner_bracket(False, True), _corner_bracket(False, False)],
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    ),
                ],
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                expand=True,
            ),
        )

        # Aspect-ratio-correct 3:4 portrait camera preview with centered Stack overlay
        viewfinder_content = (
            ft.Stack(
                [
                    ft.Container(content=camera_control, alignment=_center_align(), expand=True),
                    brackets_overlay,
                ],
                alignment=_center_align(),
                expand=True,
            )
            if camera_control is not None
            else brackets_overlay
        )

        clip_hard = getattr(ft.ClipBehavior, "HARD_EDGE", None)
        viewfinder_frame = ft.Container(
            width=210,
            height=280,  # Exact 3:4 portrait aspect ratio (no stretching)
            bgcolor=BG,
            border=_border(BORDER, 1.0),
            border_radius=16,
            clip_behavior=clip_hard,
            padding=_pad(0, 0, 0, 0),
            alignment=_center_align(),
            on_click=_capture_and_decode_camera if camera_control is not None else None,
            content=viewfinder_content,
        )
        scan_refs["viewfinder_frame"] = viewfinder_frame

        # Build mutable Flash & UPI ID pills (updated in-place without rebuilding Camera)
        flash_icon = ft.Icon(ft.Icons.FLASHLIGHT_OFF, size=15, color=PRIMARY)
        flash_label = ft.Text("Flash", size=11, weight=ft.FontWeight.W_600, color=TEXT, no_wrap=True)
        scan_refs["flash_icon"] = flash_icon
        scan_refs["flash_label"] = flash_label

        def _sync_flash_pill():
            on = state["flash_on"]
            flash_icon.icon = ft.Icons.FLASHLIGHT_ON if on else ft.Icons.FLASHLIGHT_OFF
            flash_icon.color = BG if on else PRIMARY
            flash_label.color = BG if on else TEXT
            flash_pill.bgcolor = PRIMARY if on else CARD
            flash_pill.border = _border(PRIMARY if on else BORDER, 1.0)
            if scan_status_txt is not None:
                if camera_control is not None:
                    scan_status_txt.value = "Flash ON • Auto-scanning" if on else "Auto-scanning QR..."
                else:
                    scan_status_txt.value = "Flash ON • Live Camera Ready" if on else "Point camera at any UPI QR"
                scan_status_txt.color = PRIMARY if (on or camera_control is not None) else MUTED

        async def toggle_flash(e):
            if cam_state["toggling_flash"]:
                return
            cam_state["toggling_flash"] = True
            target_on = not state["flash_on"]
            try:
                if camera_control is not None and fc_mod is not None and cam_state["initialized"]:
                    mode = fc_mod.FlashMode.TORCH if target_on else fc_mod.FlashMode.OFF
                    await camera_control.set_flash_mode(mode)
                state["flash_on"] = target_on
                _sync_flash_pill()
                if page is not None:
                    page.update()
            except Exception:
                _notify(page, "Flash toggle unavailable on this camera.", WARN)
            finally:
                cam_state["toggling_flash"] = False

        flash_pill = ft.Container(
            content=ft.Row(
                [flash_icon, flash_label],
                spacing=5,
                alignment=ft.MainAxisAlignment.CENTER,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            ),
            height=36,
            padding=_pad(10, 0, 10, 0),
            bgcolor=CARD,
            border=_border(BORDER, 1.0),
            border_radius=10,
            on_click=toggle_flash,
            expand=True,
            alignment=_center_align(),
        )
        scan_refs["flash_pill"] = flash_pill

        upi_icon = ft.Icon(ft.Icons.KEYBOARD, size=15, color=PRIMARY)
        upi_label = ft.Text("UPI ID", size=11, weight=ft.FontWeight.W_600, color=TEXT, no_wrap=True)
        scan_refs["upi_icon"] = upi_icon
        scan_refs["upi_label"] = upi_label

        def toggle_manual(e):
            new_show = not state["show_manual"]
            _sync_manual_panel_ui(new_show)
            if not new_show:
                _set_manual_error("")
            elif page is not None:
                page.update()

        upi_pill = ft.Container(
            content=ft.Row(
                [upi_icon, upi_label],
                spacing=5,
                alignment=ft.MainAxisAlignment.CENTER,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            ),
            height=36,
            padding=_pad(10, 0, 10, 0),
            bgcolor=CARD,
            border=_border(BORDER, 1.0),
            border_radius=10,
            on_click=toggle_manual,
            expand=True,
            alignment=_center_align(),
        )
        scan_refs["upi_pill"] = upi_pill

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

        gallery_pill = ft.Container(
            content=ft.Row(
                [
                    ft.Icon(ft.Icons.PHOTO_LIBRARY_OUTLINED, size=15, color=PRIMARY),
                    ft.Text("Gallery", size=11, weight=ft.FontWeight.W_600, color=TEXT, no_wrap=True),
                ],
                spacing=5,
                alignment=ft.MainAxisAlignment.CENTER,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            ),
            height=36,
            padding=_pad(10, 0, 10, 0),
            bgcolor=CARD,
            border=_border(BORDER, 1.0),
            border_radius=10,
            on_click=on_gallery_qr,
            expand=True,
            alignment=_center_align(),
        )

        floating_controls = ft.Row([flash_pill, gallery_pill, upi_pill], spacing=8)

        card_items = [viewfinder_frame]
        if camera_control is not None:
            card_items.append(
                ft.Text(
                    "Auto-scans automatically • Tap frame to scan now",
                    size=10,
                    color=MUTED,
                    text_align=ft.TextAlign.CENTER,
                )
            )
        card_items.append(floating_controls)

        viewfinder_card = ft.Container(
            expand=True,
            bgcolor=CARD,
            border=_border(BORDER, 1.0),
            border_radius=16,
            alignment=_center_align(),
            padding=_pad(12, 12, 12, 12),
            content=ft.Column(
                card_items,
                spacing=8,
                alignment=ft.MainAxisAlignment.CENTER,
                horizontal_alignment=ft.CrossAxisAlignment.CENTER,
            ),
        )
        scan_refs["viewfinder_card"] = viewfinder_card

        manual_panel = ft.Container(
            visible=False,
            padding=_pad(12, 10, 12, 10),
            bgcolor=CARD,
            border=_border(PRIMARY, 1.0),
            border_radius=12,
            content=ft.Column(
                [
                    manual_tf,
                    manual_err_txt,
                    _primary_btn(
                        "Verify & Continue",
                        lambda e: _enter_verify_from_qr(manual_tf.value, from_manual=True),
                        height=42,
                    ),
                ],
                spacing=6,
            ),
        )
        scan_refs["manual_panel"] = manual_panel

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
                                bgcolor=BG,
                                border=_border(PRIMARY, 1.0),
                                border_radius=21,
                                alignment=_center_align(),
                                content=ft.Text(p_name[:1].upper(), size=15, weight=ft.FontWeight.BOLD, color=PRIMARY),
                            ),
                            ft.Text(short_name, size=10, color=TEXT, text_align=ft.TextAlign.CENTER, max_lines=1),
                        ],
                        spacing=4,
                        horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                    ),
                )
            )

        sheet_toggle_txt = ft.Text("Expand", size=10, color=PRIMARY, weight=ft.FontWeight.W_600)
        scan_refs["sheet_toggle_txt"] = sheet_toggle_txt

        def toggle_sheet(e):
            state["sheet_expanded"] = not state["sheet_expanded"]
            exp = state["sheet_expanded"]
            sheet_toggle_txt.value = "Collapse" if exp else "Expand"
            _sync_viewfinder_size()
            viewfinder_card.expand = not exp
            bottom_sheet.expand = exp
            if page is not None:
                page.update()

        bottom_sheet = ft.Container(
            padding=_pad(12, 8, 12, 10),
            bgcolor=CARD,
            border=_border(BORDER, 1.0),
            border_radius=16,
            expand=False,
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
                            ft.Container(content=sheet_toggle_txt, on_click=toggle_sheet),
                        ],
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    ),
                    ft.Row(controls=payee_avatars, spacing=8, scroll=ft.ScrollMode.AUTO),
                ],
                spacing=8,
            ),
        )
        scan_refs["bottom_sheet"] = bottom_sheet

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
            focused_border_color=PRIMARY,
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
            focused_border_color=PRIMARY,
            border_radius=10,
            on_change=lambda e: state.__setitem__("note", e.control.value or ""),
        )

        anomaly_banner.padding = _pad(12, 8, 12, 8)
        anomaly_banner.bgcolor = CARD
        anomaly_banner.border = _border(DANGER, 1.0)
        anomaly_banner.border_radius = 10

        def on_back(e):
            _reset_to_scan(notify_shell=True)

        def on_pay_via_upi(e):
            amt_val = _parse_amt(amt_tf.value)
            if amt_val <= 0:
                _notify(page, "Enter a valid amount greater than ₹0.", DANGER)
                return
            if page is not None:
                setattr(page, "_pending_category_override", (vpa.lower(), state["selected_cat_id"], cat_name))
            try:
                flow = initiate_upi_intent_flow(state["raw_qr"], amt_val)
                if flow.get("psp_warning") and not state["psp_warning"]:
                    state["psp_warning"] = str(flow["psp_warning"]).strip()
                    _notify(page, state["psp_warning"], WARN)
                launch_upi_intent(flow["intent_uri"], page=page, internal_id=flow["internal_id"])
            except ValueError as exc:
                _notify(page, str(exc) or "Invalid UPI payment details.", DANGER)
                return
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
                        bgcolor=BG,
                        border=_border(PRIMARY, 1.0),
                        border_radius=20,
                        alignment=_center_align(),
                        content=ft.Text(name[:1].upper() if name else "M", size=15, weight=ft.FontWeight.BOLD, color=PRIMARY),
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
                        content=ft.Text(cat_name, size=10, weight=ft.FontWeight.W_600, color=PRIMARY, no_wrap=True),
                        bgcolor=BG,
                        border=_border(BORDER, 1.0),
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

        psp_warning_text = str(state.get("psp_warning") or "").strip()
        psp_warning_banner = (
            ft.Container(
                padding=_pad(12, 8, 12, 8),
                bgcolor=CARD,
                border=_border(WARN, 1.0),
                border_radius=10,
                content=ft.Row(
                    [
                        ft.Icon(ft.Icons.INFO_OUTLINE, size=16, color=WARN),
                        ft.Text(
                            psp_warning_text,
                            size=11,
                            weight=ft.FontWeight.W_600,
                            color=WARN,
                            expand=True,
                        ),
                    ],
                    spacing=8,
                ),
            )
            if psp_warning_text
            else ft.Container(visible=False)
        )

        amount_stage = ft.Container(
            padding=_pad(0, 14, 0, 14),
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
                psp_warning_banner,
                category_picker_strip,
                amount_stage,
                pay_cta,
            ],
            spacing=10,
            scroll=ft.ScrollMode.AUTO,
            expand=True,
        )

    # Mount Step 1 once inside a persistent wrapper so toggling Step 1 <-> Step 2
    # or Flash/Manual/Sheet NEVER tears down the native Android Camera texture
    scan_step_container = ft.Container(content=_build_scan_step_once(), expand=True, visible=True)
    verify_step_container = ft.Container(expand=True, visible=False)
    scan_refs["scan_step_root"] = scan_step_container
    scan_refs["verify_step_holder"] = verify_step_container

    root_holder.content = ft.Column(
        [scan_step_container, verify_step_container],
        spacing=0,
        expand=True,
    )

    def _reset_to_scan(notify_shell: bool = True) -> None:
        if page is not None and hasattr(page, "_pending_category_override"):
            setattr(page, "_pending_category_override", None)
        state["step"] = "SCAN"
        render_step()
        if notify_shell:
            hook = getattr(page, "_exptracker_on_scanner_step", None) if page is not None else None
            if callable(hook):
                hook("SCAN")

    def render_step() -> None:
        is_scan = state["step"] == "SCAN"
        scan_step_container.visible = is_scan
        verify_step_container.visible = not is_scan
        if not is_scan:
            verify_step_container.content = _build_verify_step()
        else:
            verify_step_container.content = None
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

    # 1. Verify strict VPA validation (P0: bad@x, a..b@upi, bad, sas must fail cleanly with zero @oksbi auto-append)
    for bad_vpa in ("", "bad", "sas", "bad@x", "a..b@upi", "user@@upi", "a@b", "bad vpa@upi"):
        ok, err = _validate_vpa_strict(bad_vpa)
        assert not ok and bool(err), f"Invalid VPA '{bad_vpa}' should be rejected!"

    for good_vpa in ("chaipoint@icici", "sumit-404@jio", "dmrc.metro@axis", "9876543210@ybl"):
        ok, err = _validate_vpa_strict(good_vpa)
        assert ok and not err, f"Valid VPA '{good_vpa}' was rejected: {err}"

    # 2. Verify signed UPI 2.0 URI preservation
    sample_qr = TEST_QR_PRESETS[0][1]
    parsed = parse_upi_uri(sample_qr)
    assert parsed.get("pa") == "chaipoint@icici", f"parse_upi_uri failed: {parsed}"

    built_uri = build_signed_upi_uri(sample_qr, 250.0)
    assert "mc=5411" in built_uri and "sign=MEYCIQC3x..." in built_uri, "Signed QR params must be preserved!"
    assert "am=250.00" in built_uri and "cu=INR" in built_uri, "Amount and INR currency must be injected!"

    # 3. Verify Flet control build + real Saved Payees from SQLite
    payees = _fetch_saved_payees()
    assert len(payees) > 0, "Expected non-empty saved payees from seeded SQLite DB!"

    scanner_ctrl = build_scanner_view(None)
    assert isinstance(scanner_ctrl, ft.Control), "build_scanner_view must return an ft.Control!"

    print(
        f"[PASS] M1-C3 Scanner & Verify View Verified! "
        f"Saved Payees={len(payees)} | Signed URI={built_uri}"
    )