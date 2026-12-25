"""
Automated Expenditure Tracker - Backend UPI Intent & State Preserver Bridge
Module: src/backend/upi_bridge.py
Owner: Anuj Kushwaha (Backend Developer)
Milestone: M1 Cycle 3 (#85 — Part of #83)
Branch: feature/m1-c3-upi-return-psp

Responsibilities:
1. Strict VPA syntax pre-check (user@handle) + non-blocking known-PSP handle check
   (flags unrecognized handles like abc@rty without blocking valid custom VPAs).
2. NPCI UPI 2.0 Signed Deep Link generation (preserves mc, sign, orgid, tr, mode, tid).
3. Hybrid Android UPI Launcher & Hardened 1-Tap Fallback:
   - Tries native Android startActivityForResult (via PyJNIus) WITHOUT FLAG_ACTIVITY_NEW_TASK
     so Android delivers onActivityResult when supported, capturing launch-path diagnostics.
   - Falls back cleanly to Flet 0.80+/1.0+ async LaunchMode.EXTERNAL_APPLICATION launcher.
   - Hardens the debounced, non-blocking RESUMED lifecycle guard (tracks background pause
     + DB pending-row fallback) so Android 13 / MIUI devices (e.g. Redmi 10) that stay inside
     the UPI app always surface the 1-Tap Confirm popup cleanly once on manual return.
4. Atomic rollback on failure/cancel/invalid VPA: commits to transactions / merchant_tags
   only on confirmed payment.
"""

import asyncio
import inspect
import os
import re
import sqlite3
import threading
import time
from typing import Any, Callable, Dict, Optional
from urllib.parse import parse_qsl, quote, urlencode, urlsplit, urlunsplit

try:
    from src.db.database import (
        DB_FILE,
        create_pending_txn,
        get_unresolved_pending,
        init_db,
        resolve_pending_txn,
        validate_vpa_syntax,
    )
except ImportError:
    try:
        from src.contracts import (
            create_pending_txn,
            ensure_db_ready,
            get_unresolved_pending,
            resolve_pending_txn,
        )
        DB_FILE = "tracker_dev.db"
        init_db = ensure_db_ready
    except ImportError:
        DB_FILE = "tracker_dev.db"
        create_pending_txn = None
        get_unresolved_pending = None
        init_db = None
        resolve_pending_txn = None

    _FALLBACK_VPA_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,63}@[a-zA-Z0-9][a-zA-Z0-9.-]{0,30}[a-zA-Z0-9]$")

    def validate_vpa_syntax(vpa: str) -> bool:
        cleaned = (vpa or "").strip()
        if not cleaned or ".." in cleaned or " " in cleaned:
            return False
        return bool(_FALLBACK_VPA_RE.match(cleaned))


UPI_APP_PACKAGES: Dict[str, str] = {
    "gpay": "com.google.android.apps.nbu.paisa.user",
    "google pay": "com.google.android.apps.nbu.paisa.user",
    "phonepe": "com.phonepe.app",
    "paytm": "net.one97.paytm",
    "bhim": "in.org.npci.upiapp",
    "jiofinance": "com.jio.jiofinance",
    "navi": "com.naviapp",
}

# Curated NPCI / Indian PSP handle set for non-blocking typo warnings.
# Never used to hard-block valid custom/merchant handles.
KNOWN_UPI_PSP_HANDLES = frozenset({
    # Major UPI apps
    "okaxis", "okhdfcbank", "okicici", "oksbi",
    "ybl", "ibl", "axl",
    "paytm", "ptyes", "ptaxis", "ptsbi", "pthdfc",
    "upi", "jio", "jiopay",
    "apl", "rapl", "yapl",
    "naviaxis", "superyes", "jupiteraxis", "sliceaxis", "cred",
    "fampay", "fam", "freecharge", "ikwik", "pingpay",
    "waicici", "wahdfcbank", "waaxis", "wasbi",
    # Major Indian banks
    "airtel", "airtelpaymentsbank", "postbank",
    "sbi", "hdfcbank", "icici", "axisbank", "axisb",
    "kotak", "kotak811", "kmb", "indus",
    "yesbank", "yesg", "yespay", "rbl",
    "idfcbank", "idfcfirst", "federal", "fed",
    "barodampay", "bob", "pnb", "cnrb", "canarabank",
    "unionbank", "indianbank", "iob", "uco", "centralbank", "mahb", "boi",
    "aubank", "hsbc", "citi", "sc", "db", "dbs", "equitas", "bandhan", "ujjivan",
})

UPI_ACTIVITY_REQUEST_CODE = 10074

_LAST_DISPATCHED_INTENT: Dict[str, Any] = {
    "internal_id": None,
    "intent_uri": None,
    "platform": "desktop",
    "launch_reason": "",
    "launched_at": None,
    "awaiting_return": False,
    "saw_background_pause": False,
    "auto_resolved_ids": set(),
    "last_upi_status": None,
    "requires_1tap_fallback": False,
}

_RESUME_LOCK = threading.Lock()
_LAST_RESUME_TS = 0.0
_RESUME_COOLDOWN_SEC = 1.0


def validate_upi_vpa(vpa: str) -> bool:
    """Public VPA syntax validator (user@handle) for UI/backend pre-checks."""
    return validate_vpa_syntax(vpa)


