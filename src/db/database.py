"""
src/db/database.py
Anuj Kushwaha — Production SQLite v1.1 Database Access Layer (Task S1-01 / M1-C1 / M1-C2 #75).
Automated Expenditure Tracker with QR-Integrated Payment Gateway Log Analysis.
"""

from contextlib import contextmanager
from datetime import datetime
import os
import re
import sqlite3

try:
    from src.db.seed_mock_data import DB_FILE
except ImportError:
    def _resolve_db_file() -> str:
        storage_dir = os.environ.get("FLET_APP_STORAGE_DATA")
        if storage_dir:
            os.makedirs(storage_dir, exist_ok=True)
            return os.path.join(storage_dir, "tracker_dev.db")
        return "tracker_dev.db"

    DB_FILE = _resolve_db_file()


_VPA_REGEX = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,63}@[a-zA-Z0-9][a-zA-Z0-9.-]{0,30}[a-zA-Z0-9]$")

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS user_profile (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    monthly_budget REAL DEFAULT 0.0,
    primary_upi_app TEXT DEFAULT 'GPay',
    biometric_enabled BOOLEAN DEFAULT 0,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS categories (
    category_id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT UNIQUE NOT NULL,
    budget_limit REAL DEFAULT 0.0,
    icon_name TEXT,
    is_default BOOLEAN DEFAULT 0
);

CREATE TABLE IF NOT EXISTS transactions (
    txn_id TEXT PRIMARY KEY,
    amount REAL NOT NULL,
    payee_vpa TEXT NOT NULL,
    payee_name TEXT NOT NULL,
    timestamp DATETIME NOT NULL,
    category_id INTEGER,
    is_anomaly BOOLEAN DEFAULT 0,
    notes TEXT,
    FOREIGN KEY(category_id) REFERENCES categories(category_id)
);

CREATE TABLE IF NOT EXISTS pending_transactions (
    internal_id INTEGER PRIMARY KEY AUTOINCREMENT,
    amount REAL NOT NULL,
    payee_vpa TEXT NOT NULL,
    payee_name TEXT NOT NULL,
    raw_qr_uri TEXT,
    init_time DATETIME DEFAULT CURRENT_TIMESTAMP,
    status TEXT DEFAULT 'PENDING'
);

CREATE TABLE IF NOT EXISTS merchant_tags (
    vpa_pattern TEXT PRIMARY KEY,
    category_id INTEGER NOT NULL,
    confidence REAL DEFAULT 1.0,
    FOREIGN KEY(category_id) REFERENCES categories(category_id)
);

CREATE TABLE IF NOT EXISTS bill_splits (
    split_id INTEGER PRIMARY KEY AUTOINCREMENT,
    txn_id TEXT,
    friend_name TEXT NOT NULL,
    friend_contact TEXT,
    share_amount REAL NOT NULL,
    is_settled BOOLEAN DEFAULT 0,
    FOREIGN KEY(txn_id) REFERENCES transactions(txn_id)
);

CREATE INDEX IF NOT EXISTS idx_transactions_timestamp ON transactions(timestamp DESC);
CREATE INDEX IF NOT EXISTS idx_transactions_category ON transactions(category_id);
CREATE INDEX IF NOT EXISTS idx_pending_status ON pending_transactions(status);
"""

DEFAULT_CATEGORIES = [
    (1, "Food & Dining", 4000.0, "restaurant", 1),
    (2, "Travel", 2500.0, "directions_subway", 1),
    (3, "Groceries", 2500.0, "shopping_cart", 1),
    (4, "Fuel", 1500.0, "local_gas_station", 1),
    (5, "Utilities", 1000.0, "power", 1),
    (6, "Uncategorized", 500.0, "help_outline", 1),
]


def validate_vpa_syntax(vpa: str) -> bool:
    """Validates UPI VPA syntax (user@handle) without spaces or malformed dots."""
    cleaned = (vpa or "").strip()
    if not cleaned or ".." in cleaned or " " in cleaned:
        return False
    return bool(_VPA_REGEX.match(cleaned))


def _ensure_parent_dir(db_path: str) -> None:
    """Ensures parent directory exists on Android (FLET_APP_STORAGE_DATA) or custom paths."""
    parent = os.path.dirname(os.path.abspath(db_path))
    if parent and not os.path.exists(parent):
        os.makedirs(parent, exist_ok=True)


@contextmanager
def get_db_connection(db_path: str = DB_FILE, timeout: float = 10.0):
    """
    Context manager that opens an SQLite connection, enables foreign keys, busy_timeout,
    and WAL mode, and guarantees conn.close() on exit to avoid Windows WinError 32 and
    Android brief lock contention on RESUMED.
    """
    _ensure_parent_dir(db_path)
    conn = sqlite3.connect(db_path, timeout=timeout)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA busy_timeout = 5000;")
    try:
        conn.execute("PRAGMA journal_mode = WAL;")
    except sqlite3.OperationalError:
        pass
    try:
        yield conn
    finally:
        conn.close()


def init_db(db_path: str = DB_FILE) -> None:
    """Initializes all 6 v1.1 tables, indices, and ensures baseline seed records exist."""
    with get_db_connection(db_path) as conn:
        conn.executescript(SCHEMA_SQL)
        cur = conn.cursor()

        cur.execute("SELECT COUNT(*) FROM categories")
        if cur.fetchone()[0] == 0:
            for cid, name, limit, icon, is_def in DEFAULT_CATEGORIES:
                cur.execute(
                    "INSERT OR REPLACE INTO categories (category_id, name, budget_limit, icon_name, is_default) VALUES (?, ?, ?, ?, ?)",
                    (cid, name, limit, icon, is_def),
                )

        cur.execute("SELECT COUNT(*) FROM user_profile")
        if cur.fetchone()[0] == 0:
            cur.execute(
                "INSERT INTO user_profile (name, monthly_budget, primary_upi_app, biometric_enabled) VALUES (?, ?, ?, ?)",
                ("Anuj Kushwaha", 12000.0, "GPay", 0),
            )
        conn.commit()


def create_pending_txn(
    amount: float, payee_vpa: str, payee_name: str, raw_qr_uri: str, db_path: str = DB_FILE
) -> int:
    """
    Validates amount (> 0) and VPA syntax (user@handle), then logs payment intent
    into pending_transactions BEFORE launching external UPI app.
    Never writes to merchant_tags or transactions until confirmed.
    """
    if float(amount) <= 0:
        raise ValueError(f"Pending transaction amount must be > 0, got: {amount}")
    vpa_clean = str(payee_vpa or "").strip()
    if not validate_vpa_syntax(vpa_clean):
        raise ValueError(f"Invalid UPI VPA syntax: {payee_vpa!r}. Expected user@handle.")

    init_db(db_path)
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with get_db_connection(db_path) as conn:
        cur = conn.cursor()
        cur.execute(
            "INSERT INTO pending_transactions (amount, payee_vpa, payee_name, raw_qr_uri, init_time, status) VALUES (?, ?, ?, ?, ?, 'PENDING')",
            (round(float(amount), 2), vpa_clean, str(payee_name).strip(), str(raw_qr_uri).strip(), now_str),
        )
        conn.commit()
        return int(cur.lastrowid)


def get_unresolved_pending(db_path: str = DB_FILE) -> list:
    """Returns unresolved pending transactions ordered from newest to oldest for app resume check."""
    init_db(db_path)
    with get_db_connection(db_path) as conn:
        rows = conn.execute(
            "SELECT internal_id, amount, payee_vpa, payee_name, raw_qr_uri, init_time, status "
            "FROM pending_transactions WHERE status = 'PENDING' ORDER BY internal_id DESC"
        ).fetchall()
        return [dict(r) for r in rows]


def _run_non_blocking_post_save_tagger(txn_id: str, db_path: str) -> dict:
    """Invokes Uday's post-save auto-tagger hook without ever blocking transaction persistence."""
    try:
        from src.analytics.tagger import auto_tag_saved_transaction
        return auto_tag_saved_transaction(txn_id, db_path=db_path) or {}
    except Exception:
        return {}


def resolve_pending_txn(
    internal_id: int,
    status: str = "RESOLVED",
    txn_id: str = None,
    category_id: int = None,
    is_anomaly: bool = None,
    notes: str = "",
    db_path: str = DB_FILE,
    learn_merchant: bool = False,
) -> dict:
    """
    Atomically resolves a pending transaction strictly targeting WHERE internal_id = ?.
    - On confirmed payment ('RESOLVED'): inserts into transactions and (if learn_merchant=True
      and category_id != 6) commits merchant_tags inside the same atomic SQLite transaction.
    - On failed/cancelled payment ('CANCELLED'): marks pending row CANCELLED for audit and
      guarantees zero writes to transactions or merchant_tags (atomic rollback of intent).
    """
    init_db(db_path)

    if isinstance(status, bool):
        is_confirmed = status
        status_upper = "RESOLVED" if status else "CANCELLED"
    else:
        raw_upper = str(status or "RESOLVED").strip().upper()
        is_confirmed = raw_upper in ("RESOLVED", "SUCCESS", "CONFIRMED", "PAID", "TRUE", "1")
        status_upper = "RESOLVED" if is_confirmed else "CANCELLED"

    # 1. Read pending row BEFORE opening write lock
    with get_db_connection(db_path) as conn:
        row = conn.execute(
            "SELECT amount, payee_vpa, payee_name FROM pending_transactions WHERE internal_id = ?",
            (internal_id,),
        ).fetchone()

    if not row:
        return {"success": False, "error": f"internal_id {internal_id} not found"}

    amount = float(row["amount"])
    payee_vpa = str(row["payee_vpa"]).strip()
    payee_name = str(row["payee_name"]).strip()

    tid = None
    cid = 6
    anom = 0
    needs_user_tag = False

    # 2. Compute category & anomaly OUTSIDE write transaction (prevents Android database is locked)
    if is_confirmed:
        if category_id is not None:
            cid = int(category_id)
            needs_user_tag = cid == 6
        else:
            try:
                from src.contracts import categorize_transaction
                tag_res = categorize_transaction(payee_vpa, payee_name, db_path=db_path)
                cid = int(tag_res.get("category_id", 6))
                needs_user_tag = bool(tag_res.get("needs_user_tag", cid == 6))
            except Exception:
                with get_db_connection(db_path) as conn:
                    tag_row = conn.execute(
                        "SELECT category_id FROM merchant_tags WHERE vpa_pattern = ?",
                        (payee_vpa.lower().strip(),),
                    ).fetchone()
                cid = int(tag_row["category_id"]) if tag_row else 6
                needs_user_tag = cid == 6

        if is_anomaly is not None:
            anom = 1 if is_anomaly else 0
        else:
            try:
                from src.contracts import detect_spending_anomaly
                anom_res = detect_spending_anomaly(cid, amount, db_path=db_path)
                anom = 1 if anom_res.get("is_anomaly", False) else 0
            except Exception:
                anom = 0

        tid = (txn_id or "").strip() or f"MANUAL_VERIFY_{int(datetime.now().timestamp() * 1000)}"
        now_ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    # 3. Single short atomic write transaction (rollback on any SQLite failure)
    with get_db_connection(db_path) as conn:
        try:
            cur = conn.cursor()
            cur.execute(
                "UPDATE pending_transactions SET status = ? WHERE internal_id = ?",
                (status_upper, internal_id),
            )
            if is_confirmed:
                cur.execute(
                    "INSERT OR REPLACE INTO transactions "
                    "(txn_id, amount, payee_vpa, payee_name, timestamp, category_id, is_anomaly, notes) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (tid, amount, payee_vpa, payee_name, now_ts, cid, anom, notes or "1-Tap Verified"),
                )
                if learn_merchant and cid != 6:
                    cur.execute(
                        "INSERT OR REPLACE INTO merchant_tags (vpa_pattern, category_id, confidence) VALUES (?, ?, 1.0)",
                        (payee_vpa.lower().strip(), cid),
                    )
            conn.commit()
        except Exception:
            conn.rollback()
            raise

    # 4. Run Uday's post-save auto-tagger when cid == 6 (covers calls routed via src/contracts.py)
    if is_confirmed and tid and cid == 6:
        tag_hook_res = _run_non_blocking_post_save_tagger(tid, db_path)
        if tag_hook_res.get("category_id"):
            cid = int(tag_hook_res["category_id"])
            needs_user_tag = bool(tag_hook_res.get("needs_user_tag", cid == 6))

    return {
        "success": True,
        "internal_id": internal_id,
        "status": status_upper,
        "txn_id": tid,
        "category_id": cid if is_confirmed else None,
        "is_anomaly": bool(anom) if is_confirmed else False,
        "needs_user_tag": needs_user_tag if is_confirmed else False,
    }


def get_saved_payees(db_path: str = DB_FILE) -> list:
    """
    Returns confirmed Saved Payees derived strictly from settled transactions
    and committed merchant_tags (never unconfirmed/cancelled pending rows).
    """
    init_db(db_path)
    with get_db_connection(db_path) as conn:
        rows = conn.execute(
            "SELECT t.payee_vpa, MAX(t.payee_name) AS payee_name, "
            "COALESCE(m.category_id, t.category_id, 6) AS category_id, "
            "COALESCE(c.name, 'Uncategorized') AS category_name, "
            "COUNT(t.txn_id) AS txn_count, MAX(t.timestamp) AS last_paid "
            "FROM transactions t "
            "LEFT JOIN merchant_tags m ON LOWER(t.payee_vpa) = m.vpa_pattern "
            "LEFT JOIN categories c ON COALESCE(m.category_id, t.category_id, 6) = c.category_id "
            "GROUP BY LOWER(t.payee_vpa) "
            "ORDER BY MAX(t.timestamp) DESC"
        ).fetchall()
        return [dict(r) for r in rows]


def get_user_profile(db_path: str = DB_FILE) -> dict:
    """Fetches user profile dictionary."""
    init_db(db_path)
    with get_db_connection(db_path) as conn:
        row = conn.execute("SELECT * FROM user_profile LIMIT 1").fetchone()
        return dict(row) if row else {}


def update_monthly_budget(new_budget: float, db_path: str = DB_FILE) -> bool:
    """Updates the user's monthly budget threshold."""
    init_db(db_path)
    with get_db_connection(db_path) as conn:
        conn.execute(
            "UPDATE user_profile SET monthly_budget = ? WHERE id = (SELECT id FROM user_profile LIMIT 1)",
            (float(new_budget),),
        )
        conn.commit()
        return True


def get_categories(db_path: str = DB_FILE) -> list:
    """Fetches all predefined categories and budget limits."""
    init_db(db_path)
    with get_db_connection(db_path) as conn:
        rows = conn.execute(
            "SELECT category_id, name, budget_limit, icon_name, is_default FROM categories ORDER BY category_id ASC"
        ).fetchall()
        return [dict(r) for r in rows]


def save_merchant_tag(payee_vpa: str, category_id: int, confidence: float = 1.0, db_path: str = DB_FILE) -> bool:
    """Persists manual user tag into Tier 1 merchant_tags memory table."""
    vpa_clean = (payee_vpa or "").strip().lower()
    if not validate_vpa_syntax(vpa_clean):
        raise ValueError(f"Cannot save merchant tag for invalid VPA: {payee_vpa!r}")
    init_db(db_path)
    with get_db_connection(db_path) as conn:
        conn.execute(
            "INSERT OR REPLACE INTO merchant_tags (vpa_pattern, category_id, confidence) VALUES (?, ?, ?)",
            (vpa_clean, int(category_id), float(confidence)),
        )
        conn.commit()
        return True


def get_recent_transactions(limit: int = 10, db_path: str = DB_FILE) -> list:
    """Returns recently settled transactions formatted with category names."""
    init_db(db_path)
    with get_db_connection(db_path) as conn:
        rows = conn.execute(
            "SELECT t.txn_id, t.amount, t.payee_vpa, t.payee_name, t.timestamp, c.name AS category_name, t.is_anomaly, t.notes "
            "FROM transactions t LEFT JOIN categories c ON t.category_id = c.category_id "
            "ORDER BY t.timestamp DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]


def _cleanup_test_db(path: str) -> None:
    """Safely removes temporary test database and WAL sidecar files on Windows."""
    for f in [path, f"{path}-wal", f"{path}-shm"]:
        if os.path.exists(f):
            try:
                os.remove(f)
            except PermissionError:
                pass


if __name__ == "__main__":
    import tempfile

    test_db = os.path.join(tempfile.gettempdir(), "test_tracker_anuj_m1c2.db")
    _cleanup_test_db(test_db)

    print("--- [Anuj M1-C2 #75] Running Isolated Database Self-Test Suite ---")

    # 1. Test init_db and baseline tables
    print("[1/7] Testing init_db() & schema generation...")
    init_db(test_db)
    cats = get_categories(test_db)
    assert len(cats) == 6, f"Expected 6 categories, got {len(cats)}"
    prof = get_user_profile(test_db)
    assert prof.get("monthly_budget") == 12000.0, "Expected default monthly budget Rs. 12,000"

    # 2. Test VPA syntax validation gate in create_pending_txn
    print("[2/7] Testing VPA syntax pre-check in create_pending_txn()...")
    for bad_vpa in ("", "invalid_vpa", "no-handle@", "@no-user", "bad..dot@upi", "has space@okaxis"):
        try:
            create_pending_txn(50.0, bad_vpa, "Bad", f"upi://pay?pa={bad_vpa}", db_path=test_db)
            assert False, f"Invalid VPA {bad_vpa!r} should have raised ValueError"
        except ValueError:
            pass

    # 3. Test create_pending_txn & get_unresolved_pending
    print("[3/7] Testing create_pending_txn() & DESC ordering...")
    p1 = create_pending_txn(199.0, "zomato@icici", "Zomato", "upi://pay?pa=zomato@icici&am=199.00", db_path=test_db)
    p2 = create_pending_txn(45.0, "newvendor@okaxis", "New Vendor", "upi://pay?pa=newvendor@okaxis&am=45.00", db_path=test_db)
    p3 = create_pending_txn(1.0, "test@okaxis", "Test Viva", "upi://pay?pa=test@okaxis&am=1.00", db_path=test_db)
    unresolved = get_unresolved_pending(test_db)
    assert len(unresolved) == 3 and unresolved[0]["internal_id"] == p3

    # 4. Test atomic rollback on CANCELLED/FAILURE: pending stays CANCELLED, no transaction, no merchant_tag
    print("[4/7] Testing atomic rollback on CANCELLED/FAILURE (zero merchant_tags leak)...")
    res2 = resolve_pending_txn(p2, status="FAILURE", category_id=3, learn_merchant=True, notes="Failed UPI", db_path=test_db)
    assert res2["success"] is True and res2["status"] == "CANCELLED"
    with get_db_connection(test_db) as conn:
        tag_row = conn.execute("SELECT * FROM merchant_tags WHERE vpa_pattern = 'newvendor@okaxis'").fetchone()
        assert tag_row is None, "Cancelled/failed payment must NEVER commit to merchant_tags"
        pend_row = conn.execute("SELECT status FROM pending_transactions WHERE internal_id = ?", (p2,)).fetchone()
        assert pend_row["status"] == "CANCELLED", "Failed pending row must stay CANCELLED for audit"

    # 5. Test confirmed payment commits transaction + optional learn_merchant atomically
    print("[5/7] Testing confirmed payment atomic commit + Saved Payees...")
    res1 = resolve_pending_txn(p1, status="RESOLVED", notes="Lunch order", db_path=test_db)
    assert res1["success"] is True and res1["txn_id"].startswith("MANUAL_VERIFY_") and res1["category_id"] == 1
    res3 = resolve_pending_txn(
        p3, status="RESOLVED", txn_id="UPI634389102938", category_id=2, learn_merchant=True, notes="Confirmed", db_path=test_db
    )
    assert res3["success"] is True and res3["txn_id"] == "UPI634389102938" and res3["category_id"] == 2
    saved_payees = get_saved_payees(test_db)
    saved_vpas = {sp["payee_vpa"] for sp in saved_payees}
    assert "zomato@icici" in saved_vpas and "test@okaxis" in saved_vpas
    assert "newvendor@okaxis" not in saved_vpas, "Cancelled payee must not appear in Saved Payees"

    # 6. Test cid==6 post-save auto-tagger hook
    print("[6/7] Testing cid==6 post-save tagger hook...")
    p4 = create_pending_txn(120.0, "swiggy@hdfcbank", "Swiggy", "upi://pay?pa=swiggy@hdfcbank&am=120.00", db_path=test_db)
    res4 = resolve_pending_txn(p4, status="RESOLVED", category_id=6, notes="Contracts cid=6 test", db_path=test_db)
    assert res4["success"] is True and res4["category_id"] == 1

    # 7. Test Helper CRUD functions
    print("[7/7] Testing helper CRUD queries & updates...")
    recent = get_recent_transactions(5, db_path=test_db)
    assert len(recent) == 3
    save_merchant_tag("chai@upi", 1, 1.0, db_path=test_db)
    update_monthly_budget(15000.0, db_path=test_db)
    assert get_user_profile(test_db)["monthly_budget"] == 15000.0

    _cleanup_test_db(test_db)
    print("\n[ALL PASS] Anuj M1-C2 #75 SQLite v1.1 Database Layer unit tests passed successfully!")
