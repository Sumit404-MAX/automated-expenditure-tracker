"""
Automated Expenditure Tracker - Backend UPI Intent & State Preserver Bridge
Module: src/backend/upi_bridge.py
Owner: Anuj Kushwaha (Backend Developer)
Milestone: M1 Cycle 1 (Core Payment Loop)
Branch: feature/m1-c1-android-upi-bridge

Responsibilities:
1. NPCI UPI 2.0 Signed Deep Link generation (preserves mc, sign, orgid, tr, mode, tid).
2. UPI URI extraction & normalization (parse_upi_uri).
3. Pre-intent atomic pending state preservation (initiate_upi_intent_flow -> pending_transactions).
4. Flet 0.80+/1.1+ async-safe Android/iOS UPI Intent launcher (page.launch_url with
   inspect.iscoroutine + page.run_task) and strict False return on mobile launch failure.
"""

import asyncio
import inspect
import os
import sqlite3
from typing import Any, Dict, Optional
from urllib.parse import parse_qsl, quote, urlencode, urlsplit, urlunsplit

try:
    from src.db.database import DB_FILE, create_pending_txn, init_db, resolve_pending_txn
except ImportError:
    try:
        from src.contracts import create_pending_txn, ensure_db_ready, resolve_pending_txn
        DB_FILE = "tracker_dev.db"
        init_db = ensure_db_ready
    except ImportError:
        DB_FILE = "tracker_dev.db"
        create_pending_txn = None
        init_db = None
        resolve_pending_txn = None


UPI_APP_PACKAGES: Dict[str, str] = {
    "gpay": "com.google.android.apps.nbu.paisa.user",
    "google pay": "com.google.android.apps.nbu.paisa.user",
    "phonepe": "com.phonepe.app",
    "paytm": "net.one97.paytm",
    "bhim": "in.org.npci.upiapp",
}

_LAST_DISPATCHED_INTENT: Dict[str, Any] = {
    "internal_id": None,
    "intent_uri": None,
    "platform": "desktop",
}


def parse_upi_uri(raw_uri: str) -> Dict[str, Any]:
    """
    Parses a raw UPI deep-link URI or shorthand VPA address into structured fields.
    Preserves NPCI UPI 2.0 parameters: pa, pn, am, cu, mc, tr, tid, sign, orgid, mode.
    """
    cleaned = (raw_uri or "").strip()
    if not cleaned:
        raise ValueError("UPI URI or VPA cannot be empty")

    if not cleaned.lower().startswith("upi://pay"):
        if "@" in cleaned and "://" not in cleaned:
            vpa = cleaned.split("?")[0].strip()
            name = vpa.split("@")[0].replace(".", " ").replace("_", " ").title()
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
        "raw_params": raw_params,
    }


def build_signed_upi_uri(raw_qr_uri: str, amount: float) -> str:
    """
    Builds a canonical NPCI UPI 2.0 payment URI preserving signed merchant parameters intact.
    Allows amount == 0.0 safely so live UI preview typing (e.g. clearing input field) never crashes,
    while rejecting negative amounts (< 0).
    """
    amt_val = float(amount)
    if amt_val < 0:
        raise ValueError(f"Transaction amount cannot be negative, got: {amount}")

    raw_cleaned = (raw_qr_uri or "").strip()
    if not raw_cleaned:
        raise ValueError("raw_qr_uri cannot be empty")

    if not raw_cleaned.lower().startswith("upi://pay"):
        raw_cleaned = f"upi://pay?pa={raw_cleaned}&pn=Merchant"

    parts = urlsplit(raw_cleaned)
    params = parse_qsl(parts.query, keep_blank_values=True)

    updated_params = []
    seen_am = False
    seen_cu = False

    for k, v in params:
        k_lower = k.lower()
        if k_lower == "am":
            updated_params.append(("am", f"{amt_val:.2f}"))
            seen_am = True
        elif k_lower == "cu":
            updated_params.append(("cu", "INR"))
            seen_cu = True
        else:
            updated_params.append((k, v))

    if not seen_am:
        updated_params.append(("am", f"{amt_val:.2f}"))
    if not seen_cu:
        updated_params.append(("cu", "INR"))

    new_query = urlencode(updated_params, quote_via=quote, safe="@/:=")
    return urlunsplit((parts.scheme or "upi", parts.netloc or "pay", parts.path, new_query, parts.fragment))


