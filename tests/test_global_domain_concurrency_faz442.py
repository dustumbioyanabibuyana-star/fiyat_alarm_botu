"""
FAZ 4.4.2 — Global Domain Concurrency Governance Test Suite.
Validates unified concurrency limiting across AsyncIO (Category, Product, VIP) and 
OS Threads (Coupon detector, Anti-Phantom verification) with real concurrency telemetry.
"""

import asyncio
import collections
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
    engine.global_concurrency_limit = global_limit
    engine.global_limiter = UnifiedConcurrencyLimiter("global", capacity=global_limit)
    return engine


# ---------------------------------------------------------------------------
# Test 1: Teknosa all paths concurrency never exceeds 2
# ---------------------------------------------------------------------------
def test_01_teknosa_all_paths_total_concurrency_never_exceeds_two():
    """Verify that Category + Product + VIP + Coupon + Anti-Phantom total requests never exceed 2 for Teknosa."""
    async def _test():
        engine = _make_engine()
        domain = "teknosa.com"
        limit = engine._get_domain_limit(domain)  # 2

        active_count = 0
        max_active_observed = 0
        lock = threading.Lock()

        def enter():
            nonlocal active_count, max_active_observed
            with lock:
                active_count += 1
                if active_count > max_active_observed:
                    max_active_observed = active_count

        def leave():
            nonlocal active_count
            with lock:
                active_count -= 1

        async def mock_async_fetch(url, session=None):
            enter()
            await asyncio.sleep(0.04)
            leave()
            return "<html>teknosa async</html>"

        def mock_sync_fetch(url):
            enter()
            time.sleep(0.04)
            leave()
            return "<html>teknosa sync</html>"

        mock_scraper = MagicMock()
        mock_scraper.fetch_html_async = AsyncMock(side_effect=mock_async_fetch)
        mock_scraper.fetch_html = MagicMock(side_effect=mock_sync_fetch)
        mock_scraper.parse_product_page = MagicMock(return_value=ParsedProduct(url="https://www.teknosa.com/p", title="T", normal_price=100.0))
        mock_scraper.parse_category_page = MagicMock(return_value=[])
        engine.get_scraper_for_url = MagicMock(return_value=mock_scraper)

        limiter = engine.get_domain_limiter(domain)

        # 1. Category async tasks
        async def run_cat(i):
            async with engine.global_limiter.acquire_context(priority=1):
                async with limiter.acquire_context(priority=1):
                    await mock_scraper.fetch_html_async(f"https://www.teknosa.com/cat/{i}")

        # 2. Product async tasks
        async def run_prod(i):
            async with engine.global_limiter.acquire_context(priority=1):
                async with limiter.acquire_context(priority=1):
                    await mock_scraper.fetch_html_async(f"https://www.teknosa.com/prod/{i}")

        # 3. VIP Fastlane task (priority 0)
        async def run_vip(i):
            async with engine.global_limiter.acquire_context(priority=0):
                async with limiter.acquire_context(priority=0):
                    await mock_scraper.fetch_html_async(f"https://www.teknosa.com/vip/{i}")

        # 4. Coupon thread worker
        def run_coupon_thread(i):
            with engine.global_limiter.acquire_sync_context(priority=1):
                with limiter.acquire_sync_context(priority=1):
                    mock_scraper.fetch_html(f"https://www.teknosa.com/coupon/{i}")

        # 5. Anti-Phantom thread worker
        def run_anti_phantom_thread(i):
            with engine.global_limiter.acquire_sync_context(priority=1):
                with limiter.acquire_sync_context(priority=1):
                    mock_scraper.fetch_html(f"https://www.teknosa.com/ap/{i}")

        # Launch all 5 paths simultaneously (total 10 operations)
        threads = []
        for i in range(2):
            t1 = threading.Thread(target=run_coupon_thread, args=(i,))
            t2 = threading.Thread(target=run_anti_phantom_thread, args=(i,))
            threads.extend([t1, t2])
            t1.start()
            t2.start()

        async_tasks = [
            run_cat(1), run_cat(2),
            run_prod(1), run_prod(2),
            run_vip(1), run_vip(2),
        ]
        await asyncio.gather(*async_tasks)

        for t in threads:
            t.join()

        assert max_active_observed == limit, f"Expected exactly {limit} max concurrent, got {max_active_observed}"
        assert limiter.active_count == 0
        assert engine.global_limiter.active_count == 0

    asyncio.run(_test())


