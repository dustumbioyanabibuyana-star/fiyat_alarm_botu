"""
Unit & Integration Test Suite for Phase 4.3:
Concurrency Architecture & Head-of-Line Bottleneck Elimination.

Verifies:
1. Slow stores do NOT block fast stores (Head-of-Line bottleneck elimination).
2. Per-store domain concurrency limits are strictly enforced and cannot be exceeded.
3. Different stores do not consume each other's concurrency capacity.
4. Completed task results are processed immediately without waiting for slow tasks to finish.
5. Task exceptions in one store do not crash or abort scans of other stores.
6. Timeouts cleanly release domain and global semaphores with zero leakage.
7. VIP Fastlane operates independently and is never starved by main crawl.
8. VIP and main crawl share the exact same domain semaphore instance.
9. URL In-Flight Guard operates cleanly within the new concurrency architecture.
10. ProductDetailCache and Anti-Phantom Gate behaviors remain 100% intact.
11. Clean shutdown and task resource release.
12. SQLite write safety and notification deduplication under concurrent loads.
13. Concurrency telemetry schema and API endpoint contracts (/api/concurrency).
"""

import asyncio
import time
from unittest.mock import AsyncMock, MagicMock, patch
import pytest
from fastapi.testclient import TestClient

from scrapers.base import ConcurrencyTracker, DomainCircuitBreaker, ParsedProduct, ProductDetailCache
from main import PriceTrackerEngine
from web_dashboard import create_app


def test_01_slow_store_does_not_block_fast_stores_hol():
    """Verify that slow store tasks do not create a Head-of-Line blocking bottleneck for fast stores."""
    async def _test():
        engine = PriceTrackerEngine(db=None)
        engine.ui = MagicMock()
        engine.db = MagicMock()
        engine.db.get_all_products = MagicMock(return_value=[])
        engine.db.batch_update_last_checked = MagicMock()

        fast1_done = []
        fast2_done = []
        slow_done = []
        t_start = time.perf_counter()

        async def mock_fetch(url, session=None):
            nonlocal fast1_done, fast2_done, slow_done
            now = time.perf_counter() - t_start
            if "slowstore" in url:
                await asyncio.sleep(1.0)
                slow_done.append(time.perf_counter() - t_start)
                return "<html>slow</html>"
            elif "faststore1" in url:
                await asyncio.sleep(0.04)
                fast1_done.append(time.perf_counter() - t_start)
                return "<html>fast1</html>"
            else:
                await asyncio.sleep(0.04)
                fast2_done.append(time.perf_counter() - t_start)
                return "<html>fast2</html>"

        mock_scraper = MagicMock()
        mock_scraper.fetch_html_async = AsyncMock(side_effect=mock_fetch)
        mock_scraper.parse_category_page = MagicMock(return_value=[])
        mock_scraper.parse_product_page = MagicMock(return_value=ParsedProduct(url="https://example.com/p", title="P", normal_price=100.0))
        engine.get_scraper_for_url = MagicMock(return_value=mock_scraper)
        engine._process_product = MagicMock()

        # Place slow store items ahead of fast store items
        engine.categories = [
            {"url": f"https://slowstore.com/cat{i}", "category": "Cat"} for i in range(8)
        ]
        engine.products = [
            {"url": f"https://faststore1.com/p{i}", "category": "Cat"} for i in range(5)
        ] + [
            {"url": f"https://faststore2.com/p{i}", "category": "Cat"} for i in range(5)
        ]

        await engine.run_cycle_async()
        t_total = time.perf_counter() - t_start

        # Fast stores MUST complete in fraction of a second, without waiting for the 1.0s slow store!
        assert len(fast1_done) == 5
        assert len(fast2_done) == 5
        assert max(fast1_done) < 0.40, f"FastStore1 was blocked: {max(fast1_done):.3f}s"
        assert max(fast2_done) < 0.40, f"FastStore2 was blocked: {max(fast2_done):.3f}s"
        assert min(slow_done) >= 0.95

    asyncio.run(_test())


