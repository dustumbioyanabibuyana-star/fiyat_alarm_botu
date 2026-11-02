"""
FAZ 4.4.3 — Circuit Breaker Probe Lifecycle, Fairness and Telemetry Hardening Test Suite.
Validates:
1. HALF_OPEN probe lifecycle (Cache hit, URL flight guard, success, 429, exception, timeout, cancellation, idempotency)
2. Fairness between async waiters and sync thread waiters (VIP priority preserved, starvation proof)
3. Telemetry isolation (sem_wait_ms vs http_latency_ms in Anti-Phantom and Coupon Inspector)
4. Graceful limiter shutdown and sync run_cycle concurrency compliance
"""

import asyncio
import concurrent.futures
import threading
import time
from unittest.mock import AsyncMock, MagicMock, patch
import pytest

from database import Database
from main import PriceTrackerEngine
from scrapers.base import (
    ParsedProduct,
    DomainCircuitBreaker,
    UnifiedConcurrencyLimiter,
    ConcurrencyPermit,
)


def _make_engine(global_limit: int = 50, db=None) -> PriceTrackerEngine:
    engine = PriceTrackerEngine(db=db, dashboard_enabled=False)
    engine.circuit_breaker.reset_all()
    engine.ui = MagicMock()
    engine.notifier = MagicMock()
    engine.discord_notifier = MagicMock()
    if db is None:
        engine.db = MagicMock()
        engine.db.get_all_products = MagicMock(return_value=[])
        engine.db.batch_update_last_checked = MagicMock()
        engine.db.upsert_product = MagicMock(return_value=({
            "id": 1, "is_in_stock": True, "current_price": 25000.0, "lowest_price": 25000.0, "title": "Gaming Laptop"
        }, False, False))
    engine.global_concurrency_limit = global_limit
    engine.global_limiter = UnifiedConcurrencyLimiter("global", capacity=global_limit)
    return engine


# ===========================================================================
# AŞAMA 1 — VIP HALF_OPEN PROBE LIFECYCLE TESTS
# ===========================================================================

def test_01_half_open_vip_cache_hit_releases_probe():
    """Verify that a VIP cache hit (<10s) safely releases the probe lock without penalizing the store."""
    async def _test():
        engine = _make_engine()
        cb = engine.circuit_breaker
        domain = "vatanbilgisayar.com"
        url = "https://www.vatanbilgisayar.com/vip-cpu-9800x3d.html"

        # Force domain into HALF_OPEN
        cb._domain_cooldowns[domain] = cb._get_time() - 1.0
        assert cb._get_domain_state(domain, cb._get_time()) == cb.STATE_HALF_OPEN

        # Populate fresh cache (< 10s)
        prod = ParsedProduct(url=url, title="Ryzen 7 9800X3D", normal_price=22000.0)
        engine.detail_cache.put(url, prod, store=domain)

        # Execute VIP check
        target = {"url": url, "category": "VIP", "is_vip": True}
        with patch.object(engine, "get_vip_targets", return_value=[target]):
            stats = await engine.run_vip_fastlane_async()

        assert stats["successful"] == 1
        # Probe lock MUST be released
        assert cb._domain_probing.get(domain, False) is False
        # Domain should STILL be in HALF_OPEN (not tripped to OPEN, not prematurely marked CLOSED)
        assert cb._get_domain_state(domain, cb._get_time()) == cb.STATE_HALF_OPEN

        # Next request must be permitted to probe
        allowed, reason, is_probe = cb.can_request(url)
        assert allowed is True
        assert is_probe is True

        cb.release_probe(domain)
        cb.reset_all()

    asyncio.run(_test())


