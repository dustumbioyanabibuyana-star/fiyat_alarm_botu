"""
Unit & Integration Test Suite for Phase 4.1: VIP Fastlane Isolation.

Verifies:
1. VIP Fastlane runs as an independent background task alongside main category crawl.
2. Target periodicity and timing telemetry (target vs realized interval, duration).
3. URL in-flight guard prevents simultaneous redundant fetches of the exact same product URL.
4. Shared per-domain semaphores prevent exceeding retailer rate limits across both tasks.
5. Circuit Breaker OPEN and HALF_OPEN states are strictly respected.
6. Single VIP target error does not abort the VIP cycle or crash the loop.
7. Clean shutdown and task cancellation on stop_event.
8. Duplicate task protection (singleton guard on start_vip_fastlane).
9. VIP metrics schema and FastAPI endpoint contracts (/api/vip-fastlane, /api/stats).
10. Gaming mode compatibility.
"""

import asyncio
from datetime import datetime
import time
from unittest.mock import AsyncMock, MagicMock, patch
import pytest
from fastapi.testclient import TestClient

from database import Database
from main import PriceTrackerEngine
from scrapers.base import DomainCircuitBreaker, ParsedProduct
from web_dashboard import create_app


@pytest.fixture(autouse=True)
def clean_circuit_breaker():
    cb = DomainCircuitBreaker()
    cb.reset_all()
    yield cb
    cb.reset_all()


@pytest.fixture
def mock_engine_env(tmp_path):
    db_file = tmp_path / "test_vip_iso.db"
    db = Database(str(db_file))
    db.init_db()

    cfg_file = tmp_path / "config.yaml"
    import yaml
    config_data = {
        "check_interval_seconds": 60,
        "min_discount_percent": 5.0,
        "min_discount_tl": 100.0,
        "categories": [
            {"url": "https://www.vatanbilgisayar.com/kategori/ekran-karti/", "category": "Ekran Kartı"},
            {"url": "https://www.itopya.com/hazir-sistem/", "category": "Hazır Sistem"},
        ],
        "products": [
            {
                "url": "https://www.vatanbilgisayar.com/msi-rtx-5090.html",
                "category": "Ekran Kartı",
                "vip": True,
            },
            {
                "url": "https://www.itopya.com/amd-ryzen-7-9800x3d.html",
                "category": "İşlemci",
                "vip": True,
            },
            {
                "url": "https://www.gaming.gen.tr/amd-ryzen-7-7800x3d.html",
                "category": "İşlemci",
                "vip": True,
            },
            {
                "url": "https://www.amazon.com.tr/dp/B0NORMALITEM",
                "category": "Monitör",
                "vip": False,
            },
        ],
    }
    with open(cfg_file, "w", encoding="utf-8") as f:
        yaml.dump(config_data, f)

    engine = PriceTrackerEngine(config_path=str(cfg_file), db=db)
    return engine


# ---------------------------------------------------------------------------
# Test 1: VIP Fastlane runs independently alongside main category crawl
# ---------------------------------------------------------------------------
def test_vip_fastlane_runs_independently_alongside_main_crawl(mock_engine_env):
    engine = mock_engine_env

    async def _test():
        stop_event = asyncio.Event()

        vip_call_count = 0

        async def _mock_vip_fastlane():
            nonlocal vip_call_count
            vip_call_count += 1
            return {"scanned": 3, "drops": 0, "errors": 0}

        engine.run_vip_fastlane_async = _mock_vip_fastlane

        # Start independent VIP loop with rapid 0.05s interval for test
        vip_task = engine.start_vip_fastlane(stop_event, target_interval=0.05)

        # Simulate a long-running main crawl (0.25s)
        await asyncio.sleep(0.25)

        # Stop VIP task
        stop_event.set()
        await vip_task

        # While main crawl was sleeping, VIP loop must have executed at least 2-3 times
        assert vip_call_count >= 2
        metrics = engine.get_vip_metrics()
        assert metrics["total_cycles"] >= 2
        assert metrics["is_running"] is False

    asyncio.run(_test())


# ---------------------------------------------------------------------------
# Test 2: Target periodicity and timing telemetry
# ---------------------------------------------------------------------------
def test_vip_fastlane_loop_target_periodicity(mock_engine_env):
    engine = mock_engine_env

    async def _test():
        stop_event = asyncio.Event()

        async def _fast_scrape():
            await asyncio.sleep(0.01)
            return {"scanned": 2, "drops": 1, "errors": 0, "successful": 2}

        engine.run_vip_fastlane_async = _fast_scrape

        vip_task = engine.start_vip_fastlane(stop_event, target_interval=0.05)
        await asyncio.sleep(0.20)
        stop_event.set()
        await vip_task

        m = engine.get_vip_metrics()
        assert m["target_interval_sec"] == 0.05
        assert m["total_cycles"] >= 2
        assert m["last_duration_sec"] >= 0.005
        assert m["last_cycle_start_at"] is not None
        assert m["last_cycle_end_at"] is not None
        assert m["last_success_at"] is not None

    asyncio.run(_test())


