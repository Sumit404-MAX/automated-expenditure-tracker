"""Uday Paswan — Pure-Python 3-Tier Smart Categorization, PT-09 Handle Guard & Category Override (M1-C2 #77)."""

from contextlib import closing
import os
import re
import sqlite3
import urllib.parse
from src.db.seed_mock_data import DB_FILE, seed_mock_database

DEFAULT_CATEGORY_ID = 6
DEFAULT_CATEGORY_NAME = "Uncategorized"

CATEGORY_NAMES = {
    1: "Food & Dining",
    2: "Travel",
    3: "Groceries",
    4: "Fuel",
    5: "Utilities",
    6: "Uncategorized",
}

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
            r"snack|snacks|refreshment|canteen|cafeteria|\bmess\b|tiffin|dabba|rasoi|bhojanalaya|dhaba|restaurant|"
            r"restro|bistro|cafe|bakery|bakers|confectionery|sweet|sweets|mithai|mishthan|food|foods|foodie|"
            r"kitchen|diner|dining|\beat\b|eatery|zaika|tadka|bawarchi|caterer|catering",
            re.IGNORECASE,
        ),
    ),
    (
        2,
        "Travel",
        re.compile(
            r"\buber\b|\bola\b|rapido|indrive|blusmart|blu smart|meru|savaari|zoomcar|revv|yulu|bounce|vogo|"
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
            r"reliance fresh|jiomart|jio mart|spencers|star bazaar|easyday|nature basket|24seven|\bsafal\b|"
            r"mother dairy|\bamul\b|country delight|milkbasket|freshtohome|licious|"
            r"kirana|kiryana|general store|provision|provisions|departmental|supermarket|supermart|hypermarket|"
            r"\bmart\b|grocery|groceries|rashan|ration|\batta\b|chakki|flour mill|\brice\b|\bdal\b|spices|masala|"
            r"dry fruit|dryfruits|sabzi|subzi|vegetable|veggies|fruits|\bmandi\b|organic|dairy|\bmilk\b|paneer|"
            r"\begg\b|eggs|poultry|meat|mutton|chicken shop|daily needs|home needs",
            re.IGNORECASE,
        ),
    ),
    (
        4,
        "Fuel",
        re.compile(
            r"hpcl|hindustan petroleum|bpcl|bharat petroleum|iocl|indian oil|indianoil|reliance petroleum|"
            r"jio-bp|jiobp|nayara|essar|\bshell\b|totalenergies|\bigl\b|indraprastha gas|\bmgl\b|adani gas|"
            r"\bcng\b|petrol|diesel|fuel|filling station|gas station|fuel station|petrol pump|\bpump\b|"
            r"octane|xtrapower|smartfleet|ev charging|tata power ez|statiq|ather grid|chargezone",
            re.IGNORECASE,
        ),
    ),
    (
        5,
        "Utilities",
        re.compile(
            r"\bjio\b|myjio|\bairtel\b|\bvi\b|vodafone|\bidea\b|bsnl|mtnl|act fibernet|excitel|hathway|tikona|"
            r"tata play|tataplay|tatasky|dish tv|dishtv|\bd2h\b|sun direct|\bdth\b|recharge|prepaid|postpaid|"
            r"broadband|wifi|wi-fi|fiber|fibernet|internet|telecom|mobile bill|telephone|"
            r"uppcl|pvvnl|dvvnl|mvvnl|npcl|torrent power|bses|brpl|bypl|tpddl|ndpl|tata power|tatapower|"
            r"adani electricity|mahavitaran|mseb|bescom|tangedco|cesc|wbsedcl|pspcl|dhbvn|uhbvn|"
            r"electricity|electric|\bpower\b|bijli|jal board|\bdjb\b|\bwater\b|sewage|"
            r"indane|bharatgas|bharat gas|hp gas|hpgas|piped gas|\bpng\b|\bgas\b|cylinder|"
            r"municipal|property tax|house tax|maintenance|utility|utilities|billdesk|bbps",
            re.IGNORECASE,
        ),
    ),
]


def _extract_vpa_local_part(payee_vpa: str) -> str:
    """Strips the '@psp' bank handle so personal VPAs like sum-404@jio or rahul@airtel do not false-positive."""
    vpa = urllib.parse.unquote_plus(str(payee_vpa or "")).strip().lower()
    if "@" in vpa:
        return vpa.split("@", 1)[0]
    return vpa


def _normalize_search_text(payee_vpa: str, payee_name: str) -> str:
    """Normalizes VPA local-part (before '@') + unquoted payee_name so \\b regex boundaries match cleanly."""
    vpa_local = _extract_vpa_local_part(payee_vpa)
    name_clean = urllib.parse.unquote_plus(str(payee_name or "")).strip()
    raw = f"{vpa_local} {name_clean}"
    return re.sub(r"[._\-/]+", " ", raw).strip()