def test_02_half_open_url_flight_guard_rejection_releases_probe():
    """Verify that if URL flight guard rejects a VIP item, probe lock is safely released."""
    async def _test():
        engine = _make_engine()
        cb = engine.circuit_breaker
        domain = "teknosa.com"
        url = "https://www.teknosa.com/item-vip-1"

        # Force domain into HALF_OPEN
        cb._domain_cooldowns[domain] = cb._get_time() - 1.0

        # Simulate another task holding URL flight guard
        with engine.url_flight_guard(url) as acquired_outer:
            assert acquired_outer is True

            target = {"url": url, "category": "VIP", "is_vip": True}
            with patch.object(engine, "get_vip_targets", return_value=[target]):
                stats = await engine.run_vip_fastlane_async()

            assert stats["url_skipped"] == 1
            # Probe lock MUST be released
            assert cb._domain_probing.get(domain, False) is False

        # Next request must be permitted to probe
        allowed, reason, is_probe = cb.can_request(url)
        assert allowed is True
        assert is_probe is True

        cb.release_probe(domain)
        cb.reset_all()

    asyncio.run(_test())


def test_03_half_open_successful_http_probe_closes_circuit():
    """Verify that a successful HTTP probe in VIP fastlane transitions the circuit from HALF_OPEN to CLOSED."""
    async def _test():
        engine = _make_engine()
        cb = engine.circuit_breaker
        domain = "mediamarkt.com.tr"
        url = "https://www.mediamarkt.com.tr/vip-gpu-5090"

        cb._domain_cooldowns[domain] = cb._get_time() - 1.0
        assert cb._get_domain_state(domain, cb._get_time()) == cb.STATE_HALF_OPEN

        mock_scraper = MagicMock()
        mock_scraper.fetch_html_async = AsyncMock(return_value="<html>ok</html>")
        mock_scraper.parse_product_page = MagicMock(return_value=ParsedProduct(
            url=url, title="RTX 5090", normal_price=80000.0
        ))
        engine.get_scraper_for_url = MagicMock(return_value=mock_scraper)

        target = {"url": url, "category": "VIP", "is_vip": True}
        with patch.object(engine, "get_vip_targets", return_value=[target]):
            stats = await engine.run_vip_fastlane_async()

        assert stats["successful"] == 1
        assert cb._domain_probing.get(domain, False) is False
        # Circuit must now be fully CLOSED (healthy)
        assert cb._get_domain_state(domain, cb._get_time()) == cb.STATE_CLOSED

        cb.reset_all()

    asyncio.run(_test())


def test_04_half_open_429_preserves_retry_after_and_cooldown():
    """Verify that receiving 429 during a HALF_OPEN probe immediately trips to OPEN with Retry-After."""
    async def _test():
        engine = _make_engine()
        cb = engine.circuit_breaker
        domain = "incehesap.com"
        url = "https://www.incehesap.com/vip-cpu-7800x3d"

        cb._domain_cooldowns[domain] = cb._get_time() - 1.0

        mock_err = Exception("HTTP 429 Too Many Requests")
        setattr(mock_err, "status_code", 429)
        mock_scraper = MagicMock()
        mock_scraper.fetch_html_async = AsyncMock(side_effect=mock_err)
        engine.get_scraper_for_url = MagicMock(return_value=mock_scraper)

        target = {"url": url, "category": "VIP", "is_vip": True}
        with patch.object(engine, "get_vip_targets", return_value=[target]):
            stats = await engine.run_vip_fastlane_async()

        assert stats["errors"] == 1
        assert cb._domain_probing.get(domain, False) is False
        assert cb._get_domain_state(domain, cb._get_time()) == cb.STATE_OPEN

        cb.reset_all()

    asyncio.run(_test())


