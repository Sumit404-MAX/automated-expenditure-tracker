"""Uday Paswan — Pure-Python SQLite Aggregation Queries & Financial Health Score Engine (S1-05 / M1-C2 #77)."""

from contextlib import closing
import os
import sqlite3
from datetime import datetime
from src.db.seed_mock_data import DB_FILE, seed_mock_database


def _ensure_seeded_db(db_path: str = DB_FILE) -> None:
    """Ensures tracker_dev.db exists and has seeded v1.1 tables without ever wiping live data."""
    if not db_path:
        return
    if not os.path.exists(db_path):
        seed_mock_database(db_path)
        return
    try:
        with closing(sqlite3.connect(db_path, timeout=5.0)) as conn:
            cat_count = conn.execute("SELECT COUNT(*) FROM categories").fetchone()[0]
            if cat_count == 0:
                seed_mock_database(db_path, force_reset=False)
    except sqlite3.OperationalError:
        # Never force-reset an existing Android/live DB on transient lock; only seed missing tables safely
        try:
            seed_mock_database(db_path, force_reset=False)
        except Exception:
            pass


def calculate_health_score(
    monthly_budget: float,
    spent: float,
    day: int = None,
    total_days: int = 30,
    anomalies: int = 0,
) -> dict:
    """Computes a clamped 0-100 Financial Health Score with strict PT-03 over-budget RED enforcement.

    Thresholds:
      - GREEN  (#10B981): 75..100 (on track within monthly budget)
      - YELLOW (#F59E0B): 45..74  (pacing ahead of ideal spend, still within budget)
      - RED    (#EF4444):  0..44  (over monthly budget OR severe pace/anomaly overrun)
    """
    day = max(1, int(day if day is not None else max(1, datetime.now().day)))
    total_days = max(1, int(total_days or 30))
    budget_val = float(monthly_budget or 0.0)
    spent_val = max(0.0, float(spent or 0.0))
    anomaly_count = max(0, int(anomalies or 0))

    if budget_val <= 0.0:
        return {
            "score": 50,
            "status": "YELLOW",
            "color": "#F59E0B",
            "ideal_spend": 0.0,
            "is_over_budget": False,
        }

    ideal = (budget_val / total_days) * min(day, total_days)
    is_over_budget = spent_val > budget_val

    if is_over_budget:
        # PT-03 fix: exceeding monthly_budget MUST drop into RED (<= 44, #EF4444)
        over_budget_ratio = (spent_val - budget_val) / budget_val
        raw_score = 44.0 - (over_budget_ratio * 60.0) - (anomaly_count * 5.0)
        score = int(max(0, min(44, round(raw_score))))
        status, color = "RED", "#EF4444"
    else:
        overspend_ratio = max(0.0, (spent_val - ideal) / max(1.0, ideal))
        raw_score = 100.0 - (overspend_ratio * 50.0) - (anomaly_count * 5.0)
        score = int(max(0, min(100, round(raw_score))))
        if score >= 75:
            status, color = "GREEN", "#10B981"
        elif score >= 45:
            status, color = "YELLOW", "#F59E0B"
        else:
            status, color = "RED", "#EF4444"

    return {
        "score": score,
        "status": status,
        "color": color,
        "ideal_spend": round(ideal, 2),
        "is_over_budget": is_over_budget,
    }