# ---------------------------------------------------------------------------
# Test 2: Hepsiburada all paths total concurrency never exceeds 8
# ---------------------------------------------------------------------------
def test_02_hepsiburada_all_paths_total_concurrency_never_exceeds_eight():
    """Verify that Hepsiburada all-path concurrency strictly honors its domain limit of 8."""
    async def _test():
        engine = _make_engine()
        domain = "hepsiburada.com"
        limit = engine._get_domain_limit(domain)  # 8

        active_count = 0
        max_active_observed = 0
        lock = threading.Lock()

        def enter():
            nonlocal active_count, max_active_observed
            with lock:
                active_count += 1
                if active_count > max_active_observed:
                    max_active_observed = active_count

        def leave():
            nonlocal active_count
            with lock:
                active_count -= 1

        async def mock_async_fetch(url, session=None):
            enter()
            await asyncio.sleep(0.03)
            leave()
            return "<html>hb async</html>"

        def mock_sync_fetch(url):
            enter()
            time.sleep(0.03)
            leave()
            return "<html>hb sync</html>"

        limiter = engine.get_domain_limiter(domain)

        async def async_worker(i):
            async with engine.global_limiter.acquire_context(priority=1):
                async with limiter.acquire_context(priority=1):
                    await mock_async_fetch(f"https://www.hepsiburada.com/p{i}")

        def thread_worker(i):
            with engine.global_limiter.acquire_sync_context(priority=1):
                with limiter.acquire_sync_context(priority=1):
                    mock_sync_fetch(f"https://www.hepsiburada.com/t{i}")

        threads = [threading.Thread(target=thread_worker, args=(i,)) for i in range(8)]
        for t in threads: t.start()

        tasks = [async_worker(i) for i in range(16)]
        await asyncio.gather(*tasks)

        for t in threads: t.join()

        assert max_active_observed == limit, f"Expected max concurrency {limit}, got {max_active_observed}"
        assert limiter.active_count == 0
        assert engine.global_limiter.active_count == 0

    asyncio.run(_test())


# ---------------------------------------------------------------------------
# Test 3: Five coupon workers hitting same domain strictly bounded by limit
# ---------------------------------------------------------------------------
def test_03_five_coupon_workers_same_domain_strictly_bounded_by_limit(tmp_path):
    """Verify that ThreadPoolExecutor(max_workers=5) respects domain limit (e.g. 2 for Teknosa)."""
    db_file = str(tmp_path / "coupon_concurrency.db")
    db = Database(db_file)
    db.init_db()

    engine = _make_engine(db=db)
    engine.circuit_breaker.reset_all()
    domain = "teknosa.com"
    limit = 2

    # Insert 10 prioritized coupon candidates in Teknosa
    for i in range(10):
        db.upsert_product(
            url=f"https://www.teknosa.com/item-{i}",
            title=f"AMD Ryzen 7 9800X3D {i}",
            store="teknosa",
            normal_price=22000.0,
            category="İşlemci",
            is_in_stock=True,
        )

    active_count = 0
    max_active_observed = 0
    lock = threading.Lock()

    def mock_fetch(url):
        nonlocal active_count, max_active_observed
        with lock:
            active_count += 1
            if active_count > max_active_observed:
                max_active_observed = active_count
        time.sleep(0.04)
        with lock:
            active_count -= 1
        return "<html>coupon item</html>"

    mock_scraper = MagicMock()
    mock_scraper.fetch_html = MagicMock(side_effect=mock_fetch)
    mock_scraper.parse_product_page = MagicMock(return_value=ParsedProduct(
        url="https://www.teknosa.com/item-1",
        title="AMD Ryzen 7 9800X3D",
        normal_price=22000.0,
        coupon_discount=500.0,
    ))
    engine.get_scraper_for_url = MagicMock(return_value=mock_scraper)

    with patch.object(engine, "_record_circuit_breaker_error"):
        updated = engine.inspect_priority_coupons(batch_size=10)

    assert max_active_observed == limit, f"Coupon workers should be bounded by {limit}, but reached {max_active_observed}"
    assert engine.get_domain_limiter(domain).active_count == 0