def _resolve_valid_category_name(category_id: int, db_path: str = DB_FILE):
    """Validates category_id against SQLite categories table (or CATEGORY_NAMES fallback); returns None if invalid."""
    cid = int(category_id)
    if db_path and os.path.exists(db_path):
        try:
            with closing(sqlite3.connect(db_path, timeout=5.0)) as conn:
                row = conn.execute(
                    "SELECT name FROM categories WHERE category_id = ?;",
                    (cid,),
                ).fetchone()
                return str(row[0]) if (row and row[0]) else None
        except Exception:
            pass
    return CATEGORY_NAMES.get(cid)


def categorize_transaction(
    payee_vpa: str,
    payee_name: str,
    db_path: str = DB_FILE,
    override_category_id: int = None,
) -> dict:
    """3-Tier Categorization: User Override -> Tier 1 (SQLite merchant_tags) -> Tier 2 (Regex) -> Tier 3.

    PT-09 fix: Tier 1 matches full normalized VPA; Tier 2 strips '@handle' so PSP handles (@jio, @airtel)
    never hijack personal P2P transfers. Invalid override_category_id values (e.g. 999) are safely ignored.
    """
    vpa_clean = urllib.parse.unquote_plus(str(payee_vpa or "")).strip().lower()
    name_clean = urllib.parse.unquote_plus(str(payee_name or "")).strip()

    # Optional Verify & Pay interactive category override (validated against live categories table)
    if override_category_id is not None:
        try:
            cid = int(override_category_id)
            cname = _resolve_valid_category_name(cid, db_path=db_path)
            if cname is not None:
                return {
                    "category_id": cid,
                    "category_name": cname,
                    "needs_user_tag": cid == DEFAULT_CATEGORY_ID,
                    "confidence": 1.0,
                    "tier": "User Override",
                }
        except (TypeError, ValueError):
            pass

    # Tier 1: Exact full-VPA lookup in SQLite merchant_tags (non-destructive, short timeout)
    if vpa_clean and db_path and os.path.exists(db_path):
        try:
            with closing(sqlite3.connect(db_path, timeout=5.0)) as conn:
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
            pass

    # Tier 2: Pre-compiled Indian merchant regex on VPA local-part (before '@') + payee_name only
    vpa_local = _extract_vpa_local_part(vpa_clean)
    normalized = _normalize_search_text(vpa_clean, name_clean)
    combined = f"{vpa_local} {name_clean} {normalized}"
    for cid, cname, pattern in COMPILED_REGEX_RULES:
        if pattern.search(combined):
            return {
                "category_id": cid,
                "category_name": cname,
                "needs_user_tag": False,
                "confidence": 0.85,
                "tier": "Tier 2 (Regex Heuristic)",
            }

    # Tier 3: Safe fallback for unknown / personal P2P VPAs (e.g. sum-404@jio)
    return {
        "category_id": DEFAULT_CATEGORY_ID,
        "category_name": DEFAULT_CATEGORY_NAME,
        "needs_user_tag": True,
        "confidence": 0.0,
        "tier": "Tier 3 (Needs 1-Tap User Tag)",
    }


def save_merchant_tag(payee_vpa: str, category_id: int, db_path: str = DB_FILE) -> bool:
    """Persists a normalized VPA -> category_id mapping into SQLite merchant_tags (Tier 1 memory)."""
    vpa_clean = urllib.parse.unquote_plus(str(payee_vpa or "")).strip().lower()
    if not vpa_clean or not db_path or not os.path.exists(db_path):
        return False
    try:
        cid = int(category_id)
        with closing(sqlite3.connect(db_path, timeout=5.0)) as conn:
            conn.execute("PRAGMA foreign_keys = ON;")
            conn.execute(
                "INSERT OR REPLACE INTO merchant_tags (vpa_pattern, category_id, confidence) "
                "VALUES (?, ?, 1.0);",
                (vpa_clean, cid),
            )
            conn.commit()
        return True
    except Exception:
        return False