def get_monthly_spend_summary(db_path: str = DB_FILE) -> dict:
    """Queries user_profile and transactions for current month total spend, counts, and budget."""
    _ensure_seeded_db(db_path)
    with closing(sqlite3.connect(db_path, timeout=5.0)) as conn:
        prof_row = conn.execute("SELECT monthly_budget FROM user_profile LIMIT 1").fetchone()
        monthly_budget = float(prof_row[0]) if prof_row and prof_row[0] is not None else 12000.0

        tx_row = conn.execute(
            "SELECT COALESCE(SUM(amount), 0.0), COUNT(*) FROM transactions"
        ).fetchone()
        spent_this_month = round(float(tx_row[0] or 0.0), 2)
        transaction_count = int(tx_row[1] or 0)

        anomaly_count = int(
            conn.execute("SELECT COUNT(*) FROM transactions WHERE is_anomaly = 1").fetchone()[0]
        )
        pending_count = int(
            conn.execute(
                "SELECT COUNT(*) FROM pending_transactions WHERE status = 'PENDING'"
            ).fetchone()[0]
        )
        splits_count = int(conn.execute("SELECT COUNT(*) FROM bill_splits").fetchone()[0])

    return {
        "monthly_budget": monthly_budget,
        "spent_this_month": spent_this_month,
        "total_spent": spent_this_month,
        "transaction_count": transaction_count,
        "anomaly_count": anomaly_count,
        "pending_count": pending_count,
        "splits_count": splits_count,
    }


def get_category_wise_totals(db_path: str = DB_FILE) -> list:
    """Aggregates category-wise spend and transaction counts via LEFT JOIN without pandas."""
    _ensure_seeded_db(db_path)
    with closing(sqlite3.connect(db_path, timeout=5.0)) as conn:
        rows = conn.execute(
            "SELECT c.category_id, c.name, COALESCE(SUM(t.amount), 0.0) AS total_spent, "
            "c.budget_limit, c.icon_name, COUNT(t.txn_id) AS txn_count "
            "FROM categories c "
            "LEFT JOIN transactions t ON c.category_id = t.category_id "
            "GROUP BY c.category_id "
            "ORDER BY total_spent DESC, c.category_id ASC"
        ).fetchall()

    categories = []
    for r in rows:
        safe_limit = float(r[3]) if r[3] and float(r[3]) > 0.0 else 1.0
        categories.append(
            {
                "id": int(r[0]),
                "name": str(r[1]),
                "spent": round(float(r[2] or 0.0), 2),
                "limit": safe_limit,
                "budget_limit": safe_limit,
                "icon": str(r[4] or "help_outline"),
                "count": int(r[5] or 0),
            }
        )
    return categories


def get_recent_10_transactions(limit: int = 10, db_path: str = DB_FILE) -> list:
    """Fetches the most recent 10 transactions joined with category names."""
    _ensure_seeded_db(db_path)
    safe_limit = max(1, int(limit or 10))
    with closing(sqlite3.connect(db_path, timeout=5.0)) as conn:
        rows = conn.execute(
            "SELECT t.txn_id, t.amount, t.payee_vpa, t.payee_name, t.timestamp, "
            "COALESCE(c.name, 'Uncategorized'), t.is_anomaly "
            "FROM transactions t "
            "LEFT JOIN categories c ON t.category_id = c.category_id "
            "ORDER BY t.timestamp DESC LIMIT ?",
            (safe_limit,),
        ).fetchall()

    return [
        {
            "id": str(r[0]),
            "amount": round(float(r[1] or 0.0), 2),
            "vpa": str(r[2]),
            "name": str(r[3]),
            "date": str(r[4]),
            "category": str(r[5]),
            "anomaly": bool(r[6]),
        }
        for r in rows
    ]


def get_dashboard_summary(db_path: str = DB_FILE) -> dict:
    """Combines monthly aggregates, category totals, recent 10 txns, and Health Score for UI views."""
    totals = get_monthly_spend_summary(db_path)
    cats = get_category_wise_totals(db_path)
    recent = get_recent_10_transactions(limit=10, db_path=db_path)

    budget = totals["monthly_budget"]
    spent = totals["spent_this_month"]
    anomalies = totals["anomaly_count"]

    health = calculate_health_score(budget, spent, anomalies=anomalies)
    days_left = max(1, 30 - datetime.now().day + 1)
    remaining = max(0.0, round(budget - spent, 2))
    over_budget_amount = max(0.0, round(spent - budget, 2))
    daily_safe = round(remaining / days_left, 0)

    return {
        "monthly_budget": budget,
        "spent_this_month": spent,
        "total_spent": spent,
        "remaining_budget": remaining,
        "is_over_budget": health["is_over_budget"],
        "over_budget_amount": over_budget_amount,
        "daily_safe_spend": daily_safe,
        "ideal_spend": health["ideal_spend"],
        "transaction_count": totals["transaction_count"],
        "anomaly_count": anomalies,
        "health_score": health["score"],
        "health_status": health["status"],
        "health_color": health["color"],
        "category_breakdown": cats,
        "recent_transactions": recent,
        "pending_count": totals["pending_count"],
        "splits_count": totals["splits_count"],
    }