def test_05_half_open_http_exception_trips_to_open():
    """Verify that an unexpected connection or HTTP error during probe trips back to OPEN."""
    async def _test():
        engine = _make_engine()
        cb = engine.circuit_breaker
        domain = "itopya.com"
        url = "https://www.itopya.com/vip-ram"

        cb._domain_cooldowns[domain] = cb._get_time() - 1.0

        mock_scraper = MagicMock()
        mock_scraper.fetch_html_async = AsyncMock(side_effect=ConnectionResetError("Connection dropped by peer"))
        engine.get_scraper_for_url = MagicMock(return_value=mock_scraper)

        target = {"url": url, "category": "VIP", "is_vip": True}
        with patch.object(engine, "get_vip_targets", return_value=[target]):
            stats = await engine.run_vip_fastlane_async()

        assert stats["errors"] == 1
        assert cb._domain_probing.get(domain, False) is False
        assert cb._get_domain_state(domain, cb._get_time()) == cb.STATE_OPEN

        cb.reset_all()

    asyncio.run(_test())


def test_06_half_open_timeout_trips_to_open():
    """Verify that a timeout during HALF_OPEN probe transitions back to OPEN."""
    async def _test():
        engine = _make_engine()
        cb = engine.circuit_breaker
        domain = "sinerji.gen.tr"
        url = "https://www.sinerji.gen.tr/vip-ssd"

        cb._domain_cooldowns[domain] = cb._get_time() - 1.0

        mock_scraper = MagicMock()
        mock_scraper.fetch_html_async = AsyncMock(side_effect=asyncio.TimeoutError("Probe request timed out"))
        engine.get_scraper_for_url = MagicMock(return_value=mock_scraper)

        target = {"url": url, "category": "VIP", "is_vip": True}
        with patch.object(engine, "get_vip_targets", return_value=[target]):
            stats = await engine.run_vip_fastlane_async()

        assert stats["errors"] == 1
        assert cb._domain_probing.get(domain, False) is False
        assert cb._get_domain_state(domain, cb._get_time()) == cb.STATE_OPEN

        cb.reset_all()

    asyncio.run(_test())


def test_07_half_open_cancellation_causes_no_probe_or_permit_leak():
    """Verify that task cancellation in VIP fastlane releases both the probe lock and limiter permits cleanly."""
    async def _test():
        engine = _make_engine()
        cb = engine.circuit_breaker
        domain = "tebilon.com"
        url = "https://www.tebilon.com/vip-cooler"

        cb._domain_cooldowns[domain] = cb._get_time() - 1.0

        async def hung_fetch(u, session=None):
            await asyncio.sleep(5.0)
            return "<html>hung</html>"

        mock_scraper = MagicMock()
        mock_scraper.fetch_html_async = AsyncMock(side_effect=hung_fetch)
        engine.get_scraper_for_url = MagicMock(return_value=mock_scraper)

        target = {"url": url, "category": "VIP", "is_vip": True}
        with patch.object(engine, "get_vip_targets", return_value=[target]):
            task = asyncio.create_task(engine.run_vip_fastlane_async())
            await asyncio.sleep(0.04)
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass

        # Verification: probe lock released, no permit leak
        assert cb._domain_probing.get(domain, False) is False
        assert engine.get_domain_limiter(domain).active_count == 0
        assert engine.global_limiter.active_count == 0

        # Store can be probed again
        allowed, reason, is_probe = cb.can_request(url)
        assert allowed is True
        assert is_probe is True

        cb.release_probe(domain)
        cb.reset_all()

    asyncio.run(_test())


def test_08_double_probe_resolution_is_idempotent():
    """Verify that calling release_probe twice or after record_success creates no duplicate state change."""
    cb = DomainCircuitBreaker()
    domain = "gaming.gen.tr"

    cb._domain_cooldowns[domain] = cb._get_time() - 1.0
    allowed, _, is_probe = cb.can_request(domain)
    assert allowed is True
    assert is_probe is True

    # 1. First release
    cb.release_probe(domain)
    assert cb._domain_probing.get(domain, False) is False

    # 2. Second release (idempotent)
    cb.release_probe(domain)
    assert cb._domain_probing.get(domain, False) is False

    # 3. Successful probe followed by release_probe
    allowed2, _, is_probe2 = cb.can_request(domain)
    assert is_probe2 is True
    cb.record_success(domain)
    assert cb._get_domain_state(domain, cb._get_time()) == cb.STATE_CLOSED
    cb.release_probe(domain)
    assert cb._get_domain_state(domain, cb._get_time()) == cb.STATE_CLOSED