def apply_category_override(
    payee_vpa: str,
    category_id: int,
    txn_id: str = None,
    learn_merchant: bool = True,
    db_path: str = DB_FILE,
) -> dict:
    """Handles Verify & Pay user category override on confirmed payment.

    - Saves VPA -> category_id into merchant_tags (when learn_merchant=True and category_id != 6)
      so future payments to that VPA auto-tag via Tier 1.
    - Optionally updates transactions.category_id if txn_id is provided.
    - Non-blocking: never raises into the payment flow.
    """
    vpa_clean = urllib.parse.unquote_plus(str(payee_vpa or "")).strip().lower()
    fallback = {
        "success": False,
        "payee_vpa": vpa_clean,
        "category_id": DEFAULT_CATEGORY_ID,
        "category_name": DEFAULT_CATEGORY_NAME,
        "merchant_learned": False,
        "txn_updated": False,
        "tier": "Fallback (Non-Blocking)",
    }

    if not db_path or not os.path.exists(db_path):
        return fallback

    try:
        cid = int(category_id)
        with closing(sqlite3.connect(db_path, timeout=5.0)) as conn:
            conn.execute("PRAGMA foreign_keys = ON;")
            cat_row = conn.execute(
                "SELECT name FROM categories WHERE category_id = ?;",
                (cid,),
            ).fetchone()
            if not cat_row:
                return fallback
            cname = str(cat_row[0])

            merchant_learned = False
            if learn_merchant and vpa_clean and cid != DEFAULT_CATEGORY_ID:
                conn.execute(
                    "INSERT OR REPLACE INTO merchant_tags (vpa_pattern, category_id, confidence) "
                    "VALUES (?, ?, 1.0);",
                    (vpa_clean, cid),
                )
                merchant_learned = True

            txn_updated = False
            if txn_id:
                cur = conn.execute(
                    "UPDATE transactions SET category_id = ? WHERE txn_id = ?;",
                    (cid, str(txn_id)),
                )
                txn_updated = cur.rowcount > 0

            conn.commit()

        return {
            "success": True,
            "payee_vpa": vpa_clean,
            "category_id": cid,
            "category_name": cname,
            "merchant_learned": merchant_learned,
            "txn_updated": txn_updated,
            "tier": "User Override (Learned Tier 1)" if merchant_learned else "User Override",
        }
    except Exception:
        return fallback