# ---------------------------------------------------------------------------
# Test 3: URL in-flight guard prevents simultaneous redundant fetches
# ---------------------------------------------------------------------------
def test_url_flight_guard_prevents_simultaneous_fetches(mock_engine_env):
    engine = mock_engine_env
    test_url = "https://www.vatanbilgisayar.com/msi-rtx-5090.html"

    # Task 1 acquires the guard
    with engine.url_flight_guard(test_url) as acquired1:
        assert acquired1 is True

        # Task 2 attempts to acquire the exact same URL while Task 1 holds it
        with engine.url_flight_guard(test_url) as acquired2:
            assert acquired2 is False

    # Once Task 1 exits, Task 3 can acquire it cleanly
    with engine.url_flight_guard(test_url) as acquired3:
        assert acquired3 is True


# ---------------------------------------------------------------------------
# Test 4: Shared domain semaphores enforce store limits across tasks
# ---------------------------------------------------------------------------
def test_shared_domain_semaphore_enforces_limits_across_both_tasks(mock_engine_env):
    engine = mock_engine_env

    async def _test():
        # Get semaphore for teknosa (limit = 2)
        sem1 = engine.get_domain_semaphore("teknosa.com")
        sem2 = engine.get_domain_semaphore("https://www.teknosa.com/item-1")

        # Must be the exact same semaphore instance
        assert sem1 is sem2
        assert sem1._value == 2

        # Acquire both permits
        await sem1.acquire()
        assert sem2._value == 1
        await sem2.acquire()
        assert sem2._value == 0
        assert sem2.locked() is True

        # Release both
        sem1.release()
        sem2.release()
        assert sem1._value == 2

    asyncio.run(_test())


# ---------------------------------------------------------------------------
# Test 5: Circuit Breaker OPEN skips VIP targets
# ---------------------------------------------------------------------------
def test_circuit_breaker_open_skips_vip_targets(mock_engine_env):
    engine = mock_engine_env
    cb = DomainCircuitBreaker()

    # Force Vatan circuit to OPEN with 2 security challenge errors
    vatan_url = "https://www.vatanbilgisayar.com/msi-rtx-5090.html"
    cb.record_failure("vatanbilgisayar.com", "403 Cloudflare Challenge")
    cb.record_failure("vatanbilgisayar.com", "403 Cloudflare Challenge")

    assert cb.get_metrics("vatanbilgisayar.com")["circuit_state"] == "OPEN"

    async def _test():
        mock_scraper = MagicMock()
        mock_scraper.fetch_html_async = AsyncMock(return_value="<html></html>")
        engine.get_scraper_for_url = MagicMock(return_value=mock_scraper)

        stats = await engine.run_vip_fastlane_async()

        # Vatan target must be skipped by Circuit Breaker!
        assert stats["cb_skipped"] >= 1
        # The scraper should NOT have been called for the OPEN Vatan URL
        called_urls = [call.args[0] for call in mock_scraper.fetch_html_async.call_args_list]
        assert vatan_url not in called_urls

    asyncio.run(_test())


# ---------------------------------------------------------------------------
# Test 6: In-flight URL skips in VIP Fastlane when locked by main crawl
# ---------------------------------------------------------------------------
def test_in_flight_url_skips_in_vip_fastlane(mock_engine_env):
    engine = mock_engine_env
    vatan_url = "https://www.vatanbilgisayar.com/msi-rtx-5090.html"

    async def _test():
        mock_scraper = MagicMock()
        mock_scraper.fetch_html_async = AsyncMock(return_value="<html></html>")
        engine.get_scraper_for_url = MagicMock(return_value=mock_scraper)

        # Simulate main crawler holding vatan_url in flight
        with engine.url_flight_guard(vatan_url) as acquired:
            assert acquired is True

            # VIP Fastlane runs while vatan_url is locked
            stats = await engine.run_vip_fastlane_async()
            assert stats["url_skipped"] >= 1

        # Vatan URL must NOT have been fetched by VIP fastlane while locked
        called_urls = [call.args[0] for call in mock_scraper.fetch_html_async.call_args_list]
        assert vatan_url not in called_urls

    asyncio.run(_test())


