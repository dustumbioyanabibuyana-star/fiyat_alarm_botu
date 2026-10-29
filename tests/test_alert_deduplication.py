"""
Unit and regression tests for Price Drop Alert Deduplication, Cooldown, and Anti-Flapping.
Verifies that load balancer cache desync (e.g. Laptop.com.tr flip-flopping between 15458 and 14999 TL)
does not repeatedly spam Telegram notifications.
"""

from datetime import datetime, timedelta
from unittest.mock import MagicMock
import pytest
from database import Database
from main import PriceTrackerEngine
from scrapers.base import ParsedProduct


@pytest.fixture
def temp_db(tmp_path):
    db_file = tmp_path / "test_tracker.db"
    db = Database(str(db_file))
    db.init_db()
    return db


def test_database_record_and_get_last_alert(temp_db):
    """Verifies that record_alert stores price and timestamp and get_last_alert retrieves it."""
    row, _, _ = temp_db.upsert_product(
        url="https://www.laptop.com.tr/urun/524048/wooting-80he/",
        title="Wooting 80HE",
        store="Laptop.com.tr",
        normal_price=14999.0,
        is_in_stock=True,
    )
    prod_id = row["id"]

    # Initially None
    assert temp_db.get_last_alert(prod_id) is None

    # Record alert
    temp_db.record_alert(prod_id, 14999.0)

    last_alert = temp_db.get_last_alert(prod_id)
    assert last_alert is not None
    assert last_alert["price"] == 14999.0
    assert "alerted_at" in last_alert

    # Also test by URL
    last_alert_url = temp_db.get_last_alert("https://www.laptop.com.tr/urun/524048/wooting-80he/")
    assert last_alert_url is not None
    assert last_alert_url["price"] == 14999.0


def test_price_history_anti_flapping_dampening(temp_db):
    """Verifies that price_history does not record alternating rows in rapid succession."""
    url = "https://www.laptop.com.tr/urun/524048/wooting-80he/"
    # 1st upsert: initial 14999.0
    row, _, _ = temp_db.upsert_product(
        url=url,
        title="Wooting 80HE",
        store="Laptop.com.tr",
        normal_price=14999.0,
        is_in_stock=True,
    )
    prod_id = row["id"]

    # 2nd upsert: price rises to 15458.15
    temp_db.upsert_product(
        url=url,
        title="Wooting 80HE",
        store="Laptop.com.tr",
        normal_price=15458.15,
        is_in_stock=True,
    )

    # 3rd upsert: rapid flip back to 14999.0 within seconds
    temp_db.upsert_product(
        url=url,
        title="Wooting 80HE",
        store="Laptop.com.tr",
        normal_price=14999.0,
        is_in_stock=True,
    )

    # Check history count: initial insertion (14999) + rise (15458.15)
    # The immediate flip back to 14999 within 10 minutes should be dampened
    with temp_db._get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT price FROM price_history WHERE product_id = ?", (prod_id,))
        prices = [r["price"] for r in cursor.fetchall()]

    assert len(prices) <= 2


def test_alert_deduplication_suppresses_repeat_notification(temp_db):
    """
    End-to-end test simulating load balancer flip-flop between 15458.15 and 14999.0:
    - First drop: notification sent
    - Server A flips to 15458.15: no notification
    - Server B flips to 14999.0 again: notification SUPPRESSED!
    - Genuine drop to 14500.0: notification SENT!
    """
    app = PriceTrackerEngine(db=temp_db)
    app.notifier = MagicMock()
    app.notifier.send_price_drop.return_value = True

    url = "https://www.laptop.com.tr/urun/524048/wooting-80he/"
    title = "Wooting 80HE TenZ Takeover Gaming Klavye"

    # Step 0: Baseline at 15458.15 TL
    p_base = ParsedProduct(url=url, title=title, normal_price=15458.15, is_in_stock=True)
    stats0 = {"price_drops": 0, "new_products": 0, "restocks": 0, "scanned_products": 0}
    app._process_product(p_base, category="Klavye", stats=stats0, is_detail_page=True)
    assert app.notifier.send_price_drop.call_count == 0

    # Step 1: Hits Server B (14999.00 TL) -> First drop!
    app._cycle_seen_prices.clear()
    p_drop1 = ParsedProduct(url=url, title=title, normal_price=14999.00, is_in_stock=True)
    stats1 = {"price_drops": 0, "new_products": 0, "restocks": 0, "scanned_products": 0}
    app._process_product(p_drop1, category="Klavye", stats=stats1, is_detail_page=True)

    # Assert notification was sent
    assert app.notifier.send_price_drop.call_count == 1
    assert stats1["price_drops"] == 1

    # Step 2: Hits Server A (15458.15 TL) -> Stale price rise
    app._cycle_seen_prices.clear()
    p_rise = ParsedProduct(url=url, title=title, normal_price=15458.15, is_in_stock=True)
    stats2 = {"price_drops": 0, "new_products": 0, "restocks": 0, "scanned_products": 0}
    app._process_product(p_rise, category="Klavye", stats=stats2, is_detail_page=True)

    # No new notification sent for price rise
    assert app.notifier.send_price_drop.call_count == 1

    # Step 3: Hits Server B (14999.00 TL) again -> Flapping drop!
    app._cycle_seen_prices.clear()
    p_drop2 = ParsedProduct(url=url, title=title, normal_price=14999.00, is_in_stock=True)
    stats3 = {"price_drops": 0, "new_products": 0, "restocks": 0, "scanned_products": 0}
    app._process_product(p_drop2, category="Klavye", stats=stats3, is_detail_page=True)

    # CRITICAL INVARIANT: The notification MUST BE SUPPRESSED!
    assert app.notifier.send_price_drop.call_count == 1, "Duplicate alert for 14999.00 was not suppressed!"
    assert stats3["price_drops"] == 0

    # Step 4: Genuinely drops to 14500.00 TL -> Lower than last alerted price
    app._cycle_seen_prices.clear()
    p_drop3 = ParsedProduct(url=url, title=title, normal_price=14500.00, is_in_stock=True)
    stats4 = {"price_drops": 0, "new_products": 0, "restocks": 0, "scanned_products": 0}
    app._process_product(p_drop3, category="Klavye", stats=stats4, is_detail_page=True)

    # New lower price MUST notify!
    assert app.notifier.send_price_drop.call_count == 2
    assert stats4["price_drops"] == 1
