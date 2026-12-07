"""Uday Paswan — Pure-Python 3-Tier Smart Categorization & M1 Post-Save Hook (S0-05 / M1-C1 #67)."""

import os
import re
import sqlite3
import urllib.parse
from src.db.seed_mock_data import DB_FILE, seed_mock_database

DEFAULT_CATEGORY_ID = 6
DEFAULT_CATEGORY_NAME = "Uncategorized"

COMPILED_REGEX_RULES = [
    (
        1,
        "Food & Dining",
        re.compile(
            r"zomato|swiggy|eatsure|magicpin|box8|faasos|behrouz|ovenstory|wendys|dominos|pizzahut|pizza hut|"
            r"lapinoz|la pinoz|kfc|mcdonald|burgerking|burger king|subway|starbucks|chaayos|chaipoint|chai point|"
            r"ccd|barista|tim hortons|blue tokai|third wave|wow momo|haldiram|bikanervala|bikaner|aggarwal|aggrawal|"
            r"kaleva|nathu|baskin|naturals|kwality walls|keventers|sharmatea|"
            r"momo|momos|\broll\b|rolls|kathi|frankie|biryani|shawarma|kebab|kabab|tikka|tandoori|chaap|"
            r"burger|pizza|sandwich|toast|maggi|noodle|noodles|chowmein|manchurian|chinese|pasta|macaroni|"
            r"dosa|idli|\bvada\b|uttapam|sambhar|samosa|kachori|pakora|chaat|golgappa|pani puri|panipuri|bhel|tikki|"
            r"pav bhaji|vada pav|vadapav|chole|bhature|kulcha|rajma|chawal|kadhi|paratha|parantha|roti|naan|thali|"
            r"pulao|khichdi|poha|upma|jalebi|gulab jamun|rasgulla|rabri|kulfi|falooda|icecream|ice cream|sundae|"
            r"waffle|pancake|pastry|\bcake\b|brownie|donut|cookie|biscuit|namkeen|bhujia|"
            r"\bchai\b|\btea\b|coffee|espresso|cappuccino|latte|lassi|chaas|buttermilk|juice|shake|milkshake|"
            r"smoothie|sharbat|nimbu|soda|mojito|mocktail|cold drink|soft drink|lemonade|sugarcane|ganne|"
            r"snack|snacks|refreshment|canteen|cafeteria|mess|tiffin|dabba|rasoi|bhojanalaya|dhaba|restaurant|"
            r"restro|bistro|cafe|bakery|bakers|confectionery|sweet|sweets|mithai|mishthan|food|foods|foodie|"
            r"kitchen|diner|dining|\beat\b|eatery|zaika|tadka|bawarchi|caterer|catering",
            re.IGNORECASE,
        ),
    ),
    (
        2,
        "Travel",
        re.compile(
            r"uber|ola|rapido|indrive|blusmart|blu smart|meru|savaari|zoomcar|revv|yulu|bounce|vogo|"
            r"\bcab\b|cabs|\btaxi\b|\bauto\b|rickshaw|e-rickshaw|erickshaw|shuttle|carpool|\bride\b|rides|"
            r"irctc|rail|railway|\buts\b|metro|dmrc|nmrc|bmrc|mmrc|rrts|namo bharat|rapid rail|"
            r"redbus|abhibus|zingbus|intracity|nuego|flixbus|upsrtc|\bdtc\b|hrtc|rsrtc|msrtc|ksrtc|bmtc|"
            r"\bbus\b|transport|transit|commute|makemytrip|goibibo|ixigo|cleartrip|easemytrip|yatra|"
            r"agoda|booking\.com|airbnb|\boyo\b|indigo|air india|airindia|vistara|spicejet|akasa|"
            r"airline|airport|flight|fastag|nhai|\btoll\b|parking|\btour\b|travels|travel",
            re.IGNORECASE,
        ),
    ),
    (
        3,
        "Groceries",
        re.compile(
            r"blinkit|grofers|zepto|instamart|bigbasket|bbnow|bbdaily|dmart|d-mart|reliancesmart|reliance smart|"
            r"reliance fresh|jiomart|jio mart|spencers|star bazaar|easyday|nature basket|24seven|safal|"
            r"mother dairy|amul|country delight|milkbasket|freshtohome|licious|"
            r"kirana|kiryana|general store|provision|provisions|departmental|supermarket|supermart|hypermarket|"
            r"\bmart\b|grocery|groceries|rashan|ration|\batta\b|chakki|flour mill|\brice\b|\bdal\b|spices|masala|"
            r"dry fruit|dryfruits|sabzi|subzi|vegetable|veggies|fruits|mandi|organic|dairy|\bmilk\b|paneer|"
            r"\begg\b|eggs|poultry|meat|mutton|chicken shop|daily needs|home needs",
            re.IGNORECASE,
        ),
    ),
    (
        4,
        "Fuel",
        re.compile(
            r"hpcl|hindustan petroleum|bpcl|bharat petroleum|iocl|indian oil|indianoil|reliance petroleum|"
            r"jio-bp|jiobp|nayara|essar|shell|totalenergies|\bigl\b|indraprastha gas|\bmgl\b|adani gas|"
            r"\bcng\b|petrol|diesel|fuel|filling station|gas station|fuel station|petrol pump|\bpump\b|"
            r"octane|xtrapower|smartfleet|ev charging|tata power ez|statiq|ather grid|chargezone",
            re.IGNORECASE,
        ),
    ),
    (
        5,
        "Utilities",
        re.compile(
            r"jio|myjio|airtel|\bvi\b|vodafone|idea|bsnl|mtnl|act fibernet|excitel|hathway|tikona|"
            r"tata play|tataplay|tatasky|dish tv|dishtv|\bd2h\b|sun direct|\bdth\b|recharge|prepaid|postpaid|"
            r"broadband|wifi|wi-fi|fiber|fibernet|internet|telecom|mobile bill|telephone|"
            r"uppcl|pvvnl|dvvnl|mvvnl|npcl|torrent power|bses|brpl|bypl|tpddl|ndpl|tata power|tatapower|"
            r"adani electricity|mahavitaran|mseb|bescom|tangedco|cesc|wbsedcl|pspcl|dhbvn|uhbvn|"
            r"electricity|electric|power|bijli|jal board|\bdjb\b|water|sewage|"
            r"indane|bharatgas|bharat gas|hp gas|hpgas|piped gas|\bpng\b|\bgas\b|cylinder|"
            r"municipal|property tax|house tax|maintenance|utility|utilities|billdesk|bbps",
            re.IGNORECASE,
        ),
    ),
]