# ===========================================================================
# AŞAMA 2 — ASYNC VE THREAD BEKLEYİCİLERİN ADALETİ (FAIRNESS) TESTS
# ===========================================================================

def test_09_continuous_async_load_does_not_starve_sync_waiter():
    """Verify that under continuous normal async load, a sync thread waiter gets granted a permit."""
    async def _test():
        limiter = UnifiedConcurrencyLimiter("fairness_test", capacity=1)
        sync_acquired = threading.Event()
        stop_async = asyncio.Event()
        async_grants = 0

        def sync_worker():
            with limiter.acquire_sync_context():
                sync_acquired.set()

        t_sync = threading.Thread(target=sync_worker)

        # Launch continuous async tasks
        async def continuous_async_worker():
            nonlocal async_grants
            while not stop_async.is_set():
                async with limiter.acquire_context(priority=1):
                    async_grants += 1
                    await asyncio.sleep(0.005)

        async_tasks = [asyncio.create_task(continuous_async_worker()) for _ in range(3)]
        await asyncio.sleep(0.01)

        # Start sync waiter while async load is running
        t_sync.start()

        # The sync waiter must acquire the permit within reasonable time (no starvation!)
        t0 = time.time()
        while not sync_acquired.is_set() and (time.time() - t0) < 1.0:
            await asyncio.sleep(0.01)

        stop_async.set()
        await asyncio.gather(*async_tasks)
        t_sync.join()

        assert sync_acquired.is_set(), "Sync thread was starved by continuous async load!"
        assert limiter.active_count == 0

    asyncio.run(_test())


def test_10_continuous_sync_load_does_not_starve_async_waiter():
    """Verify that under continuous sync thread load, an async waiter can still acquire a permit."""
    async def _test():
        limiter = UnifiedConcurrencyLimiter("sync_load_test", capacity=1)
        stop_sync = threading.Event()
        sync_count = 0

        def sync_flooder():
            nonlocal sync_count
            while not stop_sync.is_set():
                with limiter.acquire_sync_context():
                    sync_count += 1
                    time.sleep(0.005)

        threads = [threading.Thread(target=sync_flooder) for _ in range(2)]
        for t in threads: t.start()
        await asyncio.sleep(0.01)

        # Async task requests permit
        async_got_permit = False
        async with limiter.acquire_context(priority=1):
            async_got_permit = True

        stop_sync.set()
        for t in threads: t.join()

        assert async_got_permit is True, "Async task was starved by continuous sync thread load!"
        assert limiter.active_count == 0

    asyncio.run(_test())


def test_11_vip_priority_zero_bypasses_fairness_counter():
    """Verify that VIP tasks (priority 0) immediately jump ahead of normal tasks and ignore fairness delays."""
    async def _test():
        limiter = UnifiedConcurrencyLimiter("vip_fairness_test", capacity=1)
        p = await limiter.acquire_async()

        execution_order = []

        async def normal_async():
            async with limiter.acquire_context(priority=1):
                execution_order.append("NORMAL_ASYNC")

        def thread_task():
            with limiter.acquire_sync_context(priority=1):
                execution_order.append("THREAD_TASK")

        async def vip_async():
            async with limiter.acquire_context(priority=0):
                execution_order.append("VIP_PRIO_0")

        # Queue normal async and thread tasks
        t_async = asyncio.create_task(normal_async())
        t_thread = threading.Thread(target=thread_task)
        t_thread.start()
        await asyncio.sleep(0.01)

        # VIP task arrives last
        t_vip = asyncio.create_task(vip_async())
        await asyncio.sleep(0.01)

        # Release first slot: VIP must be granted first!
        p.release()
        await asyncio.gather(t_async, t_vip)
        t_thread.join()

        assert execution_order[0] == "VIP_PRIO_0", f"VIP priority 0 did not run first! Order: {execution_order}"
        assert limiter.active_count == 0

    asyncio.run(_test())