def check_vpa_psp_handle(vpa: str) -> Dict[str, Any]:
    """
    Non-blocking check for whether a syntactically valid VPA uses a commonly
    recognized Indian UPI PSP handle (flags typos like abc@rty without blocking
    valid custom/merchant VPAs like modx@ptyes or sum-404@jio).
    """
    cleaned = (vpa or "").strip().lower()
    if not validate_vpa_syntax(cleaned) or "@" not in cleaned:
        return {
            "vpa": cleaned,
            "is_valid_syntax": False,
            "psp_handle": "",
            "is_known_psp": False,
            "warning": None,
        }
    handle = cleaned.rsplit("@", 1)[1].strip()
    is_known = handle in KNOWN_UPI_PSP_HANDLES
    warning = None if is_known else (
        f"Unrecognized UPI handle '@{handle}'. Double-check before paying (valid custom VPAs can still proceed)."
    )
    return {
        "vpa": cleaned,
        "is_valid_syntax": True,
        "psp_handle": handle,
        "is_known_psp": is_known,
        "warning": warning,
    }


def get_last_launch_diagnostics() -> Dict[str, Any]:
    """Returns a snapshot of the latest UPI launch path and fallback diagnostics."""
    return {
        "internal_id": _LAST_DISPATCHED_INTENT.get("internal_id"),
        "platform": _LAST_DISPATCHED_INTENT.get("platform"),
        "launch_reason": _LAST_DISPATCHED_INTENT.get("launch_reason"),
        "launched_at": _LAST_DISPATCHED_INTENT.get("launched_at"),
        "awaiting_return": bool(_LAST_DISPATCHED_INTENT.get("awaiting_return", False)),
        "last_upi_status": _LAST_DISPATCHED_INTENT.get("last_upi_status"),
        "requires_1tap_fallback": bool(_LAST_DISPATCHED_INTENT.get("requires_1tap_fallback", False)),
    }


def parse_upi_uri(raw_uri: str) -> Dict[str, Any]:
    """
    Parses a raw UPI deep-link URI or shorthand VPA address into structured fields.
    Preserves NPCI UPI 2.0 parameters: pa, pn, am, cu, mc, tr, tid, sign, orgid, mode.
    Also attaches non-blocking PSP handle metadata (psp_handle, is_known_psp, psp_warning).
    """
    cleaned = (raw_uri or "").strip()
    if not cleaned:
        raise ValueError("UPI URI or VPA cannot be empty")

    if not cleaned.lower().startswith("upi://pay"):
        if "@" in cleaned and "://" not in cleaned:
            vpa = cleaned.split("?")[0].strip()
            if not validate_vpa_syntax(vpa):
                raise ValueError(f"Invalid UPI VPA syntax: {vpa!r}. Expected user@handle.")
            name = vpa.split("@")[0].replace(".", " ").replace("_", " ").title()
            psp = check_vpa_psp_handle(vpa)
            return {
                "pa": vpa,
                "pn": name or "Merchant",
                "am": None,
                "cu": "INR",
                "mc": None,
                "tr": None,
                "tid": None,
                "sign": None,
                "orgid": None,
                "mode": "00",
                "psp_handle": psp["psp_handle"],
                "is_known_psp": psp["is_known_psp"],
                "psp_warning": psp["warning"],
                "raw_params": {"pa": vpa, "pn": name or "Merchant", "cu": "INR"},
            }
        cleaned = f"upi://pay?pa={cleaned}&pn=Merchant"

    parts = urlsplit(cleaned)
    query_tuples = parse_qsl(parts.query, keep_blank_values=True)
    raw_params = {k: v for k, v in query_tuples}

    parsed_am = None
    if raw_params.get("am"):
        try:
            parsed_am = float(raw_params["am"])
        except ValueError:
            parsed_am = None

    payee_vpa = raw_params.get("pa", "").strip()
    payee_name = raw_params.get("pn", "").strip()
    if not payee_name and payee_vpa:
        payee_name = payee_vpa.split("@")[0].replace(".", " ").replace("_", " ").title()
    psp = check_vpa_psp_handle(payee_vpa)

    return {
        "pa": payee_vpa,
        "pn": payee_name or "Merchant",
        "am": parsed_am,
        "cu": raw_params.get("cu", "INR"),
        "mc": raw_params.get("mc"),
        "tr": raw_params.get("tr"),
        "tid": raw_params.get("tid"),
        "sign": raw_params.get("sign"),
        "orgid": raw_params.get("orgid"),
        "mode": raw_params.get("mode", "00"),
        "psp_handle": psp["psp_handle"],
        "is_known_psp": psp["is_known_psp"],
        "psp_warning": psp["warning"],
        "raw_params": raw_params,
    }