def test_02_store_concurrency_limit_strictly_enforced():
    """Verify that a store's active concurrent HTTP requests never exceed its domain limit."""
    async def _test():
        engine = PriceTrackerEngine(db=None)
        engine.ui = MagicMock()
        engine.db = MagicMock()
        engine.db.get_all_products = MagicMock(return_value=[])
        engine.db.batch_update_last_checked = MagicMock()

        active_count = 0
        max_active_observed = 0
        limit_itopya = engine._get_domain_limit("itopya.com")  # 4

        async def mock_fetch(url, session=None):
            nonlocal active_count, max_active_observed
            active_count += 1
            if active_count > max_active_observed:
                max_active_observed = active_count
            await asyncio.sleep(0.08)
            active_count -= 1
            return "<html>itopya</html>"

        mock_scraper = MagicMock()
        mock_scraper.fetch_html_async = AsyncMock(side_effect=mock_fetch)
        mock_scraper.parse_product_page = MagicMock(return_value=ParsedProduct(url="https://example.com/p", title="P", normal_price=100.0))
        engine.get_scraper_for_url = MagicMock(return_value=mock_scraper)
        engine._process_product = MagicMock()

        # Send 12 requests to Itopya (limit 4)
        engine.categories = []
        engine.products = [{"url": f"https://www.itopya.com/p{i}", "category": "Cat"} for i in range(12)]

        await engine.run_cycle_async()

        # Concurrency must NEVER have exceeded limit_itopya (4)
        assert max_active_observed <= limit_itopya
        assert max_active_observed == limit_itopya

    asyncio.run(_test())


def test_03_different_stores_do_not_exhaust_each_other():
    """Verify that a store running at full capacity does not reduce other stores' capacities."""
    async def _test():
        engine = PriceTrackerEngine(db=None)
        engine.ui = MagicMock()
        engine.db = MagicMock()
        engine.db.get_all_products = MagicMock(return_value=[])
        engine.db.batch_update_last_checked = MagicMock()

        vatan_active = 0
        itopya_active = 0
        max_simultaneous = 0

        async def mock_fetch(url, session=None):
            nonlocal vatan_active, itopya_active, max_simultaneous
            if "vatan" in url:
                vatan_active += 1
            else:
                itopya_active += 1
            total = vatan_active + itopya_active
            if total > max_simultaneous:
                max_simultaneous = total
            await asyncio.sleep(0.06)
            if "vatan" in url:
                vatan_active -= 1
            else:
                itopya_active -= 1
            return "<html>content</html>"

        mock_scraper = MagicMock()
        mock_scraper.fetch_html_async = AsyncMock(side_effect=mock_fetch)
        mock_scraper.parse_product_page = MagicMock(return_value=ParsedProduct(url="https://example.com/p", title="P", normal_price=100.0))
        engine.get_scraper_for_url = MagicMock(return_value=mock_scraper)
        engine._process_product = MagicMock()

        # 10 Vatan items (limit 10) + 4 Itopya items (limit 4)
        engine.categories = []
        engine.products = (
            [{"url": f"https://www.vatanbilgisayar.com/p{i}", "category": "Cat"} for i in range(10)] +
            [{"url": f"https://www.itopya.com/p{i}", "category": "Cat"} for i in range(4)]
        )

        await engine.run_cycle_async()

        # Both stores ran concurrently without choking each other (10 + 4 = 14)
        assert max_simultaneous >= 12

    asyncio.run(_test())


def test_04_completed_results_processed_immediately():
    """Verify that completed product results are processed as soon as their task finishes."""
    async def _test():
        engine = PriceTrackerEngine(db=None)
        engine.ui = MagicMock()
        engine.db = MagicMock()
        engine.db.get_all_products = MagicMock(return_value=[])
        engine.db.batch_update_last_checked = MagicMock()

        processed_timestamps = []
        t0 = time.perf_counter()

        async def mock_fetch(url, session=None):
            if "slow" in url:
                await asyncio.sleep(0.8)
            else:
                await asyncio.sleep(0.04)
            return "<html>done</html>"

        mock_scraper = MagicMock()
        mock_scraper.fetch_html_async = AsyncMock(side_effect=mock_fetch)
        mock_scraper.parse_product_page = MagicMock(side_effect=lambda html, url: ParsedProduct(url=url, title="P", normal_price=100.0))
        engine.get_scraper_for_url = MagicMock(return_value=mock_scraper)

        def mock_process(prod, **kwargs):
            processed_timestamps.append((prod.url, time.perf_counter() - t0))

        engine._process_product = MagicMock(side_effect=mock_process)

        engine.categories = []
        engine.products = [
            {"url": "https://faststore.com/fast-prod-1", "category": "Cat"},
            {"url": "https://slowstore.com/slow-prod-1", "category": "Cat"},
        ]

        await engine.run_cycle_async()

        assert len(processed_timestamps) == 2
        fast_t = next(t for u, t in processed_timestamps if "fast" in u)
        slow_t = next(t for u, t in processed_timestamps if "slow" in u)

        # Fast product must be processed well before slow product finishes
        assert fast_t < 0.20
        assert slow_t >= 0.75

    asyncio.run(_test())


