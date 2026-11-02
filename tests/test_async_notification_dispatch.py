import asyncio
import time
import pytest
from unittest.mock import MagicMock, AsyncMock
from scrapers.base import ParsedProduct
from database import Database
from main import PriceTrackerEngine


def test_async_price_drop_dispatch_does_not_block_event_loop(tmp_path):
    """
    Verifies that during async scanning (_scrape_product), slow notification
    dispatch (e.g. 300ms Telegram network latency) runs off the main event loop thread
    via asyncio.to_thread, allowing concurrent coroutines (like heartbeats or other scrapers)
    to progress without stalling.
    """
    db_file = str(tmp_path / "test_async_notify.db")
    db = Database(db_file)
    db.init_db()

    # Pre-seed product at 50,000 TL
    url = "https://www.vatanbilgisayar.com/gpu-async-test.html"
    db.upsert_product(
        url=url,
        title="Async Test GPU",
        store="Vatan",
        normal_price=50000.0,
        is_in_stock=True,
    )

    engine = PriceTrackerEngine(db=db, dashboard_enabled=False)
    engine.is_baseline_run = False
    engine.circuit_breaker.reset_all()

    # Mock notifier to simulate 300ms network delay
    is_notifying = False

    def slow_send_price_drop(*args, **kwargs):
        nonlocal is_notifying
        is_notifying = True
        time.sleep(0.30)
        is_notifying = False
        return True

    engine.notifier.send_price_drop = MagicMock(side_effect=slow_send_price_drop)

    # Product with price drop to 40,000 TL
    dropped_prod = ParsedProduct(url=url, title="Async Test GPU", normal_price=40000.0, is_in_stock=True)

    mock_scraper = MagicMock()
    mock_scraper.fetch_html_async = AsyncMock(return_value="<html>mock</html>")
    mock_scraper.parse_product_page = MagicMock(return_value=dropped_prod)
    engine.get_scraper_for_url = MagicMock(return_value=mock_scraper)

    async def main_test():
        heartbeat_ticks_during_notification = 0
        stop_heartbeat = False

        async def heartbeat():
            nonlocal heartbeat_ticks_during_notification
            while not stop_heartbeat:
                await asyncio.sleep(0.02)
                if is_notifying:
                    heartbeat_ticks_during_notification += 1

        stats = {"price_drops": 0, "new_products": 0, "restocks": 0, "scanned_products": 0}
        prod_item = {"url": url, "category": "Ekran Kartı"}

        hb_task = asyncio.create_task(heartbeat())
        try:
            await engine._scrape_product_async(prod_item, stats=stats)
        finally:
            stop_heartbeat = True
            await hb_task

        # Heartbeat must have ticked while slow notification was dispatched in background thread
        assert heartbeat_ticks_during_notification >= 3, (
            f"Event loop was blocked during notification dispatch! "
            f"Ticks during notification: {heartbeat_ticks_during_notification}"
        )
        assert engine.notifier.send_price_drop.call_count == 1
        assert stats["price_drops"] == 1

    asyncio.run(main_test())