def build_signed_upi_uri(raw_qr_uri: str, amount: float) -> str:
    """
    Builds a canonical NPCI UPI 2.0 payment URI preserving signed merchant parameters intact.
    Preserves mc, sign, orgid, tr, tid, mode verbatim while injecting am (2 decimals) and cu=INR.
    """
    if float(amount) <= 0:
        raise ValueError(f"Transaction amount must be strictly positive (> 0), got: {amount}")

    raw_cleaned = (raw_qr_uri or "").strip()
    if not raw_cleaned:
        raise ValueError("raw_qr_uri cannot be empty")

    if not raw_cleaned.lower().startswith("upi://pay"):
        if not validate_vpa_syntax(raw_cleaned.split("?")[0]):
            raise ValueError(f"Invalid UPI VPA syntax: {raw_cleaned!r}")
        raw_cleaned = f"upi://pay?pa={raw_cleaned}&pn=Merchant"

    parts = urlsplit(raw_cleaned)
    params = parse_qsl(parts.query, keep_blank_values=True)

    updated_params = []
    seen_am = False
    seen_cu = False
    pa_val = ""

    for k, v in params:
        k_lower = k.lower()
        if k_lower == "pa":
            pa_val = v.strip()
            updated_params.append((k, pa_val))
        elif k_lower == "am":
            updated_params.append(("am", f"{float(amount):.2f}"))
            seen_am = True
        elif k_lower == "cu":
            updated_params.append(("cu", "INR"))
            seen_cu = True
        else:
            updated_params.append((k, v))

    if not validate_vpa_syntax(pa_val):
        raise ValueError(f"Invalid or missing payee VPA (pa) in URI: {pa_val!r}")

    if not seen_am:
        updated_params.append(("am", f"{float(amount):.2f}"))
    if not seen_cu:
        updated_params.append(("cu", "INR"))

    new_query = urlencode(updated_params, quote_via=quote, safe="@/:=")
    return urlunsplit((parts.scheme or "upi", parts.netloc or "pay", parts.path, new_query, parts.fragment))


def parse_upi_response_string(response_str: str) -> Dict[str, Any]:
    """
    Parses standard NPCI UPI intent response extras returned by Android startActivityForResult:
    e.g. 'txnId=UPI123456&responseCode=00&Status=SUCCESS&txnRef=TR998877&ApprovalRefNo=412345'

    Status mapping:
    - SUCCESS (or responseCode=00 without failure): status='RESOLVED', upi_status='SUCCESS', requires_1tap_fallback=False
    - FAILURE / FAILED / CANCELLED / DECLINED:     status='CANCELLED', upi_status='FAILURE', requires_1tap_fallback=False
    - SUBMITTED:                                   status='PENDING', upi_status='SUBMITTED', requires_1tap_fallback=True
    - Empty / missing status:                      status='PENDING', upi_status='UNKNOWN', requires_1tap_fallback=True
    """
    raw = (response_str or "").strip()
    if not raw:
        return {
            "status": "PENDING",
            "upi_status": "UNKNOWN",
            "is_success": False,
            "requires_1tap_fallback": True,
            "txn_id": None,
            "response_code": "",
            "raw": "",
        }

    query_part = raw.split("?", 1)[1] if "?" in raw else raw
    kv = {k.strip().lower(): v.strip() for k, v in parse_qsl(query_part, keep_blank_values=True)}

    status_raw = kv.get("status", "").upper()
    resp_code = kv.get("responsecode", "")
    txn_id = kv.get("txnid") or kv.get("approvalrefno") or kv.get("txnref") or None

    is_failure = status_raw in ("FAILURE", "FAILED", "CANCELLED", "DECLINED", "SUBMITTED_FAILED")
    is_submitted = status_raw == "SUBMITTED"
    is_success = (status_raw == "SUCCESS") or (resp_code == "00" and not is_failure and not is_submitted)

    if is_success:
        norm_status = "RESOLVED"
        upi_status = "SUCCESS"
        requires_fallback = False
    elif is_failure:
        norm_status = "CANCELLED"
        upi_status = "FAILURE"
        requires_fallback = False
    elif is_submitted:
        norm_status = "PENDING"
        upi_status = "SUBMITTED"
        requires_fallback = True
    else:
        norm_status = "PENDING"
        upi_status = "UNKNOWN"
        requires_fallback = True

    return {
        "status": norm_status,
        "upi_status": upi_status,
        "is_success": is_success,
        "requires_1tap_fallback": requires_fallback,
        "txn_id": txn_id,
        "response_code": resp_code,
        "raw": raw,
    }


def _is_mobile_platform(page: Optional[Any] = None) -> bool:
    """Detects whether the current runtime is Android or iOS."""
    if page is not None:
        plat = str(getattr(page, "platform", "")).lower()
        if "android" in plat or "ios" in plat:
            return True
    if os.environ.get("ANDROID_ARGUMENT") or os.environ.get("ANDROID_ROOT") or os.environ.get("FLET_APP_STORAGE_DATA"):
        return True
    return False


def _schedule_flet_coroutine(coro: Any, page: Optional[Any] = None, on_error: Optional[Callable[[Exception], None]] = None) -> bool:
    """Safely schedules a Flet 0.80+/1.0+ async coroutine via page.run_task or asyncio."""
    if page is not None and hasattr(page, "run_task") and callable(page.run_task):
        async def _runner():
            try:
                return await coro
            except Exception as exc:
                print(f"[UPI Bridge Async Guard] Coroutine failed cleanly: {exc}")
                if callable(on_error):
                    try:
                        on_error(exc)
                    except Exception:
                        pass
                return None

        page.run_task(_runner)
        return True

    try:
        loop = asyncio.get_running_loop()
        loop.create_task(coro)
        return True
    except RuntimeError:
        try:
            asyncio.run(coro)
            return True
        except Exception:
            try:
                coro.close()
            except Exception:
                pass
            return False


def _notify_launch_error(page: Optional[Any], message: str) -> None:
    """Displays a non-blocking error SnackBar if async UPI launch fails on Android."""
    if page is None:
        return
    try:
        import flet as ft  # type: ignore

        snack = ft.SnackBar(
            content=ft.Text(message, color="#FFFFFF", size=12),
            bgcolor="#EF4444",
            open=True,
        )
        if hasattr(page, "overlay"):
            page.overlay.append(snack)
        if hasattr(page, "update"):
            page.update()
    except Exception:
        pass


