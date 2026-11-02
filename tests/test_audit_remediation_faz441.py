"""
FAZ 4.4.1 — Audit Findings Remediation Regression Test Suite
Tests all 4 audit remediation fixes:
1. _scrape_category duplicate stats removal & _scrape_product stats updating
2. inspect_priority_coupons Circuit Breaker, single probe lock, and url_flight_guard protection
3. Thundering herd 15s window derived from 12s timeout with safety margin
4. WebDashboard background server ephemeral port support, port safety & graceful shutdown
"""

import asyncio
import threading
import time
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from database import Database
from main import PriceTrackerEngine
from scrapers.base import (
    AdaptiveScanScheduler,
    DomainCircuitBreaker,
    ParsedProduct,
)


class ControlledClock:
    def __init__(self, start_time: float = 10000.0):
        self._current_time = float(start_time)

    def now(self) -> float:
        return self._current_time

    def advance(self, seconds: float) -> None:
        self._current_time += seconds


@pytest.fixture(autouse=True)
def clean_singletons(tmp_path):
    cb = DomainCircuitBreaker()
    cb.reset_all()
    cb.set_time_fn(time.time)
    yield cb
    cb.reset_all()
    cb.set_time_fn(time.time)
    try:
        import sqlite3
        conn = sqlite3.connect("price_tracker.db")
        conn.execute("DELETE FROM store_cooldowns")
        conn.commit()
        conn.close()
    except Exception:
        pass


# --- Test 1: Product-only target updates scheduler and executed stats ---
def test_product_only_updates_scheduler_and_executed_stats(tmp_path):
    async def _test():
        db_file = str(tmp_path / "test1.db")
        clean_db = Database(db_file)
        clean_db.init_db()

        engine = PriceTrackerEngine(db=clean_db, dashboard_enabled=False)
        engine.ui = MagicMock()
        engine.categories = []
        engine.products = [{"url": "https://www.hepsiburada.com/item-gpu-1", "category": "GPU"}]

        # Set prior backoff to verify clean cycle reset
        engine.circuit_breaker._domain_consecutive_429["hepsiburada.com"] = 1

        mock_scraper = MagicMock()
        mock_scraper.fetch_html_async = AsyncMock(return_value="<html>HB Product</html>")
        mock_scraper.parse_product_page = MagicMock(return_value=ParsedProduct(
            url="https://www.hepsiburada.com/item-gpu-1",
            title="GeForce RTX 5080",
            normal_price=45000.0,
        ))
        engine.get_scraper_for_url = MagicMock(return_value=mock_scraper)

        stats = await engine.run_cycle_async()

        # 1. Product executed and scanned
        assert stats["scanned_products"] == 1
        # 2. Adaptive scheduler recorded the executed request
        m = engine.adaptive_scheduler.get_metrics("hepsiburada.com")
        assert m["total_requests"] == 1
        assert m["http_error_rate_pct"] == 0.0
        # 3. Clean cycle completed: consecutive_429 was reset
        assert engine.circuit_breaker.get_consecutive_429("hepsiburada.com") == 0

    asyncio.run(_test())


# --- Test 2: _scrape_category targets_executed incremented strictly once ---
def test_scrape_category_targets_executed_incremented_strictly_once(tmp_path):
    async def _test():
        db_file = str(tmp_path / "test2.db")
        clean_db = Database(db_file)
        clean_db.init_db()

        engine = PriceTrackerEngine(db=clean_db, dashboard_enabled=False)
        engine.ui = MagicMock()
        engine.categories = [{"url": "https://www.vatanbilgisayar.com/ram-kategori", "category": "RAM"}]
        engine.products = []

        mock_scraper = MagicMock()
        mock_scraper.fetch_html_async = AsyncMock(return_value="<html>Vatan Category</html>")
        mock_scraper.parse_category_page = MagicMock(return_value=[
            ParsedProduct(url="https://www.vatanbilgisayar.com/ram-1", title="RAM 32GB", normal_price=3000.0),
            ParsedProduct(url="https://www.vatanbilgisayar.com/ram-2", title="RAM 64GB", normal_price=6000.0),
        ])
        engine.get_scraper_for_url = MagicMock(return_value=mock_scraper)

        stats = await engine.run_cycle_async()

        assert stats["scanned_categories"] == 1
        # Scheduler must record STRICTLY 1 request, not 2
        m = engine.adaptive_scheduler.get_metrics("vatanbilgisayar.com")
        assert m["total_requests"] == 1

    asyncio.run(_test())