def _normalize_search_text(payee_vpa: str, payee_name: str) -> str:
    """Unquotes UPI QR fields and replaces separators so \\b regex boundaries match cleanly."""
    raw = f"{urllib.parse.unquote_plus(str(payee_vpa or ''))} {urllib.parse.unquote_plus(str(payee_name or ''))}"
    return re.sub(r"[._\-/@]+", " ", raw).strip()


def categorize_transaction(payee_vpa: str, payee_name: str, db_path: str = DB_FILE) -> dict:
    """3-Tier Categorization: Tier 1 (SQLite merchant_tags) -> Tier 2 (Regex) -> Tier 3 (User Tag Popup).

    Non-blocking & Android-safe: never resets or mutates the SQLite database on read errors.
    """
    vpa_clean = urllib.parse.unquote_plus(str(payee_vpa or "")).strip().lower()
    name_clean = urllib.parse.unquote_plus(str(payee_name or "")).strip()

    # Tier 1: Exact VPA lookup in SQLite merchant_tags (non-destructive, short timeout)
    if vpa_clean and db_path and os.path.exists(db_path):
        conn = None
        try:
            conn = sqlite3.connect(db_path, timeout=5.0)
            row = conn.execute(
                "SELECT m.category_id, c.name, m.confidence "
                "FROM merchant_tags m "
                "JOIN categories c ON m.category_id = c.category_id "
                "WHERE LOWER(TRIM(m.vpa_pattern)) = ?;",
                (vpa_clean,),
            ).fetchone()
            if row:
                return {
                    "category_id": int(row[0]),
                    "category_name": str(row[1]),
                    "needs_user_tag": False,
                    "confidence": float(row[2]),
                    "tier": "Tier 1 (Memory Match)",
                }
        except Exception:
            # Never block or reset real M1 SQLite DB on lock/schema errors; fall through to Tier 2
            pass
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass

    # Tier 2: Pre-compiled Indian merchant/VPA regex rules with word-boundary protection
    combined = f"{vpa_clean} {name_clean} {_normalize_search_text(vpa_clean, name_clean)}"
    for cid, cname, pattern in COMPILED_REGEX_RULES:
        if pattern.search(combined):
            return {
                "category_id": cid,
                "category_name": cname,
                "needs_user_tag": False,
                "confidence": 0.85,
                "tier": "Tier 2 (Regex Heuristic)",
            }

    # Tier 3: Safe fallback for unknown / P2P merchants
    return {
        "category_id": DEFAULT_CATEGORY_ID,
        "category_name": DEFAULT_CATEGORY_NAME,
        "needs_user_tag": True,
        "confidence": 0.0,
        "tier": "Tier 3 (Needs 1-Tap User Tag)",
    }