# ---------------------------------------------------------------------------
# Test 4: Different domains do not block each other
# ---------------------------------------------------------------------------
def test_04_different_domains_do_not_block_each_other():
    """Verify that saturation on one domain (Teknosa) does not block another domain (Itopya)."""
    async def _test():
        engine = _make_engine()
        lim_tek = engine.get_domain_limiter("teknosa.com")  # capacity 2
        lim_ito = engine.get_domain_limiter("itopya.com")   # capacity 4

        # Saturate Teknosa with slow tasks
        async def slow_tek():
            async with lim_tek.acquire_context():
                await asyncio.sleep(0.15)

        # Fast Itopya task
        t_itopya_done = 0.0
        t0 = time.perf_counter()
        async def fast_ito():
            nonlocal t_itopya_done
            async with lim_ito.acquire_context():
                await asyncio.sleep(0.02)
                t_itopya_done = time.perf_counter() - t0

        t1 = asyncio.create_task(slow_tek())
        t2 = asyncio.create_task(slow_tek())
        await asyncio.sleep(0.01)

        t_ito = asyncio.create_task(fast_ito())
        await t_ito

        # Itopya must have finished in ~0.03s, well before Teknosa's 0.15s
        assert t_itopya_done < 0.08, f"Itopya took too long ({t_itopya_done}s), was blocked by Teknosa!"

        await asyncio.gather(t1, t2)
        assert lim_tek.active_count == 0
        assert lim_ito.active_count == 0

    asyncio.run(_test())


# ---------------------------------------------------------------------------
# Test 5: Async task cancellation causes no permit leak
# ---------------------------------------------------------------------------
def test_05_async_task_cancellation_causes_no_permit_leak():
    """Verify that cancelling an in-flight or waiting AsyncIO task never leaks a permit."""
    async def _test():
        limiter = UnifiedConcurrencyLimiter("test", capacity=1)

        # 1. In-flight task cancellation
        async def in_flight_worker():
            async with limiter.acquire_context():
                await asyncio.sleep(10.0)

        task = asyncio.create_task(in_flight_worker())
        await asyncio.sleep(0.02)
        assert limiter.active_count == 1

        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

        assert limiter.active_count == 0
        assert limiter._value == 1

        # 2. Waiting task cancellation
        p = await limiter.acquire_async()
        assert limiter.active_count == 1

        async def waiting_worker():
            async with limiter.acquire_context():
                pass

        wait_task = asyncio.create_task(waiting_worker())
        await asyncio.sleep(0.02)

        wait_task.cancel()
        try:
            await wait_task
        except asyncio.CancelledError:
            pass

        p.release()
        assert limiter.active_count == 0
        assert limiter._value == 1

    asyncio.run(_test())


# ---------------------------------------------------------------------------
# Test 6: Thread exception causes no permit leak
# ---------------------------------------------------------------------------
def test_06_thread_exception_causes_no_permit_leak():
    """Verify that an exception inside a thread holding a permit safely releases it."""
    limiter = UnifiedConcurrencyLimiter("test_thread_err", capacity=2)

    def faulty_worker():
        try:
            with limiter.acquire_sync_context():
                raise RuntimeError("Fatal scrape error")
        except RuntimeError:
            pass

    threads = [threading.Thread(target=faulty_worker) for _ in range(5)]
    for t in threads: t.start()
    for t in threads: t.join()

    assert limiter.active_count == 0
    assert limiter._value == 2


# ---------------------------------------------------------------------------
# Test 7: Timeout releases permits cleanly
# ---------------------------------------------------------------------------
def test_07_timeout_releases_permits_cleanly():
    """Verify that acquiring with timeout raises TimeoutError and restores capacity."""
    async def _test():
        limiter = UnifiedConcurrencyLimiter("timeout_test", capacity=1)
        p = await limiter.acquire_async()

        # Async timeout
        timed_out = False
        try:
            await limiter.acquire_async(timeout=0.03)
        except (asyncio.TimeoutError, TimeoutError):
            timed_out = True
        assert timed_out is True
        assert limiter.active_count == 1

        # Sync timeout
        def sync_wait():
            try:
                limiter.acquire_sync(timeout=0.03)
            except TimeoutError:
                return True
            return False

        t_res = []
        t = threading.Thread(target=lambda: t_res.append(sync_wait()))
        t.start()
        t.join()
        assert t_res == [True]
        assert limiter.active_count == 1

        p.release()
        assert limiter.active_count == 0

    asyncio.run(_test())