def _get_external_launch_mode() -> Any:
    """Returns ft.LaunchMode.EXTERNAL_APPLICATION when available on Flet 0.80+/1.0+."""
    try:
        import flet as ft  # type: ignore

        launch_mode_enum = getattr(ft, "LaunchMode", None)
        return getattr(launch_mode_enum, "EXTERNAL_APPLICATION", None) if launch_mode_enum else None
    except Exception:
        return None


def _launch_via_flet(intent_uri: str, page: Optional[Any] = None) -> bool:
    """
    Invokes Flet's page.launch_url(intent_uri) or ft.UrlLauncher().launch_url(intent_uri),
    preferring LaunchMode.EXTERNAL_APPLICATION on Flet 0.80+/1.0+ so Android 13 / MIUI
    opens external UPI apps cleanly instead of stalling in an in-app view.
    """
    ext_mode = _get_external_launch_mode()

    def _on_async_err(exc: Exception) -> None:
        _LAST_DISPATCHED_INTENT["platform"] = "mobile_launch_failed"
        _LAST_DISPATCHED_INTENT["launch_reason"] = f"flet_async_error: {exc}"
        _LAST_DISPATCHED_INTENT["awaiting_return"] = False
        _notify_launch_error(page, f"No UPI app found or launch blocked: {exc}")

    if page is not None and hasattr(page, "launch_url") and callable(page.launch_url):
        try:
            if ext_mode is not None:
                res = page.launch_url(intent_uri, mode=ext_mode)
            else:
                res = page.launch_url(intent_uri)
        except TypeError:
            res = page.launch_url(intent_uri)
        if inspect.iscoroutine(res):
            return _schedule_flet_coroutine(res, page=page, on_error=_on_async_err)
        return True if res is None else bool(res)

    try:
        import flet as ft  # type: ignore

        url_launcher_cls = getattr(ft, "UrlLauncher", None)
        if url_launcher_cls is not None:
            launcher = url_launcher_cls()
            if hasattr(launcher, "launch_url") and callable(launcher.launch_url):
                try:
                    if ext_mode is not None:
                        res = launcher.launch_url(intent_uri, mode=ext_mode)
                    else:
                        res = launcher.launch_url(intent_uri)
                except TypeError:
                    res = launcher.launch_url(intent_uri)

                if inspect.iscoroutine(res):
                    return _schedule_flet_coroutine(res, page=page, on_error=_on_async_err)
                return True if res is None else bool(res)
    except Exception as exc:
        _LAST_DISPATCHED_INTENT["launch_reason"] = f"flet_launcher_error: {exc}"
        print(f"[UPI Bridge Flet Launcher Error] {exc}")

    return False


def _dispatch_result_to_flet_loop(
    internal_id: int,
    response_str: str,
    db_path: str = DB_FILE,
    page: Optional[Any] = None,
    on_result: Optional[Callable[[Dict[str, Any]], None]] = None,
) -> Dict[str, Any]:
    """
    Processes startActivityForResult response and marshals any UI callback onto Flet's loop
    so Android's onActivityResult thread never deadlocks the UI.
    """
    res = handle_upi_return_callback(internal_id=internal_id, response_str=response_str, db_path=db_path)
    if res.get("auto_resolved"):
        _LAST_DISPATCHED_INTENT["auto_resolved_ids"].add(internal_id)
    _LAST_DISPATCHED_INTENT["last_upi_status"] = res.get("upi_status")

    if callable(on_result):
        if page is not None and hasattr(page, "run_task") and callable(page.run_task):
            async def _notify_ui():
                await asyncio.sleep(0.1)
                on_result(res)

            page.run_task(_notify_ui)
        else:
            try:
                on_result(res)
            except Exception:
                pass
    return res


def _launch_via_android_activity_result(
    intent_uri: str,
    internal_id: Optional[int] = None,
    preferred_app: Optional[str] = None,
    db_path: str = DB_FILE,
    page: Optional[Any] = None,
    on_result: Optional[Callable[[Dict[str, Any]], None]] = None,
) -> bool:
    """
    Attempts native Android startActivityForResult via PyJNIus so explicit
    SUCCESS / FAILURE / SUBMITTED intent extras are captured automatically.
    Explicitly avoids FLAG_ACTIVITY_NEW_TASK (which cancels onActivityResult on
    Android 13 / MIUI) and records the exact fallback reason if unavailable.
    """
    try:
        from jnius import autoclass  # type: ignore
        from android import activity as android_activity  # type: ignore

        PythonActivity = autoclass("org.kivy.android.PythonActivity")
        Intent = autoclass("android.content.Intent")
        Uri = autoclass("android.net.Uri")

        current_activity = getattr(PythonActivity, "mActivity", None)
        if current_activity is None:
            _LAST_DISPATCHED_INTENT["launch_reason"] = "native_no_active_activity"
            return False

        intent = Intent(Intent.ACTION_VIEW, Uri.parse(intent_uri))
        if preferred_app:
            pkg = UPI_APP_PACKAGES.get(preferred_app.strip().lower())
            if pkg:
                intent.setPackage(pkg)

        def _on_activity_result(request_code: int, result_code: int, data: Any) -> None:
            if request_code != UPI_ACTIVITY_REQUEST_CODE:
                return
            try:
                android_activity.unbind(on_activity_result=_on_activity_result)
            except Exception:
                pass

            response_str = ""
            if data is not None:
                try:
                    response_str = data.getStringExtra("response") or ""
                    if not response_str:
                        status_extra = data.getStringExtra("Status") or data.getStringExtra("status") or ""
                        if status_extra:
                            response_str = f"Status={status_extra}"
                except Exception:
                    response_str = ""

            target_id = internal_id if internal_id is not None else _LAST_DISPATCHED_INTENT.get("internal_id")
            if target_id is not None:
                _dispatch_result_to_flet_loop(
                    internal_id=int(target_id),
                    response_str=response_str,
                    db_path=db_path,
                    page=page,
                    on_result=on_result,
                )

        android_activity.bind(on_activity_result=_on_activity_result)
        current_activity.startActivityForResult(intent, UPI_ACTIVITY_REQUEST_CODE)
        _LAST_DISPATCHED_INTENT["launch_reason"] = "native_start_activity_for_result"
        return True
    except ImportError:
        # Expected in Flet/Flutter APKs where org.kivy.android.PythonActivity is absent
        _LAST_DISPATCHED_INTENT["launch_reason"] = "pyjnius_unavailable_flutter_apk"
        return False
    except Exception as exc:
        _LAST_DISPATCHED_INTENT["launch_reason"] = f"native_launch_error: {exc}"
        print(f"[UPI Bridge Native Fallback] {exc}")
        return False