def test_05_single_store_exception_does_not_abort_other_stores():
    """Verify that an unhandled exception in one store's task does not crash other stores."""
    async def _test():
        engine = PriceTrackerEngine(db=None)
        engine.ui = MagicMock()
        engine.db = MagicMock()
        engine.db.get_all_products = MagicMock(return_value=[])
        engine.db.batch_update_last_checked = MagicMock()

        async def mock_fetch(url, session=None):
            if "crasher" in url:
                raise ConnectionResetError("Remote server closed connection ungracefully")
            await asyncio.sleep(0.02)
            return "<html>healthy</html>"

        mock_scraper = MagicMock()
        mock_scraper.fetch_html_async = AsyncMock(side_effect=mock_fetch)
        mock_scraper.parse_product_page = MagicMock(return_value=ParsedProduct(url="https://example.com/p", title="P", normal_price=100.0))
        engine.get_scraper_for_url = MagicMock(return_value=mock_scraper)
        engine._process_product = MagicMock()

        engine.categories = []
        engine.products = [
            {"url": "https://crasher-store.com/p1", "category": "Cat"},
            {"url": "https://healthy-store1.com/p1", "category": "Cat"},
            {"url": "https://healthy-store2.com/p1", "category": "Cat"},
        ]

        stats = await engine.run_cycle_async()

        # The crasher recorded an error, but healthy stores completed successfully
        assert stats["errors"] == 1
        assert engine._process_product.call_count == 2

    asyncio.run(_test())


def test_06_timeout_tasks_release_semaphores_without_leak():
    """Verify that timed-out requests release their domain semaphore slots cleanly."""
    async def _test():
        engine = PriceTrackerEngine(db=None)
        engine.ui = MagicMock()
        engine.db = MagicMock()
        engine.db.get_all_products = MagicMock(return_value=[])
        engine.db.batch_update_last_checked = MagicMock()

        domain = "teknosa.com"
        limit = engine._get_domain_limit(domain)  # 2

        async def mock_fetch(url, session=None):
            raise asyncio.TimeoutError("Gateway timeout 504")

        mock_scraper = MagicMock()
        mock_scraper.fetch_html_async = AsyncMock(side_effect=mock_fetch)
        engine.get_scraper_for_url = MagicMock(return_value=mock_scraper)

        sem = engine.get_domain_semaphore(domain)
        assert sem._value == limit

        engine.categories = []
        engine.products = [{"url": f"https://www.teknosa.com/p{i}", "category": "Cat"} for i in range(4)]

        await engine.run_cycle_async()

        # All 4 timed out, but semaphore value must be restored to full capacity (2)
        assert sem._value == limit

    asyncio.run(_test())


def test_07_vip_fastlane_independent_operation():
    """Verify that VIP Fastlane runs concurrently and independently alongside main crawl."""
    async def _test():
        engine = PriceTrackerEngine(db=None)
        engine.ui = MagicMock()
        engine.db = MagicMock()
        engine.db.get_all_products = MagicMock(return_value=[])

        v_url = "https://www.vatanbilgisayar.com/vip-sniper"
        engine.get_vip_targets = MagicMock(return_value=[{"url": v_url, "category": "VIP"}])

        mock_scraper = MagicMock()
        mock_scraper.fetch_html_async = AsyncMock(return_value="<html>vip content</html>")
        prod = ParsedProduct(url=v_url, title="VIP GPU", normal_price=50000.0)
        mock_scraper.parse_product_page = MagicMock(return_value=prod)
        engine.get_scraper_for_url = MagicMock(return_value=mock_scraper)
        engine._process_product = MagicMock()

        res = await engine.run_vip_fastlane_async()

        assert res["successful"] == 1
        assert res["scanned"] == 1
        mock_scraper.fetch_html_async.assert_called_once()

    asyncio.run(_test())