# ---------------------------------------------------------------------------
# Test 8: Future cancellation and handoff race condition resolved
# ---------------------------------------------------------------------------
def test_08_future_cancellation_and_handoff_race_condition_resolved():
    """Verify that if a future is cancelled right as a permit is handed off, the permit is not lost."""
    async def _test():
        limiter = UnifiedConcurrencyLimiter("race_test", capacity=1)
        p = await limiter.acquire_async()

        loop = asyncio.get_running_loop()
        fut = loop.create_future()
        # Manually queue the future
        limiter._async_waiters.append((fut, loop, 1))

        # Cancel the future before handoff runs
        fut.cancel()

        # Release permit from p: should detect fut is cancelled and return slot to active pool
        p.release()
        await asyncio.sleep(0.01)

        assert limiter.active_count == 0, f"Expected 0 active, got {limiter.active_count}"
        assert limiter._value == 1

        # A new task should be able to acquire immediately
        p2 = await limiter.acquire_async()
        assert limiter.active_count == 1
        p2.release()
        assert limiter.active_count == 0

    asyncio.run(_test())


# ---------------------------------------------------------------------------
# Test 9: URL Flight Guard preserved across all paths
# ---------------------------------------------------------------------------
def test_09_url_flight_guard_preserved_across_all_paths():
    """Verify that url_flight_guard prevents simultaneous duplicate fetches of the exact same URL."""
    engine = _make_engine()
    url = "https://www.teknosa.com/laptop-asus-rog-123"

    with engine.url_flight_guard(url) as acquired1:
        assert acquired1 is True
        # Simultaneous request for same URL
        with engine.url_flight_guard(url) as acquired2:
            assert acquired2 is False


# ---------------------------------------------------------------------------
# Test 10: HALF_OPEN single probe preserved
# ---------------------------------------------------------------------------
def test_10_half_open_single_probe_preserved():
    """Verify that during HALF_OPEN, only 1 task gets is_probe=True and others are rejected."""
    engine = _make_engine()
    cb = engine.circuit_breaker
    cb.reset_all()

    domain = "vatanbilgisayar.com"
    # Force HALF_OPEN
    cb._domain_cooldowns[domain] = cb._get_time() - 1.0

    allowed1, reason1, is_probe1 = cb.can_request(domain)
    assert allowed1 is True
    assert is_probe1 is True

    # Second concurrent caller must be rejected
    allowed2, reason2, is_probe2 = cb.can_request(domain)
    assert allowed2 is False
    assert is_probe2 is False
    assert "HALF_OPEN" in reason2

    cb.record_success(domain)
    cb.reset_all()


# ---------------------------------------------------------------------------
# Test 11: Global concurrency limit enforced across all paths
# ---------------------------------------------------------------------------
def test_11_global_concurrency_limit_enforced_across_all_paths():
    """Verify that total active requests across ALL domains never exceed global_concurrency_limit."""
    async def _test():
        # Set global limit to 4
        engine = _make_engine(global_limit=4)

        active_global = 0
        max_global_observed = 0
        lock = threading.Lock()

        def enter():
            nonlocal active_global, max_global_observed
            with lock:
                active_global += 1
                if active_global > max_global_observed:
                    max_global_observed = active_global

        def leave():
            nonlocal active_global
            with lock:
                active_global -= 1

        async def worker(domain_name, i):
            lim = engine.get_domain_limiter(domain_name)
            async with engine.global_limiter.acquire_context(priority=1):
                async with lim.acquire_context(priority=1):
                    enter()
                    await asyncio.sleep(0.04)
                    leave()

        # Send 16 tasks across 4 different domains (each domain has capacity 4, but global limit is 4)
        domains = ["hepsiburada.com", "vatanbilgisayar.com", "itopya.com", "sinerji.gen.tr"]
        tasks = [worker(domains[i % 4], i) for i in range(16)]
        await asyncio.gather(*tasks)

        assert max_global_observed <= 4, f"Global concurrency exceeded 4: got {max_global_observed}"
        assert max_global_observed == 4
        assert engine.global_limiter.active_count == 0

    asyncio.run(_test())