def _trigger_1tap_fallback_check(
    page: Optional[Any],
    db_path: str,
    on_resolved: Optional[Callable[[Dict[str, Any]], None]] = None,
) -> None:
    """
    DB-backed 1-Tap fallback check on RESUMED: ensures that even if Android 13 / MIUI
    (e.g. Redmi 10) kept the user inside the UPI app or recreated the Flet activity,
    any unresolved PENDING row still surfaces the confirmation popup cleanly once.
    """
    if get_unresolved_pending is None:
        return
    try:
        pending = get_unresolved_pending(db_path)
    except Exception as exc:
        print(f"[UPI Bridge Resume Guard] Pending lookup failed: {exc}")
        return

    if not pending:
        _LAST_DISPATCHED_INTENT["awaiting_return"] = False
        if callable(on_resolved):
            try:
                on_resolved({"success": True, "auto_resolved": True})
            except Exception:
                pass
        return

    latest = pending[0]
    latest_id = latest.get("internal_id")
    if latest_id is not None and latest_id in _LAST_DISPATCHED_INTENT["auto_resolved_ids"]:
        return

    _LAST_DISPATCHED_INTENT["requires_1tap_fallback"] = True
    try:
        from src.ui.popups import show_resume_verification_popup

        show_resume_verification_popup(page, pending_txn=latest, on_resolved=on_resolved)
    except Exception as exc:
        print(f"[UPI Bridge Resume Guard] 1-Tap popup trigger skipped: {exc}")


def install_nonblocking_resume_guard(
    page: Optional[Any],
    on_resolved: Optional[Callable[[Dict[str, Any]], None]] = None,
    db_path: str = DB_FILE,
) -> None:
    """
    Wraps page.on_app_lifecycle_state_change with a debounced, non-blocking async guard.
    Prevents RESUMED UI freezes when returning via Android Back or app switcher, tracks
    background pause -> resume transitions, and suppresses the 1-Tap popup when
    startActivityForResult already auto-resolved the transaction.
    """
    if page is None or getattr(page, "_upi_bridge_resume_guarded", False):
        return

    prev_handler = getattr(page, "on_app_lifecycle_state_change", None)

    def _safe_lifecycle_handler(e: Any) -> None:
        global _LAST_RESUME_TS
        state_str = str(getattr(e, "state", getattr(e, "data", e))).upper()
        if any(tok in state_str for tok in ("PAUSE", "INACTIVE", "HIDDEN", "DETACH")):
            _LAST_DISPATCHED_INTENT["saw_background_pause"] = True
            if callable(prev_handler):
                try:
                    prev_handler(e)
                except Exception:
                    pass
            return

        if "RESUME" not in state_str:
            if callable(prev_handler):
                try:
                    prev_handler(e)
                except Exception:
                    pass
            return

        now = time.monotonic()
        with _RESUME_LOCK:
            if (now - _LAST_RESUME_TS) < _RESUME_COOLDOWN_SEC:
                return
            _LAST_RESUME_TS = now
        _LAST_DISPATCHED_INTENT["saw_background_pause"] = False

        async def _deferred_resume_work() -> None:
            # Yield briefly so Android 13 / MIUI Flutter surface finishes re-attaching
            await asyncio.sleep(0.20)
            last_id = _LAST_DISPATCHED_INTENT.get("internal_id")
            if last_id is not None and last_id in _LAST_DISPATCHED_INTENT["auto_resolved_ids"]:
                # Already auto-resolved via startActivityForResult -> skip 1-Tap popup!
                _LAST_DISPATCHED_INTENT["awaiting_return"] = False
                return
            if callable(prev_handler):
                try:
                    res = prev_handler(e)
                    if inspect.iscoroutine(res):
                        await res
                except Exception as exc:
                    print(f"[UPI Bridge Resume Guard] Lifecycle handler error: {exc}")
                    _trigger_1tap_fallback_check(page, db_path, on_resolved=on_resolved)
            else:
                _trigger_1tap_fallback_check(page, db_path, on_resolved=on_resolved)

        if hasattr(page, "run_task") and callable(page.run_task):
            page.run_task(_deferred_resume_work)
        elif callable(prev_handler):
            try:
                prev_handler(e)
            except Exception as exc:
                print(f"[UPI Bridge Resume Guard] Sync fallback error: {exc}")
                _trigger_1tap_fallback_check(page, db_path, on_resolved=on_resolved)

    try:
        page.on_app_lifecycle_state_change = _safe_lifecycle_handler
        setattr(page, "_upi_bridge_resume_guarded", True)
    except Exception:
        pass