def parse_upi_response_string(response_str: str) -> Dict[str, Any]:
    """
    Parses standard NPCI UPI intent response extras returned by Android UPI PSPs:
    e.g. 'txnId=UPI123456&responseCode=00&Status=SUCCESS&txnRef=TR998877&ApprovalRefNo=412345'
    Empty or stripped responses return status='PENDING' so the 1-Tap Resume Popup triggers.
    """
    raw = (response_str or "").strip()
    if not raw:
        return {"status": "PENDING", "is_success": False, "txn_id": None, "response_code": "", "raw": ""}

    query_part = raw.split("?", 1)[1] if "?" in raw else raw
    kv = {k.strip().lower(): v.strip() for k, v in parse_qsl(query_part, keep_blank_values=True)}

    status_raw = kv.get("status", "").upper()
    resp_code = kv.get("responsecode", "")
    txn_id = kv.get("txnid") or kv.get("approvalrefno") or kv.get("txnref") or None

    is_success = (status_raw == "SUCCESS") or (resp_code == "00" and status_raw != "FAILURE")
    is_failure = status_raw in ("FAILURE", "FAILED", "CANCELLED", "SUBMITTED_FAILED")

    norm_status = "RESOLVED" if is_success else ("CANCELLED" if is_failure else "PENDING")
    return {
        "status": norm_status,
        "is_success": is_success,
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


def _schedule_flet_coroutine(coro: Any, page: Optional[Any] = None) -> bool:
    """Safely schedules a Flet 0.80+/1.1+ async launch_url coroutine via page.run_task or asyncio."""
    if page is not None and hasattr(page, "run_task") and callable(page.run_task):
        async def _runner():
            return await coro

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


def _launch_via_flet(intent_uri: str, page: Optional[Any] = None) -> bool:
    """
    Invokes Flet's page.launch_url(intent_uri) (or ft.UrlLauncher attached to page.services/overlay),
    handling both synchronous calls and Flet 0.80+/1.1+ coroutines safely.
    """
    if page is not None and hasattr(page, "launch_url") and callable(page.launch_url):
        res = page.launch_url(intent_uri)
        if inspect.iscoroutine(res):
            return _schedule_flet_coroutine(res, page=page)
        return True if res is None else bool(res)

    try:
        import flet as ft  # type: ignore

        url_launcher_cls = getattr(ft, "UrlLauncher", None)
        if url_launcher_cls is not None and page is not None:
            launcher = url_launcher_cls()
            services = getattr(page, "services", None)
            if isinstance(services, list) and launcher not in services:
                services.append(launcher)
            elif hasattr(page, "overlay") and isinstance(page.overlay, list) and launcher not in page.overlay:
                page.overlay.append(launcher)
            if hasattr(launcher, "launch_url") and callable(launcher.launch_url):
                res = launcher.launch_url(intent_uri)
                if inspect.iscoroutine(res):
                    return _schedule_flet_coroutine(res, page=page)
                return True if res is None else bool(res)
    except Exception:
        pass

    return False


def launch_upi_intent(
    intent_uri: str,
    page: Optional[Any] = None,
    preferred_app: Optional[str] = None,
) -> bool:
    """
    Cross-platform Flet 0.80+/1.1+ UPI intent launcher:
    - On Android/iOS: Dispatches via page.launch_url(intent_uri) using inspect.iscoroutine() +
      page.run_task(). If dispatch fails on mobile, strictly returns False.
    - On Windows/Linux Desktop: Logs simulated dispatch cleanly and returns True without crashing.
    """
    if not intent_uri or not str(intent_uri).strip():
        return False

    _LAST_DISPATCHED_INTENT["intent_uri"] = intent_uri
    is_mobile = _is_mobile_platform(page)

    if is_mobile:
        try:
            launched = _launch_via_flet(intent_uri, page=page)
            if launched:
                _LAST_DISPATCHED_INTENT["platform"] = "flet_mobile_launcher"
                return True
        except Exception as exc:
            print(f"[UPI Bridge Android Error] Mobile UPI launch failed: {exc}")
        _LAST_DISPATCHED_INTENT["platform"] = "mobile_launch_failed"
        return False

    _LAST_DISPATCHED_INTENT["platform"] = "desktop_simulator"
    print(f"[UPI Bridge Desktop Simulator] Intent ready -> {intent_uri}")
    return True


def initiate_upi_intent_flow(
    raw_qr_uri: str,
    amount: float,
    db_path: str = DB_FILE,
    page: Optional[Any] = None,
    auto_launch: bool = False,
    preferred_app: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Core M1-C1 Pipeline: Preserves transaction state BEFORE switching to an external UPI app.
    Strictly enforces amount > 0 before persisting or launching a UPI intent.
    """
    if float(amount) <= 0:
        raise ValueError(f"Amount must be greater than zero, received {amount}")

    parsed = parse_upi_uri(raw_qr_uri)
    payee_vpa = parsed["pa"]
    payee_name = parsed["pn"]

    if not payee_vpa:
        raise ValueError(f"Failed to extract payee VPA from URI: {raw_qr_uri}")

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
        launched = launch_upi_intent(signed_uri, page=page, preferred_app=preferred_app)

    return {
        "internal_id": internal_id,
        "intent_uri": signed_uri,
        "payee_vpa": payee_vpa,
        "payee_name": payee_name,
        "amount": round(float(amount), 2),
        "status": "PENDING",
        "launched": launched,
    }


def handle_upi_return_callback(
    internal_id: int,
    response_str: str = "",
    db_path: str = DB_FILE,
) -> Dict[str, Any]:
    """
    Processes automated UPI return response string if captured from Android Intent result.
    """
    parsed = parse_upi_response_string(response_str)
    if parsed["status"] == "PENDING":
        return {
            "success": True,
            "auto_resolved": False,
            "requires_1tap_fallback": True,
            "internal_id": internal_id,
            "status": "PENDING",
        }

    if resolve_pending_txn is not None:
        res = resolve_pending_txn(
            internal_id=internal_id,
            status=parsed["status"],
            txn_id=parsed["txn_id"],
            notes=f"Auto-Captured UPI Callback ({parsed['response_code'] or parsed['status']})",
            db_path=db_path,
        )
        res["auto_resolved"] = True
        res["requires_1tap_fallback"] = False
        return res

    return {"success": False, "error": "resolve_pending_txn unavailable"}


if __name__ == "__main__":
    import tempfile

    print("\n==================================================")
    print(" Running Anuj Kushwaha's M1-C1 UPI Bridge Unit Tests")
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

    # Test 2: Shorthand VPA parsing, 0.0 live-preview safety & negative-amount guard
    parsed_vpa = parse_upi_uri("anuj.kushwaha@paytm")
    assert parsed_vpa["pa"] == "anuj.kushwaha@paytm"
    assert "Anuj" in parsed_vpa["pn"]
    zero_preview = build_signed_upi_uri("merchant@upi", 0.0)
    assert "am=0.00" in zero_preview, "0.0 preview URI must not crash when user clears input"
    try:
        build_signed_upi_uri("merchant@upi", -5.0)
        assert False, "Negative amount must raise ValueError"
    except ValueError:
        pass
    print("[PASS] Test 2: Shorthand VPA, 0.0 live-preview safety & negative-amount guard passed.")

    # Test 3: NPCI response string parser & async Flet mobile launcher checks
    ok_resp = parse_upi_response_string("txnId=UPI99887766&responseCode=00&Status=SUCCESS&ApprovalRefNo=412345")
    assert ok_resp["status"] == "RESOLVED" and ok_resp["txn_id"] == "UPI99887766"
    empty_resp = parse_upi_response_string("")
    assert empty_resp["status"] == "PENDING", "Empty callback must trigger 1-Tap fallback"

    scheduled_tasks = []

    class _MockAndroidPage:
        platform = "android"

        async def launch_url(self, uri):
            return uri

        def run_task(self, fn):
            scheduled_tasks.append(fn)

    class _MockBrokenAndroidPage:
        platform = "android"

        def launch_url(self, uri):
            raise RuntimeError("No UPI Activity installed")

    assert launch_upi_intent(built_uri, page=_MockAndroidPage()) is True
    assert len(scheduled_tasks) == 1, "Expected async coroutine to be scheduled via page.run_task"
    coro_obj = scheduled_tasks[0]()
    coro_obj.close()

    assert launch_upi_intent(built_uri, page=_MockBrokenAndroidPage()) is False, (
        "Failed mobile launch must return False instead of desktop simulator True"
    )
    print("[PASS] Test 3: Async Flet mobile launcher & strict mobile False failure guard passed.")

    # Test 4: Atomic pre-intent SQLite persistence + callback resolution
    test_db = os.path.join(tempfile.gettempdir(), "test_m1_c1_upi_bridge.db")
    for f in (test_db, f"{test_db}-wal", f"{test_db}-shm"):
        if os.path.exists(f):
            try:
                os.remove(f)
            except OSError:
                pass

    if init_db is not None:
        init_db(test_db)

    payload = initiate_upi_intent_flow(sample_qr, 1.0, db_path=test_db, auto_launch=True)
    assert payload["internal_id"] > 0
    assert payload["status"] == "PENDING"
    assert payload["launched"] is True

    fb = handle_upi_return_callback(payload["internal_id"], "", db_path=test_db)
    assert fb["requires_1tap_fallback"] is True

    resolved = handle_upi_return_callback(
        payload["internal_id"],
        "txnId=UPI99887766&responseCode=00&Status=SUCCESS",
        db_path=test_db,
    )
    assert resolved["success"] is True and resolved["txn_id"] == "UPI99887766"
    print(f"[PASS] Test 4: End-to-end pre-intent PENDING -> callback resolution verified (ID={payload['internal_id']}).")

    for f in (test_db, f"{test_db}-wal", f"{test_db}-shm"):
        if os.path.exists(f):
            try:
                os.remove(f)
            except OSError:
                pass

    print("==================================================")
    print(" ALL M1-C1 UPI BRIDGE UNIT TESTS PASSED! ")
    print("==================================================\n")