# ===========================================================================
# AŞAMA 3 — HTTP GECİKMESİ VE SEMAPHORE BEKLEME METRİKLERİ TESTS
# ===========================================================================

def test_13_anti_phantom_isolates_queue_wait_from_http_latency():
    """Verify that Anti-Phantom gate tracks sem_wait_ms separately from http_latency_ms."""
    engine = _make_engine()
    domain = "teknosa.com"
    url = "https://www.teknosa.com/laptop-gaming-1"

    lim = engine.get_domain_limiter(domain)
    # Fully occupy Teknosa capacity (2 slots)
    p1 = lim.acquire_sync()
    p2 = lim.acquire_sync()

    def release_after_delay():
        time.sleep(0.05)
        p1.release()

    threading.Thread(target=release_after_delay).start()

    recorded_latency = None
    orig_record_success = engine.circuit_breaker.record_success

    def spy_record_success(u, latency_ms=None):
        nonlocal recorded_latency
        recorded_latency = latency_ms
        orig_record_success(u, latency_ms=latency_ms)

    engine.circuit_breaker.record_success = spy_record_success

    mock_scraper = MagicMock()
    def fast_fetch(u):
        time.sleep(0.005)  # 5ms HTTP response
        return "<html>in stock</html>"

    mock_scraper.fetch_html = MagicMock(side_effect=fast_fetch)
    mock_scraper.parse_product_page = MagicMock(return_value=ParsedProduct(
        url=url, title="Gaming Laptop", normal_price=30000.0, campaign_price=25000.0, is_in_stock=True
    ))
    engine.get_scraper_for_url = MagicMock(return_value=mock_scraper)

    # Set old price to trigger Anti-Phantom live check (30000 -> 25000)
    engine.is_baseline_run = False
    old_prod = {
        "url": url,
        "title": "Gaming Laptop",
        "normal_price": 30000.0,
        "current_price": 30000.0,
        "lowest_price": 30000.0,
        "effective_price": 30000.0,
        "is_in_stock": True,
        "category": "Laptop",
        "store": "teknosa",
    }
    engine.db.get_product_by_url = MagicMock(return_value=old_prod)

    candidate = ParsedProduct(url=url, title="Gaming Laptop", normal_price=30000.0, campaign_price=25000.0)
    stats = {"scanned_products": 0, "price_drops": 0, "new_products": 0, "restocks": 0, "errors": 0}

    engine._process_product(candidate, category="Laptop", stats=stats, is_detail_page=False)

    p2.release()

    # The HTTP latency reported to Circuit Breaker must NOT contain the 50ms semaphore wait time
    assert recorded_latency is not None, "record_success was not called"
    assert recorded_latency < 25.0, f"HTTP latency leaked semaphore wait time! Got: {recorded_latency}ms"