def launch_upi_intent(
    intent_uri: str,
    page: Optional[Any] = None,
    preferred_app: Optional[str] = None,
    internal_id: Optional[int] = None,
    db_path: str = DB_FILE,
    on_result: Optional[Callable[[Dict[str, Any]], None]] = None,
) -> bool:
    """
    Hybrid Flet 0.80+/1.0+ & Android UPI intent launcher:
    - On Android/iOS: Installs non-blocking RESUMED guard, tries native startActivityForResult
      for automatic SUCCESS/FAILURE/SUBMITTED capture, and falls back to Flet launch_url.
      Returns strict False if mobile dispatch fails.
    - On Windows/Linux Desktop: Logs simulated dispatch cleanly and returns True.
    """
    if not intent_uri or not str(intent_uri).strip():
        return False

    _LAST_DISPATCHED_INTENT["intent_uri"] = intent_uri
    _LAST_DISPATCHED_INTENT["launched_at"] = time.time()
    _LAST_DISPATCHED_INTENT["awaiting_return"] = True
    _LAST_DISPATCHED_INTENT["requires_1tap_fallback"] = False
    if internal_id is not None:
        _LAST_DISPATCHED_INTENT["internal_id"] = internal_id

    if page is not None:
        install_nonblocking_resume_guard(page, on_resolved=on_result, db_path=db_path)

    is_mobile = _is_mobile_platform(page)

    if is_mobile:
        try:
            native_ok = _launch_via_android_activity_result(
                intent_uri=intent_uri,
                internal_id=internal_id,
                preferred_app=preferred_app,
                db_path=db_path,
                page=page,
                on_result=on_result,
            )
            if native_ok:
                _LAST_DISPATCHED_INTENT["platform"] = "android_start_activity_for_result"
                return True

            launched = _launch_via_flet(intent_uri, page=page)
            if launched:
                _LAST_DISPATCHED_INTENT["platform"] = "flet_mobile_launcher"
                _LAST_DISPATCHED_INTENT["requires_1tap_fallback"] = True
                return True
        except Exception as exc:
            _LAST_DISPATCHED_INTENT["launch_reason"] = f"mobile_launch_exception: {exc}"
            print(f"[UPI Bridge Android Error] Mobile UPI launch failed: {exc}")
        _LAST_DISPATCHED_INTENT["platform"] = "mobile_launch_failed"
        _LAST_DISPATCHED_INTENT["awaiting_return"] = False
        return False

    # Desktop simulator safe mode (prevents Windows 'no app associated with upi://' popup error)
    _LAST_DISPATCHED_INTENT["platform"] = "desktop_simulator"
    _LAST_DISPATCHED_INTENT["launch_reason"] = "desktop_safe_mode"
    print(f"[UPI Bridge Desktop Simulator] Intent ready -> {intent_uri}")
    return True


def initiate_upi_intent_flow(
    raw_qr_uri: str,
    amount: float,
    db_path: str = DB_FILE,
    page: Optional[Any] = None,
    auto_launch: bool = False,
    preferred_app: Optional[str] = None,
    on_result: Optional[Callable[[Dict[str, Any]], None]] = None,
) -> Dict[str, Any]:
    """
    Core M1-C3 Pipeline:
    1. Validates amount > 0 and VPA syntax (user@handle) BEFORE any DB write or launch.
    2. Preserves NPCI UPI 2.0 signed parameters via build_signed_upi_uri().
    3. Attaches non-blocking PSP handle warning metadata (never blocks valid custom VPAs).
    4. Logs PENDING row in pending_transactions (never touches merchant_tags until confirmed).
    """
    if float(amount) <= 0:
        raise ValueError(f"Amount must be greater than zero, received {amount}")

    parsed = parse_upi_uri(raw_qr_uri)
    payee_vpa = parsed["pa"]
    payee_name = parsed["pn"]

    if not validate_vpa_syntax(payee_vpa):
        raise ValueError(f"Invalid payee VPA syntax: {payee_vpa!r}. Expected user@handle.")

    signed_uri = build_signed_upi_uri(raw_qr_uri, float(amount))

    if create_pending_txn is not None:
        internal_id = create_pending_txn(
            amount=float(amount),
            payee_vpa=payee_vpa,
            payee_name=payee_name,
            raw_qr_uri=signed_uri,
            db_path=db_path,
        )
    else:
        conn = sqlite3.connect(db_path, timeout=10.0)
        try:
            conn.execute("PRAGMA foreign_keys = ON;")
            cur = conn.cursor()
            cur.execute(
                "INSERT INTO pending_transactions (amount, payee_vpa, payee_name, raw_qr_uri, status) "
                "VALUES (?, ?, ?, ?, 'PENDING')",
                (round(float(amount), 2), payee_vpa, payee_name, signed_uri),
            )
            conn.commit()
            internal_id = int(cur.lastrowid)
        finally:
            conn.close()

    _LAST_DISPATCHED_INTENT["internal_id"] = internal_id
    _LAST_DISPATCHED_INTENT["intent_uri"] = signed_uri

    launched = False
    if auto_launch:
        launched = launch_upi_intent(
            signed_uri,
            page=page,
            preferred_app=preferred_app,
            internal_id=internal_id,
            db_path=db_path,
            on_result=on_result,
        )

    return {
        "internal_id": internal_id,
        "intent_uri": signed_uri,
        "payee_vpa": payee_vpa,
        "payee_name": payee_name,
        "amount": round(float(amount), 2),
        "status": "PENDING",
        "launched": launched,
        "psp_handle": parsed.get("psp_handle", ""),
        "is_known_psp": bool(parsed.get("is_known_psp", False)),
        "psp_warning": parsed.get("psp_warning"),
        "launch_mode": _LAST_DISPATCHED_INTENT.get("platform"),
        "requires_1tap_fallback": bool(_LAST_DISPATCHED_INTENT.get("requires_1tap_fallback", False)),
    }