if __name__ == "__main__":
    import tempfile

    # 1. PT-03 Playtest Scenario: Rs.15,040 spent vs Rs.12,000 cap MUST be RED (<= 44, #EF4444)
    h_pt03 = calculate_health_score(12000.0, 15040.0, day=25, total_days=30, anomalies=1)
    assert h_pt03["score"] <= 44 and h_pt03["status"] == "RED" and h_pt03["color"] == "#EF4444", h_pt03
    assert h_pt03["is_over_budget"] is True, h_pt03

    # 2. Boundary over-budget (+Rs.1 over cap) -> capped at 44 RED
    h_just_over = calculate_health_score(12000.0, 12001.0, day=30, total_days=30, anomalies=0)
    assert h_just_over["score"] == 44 and h_just_over["status"] == "RED" and h_just_over["color"] == "#EF4444", h_just_over

    # 3. Extreme over-budget -> clamped at 0 RED
    h_extreme = calculate_health_score(12000.0, 30000.0, day=20, total_days=30, anomalies=3)
    assert h_extreme["score"] == 0 and h_extreme["status"] == "RED", h_extreme

    # 4. On-track GREEN & mid-pace YELLOW checks
    h_green = calculate_health_score(12000.0, 6000.0, day=15, total_days=30, anomalies=0)
    assert h_green["score"] == 100 and h_green["status"] == "GREEN" and h_green["color"] == "#10B981", h_green
    assert h_green["ideal_spend"] == 6000.0 and h_green["is_over_budget"] is False

    h_yellow = calculate_health_score(12000.0, 10000.0, day=15, total_days=30, anomalies=0)
    assert 45 <= h_yellow["score"] <= 74 and h_yellow["status"] == "YELLOW" and h_yellow["color"] == "#F59E0B", h_yellow

    # 5. Zero-budget guardrail
    h_zero = calculate_health_score(0.0, 500.0, day=10)
    assert h_zero["score"] == 50 and h_zero["status"] == "YELLOW", h_zero

    # 6. Verify isolated SQLite DB aggregations & over-budget dashboard summary
    with tempfile.TemporaryDirectory() as tmpdir:
        test_db = os.path.join(tmpdir, "m1_c2_health_test.db")
        seed_mock_database(test_db, force_reset=True)

        cat_list = get_category_wise_totals(test_db)
        assert isinstance(cat_list, list) and len(cat_list) == 6
        assert all(c["limit"] > 1.0 and "spent" in c and "count" in c for c in cat_list)

        recent_10 = get_recent_10_transactions(limit=10, db_path=test_db)
        assert isinstance(recent_10, list) and len(recent_10) == 10

        summary = get_dashboard_summary(test_db)
        assert summary["monthly_budget"] == 12000.0 and summary["spent_this_month"] > 12000.0
        assert summary["health_score"] <= 44 and summary["health_status"] == "RED", summary
        assert summary["health_color"] == "#EF4444" and summary["is_over_budget"] is True

    print(
        "[PASS] Uday M1-C2 #77 Health Score (PT-03) & SQLite Aggregations Verified:",
        {
            "pt03_15040_vs_12000": f"{h_pt03['score']}/100 ({h_pt03['status']})",
            "seeded_db_spend": summary["spent_this_month"],
            "seeded_db_health": f"{summary['health_score']}/100 ({summary['health_status']})",
            "green_check": f"{h_green['score']}/100 ({h_green['status']})",
            "yellow_check": f"{h_yellow['score']}/100 ({h_yellow['status']})",
        },
    )