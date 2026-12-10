"""
src/db/database.py
Anuj Kushwaha — Production SQLite v1.1 Database Access Layer (Task S1-01 / M1-C1).
Automated Expenditure Tracker with QR-Integrated Payment Gateway Log Analysis.
"""

from contextlib import contextmanager
import os
import sqlite3
from datetime import datetime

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


def _ensure_parent_dir(db_path: str) -> None:
    """Ensures parent directory exists on Android (FLET_APP_STORAGE_DATA) or custom paths."""
    parent = os.path.dirname(os.path.abspath(db_path))
    if parent and not os.path.exists(parent):
        os.makedirs(parent, exist_ok=True)


@contextmanager
def get_db_connection(db_path: str = DB_FILE, timeout: float = 10.0):
    """
    Context manager that opens an SQLite connection, enables foreign keys and WAL mode,
    and guarantees conn.close() on exit to avoid Windows file locks (WinError 32) and
    Android brief lock contention.
    """
    _ensure_parent_dir(db_path)
    conn = sqlite3.connect(db_path, timeout=timeout)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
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
    """Logs payment intent before launching external UPI app. Returns unique auto-increment internal_id."""
    if float(amount) <= 0:
        raise ValueError(f"Pending transaction amount must be > 0, got: {amount}")
    init_db(db_path)
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with get_db_connection(db_path) as conn:
        cur = conn.cursor()
        cur.execute(
            "INSERT INTO pending_transactions (amount, payee_vpa, payee_name, raw_qr_uri, init_time, status) VALUES (?, ?, ?, ?, ?, 'PENDING')",
            (round(float(amount), 2), str(payee_vpa).strip(), str(payee_name).strip(), str(raw_qr_uri).strip(), now_str),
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
    """Invokes Uday's M1-C1 post-save auto-tagger hook without ever blocking transaction persistence."""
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
) -> dict:
    """
    Atomically resolves a pending transaction strictly targeting WHERE internal_id = ?.
    Reads pending row and computes category + anomaly BEFORE opening the SQLite write
    transaction so no secondary connection opens during an uncommitted write lock on Android.
    Triggers Uday's auto_tag_saved_transaction() whenever an Uncategorized (cid == 6) row saves.
    """
    init_db(db_path)

    if isinstance(status, bool):
        is_confirmed = status
        status_upper = "RESOLVED" if status else "CANCELLED"
    else:
        status_upper = str(status or "RESOLVED").strip().upper()
        is_confirmed = status_upper in ("RESOLVED", "SUCCESS", "CONFIRMED", "PAID", "TRUE", "1")
        if is_confirmed:
            status_upper = "RESOLVED"

    # 1. Read pending row BEFORE opening write lock
    with get_db_connection(db_path) as conn:
        row = conn.execute(
            "SELECT amount, payee_vpa, payee_name FROM pending_transactions WHERE internal_id = ?",
            (internal_id,),
        ).fetchone()

    if not row:
        return {"success": False, "error": f"internal_id {internal_id} not found"}

    amount = float(row["amount"])
    payee_vpa = str(row["payee_vpa"])
    payee_name = str(row["payee_name"])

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

    # 3. Single short atomic write transaction (no external calls while locked)
    with get_db_connection(db_path) as conn:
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
        conn.commit()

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
    init_db(db_path)
    with get_db_connection(db_path) as conn:
        conn.execute(
            "INSERT OR REPLACE INTO merchant_tags (vpa_pattern, category_id, confidence) VALUES (?, ?, ?)",
            (payee_vpa.lower().strip(), int(category_id), float(confidence)),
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

    test_db = os.path.join(tempfile.gettempdir(), "test_tracker_anuj_m1.db")
    _cleanup_test_db(test_db)

    print("--- [Anuj M1-C1] Running Isolated Database Self-Test Suite ---")

    # 1. Test init_db and baseline tables
    print("[1/6] Testing init_db() & schema generation...")
    init_db(test_db)
    cats = get_categories(test_db)
    assert len(cats) == 6, f"Expected 6 categories, got {len(cats)}"
    prof = get_user_profile(test_db)
    assert prof.get("monthly_budget") == 12000.0, "Expected default monthly budget Rs. 12,000"

    # 2. Test create_pending_txn
    print("[2/6] Testing create_pending_txn() state logging...")
    p1 = create_pending_txn(199.0, "zomato@icici", "Zomato", "upi://pay?pa=zomato@icici&am=199.00", db_path=test_db)
    p2 = create_pending_txn(45.0, "chai@upi", "Chai Point", "upi://pay?pa=chai@upi&am=45.00", db_path=test_db)
    p3 = create_pending_txn(1.0, "test@okaxis", "Test Viva", "upi://pay?pa=test@okaxis&am=1.00", db_path=test_db)
    assert p1 > 0 and p2 > p1 and p3 > p2, f"Expected sequential positive internal IDs, got {p1}, {p2}, {p3}"

    # 3. Test get_unresolved_pending
    print("[3/6] Testing get_unresolved_pending() ordering...")
    unresolved = get_unresolved_pending(test_db)
    assert len(unresolved) == 3, f"Expected 3 unresolved rows, got {len(unresolved)}"
    assert unresolved[0]["internal_id"] == p3, "Expected DESC ordering (newest first)"

    # 4. Test resolve_pending_txn isolation (WHERE internal_id = ?) + fallback ID + cid==6 hook
    print("[4/6] Testing resolve_pending_txn() lock-free pre-read & cid==6 post-save hook...")
    res1 = resolve_pending_txn(p1, status="RESOLVED", notes="Lunch order", db_path=test_db)
    assert res1["success"] is True
    assert res1["txn_id"].startswith("MANUAL_VERIFY_")
    assert res1["category_id"] == 1, f"Expected Food & Dining (1), got {res1['category_id']}"

    # Simulate src/contracts.py passing category_id=6 explicitly -> should invoke post-save tagger hook
    p4 = create_pending_txn(120.0, "swiggy@hdfcbank", "Swiggy", "upi://pay?pa=swiggy@hdfcbank&am=120.00", db_path=test_db)
    res4 = resolve_pending_txn(p4, status="RESOLVED", category_id=6, notes="Contracts cid=6 test", db_path=test_db)
    assert res4["success"] is True and res4["category_id"] == 1, (
        f"Expected cid==6 post-save tagger hook to re-tag Swiggy to 1, got {res4['category_id']}"
    )

    # 5. Test real UPI txn_id capture + CANCELLED flow
    print("[5/6] Testing real NPCI txn_id persistence & CANCELLED status...")
    res3 = resolve_pending_txn(p3, status="RESOLVED", txn_id="UPI634389102938", notes="Real Rs.1 Viva Test", db_path=test_db)
    assert res3["success"] is True and res3["txn_id"] == "UPI634389102938"
    res2 = resolve_pending_txn(p2, status="CANCELLED", notes="User cancelled", db_path=test_db)
    assert res2["success"] is True and res2["status"] == "CANCELLED"
    assert len(get_unresolved_pending(test_db)) == 0, "Expected 0 unresolved pending rows"

    # 6. Test Helper CRUD functions
    print("[6/6] Testing helper CRUD queries & updates...")
    recent = get_recent_transactions(5, db_path=test_db)
    assert len(recent) == 3
    assert any(r["txn_id"] == "UPI634389102938" and r["amount"] == 1.0 for r in recent)

    save_merchant_tag("chai@upi", 1, 1.0, db_path=test_db)
    update_monthly_budget(15000.0, db_path=test_db)
    assert get_user_profile(test_db)["monthly_budget"] == 15000.0

    _cleanup_test_db(test_db)
    print("\n[ALL PASS] Anuj M1-C1 SQLite v1.1 Database Layer unit tests passed successfully!")