def auto_tag_saved_transaction(
    txn_id: str,
    db_path: str = DB_FILE,
    force_retag: bool = False,
) -> dict:
    """Lightweight post-save hook for a single M1 SQLite transaction row.

    Safe to call immediately after saving a ₹1 UPI payment:
    - Preserves any existing non-default category unless force_retag=True.
    - Updates transactions.category_id in place using PRAGMA foreign_keys = ON.
    - Never raises exceptions into the payment loop.
    """
    fallback = {
        "txn_id": str(txn_id or ""),
        "updated": False,
        "category_id": DEFAULT_CATEGORY_ID,
        "category_name": DEFAULT_CATEGORY_NAME,
        "needs_user_tag": True,
        "confidence": 0.0,
        "tier": "Fallback (Non-Blocking)",
    }

    if not txn_id or not db_path or not os.path.exists(db_path):
        return fallback

    conn = None
    try:
        conn = sqlite3.connect(db_path, timeout=5.0)
        conn.execute("PRAGMA foreign_keys = ON;")
        row = conn.execute(
            "SELECT t.payee_vpa, t.payee_name, t.category_id, c.name "
            "FROM transactions t "
            "LEFT JOIN categories c ON t.category_id = c.category_id "
            "WHERE t.txn_id = ?;",
            (txn_id,),
        ).fetchone()

        if not row:
            return fallback

        payee_vpa, payee_name, current_cid, current_cname = row

        # Preserve already-tagged rows unless force_retag is requested
        if not force_retag and current_cid is not None and int(current_cid) != DEFAULT_CATEGORY_ID:
            return {
                "txn_id": str(txn_id),
                "updated": False,
                "category_id": int(current_cid),
                "category_name": str(current_cname or DEFAULT_CATEGORY_NAME),
                "needs_user_tag": False,
                "confidence": 1.0,
                "tier": "Existing Tag Preserved",
            }

        tag = categorize_transaction(payee_vpa, payee_name, db_path=db_path)
        new_cid = int(tag["category_id"])
        updated = current_cid is None or int(current_cid) != new_cid

        if updated:
            conn.execute(
                "UPDATE transactions SET category_id = ? WHERE txn_id = ?;",
                (new_cid, txn_id),
            )
            conn.commit()

        return {
            "txn_id": str(txn_id),
            "updated": updated,
            "category_id": new_cid,
            "category_name": tag["category_name"],
            "needs_user_tag": tag["needs_user_tag"],
            "confidence": tag["confidence"],
            "tier": tag["tier"],
        }
    except Exception:
        return fallback
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def auto_tag_uncategorized_transactions(db_path: str = DB_FILE, limit: int = 50) -> dict:
    """Lightweight post-save sweep for any M1 SQLite rows with NULL or Uncategorized (6) category_id."""
    summary = {"scanned": 0, "tagged": 0, "still_uncategorized": 0, "results": []}
    if not db_path or not os.path.exists(db_path):
        return summary

    conn = None
    try:
        conn = sqlite3.connect(db_path, timeout=5.0)
        conn.execute("PRAGMA foreign_keys = ON;")
        rows = conn.execute(
            "SELECT txn_id, payee_vpa, payee_name, category_id "
            "FROM transactions "
            "WHERE category_id IS NULL OR category_id = ? "
            "ORDER BY timestamp DESC LIMIT ?;",
            (DEFAULT_CATEGORY_ID, max(1, int(limit))),
        ).fetchall()

        summary["scanned"] = len(rows)
        updates = []
        for tid, vpa, name, cur_cid in rows:
            tag = categorize_transaction(vpa, name, db_path=db_path)
            new_cid = int(tag["category_id"])
            if cur_cid is None or new_cid != int(cur_cid):
                updates.append((new_cid, tid))
            if new_cid != DEFAULT_CATEGORY_ID:
                summary["tagged"] += 1
            else:
                summary["still_uncategorized"] += 1
            summary["results"].append({"txn_id": tid, **tag})

        if updates:
            conn.executemany(
                "UPDATE transactions SET category_id = ? WHERE txn_id = ?;",
                updates,
            )
            conn.commit()
    except Exception:
        pass
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass

    return summary