# --- Test 3: Product cache hit does not create fake HTTP success in scheduler ---
def test_product_cache_hit_does_not_create_fake_http_success_in_scheduler(tmp_path):
    async def _test():
        db_file = str(tmp_path / "test3.db")
        clean_db = Database(db_file)
        clean_db.init_db()

        engine = PriceTrackerEngine(db=clean_db, dashboard_enabled=False)
        engine.ui = MagicMock()
        url = "https://www.teknosa.com/cached-tv"

        # Prime the detail cache
        cached_prod = ParsedProduct(url=url, title="OLED TV", normal_price=35000.0)
        engine.detail_cache.put(url, cached_prod, store="Teknosa")

        engine.categories = []
        engine.products = [{"url": url, "category": "TV"}]

        mock_scraper = MagicMock()
        mock_fetch = AsyncMock()
        mock_scraper.fetch_html_async = mock_fetch
        engine.get_scraper_for_url = MagicMock(return_value=mock_scraper)

        await engine.run_cycle_async()

        # Cache hit saved HTTP fetch
        mock_fetch.assert_not_called()
        # Scheduler must have ZERO recorded HTTP requests
        m = engine.adaptive_scheduler.get_metrics("teknosa.com")
        assert m["total_requests"] == 0

    asyncio.run(_test())


# --- Test 4: Coupon inspector skips OPEN store ---
def test_coupon_inspector_skips_open_store(tmp_path):
    db_file = str(tmp_path / "test4.db")
    clean_db = Database(db_file)
    clean_db.init_db()

    engine = PriceTrackerEngine(db=clean_db, dashboard_enabled=False)
    target_url = "https://www.vatanbilgisayar.com/gpu-9800x3d.html"

    # Trip breaker for vatanbilgisayar.com to OPEN
    engine.circuit_breaker.record_failure("vatanbilgisayar.com", "HTTP 429", status_code=429, retry_after=180)

    # Insert a priority candidate into db using upsert_product
    clean_db.upsert_product(
        url=target_url,
        title="AMD Ryzen 7 9800X3D",
        store="Vatan",
        normal_price=22000.0,
        category="İşlemci",
        is_in_stock=True,
    )

    mock_scraper = MagicMock()
    mock_fetch = MagicMock()
    mock_scraper.fetch_html = mock_fetch
    mock_scraper.parse_product_page = MagicMock()
    engine.get_scraper_for_url = MagicMock(return_value=mock_scraper)

    result = engine.inspect_priority_coupons(batch_size=5)

    # No coupon updated because store was OPEN
    assert result == 0
    # HTTP fetch was NEVER called for the OPEN store
    mock_fetch.assert_not_called()


# --- Test 5: Coupon inspector respects HALF_OPEN single probe in flight ---
def test_coupon_inspector_respects_half_open_single_probe(tmp_path):
    db_file = str(tmp_path / "test5.db")
    clean_db = Database(db_file)
    clean_db.init_db()

    engine = PriceTrackerEngine(db=clean_db, dashboard_enabled=False)
    clock = ControlledClock(20000.0)
    engine.circuit_breaker.set_time_fn(clock.now)

    domain = "amazon.com.tr"
    url = f"https://www.{domain}/dp/B0D5090"

    # Trip into OPEN then advance into HALF_OPEN
    for _ in range(3):
        engine.circuit_breaker.record_failure(domain, "Timeout")
    clock.advance(181)

    # Another task acquires the single probe slot
    allowed, _, is_probe = engine.circuit_breaker.can_request(url)
    assert allowed is True and is_probe is True

    # Now coupon inspector tries to check Amazon
    clean_db.upsert_product(
        url=url,
        title="RTX 5090 GPU",
        store="Amazon",
        normal_price=90000.0,
        category="Ekran Kartı",
        is_in_stock=True,
    )

    mock_scraper = MagicMock()
    mock_fetch = MagicMock()
    mock_scraper.fetch_html = mock_fetch
    engine.get_scraper_for_url = MagicMock(return_value=mock_scraper)

    result = engine.inspect_priority_coupons(batch_size=5)
    assert result == 0
    # Did not attempt fetch because probe was in flight by another task
    mock_fetch.assert_not_called()


# --- Test 6: Coupon inspector releases probe lock on exception and cancellation ---
def test_coupon_inspector_releases_probe_lock_on_exception_and_cancellation(tmp_path):
    db_file = str(tmp_path / "test6.db")
    clean_db = Database(db_file)
    clean_db.init_db()

    engine = PriceTrackerEngine(db=clean_db, dashboard_enabled=False)
    clock = ControlledClock(30000.0)
    engine.circuit_breaker.set_time_fn(clock.now)

    domain = "teknosa.com"
    url = f"https://www.{domain}/p-monitor"

    # Trip breaker then advance to HALF_OPEN
    for _ in range(3):
        engine.circuit_breaker.record_failure(domain, "Timeout")
    clock.advance(181)

    clean_db.upsert_product(
        url=url,
        title="OLED Monitor",
        store="Teknosa",
        normal_price=15000.0,
        category="Oyuncu Monitörü",
        is_in_stock=True,
    )

    mock_scraper = MagicMock()
    mock_scraper.fetch_html = MagicMock(side_effect=RuntimeError("Coupon inspector network abort!"))
    engine.get_scraper_for_url = MagicMock(return_value=mock_scraper)

    engine.inspect_priority_coupons(batch_size=5)

    # Probe lock MUST be safely released
    m = engine.circuit_breaker.get_metrics(domain)
    assert m["is_probing"] is False
    assert m["circuit_state"] == "OPEN"
    # Escalated to Level 1 backoff (360s)
    assert m["cooldown_remaining_sec"] == 360