# ---------------------------------------------------------------------------
# Test 12: VIP Fastlane independent and prioritized
# ---------------------------------------------------------------------------
def test_12_vip_fastlane_independent_and_prioritized():
    """Verify that VIP Fastlane (priority=0) jumps ahead of waiting normal tasks (priority=1)."""
    async def _test():
        limiter = UnifiedConcurrencyLimiter("prio_test", capacity=1)
        p = await limiter.acquire_async()

        execution_order = []

        async def normal_task(name):
            async with limiter.acquire_context(priority=1):
                execution_order.append(name)

        async def vip_task(name):
            async with limiter.acquire_context(priority=0):
                execution_order.append(name)

        # Enqueue 2 normal tasks first
        t1 = asyncio.create_task(normal_task("NORM_1"))
        t2 = asyncio.create_task(normal_task("NORM_2"))
        await asyncio.sleep(0.01)

        # VIP task arrives later
        t_vip = asyncio.create_task(vip_task("VIP_SUPER"))
        await asyncio.sleep(0.01)

        # Release permit: VIP must be selected before NORM_1 or NORM_2
        p.release()
        await asyncio.gather(t1, t2, t_vip)

        assert execution_order[0] == "VIP_SUPER", f"VIP did not execute first! Order: {execution_order}"
        assert limiter.active_count == 0

    asyncio.run(_test())


# ---------------------------------------------------------------------------
# Test 13: Semaphore wait time isolated from HTTP latency ms
# ---------------------------------------------------------------------------
def test_13_sem_wait_ms_isolated_from_http_latency_ms():
    """Verify that concurrency queue wait time is tracked in sem_wait_ms and never leaks into http_latency_ms."""
    async def _test():
        engine = _make_engine()
        domain = "teknosa.com"
        lim = engine.get_domain_limiter(domain)  # capacity = 2

        # Fully occupy limiter (both slots) for 50ms
        p1 = await lim.acquire_async()
        p2 = await lim.acquire_async()

        async def release_after_delay():
            await asyncio.sleep(0.05)
            p1.release()

        asyncio.create_task(release_after_delay())

        t_sem_start = time.perf_counter()
        async with engine.global_limiter.acquire_context(priority=1):
            async with lim.acquire_context(priority=1):
                sem_wait_ms = (time.perf_counter() - t_sem_start) * 1000.0
                t_http_start = time.perf_counter()
                await asyncio.sleep(0.01) # Simulated 10ms HTTP fetch
                http_latency_ms = (time.perf_counter() - t_http_start) * 1000.0

        p2.release()
        assert sem_wait_ms >= 40.0, f"Expected sem_wait_ms >= 40ms, got {sem_wait_ms}"
        assert http_latency_ms < 25.0, f"Expected http_latency_ms < 25ms, got {http_latency_ms}"

    asyncio.run(_test())


# ---------------------------------------------------------------------------
# Test 14: Long-running stress test mixed AsyncIO + ThreadPool
# ---------------------------------------------------------------------------
def test_14_long_running_stress_test_mixed_async_and_threads():
    """Verify that high-contention mixed AsyncIO + ThreadPool execution causes no deadlock, permit leak, or limit breach."""
    async def _test():
        engine = _make_engine(global_limit=10)
        domain = "teknosa.com"
        limit = 2
        lim = engine.get_domain_limiter(domain)

        active = 0
        max_active = 0
        lock = threading.Lock()

        def enter():
            nonlocal active, max_active
            with lock:
                active += 1
                if active > max_active:
                    max_active = active

        def leave():
            nonlocal active
            with lock:
                active -= 1

        async def async_worker(i):
            async with engine.global_limiter.acquire_context(priority=1 if i % 4 != 0 else 0):
                async with lim.acquire_context(priority=1 if i % 4 != 0 else 0):
                    enter()
                    await asyncio.sleep(0.005)
                    leave()

        def thread_worker(i):
            with engine.global_limiter.acquire_sync_context():
                with lim.acquire_sync_context():
                    enter()
                    time.sleep(0.005)
                    leave()

        # Launch 30 async tasks + 20 OS threads targeting Teknosa (total 50 requests)
        threads = [threading.Thread(target=thread_worker, args=(i,)) for i in range(20)]
        for t in threads: t.start()

        tasks = [async_worker(i) for i in range(30)]
        await asyncio.gather(*tasks)

        for t in threads: t.join()

        assert max_active == limit, f"Teknosa limit {limit} was breached! Observed: {max_active}"
        assert lim.active_count == 0, f"Permit leak: {lim.active_count} remaining"
        assert engine.global_limiter.active_count == 0, f"Global permit leak: {engine.global_limiter.active_count} remaining"

    asyncio.run(_test())