if __name__ == "__main__":
    from contextlib import closing
    import tempfile

    # 1. Verify Tier 1, Tier 2, Tier 3 & edge cases on seeded DB
    seed_mock_database(DB_FILE)

    r_tier1 = categorize_transaction("zomato@icici", "Zomato")
    assert isinstance(r_tier1, dict) and r_tier1["category_id"] == 1
    assert r_tier1["category_name"] == "Food & Dining" and r_tier1["needs_user_tag"] is False
    assert r_tier1["confidence"] == 1.0 and "Tier 1" in r_tier1["tier"]

    r1 = categorize_transaction("apmomos@upi", "AP momos")
    assert r1["category_id"] == 1 and r1["category_name"] == "Food & Dining"
    assert r1["needs_user_tag"] is False and r1["confidence"] == 0.85

    # Underscore / URL-encoded QR edge case + word-boundary P2P false-positive guard
    r_encoded = categorize_transaction("sharma_chai@okaxis", "Sharma%20Chai")
    assert r_encoded["category_id"] == 1, f"Encoded/underscore chai failed: {r_encoded}"
    r_p2p = categorize_transaction("chaitanya.sharma@okaxis", "Chaitanya Sharma")
    assert r_p2p["category_id"] == 6 and r_p2p["needs_user_tag"] is True, f"False positive on P2P name: {r_p2p}"

    # None / empty input guard (non-blocking)
    r_empty = categorize_transaction(None, None)
    assert r_empty["category_id"] == 6 and r_empty["needs_user_tag"] is True

    # 2. Verify M1 Post-Save Hook on an isolated temporary SQLite DB (Windows-safe closing)
    with tempfile.TemporaryDirectory() as tmpdir:
        test_db = os.path.join(tmpdir, "m1_android_test.db")
        seed_mock_database(test_db, force_reset=True)

        with closing(sqlite3.connect(test_db)) as conn:
            conn.execute("PRAGMA foreign_keys = ON;")
            conn.execute(
                "INSERT INTO transactions VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                ("M1_TEST_001", 1.0, "swiggy@hdfcbank", "Swiggy", "2026-12-07 22:00:00", None, 0, "M1 Rs.1 Tier-1 test"),
            )
            conn.execute(
                "INSERT INTO transactions VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                ("M1_TEST_002", 1.0, "sharma_chai@ybl", "Sharma%20Chai", "2026-12-07 22:05:00", 6, 0, "M1 Rs.1 Tier-2 test"),
            )
            conn.execute(
                "INSERT INTO transactions VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                ("M1_TEST_003", 1.0, "tejas.friend@okaxis", "Tejas Kumar", "2026-12-07 22:10:00", None, 0, "M1 Rs.1 Tier-3 P2P test"),
            )
            conn.commit()

        # Single-row post-save hook on Tier 1 NULL row
        hook1 = auto_tag_saved_transaction("M1_TEST_001", db_path=test_db)
        assert hook1["updated"] is True and hook1["category_id"] == 1 and "Tier 1" in hook1["tier"], hook1

        # Re-running hook preserves existing tag (idempotent)
        hook1_again = auto_tag_saved_transaction("M1_TEST_001", db_path=test_db)
        assert hook1_again["updated"] is False and hook1_again["category_id"] == 1, hook1_again

        # Batch sweep on remaining NULL / Uncategorized rows
        sweep = auto_tag_uncategorized_transactions(db_path=test_db)
        assert sweep["scanned"] >= 2 and sweep["tagged"] >= 1 and sweep["still_uncategorized"] >= 1, sweep

        # Verify SQLite persisted values (closing releases Windows file lock before tmpdir cleanup)
        with closing(sqlite3.connect(test_db)) as conn:
            rows = dict(
                conn.execute(
                    "SELECT txn_id, category_id FROM transactions WHERE txn_id IN ('M1_TEST_001','M1_TEST_002','M1_TEST_003')"
                ).fetchall()
            )
        assert rows["M1_TEST_001"] == 1 and rows["M1_TEST_002"] == 1 and rows["M1_TEST_003"] == 6, rows

        # Missing row / missing DB path never raises
        assert auto_tag_saved_transaction("NON_EXISTENT", db_path=test_db)["updated"] is False
        assert auto_tag_saved_transaction("M1_TEST_001", db_path=os.path.join(tmpdir, "missing.db"))["updated"] is False

    # 3. Verify 20 Sample Indian Merchants
    sample_20_merchants = [
        ("zomato.order@hdfcbank", "Zomato India", 1),
        ("apmomos@upi", "AP Momos", 1),
        ("Nitracanteen.order@sbi", "NITRA CANTEEN", 1),
        ("haldiram.snacks@sbi", "Haldiram Bhujiawala", 1),
        ("sharmatea@upi", "Sharma Tea Stall", 1),
        ("uber.india@axis", "Uber Cab Trip", 2),
        ("ola.cabs@hdfcbank", "Ola Auto Ride", 2),
        ("rapido.bike@icici", "Rapido Bike Taxi", 2),
        ("irctc.tourism@sbi", "IRCTC Rail Ticket", 2),
        ("dmrc.smartcard@axis", "Delhi Metro Rail", 2),
        ("blinkit.grofers@hdfcbank", "Blinkit Instant", 3),
        ("zepto.now@icici", "Zepto Grocery", 3),
        ("bigbasket.daily@axis", "BigBasket Supermart", 3),
        ("dmart.avenue@sbi", "DMart Supermarket", 3),
        ("apnakirana@okaxis", "Apna Kirana Mart", 3),
        ("hpcl.retail@icici", "HPCL Petrol Pump", 4),
        ("bpcl.smartfleet@sbi", "BPCL Fuel Station", 4),
        ("iocl.xtrapower@axis", "Indian Oil Pump", 4),
        ("jio.prepaid@paytm", "Jio Mobile Recharge", 5),
        ("uppcl.bill@sbi", "UPPCL Electricity Bill", 5),
    ]
    for vpa, m_name, expected_cid in sample_20_merchants:
        res = categorize_transaction(vpa, m_name)
        assert res["category_id"] == expected_cid, f"Mismatch for {m_name}: {res}"

    print("[PASS] Uday M1-C1 #67 Post-Save Auto-Tagger & 3-Tier Engine Verified:", hook1, sweep["tagged"], "batch-tagged")