def handle_upi_return_callback(
    internal_id: int,
    response_str: str = "",
    db_path: str = DB_FILE,
    category_id: Optional[int] = None,
    learn_merchant: bool = False,
) -> Dict[str, Any]:
    """
    Processes automated UPI return response string captured from Android startActivityForResult:
    - SUCCESS -> auto-resolves to RESOLVED (commits transaction & optional merchant_tag), no 1-Tap popup.
    - FAILURE / CANCELLED -> auto-resolves to CANCELLED (atomic rollback, keeps CANCELLED audit row), no 1-Tap popup.
    - SUBMITTED / empty -> keeps PENDING and signals requires_1tap_fallback=True.
    """
    parsed = parse_upi_response_string(response_str)
    if parsed["status"] == "PENDING":
        _LAST_DISPATCHED_INTENT["requires_1tap_fallback"] = True
        _LAST_DISPATCHED_INTENT["last_upi_status"] = parsed["upi_status"]
        return {
            "success": True,
            "auto_resolved": False,
            "requires_1tap_fallback": True,
            "upi_status": parsed["upi_status"],
            "internal_id": internal_id,
            "status": "PENDING",
        }

    if resolve_pending_txn is not None:
        res = resolve_pending_txn(
            internal_id=internal_id,
            status=parsed["status"],
            txn_id=parsed["txn_id"],
            category_id=category_id,
            notes=f"Auto-Captured UPI Callback ({parsed['upi_status']} / {parsed['response_code'] or 'N/A'})",
            db_path=db_path,
            learn_merchant=learn_merchant,
        )
        res["auto_resolved"] = True
        res["requires_1tap_fallback"] = False
        res["upi_status"] = parsed["upi_status"]
        _LAST_DISPATCHED_INTENT["auto_resolved_ids"].add(internal_id)
        _LAST_DISPATCHED_INTENT["awaiting_return"] = False
        _LAST_DISPATCHED_INTENT["requires_1tap_fallback"] = False
        _LAST_DISPATCHED_INTENT["last_upi_status"] = parsed["upi_status"]
        return res

    return {"success": False, "error": "resolve_pending_txn unavailable"}