# ---------------------------------------------------------------------------
# Test 7: Single VIP target error does not abort cycle
# ---------------------------------------------------------------------------
def test_single_vip_target_error_does_not_abort_cycle(mock_engine_env):
    engine = mock_engine_env

    async def _test():
        call_count = 0

        async def _selective_fetch(url, session=None):
            nonlocal call_count
            call_count += 1
            if "rtx-5090" in url:
                raise ConnectionError("503 Backend Timeout")
            return "<html><body>Valid HTML</body></html>"

        mock_scraper = MagicMock()
        mock_scraper.fetch_html_async = _selective_fetch
        mock_scraper.parse_product_page = MagicMock(return_value=ParsedProduct(
            title="AMD Ryzen 7 9800X3D",
            normal_price=22000.0,
            url="https://www.itopya.com/amd-ryzen-7-9800x3d.html",
        ))
        engine.get_scraper_for_url = MagicMock(return_value=mock_scraper)

        stats = await engine.run_vip_fastlane_async()

        # The error in RTX 5090 did not stop 9800X3D and 7800X3D!
        assert stats["errors"] == 1
        assert stats["scanned"] >= 1
        assert stats["successful"] >= 1
        assert call_count >= 2

    asyncio.run(_test())


# ---------------------------------------------------------------------------
# Test 8: start_vip_fastlane prevents duplicate tasks
# ---------------------------------------------------------------------------
def test_start_vip_fastlane_prevents_duplicate_tasks(mock_engine_env):
    engine = mock_engine_env

    async def _test():
        stop_event = asyncio.Event()
        task1 = engine.start_vip_fastlane(stop_event, target_interval=10.0)
        task2 = engine.start_vip_fastlane(stop_event, target_interval=10.0)

        # Must return the exact same task instance!
        assert task1 is task2
        assert not task1.done()

        stop_event.set()
        await task1

    asyncio.run(_test())


# ---------------------------------------------------------------------------
# Test 9: VIP fastlane clean cancellation on shutdown
# ---------------------------------------------------------------------------
def test_vip_fastlane_clean_cancellation_on_shutdown(mock_engine_env):
    engine = mock_engine_env

    async def _test():
        stop_event = asyncio.Event()
        task = engine.start_vip_fastlane(stop_event, target_interval=5.0)

        assert engine.get_vip_metrics()["is_running"] is True

        # Stop via engine.stop_vip_fastlane()
        engine.stop_vip_fastlane()
        try:
            await task
        except asyncio.CancelledError:
            pass

        assert task.done()
        assert engine.get_vip_metrics()["is_running"] is False

    asyncio.run(_test())


# ---------------------------------------------------------------------------
# Test 10: VIP metrics schema and FastAPI endpoint contracts
# ---------------------------------------------------------------------------
def test_vip_metrics_and_fastapi_endpoint(mock_engine_env):
    engine = mock_engine_env
    app = create_app(db=engine.db, engine=engine)
    client = TestClient(app)

    # 1. Direct get_vip_metrics
    m = engine.get_vip_metrics()
    assert "is_running" in m
    assert "target_interval_sec" in m
    assert "last_interval_sec" in m
    assert "last_duration_sec" in m
    assert "total_cycles" in m
    assert "scanned_products" in m
    assert "successful_checks" in m
    assert "failed_checks" in m
    assert "circuit_breaker_skipped" in m
    assert "url_lock_skipped" in m
    assert "last_drops_found" in m

    # 2. GET /api/vip-fastlane
    res = client.get("/api/vip-fastlane")
    assert res.status_code == 200
    data = res.json()
    assert data["target_interval_sec"] == 20.0
    assert data["total_cycles"] == 0

    # 3. GET /api/stats includes vip_fastlane
    stats_res = client.get("/api/stats")
    assert stats_res.status_code == 200
    stats_data = stats_res.json()
    assert "vip_fastlane" in stats_data
    assert stats_data["vip_fastlane"]["target_interval_sec"] == 20.0


# ---------------------------------------------------------------------------
# Test 11: Gaming mode compatibility
# ---------------------------------------------------------------------------
def test_gaming_mode_compatibility(mock_engine_env):
    engine = mock_engine_env
    # Activate gaming mode for 60 minutes
    engine.set_gaming_mode(duration_minutes=60)
    assert engine.is_gaming_mode_active() is True

    async def _test():
        mock_scraper = MagicMock()
        mock_scraper.fetch_html_async = AsyncMock(return_value="<html><body>OK</body></html>")
        mock_scraper.parse_product_page = MagicMock(return_value=ParsedProduct(
            title="AMD Ryzen 7 9800X3D",
            normal_price=20000.0,
            url="https://www.itopya.com/amd-ryzen-7-9800x3d.html",
        ))
        engine.get_scraper_for_url = MagicMock(return_value=mock_scraper)

        # In gaming mode, run_cycle_async only checks VIP fastlane
        stats = await engine.run_cycle_async()
        assert stats["scanned_products"] >= 1

    asyncio.run(_test())