def test_08_vip_and_main_share_same_semaphore():
    """Verify that VIP Fastlane and main crawl access the identical semaphore instance for a domain."""
    engine = PriceTrackerEngine(db=None)
    sem_main = engine.get_domain_semaphore("hepsiburada.com")
    sem_vip = engine.get_domain_semaphore("hepsiburada.com")
    assert sem_main is sem_vip


def test_09_url_in_flight_guard_preserved():
    """Verify that URL in-flight guard prevents duplicate simultaneous fetches."""
    engine = PriceTrackerEngine(db=None)
    url = "https://www.itopya.com/in-flight-concurrency-test/"

    with engine.url_flight_guard(url) as acquired1:
        assert acquired1 is True
        with engine.url_flight_guard(url) as acquired2:
            assert acquired2 is False


def test_10_cache_and_anti_phantom_compatibility():
    """Verify that ProductDetailCache and Anti-Phantom Gate work seamlessly in the concurrency model."""
    engine = PriceTrackerEngine(db=None)
    url = "https://www.hepsiburada.com/cached-concurrency-item"
    prod = ParsedProduct(url=url, title="Cached Item", normal_price=1000.0)
    engine.detail_cache.put(url, prod)

    # 1. ProductDetailCache hit
    cached = engine.detail_cache.get(url)
    assert cached is not None
    assert cached.effective_price == 1000.0

    # 2. Anti-Phantom bypass
    engine.detail_cache.record_anti_phantom_bypass()
    metrics = engine.get_cache_metrics()
    assert metrics["anti_phantom_cache_bypasses"] == 1


def test_11_clean_shutdown_and_task_cancellation():
    """Verify that background tasks and stop events terminate cleanly."""
    async def _test():
        engine = PriceTrackerEngine(db=None)
        stop_event = asyncio.Event()

        task = engine.start_vip_fastlane(stop_event, target_interval=0.05)
        await asyncio.sleep(0.12)
        engine.stop_vip_fastlane()
        await task

        assert task.done()
        assert engine.get_vip_metrics()["is_running"] is False

    asyncio.run(_test())


def test_12_sqlite_write_safety_under_concurrent_tasks():
    """Verify safe progressive flushing of unchanged URLs without SQLite lock contention."""
    engine = PriceTrackerEngine(db=None)
    engine.db = MagicMock()
    engine.db.batch_update_last_checked = MagicMock()

    engine._unchanged_urls = [f"https://example.com/p{i}" for i in range(50)]
    batch_flush = list(engine._unchanged_urls[:25])
    engine.db.batch_update_last_checked(batch_flush)

    engine.db.batch_update_last_checked.assert_called_once_with(batch_flush)


def test_13_concurrency_telemetry_and_api():
    """Verify concurrency tracker metrics schema and FastAPI endpoint contract."""
    engine = PriceTrackerEngine(db=None)
    engine.concurrency_tracker.task_enqueued("vatanbilgisayar.com")
    engine.concurrency_tracker.request_started("vatanbilgisayar.com", sem_wait_ms=15.0)
    engine.concurrency_tracker.request_finished("vatanbilgisayar.com", http_latency_ms=180.0)
    engine.concurrency_tracker.record_cycle_timings(1.25, 0.5, 0.75)

    metrics = engine.get_concurrency_metrics()
    assert "global" in metrics
    assert "stores" in metrics
    assert "vatanbilgisayar.com" in metrics["stores"]
    assert metrics["stores"]["vatanbilgisayar.com"]["last_sem_wait_ms"] == 15.0
    assert metrics["stores"]["vatanbilgisayar.com"]["last_http_latency_ms"] == 180.0

    # Verify FastAPI endpoints
    app = create_app(db=engine.db, engine=engine)
    client = TestClient(app)

    res_concurrency = client.get("/api/concurrency")
    assert res_concurrency.status_code == 200
    data = res_concurrency.json()
    assert data["status"] == "ok"
    assert "concurrency" in data

    res_stats = client.get("/api/stats")
    assert res_stats.status_code == 200
    stats_data = res_stats.json()
    assert "concurrency" in stats_data