if __name__ == "__main__":
    import tempfile

    print("\n==================================================")
    print(" Running Anuj Kushwaha's M1-C2 #75 UPI Bridge Tests")
    print("==================================================")

    # Test 1: Signed NPCI 2.0 QR Code parameter preservation
    sample_qr = (
        "upi://pay?pa=starbucks@hdfcbank&pn=Starbucks%20Coffee"
        "&mc=5812&sign=MEYCIQC3Z8810A98BCF==&orgid=159002&tr=SBX982341&tid=TID7788&mode=02"
    )
    built_uri = build_signed_upi_uri(sample_qr, 1.0)
    assert "mc=5812" in built_uri
    assert "sign=MEYCIQC3Z8810A98BCF==" in built_uri
    assert "orgid=159002" in built_uri
    assert "tr=SBX982341" in built_uri
    assert "tid=TID7788" in built_uri
    assert "mode=02" in built_uri
    assert "am=1.00" in built_uri
    assert "cu=INR" in built_uri
    assert "@" in built_uri and "%40" not in built_uri
    print("[PASS] Test 1: NPCI UPI 2.0 signed parameters preserved verbatim (Rs. 1.00).")

    # Test 2: VPA pre-check & zero-amount guard
    parsed_vpa = parse_upi_uri("anuj.kushwaha@paytm")
    assert parsed_vpa["pa"] == "anuj.kushwaha@paytm"
    assert "Anuj" in parsed_vpa["pn"]
    for bad_vpa in ("notavpa", "bad@x", "a..b@upi", "user @paytm"):
        try:
            initiate_upi_intent_flow(bad_vpa, 100.0)
            assert False, f"Invalid VPA {bad_vpa!r} must raise ValueError before DB write"
        except ValueError:
            pass
    try:
        build_signed_upi_uri("merchant@upi", 0.0)
        assert False, "Zero amount must raise ValueError"
    except ValueError:
        pass
    print("[PASS] Test 2: VPA syntax pre-check & zero-amount guard passed.")

    # Test 3: NPCI response parser (SUCCESS / FAILURE / SUBMITTED / empty)
    ok_resp = parse_upi_response_string("txnId=UPI99887766&responseCode=00&Status=SUCCESS&ApprovalRefNo=412345")
    assert ok_resp["status"] == "RESOLVED" and ok_resp["upi_status"] == "SUCCESS" and ok_resp["requires_1tap_fallback"] is False
    fail_resp = parse_upi_response_string("txnId=UPI000&responseCode=ZM&Status=FAILURE")
    assert fail_resp["status"] == "CANCELLED" and fail_resp["upi_status"] == "FAILURE" and fail_resp["requires_1tap_fallback"] is False
    sub_resp = parse_upi_response_string("txnId=UPI111&Status=SUBMITTED")
    assert sub_resp["status"] == "PENDING" and sub_resp["upi_status"] == "SUBMITTED" and sub_resp["requires_1tap_fallback"] is True
    empty_resp = parse_upi_response_string("")
    assert empty_resp["status"] == "PENDING" and empty_resp["requires_1tap_fallback"] is True
    print("[PASS] Test 3: NPCI SUCCESS / FAILURE / SUBMITTED / empty callback parsing passed.")

    # Test 4: Async Flet mobile launcher & non-blocking RESUMED debounce guard
    scheduled_tasks = []

    class _MockAndroidPage:
        platform = "android"
        on_app_lifecycle_state_change = None

        async def launch_url(self, uri):
            return uri

        def run_task(self, fn):
            scheduled_tasks.append(fn)

    class _MockBrokenAndroidPage:
        platform = "android"
        on_app_lifecycle_state_change = None

        def launch_url(self, uri):
            raise RuntimeError("No UPI Activity installed")

    mock_page = _MockAndroidPage()
    assert launch_upi_intent(built_uri, page=mock_page) is True
    assert getattr(mock_page, "_upi_bridge_resume_guarded", False) is True
    assert len(scheduled_tasks) == 1, "Expected async launch_url coroutine scheduled via page.run_task"
    scheduled_tasks[0]().close()

    # Rapid duplicate RESUMED events must debounce without stacking
    mock_page.on_app_lifecycle_state_change(type("Evt", (), {"state": "RESUMED"})())
    mock_page.on_app_lifecycle_state_change(type("Evt", (), {"state": "RESUMED"})())
    assert len(scheduled_tasks) == 2, "Duplicate RESUMED within cooldown must be debounced"
    scheduled_tasks[1]().close()

    assert launch_upi_intent(built_uri, page=_MockBrokenAndroidPage()) is False
    print("[PASS] Test 4: Async Flet mobile launcher & non-blocking RESUMED debounce guard passed.")

    # Test 5: Atomic pre-intent SQLite persistence, auto-return SUCCESS, and FAILURE rollback
    test_db = os.path.join(tempfile.gettempdir(), "test_m1_c2_upi_bridge.db")
    for f in (test_db, f"{test_db}-wal", f"{test_db}-shm"):
        if os.path.exists(f):
            try:
                os.remove(f)
            except OSError:
                pass

    if init_db is not None:
        init_db(test_db)

    payload_ok = initiate_upi_intent_flow(sample_qr, 1.0, db_path=test_db, auto_launch=True)
    fb = handle_upi_return_callback(payload_ok["internal_id"], "", db_path=test_db)
    assert fb["requires_1tap_fallback"] is True

    resolved = handle_upi_return_callback(
        payload_ok["internal_id"],
        "txnId=UPI99887766&responseCode=00&Status=SUCCESS",
        db_path=test_db,
        category_id=1,
        learn_merchant=True,
    )
    assert resolved["success"] is True and resolved["auto_resolved"] is True and resolved["txn_id"] == "UPI99887766"

    payload_fail = initiate_upi_intent_flow("upi://pay?pa=failshop@okaxis&pn=FailShop", 55.0, db_path=test_db)
    failed = handle_upi_return_callback(
        payload_fail["internal_id"],
        "Status=FAILURE&responseCode=ZM",
        db_path=test_db,
        category_id=3,
        learn_merchant=True,
    )
    assert failed["success"] is True and failed["status"] == "CANCELLED" and failed["auto_resolved"] is True
    with sqlite3.connect(test_db) as conn:
        assert conn.execute("SELECT * FROM merchant_tags WHERE vpa_pattern = 'failshop@okaxis'").fetchone() is None
        assert conn.execute("SELECT status FROM pending_transactions WHERE internal_id = ?", (payload_fail["internal_id"],)).fetchone()[0] == "CANCELLED"

    for f in (test_db, f"{test_db}-wal", f"{test_db}-shm"):
        if os.path.exists(f):
            try:
                os.remove(f)
            except OSError:
                pass

    print("[PASS] Test 5: End-to-end auto-return SUCCESS + atomic FAILURE rollback verified.")

    # Test 6: Non-blocking known-PSP handle check (abc@rty warns, custom valid VPAs still pass)
    unknown_psp = check_vpa_psp_handle("abc@rty")
    assert unknown_psp["is_valid_syntax"] is True
    assert unknown_psp["psp_handle"] == "rty"
    assert unknown_psp["is_known_psp"] is False
    assert unknown_psp["warning"] and "@rty" in unknown_psp["warning"]

    parsed_unknown = parse_upi_uri("abc@rty")
    assert parsed_unknown["pa"] == "abc@rty" and parsed_unknown["is_known_psp"] is False
    assert parsed_unknown["psp_warning"] is not None

    for known_vpa in ("modx@ptyes", "sum-404@jio", "sy1738372@oksbi", "zomato@icici", "user@ybl"):
        res_known = check_vpa_psp_handle(known_vpa)
        assert res_known["is_valid_syntax"] is True and res_known["is_known_psp"] is True
        assert res_known["warning"] is None

    diag = get_last_launch_diagnostics()
    assert "platform" in diag and "launch_reason" in diag and "requires_1tap_fallback" in diag
    print("[PASS] Test 6: Non-blocking known-PSP handle check & launch diagnostics passed.")
    print("==================================================")
    print(" ALL M1-C3 #85 UPI BRIDGE UNIT TESTS PASSED! ")
    print("==================================================\n")