def test_14_coupon_detector_isolates_queue_wait_from_http_latency(tmp_path):
    """Verify that coupon detector measures sem_wait_ms separately from http_latency_ms."""
    db_file = str(tmp_path / "coupon_telemetry.db")
    db = Database(db_file)
    db.init_db()

    engine = _make_engine(db=db)
    domain = "teknosa.com"
    url = "https://www.teknosa.com/item-coupon-test"

    db.upsert_product(
        url=url,
        title="Ryzen 7 9800X3D Coupon Item",
        store="teknosa",
        normal_price=22000.0,
        category="İşlemci",
        is_in_stock=True,
    )

    lim = engine.get_domain_limiter(domain)
    # Squeeze both slots
    p1 = lim.acquire_sync()
    p2 = lim.acquire_sync()

    def release_after():
        time.sleep(0.05)
        p1.release()

    threading.Thread(target=release_after).start()

    recorded_latency = None
    orig_record_success = engine.circuit_breaker.record_success

    def spy_record(u, latency_ms=None):
        nonlocal recorded_latency
        recorded_latency = latency_ms
        orig_record_success(u, latency_ms=latency_ms)

    engine.circuit_breaker.record_success = spy_record

    mock_scraper = MagicMock()
    mock_scraper.fetch_html = MagicMock(side_effect=lambda u: (time.sleep(0.005), "<html>coupon</html>")[1])
    mock_scraper.parse_product_page = MagicMock(return_value=ParsedProduct(
        url=url, title="Ryzen 7 9800X3D", normal_price=22000.0, coupon_discount=200.0
    ))
    engine.get_scraper_for_url = MagicMock(return_value=mock_scraper)

    with patch.object(engine, "_record_circuit_breaker_error"):
        engine.inspect_priority_coupons(batch_size=1)

    p2.release()

    assert recorded_latency is not None
    assert recorded_latency < 25.0, f"Coupon HTTP latency was contaminated by semaphore wait! Got: {recorded_latency}ms"


# ===========================================================================
# AŞAMA 4 — KAPATMA VE SENKRON CLI YOLU TESTS
# ===========================================================================

def test_15_limiter_close_cancels_async_futures_and_unblocks_sync_threads():
    """Verify that limiter.close() gracefully cancels waiting async tasks and raises RuntimeError on waiting threads."""
    async def _test():
        limiter = UnifiedConcurrencyLimiter("close_test", capacity=1)
        p = await limiter.acquire_async()

        # 1. Async waiter
        async_cancelled = False
        async def waiting_async():
            nonlocal async_cancelled
            try:
                await limiter.acquire_async()
            except (asyncio.CancelledError, RuntimeError):
                async_cancelled = True

        task = asyncio.create_task(waiting_async())

        # 2. Sync thread waiter
        thread_caught_err = False
        def waiting_sync():
            nonlocal thread_caught_err
            try:
                limiter.acquire_sync()
            except RuntimeError:
                thread_caught_err = True

        t = threading.Thread(target=waiting_sync)
        t.start()
        await asyncio.sleep(0.02)

        # Close limiter while both are waiting
        limiter.close()
        await asyncio.sleep(0.02)
        await task
        t.join()

        assert async_cancelled is True, "Async waiter was not cancelled on limiter close!"
        assert thread_caught_err is True, "Thread waiter was not unblocked with RuntimeError on limiter close!"

        # In-flight permit can still release cleanly without exception
        p.release()
        assert limiter.active_count == 0

    asyncio.run(_test())


def test_16_sync_run_cycle_respects_global_and_domain_limiter():
    """Verify that synchronous run_cycle() acquires permits through global and domain limiters."""
    engine = _make_engine(global_limit=1)
    domain = "teknosa.com"
    url = "https://www.teknosa.com/cat/test-sync"

    observed_global_active = []
    observed_domain_active = []

    def mock_fetch(u):
        observed_global_active.append(engine.global_limiter.active_count)
        observed_domain_active.append(engine.get_domain_limiter(domain).active_count)
        return "<html><body></body></html>"

    mock_scraper = MagicMock()
    mock_scraper.fetch_html = MagicMock(side_effect=mock_fetch)
    mock_scraper.parse_category_page = MagicMock(return_value=[])
    engine.get_scraper_for_url = MagicMock(return_value=mock_scraper)

    engine.categories = [{"url": url, "category": "Test"}]
    engine.products = []

    with patch.object(engine, "_record_circuit_breaker_error"):
        engine.run_cycle()

    assert observed_global_active == [1], f"run_cycle did not acquire global permit! Observed: {observed_global_active}"
    assert observed_domain_active == [1], f"run_cycle did not acquire domain permit! Observed: {observed_domain_active}"
    assert engine.global_limiter.active_count == 0
    assert engine.get_domain_limiter(domain).active_count == 0