def auto_tag_saved_transaction(
    txn_id: str,
    db_path: str = DB_FILE,
    force_retag: bool = False,
    override_category_id: int = None,
) -> dict:
    """Lightweight post-save hook for a single M1 SQLite transaction row (lock-free, no nested connections).

    - Closes the initial read connection before calling apply_category_override() or categorize_transaction()
      to prevent Android SQLite write-lock contention.
    - If override_category_id is passed from Verify & Pay, applies it AND learns the merchant VPA.
    - Otherwise preserves any existing non-default category unless force_retag=True.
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

    try:
        # 1. Short read-only lookup; connection is closed immediately on exit
        with closing(sqlite3.connect(db_path, timeout=5.0)) as conn:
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

        # 2. Interactive Verify & Pay override path (read connection is already closed)
        if override_category_id is not None:
            ov = apply_category_override(
                payee_vpa=payee_vpa,
                category_id=int(override_category_id),
                txn_id=txn_id,
                learn_merchant=True,
                db_path=db_path,
            )
            if ov["success"]:
                return {
                    "txn_id": str(txn_id),
                    "updated": ov["txn_updated"],
                    "category_id": ov["category_id"],
                    "category_name": ov["category_name"],
                    "needs_user_tag": ov["category_id"] == DEFAULT_CATEGORY_ID,
                    "confidence": 1.0,
                    "tier": ov["tier"],
                }

        # 3. Preserve already-tagged rows (including user-picked categories) unless force_retag is True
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

        # 4. Run 3-tier categorization outside any write lock, then commit a single short UPDATE
        tag = categorize_transaction(payee_vpa, payee_name, db_path=db_path)
        new_cid = int(tag["category_id"])
        updated = current_cid is None or int(current_cid) != new_cid

        if updated:
            with closing(sqlite3.connect(db_path, timeout=5.0)) as conn:
                conn.execute("PRAGMA foreign_keys = ON;")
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


def auto_tag_uncategorized_transactions(db_path: str = DB_FILE, limit: int = 50) -> dict:
    """Lightweight post-save sweep for any M1 SQLite rows with NULL or Uncategorized (6) category_id."""
    summary = {"scanned": 0, "tagged": 0, "still_uncategorized": 0, "results": []}
    if not db_path or not os.path.exists(db_path):
        return summary

    try:
        with closing(sqlite3.connect(db_path, timeout=5.0)) as conn:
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
            with closing(sqlite3.connect(db_path, timeout=5.0)) as conn:
                conn.execute("PRAGMA foreign_keys = ON;")
                conn.executemany(
                    "UPDATE transactions SET category_id = ? WHERE txn_id = ?;",
                    updates,
                )
                conn.commit()
    except Exception:
        pass

    return summary


if __name__ == "__main__":
    import tempfile

    # 1. Verify Tier 1, Tier 2, Tier 3 & PT-09 personal VPA false-positive guards on isolated DB
    with tempfile.TemporaryDirectory() as tmpdir:
        test_db = os.path.join(tmpdir, "m1_c2_tagger_test.db")
        seed_mock_database(test_db, force_reset=True)

        # Tier 1 seeded merchant
        r_tier1 = categorize_transaction("zomato@icici", "Zomato", db_path=test_db)
        assert r_tier1["category_id"] == 1 and r_tier1["confidence"] == 1.0 and "Tier 1" in r_tier1["tier"], r_tier1

        # PT-09 CRITICAL CHECK: Personal VPAs with @jio / @airtel / name substrings MUST return Tier 3
        pt09_personal_vpas = [
            ("sum-404@jio", "Sumit Kushwaha"),
            ("sum-404@jio", ""),
            ("rahul.verma@airtel", "Rahul Verma"),
            ("bhola.sharma@okaxis", "Bhola Sharma"),
            ("kuber.singh@okicici", "Kuber Singh"),
            ("chaitanya.sharma@okaxis", "Chaitanya Sharma"),
            ("amulya.verma@okaxis", "Amulya Verma"),
            ("safalta.sharma@okicici", "Safalta Sharma"),
            ("mandira.roy@ybl", "Mandira Roy"),
            ("messi.fan@okaxis", "Messi Fan"),
        ]
        for vpa, pname in pt09_personal_vpas:
            res = categorize_transaction(vpa, pname, db_path=test_db)
            assert res["category_id"] == 6 and res["needs_user_tag"] is True, f"PT-09 false positive for {vpa}: {res}"

        # PR #79 review check: invalid override_category_id (e.g. 999, -1) MUST be ignored
        r_invalid_ov1 = categorize_transaction("zomato@icici", "Zomato", db_path=test_db, override_category_id=999)
        assert r_invalid_ov1["category_id"] == 1 and "Tier 1" in r_invalid_ov1["tier"], r_invalid_ov1
        r_invalid_ov2 = categorize_transaction("sum-404@jio", "Sumit Kushwaha", db_path=test_db, override_category_id=999)
        assert r_invalid_ov2["category_id"] == 6 and r_invalid_ov2["needs_user_tag"] is True and "Tier 3" in r_invalid_ov2["tier"], r_invalid_ov2

        # None / empty input guard
        r_empty = categorize_transaction(None, None, db_path=test_db)
        assert r_empty["category_id"] == 6 and r_empty["needs_user_tag"] is True

        # 2. Verify Interactive Category Override -> saves to merchant_tags -> repeat payment hits Tier 1!
        with closing(sqlite3.connect(test_db)) as conn:
            conn.execute("PRAGMA foreign_keys = ON;")
            conn.execute(
                "INSERT INTO transactions VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                ("M1C2_OV_001", 10.0, "sum-404@jio", "Sumit Kushwaha", "2026-12-14 22:00:00", 6, 0, "Verify & Pay override test"),
            )
            conn.execute(
                "INSERT INTO transactions VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                ("M1C2_SWEEP_001", 50.0, "sharma_chai@ybl", "Sharma%20Chai", "2026-12-14 22:05:00", None, 0, "Encoded chai test"),
            )
            conn.commit()

        # User picks Food & Dining (1) on Verify & Pay for sum-404@jio and confirms payment
        ov_res = auto_tag_saved_transaction("M1C2_OV_001", db_path=test_db, override_category_id=1)
        assert ov_res["updated"] is True and ov_res["category_id"] == 1 and ov_res["needs_user_tag"] is False, ov_res

        # Next payment to sum-404@jio MUST auto-tag via Tier 1 (Memory Match)
        repeat_res = categorize_transaction("sum-404@jio", "Sumit Kushwaha", db_path=test_db)
        assert repeat_res["category_id"] == 1 and repeat_res["needs_user_tag"] is False, repeat_res
        assert "Tier 1" in repeat_res["tier"] and repeat_res["confidence"] == 1.0, repeat_res

        # Direct override preview via categorize_transaction(..., override_category_id=3)
        preview_ov = categorize_transaction("unknown@upi", "Local Shop", db_path=test_db, override_category_id=3)
        assert preview_ov["category_id"] == 3 and preview_ov["category_name"] == "Groceries" and preview_ov["tier"] == "User Override", preview_ov

        # Batch sweep tags NULL/Uncategorized rows cleanly
        sweep = auto_tag_uncategorized_transactions(db_path=test_db)
        assert sweep["scanned"] >= 1 and sweep["tagged"] >= 1, sweep

        # 3. Verify 20 Sample Indian Merchants still classify 100% accurately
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
            res = categorize_transaction(vpa, m_name, db_path=test_db)
            assert res["category_id"] == expected_cid, f"Mismatch for {m_name}: {res}"

    print(
        "[PASS] Uday M1-C2 #77 PR #79 Review Fixes (Lock-Free Hook, Override Validation, Word Boundaries) Verified:",
        {"override_learned": ov_res["tier"], "repeat_tier": repeat_res["tier"]},
    )