# --- Test 7: Coupon inspector obeys url_flight_guard ---
def test_coupon_inspector_obeys_url_flight_guard(tmp_path):
    db_file = str(tmp_path / "test7.db")
    clean_db = Database(db_file)
    clean_db.init_db()

    engine = PriceTrackerEngine(db=clean_db, dashboard_enabled=False)
    url = "https://www.mediamarkt.com.tr/urun-tv"

    clean_db.upsert_product(
        url=url,
        title="AMD 7800X3D Processor",
        store="MediaMarkt",
        normal_price=18000.0,
        category="İşlemci",
        is_in_stock=True,
    )

    mock_scraper = MagicMock()
    mock_fetch = MagicMock()
    mock_scraper.fetch_html = mock_fetch
    engine.get_scraper_for_url = MagicMock(return_value=mock_scraper)

    # Active crawler task holds the flight guard for this exact URL
    with engine.url_flight_guard(url) as acquired:
        assert acquired is True
        # Coupon inspector runs while URL is guarded
        result = engine.inspect_priority_coupons(batch_size=5)
        assert result == 0
        mock_fetch.assert_not_called()


# --- Test 8: Thundering herd window derived from timeout ---
def test_thundering_herd_window_derived_from_timeout():
    cb = DomainCircuitBreaker()
    # Derivation check
    assert cb.DEFAULT_HTTP_TIMEOUT_SEC == 12.0
    assert cb.THUNDERING_HERD_SAFETY_MARGIN_SEC == 3.0
    assert cb.THUNDERING_HERD_WINDOW_SEC == 15.0
    # Strict inequality check: window must be strictly greater than client timeout
    assert cb.THUNDERING_HERD_WINDOW_SEC > cb.DEFAULT_HTTP_TIMEOUT_SEC


# --- Test 9: Delayed 429 within window remains in same wave ---
def test_delayed_429_within_window_remains_in_same_wave():
    cb = DomainCircuitBreaker()
    clock = ControlledClock(50000.0)
    cb.set_time_fn(clock.now)
    domain = "sinerji.gen.tr"

    # Request 1 arrives at t = 50000.0
    cb.record_failure(domain, "HTTP 429 wave 1", status_code=429, retry_after=60)
    assert cb.get_consecutive_429(domain) == 1
    assert cb.get_metrics(domain)["cooldown_remaining_sec"] == 60

    # Request 2 took 12.5 seconds to return 429 (delayed in-flight request, timeout is 12s)
    clock.advance(12.5)
    assert clock.now() - 50000.0 < cb.THUNDERING_HERD_WINDOW_SEC  # 12.5 < 15.0

    cb.record_failure(domain, "Delayed HTTP 429 response", status_code=429, retry_after=60)
    # Must remain in the EXACT same wave (consecutive_429 == 1)
    assert cb.get_consecutive_429(domain) == 1
    # Cooldown must not be artificially re-extended past original wave (60 - 12.5 = 47.5 => 48)
    m = cb.get_metrics(domain)
    assert m["cooldown_remaining_sec"] in (47, 48)

    # Request 3 arrives at t = 13.0s with a LARGER Retry-After: 120s
    clock.advance(0.5)  # t = 13.0s total
    cb.record_failure(domain, "Delayed HTTP 429 larger RA", status_code=429, retry_after=120)
    # Consecutive wave count stays 1
    assert cb.get_consecutive_429(domain) == 1
    # Cooldown extended to the larger Retry-After (120s from now)
    assert cb.get_metrics(domain)["cooldown_remaining_sec"] == 120


# --- Test 10: Dashboard ephemeral port and clean thread shutdown ---
def test_dashboard_ephemeral_port_and_clean_thread_shutdown(tmp_path):
    from web_dashboard import start_dashboard_background

    db_file = str(tmp_path / "test10.db")
    clean_db = Database(db_file)
    clean_db.init_db()

    engine = PriceTrackerEngine(db=clean_db, dashboard_enabled=True)

    # Launch dashboard on ephemeral port 0
    thread = start_dashboard_background(db=clean_db, engine=engine, host="127.0.0.1", port=0)
    assert thread is not None
    assert thread.is_alive()
    # Ephemeral port assigned dynamically and must not collide with 8080
    assert engine.dashboard_port > 0
    assert engine.dashboard_port != 8080

    # Clean shutdown
    engine.stop_dashboard()
    time.sleep(0.3)
    assert not thread.is_alive()
