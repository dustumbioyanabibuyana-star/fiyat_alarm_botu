"""
FAZ 4.4.4 — UnifiedConcurrencyLimiter Shutdown Integration Test Suite.
Validates:
1. Normal shutdown closes global limiter.
2. Normal shutdown closes all domain limiters.
3. Shutdown unblocks waiting sync threads with RuntimeError.
4. Shutdown cancels waiting async tasks cleanly.
5. In-flight active permits release safely and idempotently post-shutdown.
6. Engine close() and close_limiters() are idempotent on repeated calls.
7. Failure in closing one limiter does not abort closing remaining limiters.
8. run_forever_async() cleans up properly on error and cancellation.
9. run_cycle() preserves limiters across cycles; engine.close() cleans up CLI/session.
10. Post-shutdown acquire attempts are rejected immediately with RuntimeError.
11. Engine context manager support (sync and async).
12. In-flight OS worker threads release permits safely via context manager post-shutdown.
"""

import asyncio
import threading
import time
from unittest.mock import MagicMock
import pytest

from main import PriceTrackerEngine
from scrapers.base import (
    DomainCircuitBreaker,
    UnifiedConcurrencyLimiter,
)


def _make_engine(global_limit: int = 50, db=None) -> PriceTrackerEngine:
    engine = PriceTrackerEngine(db=db, dashboard_enabled=False)
    engine.circuit_breaker.reset_all()
    engine.ui = MagicMock()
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


def test_01_normal_shutdown_closes_global_limiter():
    """Verify that engine.close() shuts down self.global_limiter."""
    engine = _make_engine()
    assert not engine.global_limiter.is_closed
    engine.close()
    assert engine.global_limiter.is_closed
    assert engine.global_limiter.active_count == 0


def test_02_normal_shutdown_closes_all_domain_limiters():
    """Verify that engine.close() shuts down all active domain limiters."""
    engine = _make_engine()
    d1 = engine.get_domain_limiter("vatanbilgisayar.com")
    d2 = engine.get_domain_limiter("amazon.com.tr")
    d3 = engine.get_domain_limiter("teknosa.com")

    assert not d1.is_closed
    assert not d2.is_closed
    assert not d3.is_closed

    engine.close()

    assert d1.is_closed
    assert d2.is_closed
    assert d3.is_closed


def test_03_shutdown_unblocks_waiting_sync_thread_with_runtime_error():
    """Verify that close_limiters() immediately unblocks waiting sync threads with RuntimeError."""
    engine = _make_engine()
    limiter = engine.get_domain_limiter("vatanbilgisayar.com")
    # saturate capacity
    permits = [limiter.acquire_sync() for _ in range(limiter.capacity)]

    thread_error = None
    started_evt = threading.Event()

    def sync_worker():
        nonlocal thread_error
        started_evt.set()
        try:
            limiter.acquire_sync(timeout=5.0)
        except Exception as e:
            thread_error = e

    t = threading.Thread(target=sync_worker)
    t.start()
    assert started_evt.wait(timeout=2.0)
    time.sleep(0.05)  # ensure worker is blocked in condition.wait()

    engine.close_limiters()
    t.join(timeout=2.0)
    assert not t.is_alive(), "Worker thread hung on close_limiters!"

    assert isinstance(thread_error, RuntimeError)
    assert "is closed" in str(thread_error)

    # Clean up held permits
    for p in permits:
        p.release()


def test_04_shutdown_cancels_waiting_async_task():
    """Verify that close_limiters() cancels coroutines waiting in acquire_async()."""
    async def _run():
        engine = _make_engine()
        limiter = engine.get_domain_limiter("amazon.com.tr")
        permits = [await limiter.acquire_async() for _ in range(limiter.capacity)]

        cancelled = False
        caught_err = None

        async def async_worker():
            nonlocal cancelled, caught_err
            try:
                await limiter.acquire_async()
            except asyncio.CancelledError:
                cancelled = True
                raise
            except Exception as e:
                caught_err = e

        task = asyncio.create_task(async_worker())
        await asyncio.sleep(0.02)  # ensure task is queued in _async_waiters

        engine.close_limiters()
        await asyncio.sleep(0.02)

        with pytest.raises(asyncio.CancelledError):
            await task

        assert cancelled is True

        for p in permits:
            p.release()
        engine.close()

    asyncio.run(_run())


def test_05_active_permit_released_cleanly_after_shutdown():
    """Verify that in-flight permits can safely and idempotently release after shutdown."""
    engine = _make_engine()
    limiter = engine.get_domain_limiter("teknosa.com")
    permit = limiter.acquire_sync()
    assert limiter.active_count == 1

    engine.close()
    assert limiter.is_closed

    # In-flight task finally block releases permit
    permit.release()
    assert limiter.active_count == 0

    # Redundant release is safe no-op
    permit.release()
    assert limiter.active_count == 0


def test_06_close_is_idempotent_on_repeated_calls():
    """Verify that calling close() and close_limiters() multiple times is completely safe."""
    engine = _make_engine()
    engine.get_domain_limiter("vatanbilgisayar.com")
    engine.get_domain_limiter("itopya.com")

    engine.close()
    engine.close()
    engine.close_limiters()
    engine.close()
    engine.stop_vip_fastlane()
    engine.stop_dashboard()

    assert engine.global_limiter.is_closed
    for lim in engine._domain_limiters.values():
        assert lim.is_closed


def test_07_failure_in_one_limiter_does_not_abort_closing_others():
    """Verify that if one limiter raises an exception during close, remaining limiters still close."""
    engine = _make_engine()
    d1 = engine.get_domain_limiter("store1.com")
    d2 = engine.get_domain_limiter("store2.com")
    d3 = engine.get_domain_limiter("store3.com")

    # Corrupt d2
    def bad_close():
        raise RuntimeError("Corrupted hardware error in d2")
    d2.close = bad_close

    engine.close_limiters()

    assert d1.is_closed
    assert d3.is_closed
    assert engine.global_limiter.is_closed


def test_08_run_forever_async_cleans_up_on_error_and_cancellation():
    """Verify that _run_forever_async cleans up VIP task, dashboard, and limiters upon cancellation."""
    async def _run():
        engine = _make_engine()
        engine.get_domain_limiter("vatanbilgisayar.com")

        # Mock run_cycle_async to hang or yield
        async def mock_cycle():
            await asyncio.sleep(0.5)
            return {"scanned_categories": 1, "scanned_products": 1, "price_drops": 0, "errors": 0}

        engine.run_cycle_async = mock_cycle

        task = asyncio.create_task(engine._run_forever_async(max_cycles=5))
        await asyncio.sleep(0.05)

        # Cancel the running async engine
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

        assert engine.global_limiter.is_closed
        assert engine._domain_limiters["vatanbilgisayar.com"].is_closed
        assert engine._vip_fastlane_task is None or engine._vip_fastlane_task.done()

    asyncio.run(_run())


def test_09_run_cycle_and_cli_exit_path_behavior():
    """Verify run_cycle preserves limiters across multiple cycles, and engine.close cleanly terminates them."""
    engine = _make_engine()
    engine.categories = [{"name": "Test", "url": "https://vatanbilgisayar.com/cat"}]
    engine.products = []

    # Mock scraper to avoid real HTTP
    mock_scraper = MagicMock()
    mock_scraper.parse_category_page.return_value = []
    mock_scraper.fetch_html.return_value = "<html></html>"
    engine.get_scraper_for_url = MagicMock(return_value=mock_scraper)

    # 1. Run cycle 1: limiters should stay open
    stats1 = engine.run_cycle()
    assert not engine.global_limiter.is_closed
    assert not engine.get_domain_limiter("vatanbilgisayar.com").is_closed

    # 2. Run cycle 2: limiters still stay open
    stats2 = engine.run_cycle()
    assert not engine.global_limiter.is_closed
    assert not engine.get_domain_limiter("vatanbilgisayar.com").is_closed

    # 3. CLI exit / engine close
    engine.close()
    assert engine.global_limiter.is_closed
    assert engine.get_domain_limiter("vatanbilgisayar.com").is_closed


def test_10_post_shutdown_acquire_attempts_rejected_immediately():
    """Verify that acquiring permits after shutdown raises RuntimeError immediately."""
    async def _run():
        engine = _make_engine()
        limiter = engine.get_domain_limiter("vatanbilgisayar.com")
        engine.close()

        # Sync acquire raises
        with pytest.raises(RuntimeError, match="is closed"):
            limiter.acquire_sync()

        # Async acquire raises
        with pytest.raises(RuntimeError, match="is closed"):
            await limiter.acquire_async()

        # Global limiter raises
        with pytest.raises(RuntimeError, match="is closed"):
            engine.global_limiter.acquire_sync()

        # Newly lazily requested domain limiter is also already closed
        new_lim = engine.get_domain_limiter("new-unseen-store.com")
        assert new_lim.is_closed
        with pytest.raises(RuntimeError, match="is closed"):
            new_lim.acquire_sync()

    asyncio.run(_run())


def test_11_engine_context_manager_support_sync_and_async():
    """Verify engine can be used as sync and async context manager, closing limiters on exit."""
    # Sync context manager
    with _make_engine() as eng_sync:
        eng_sync.get_domain_limiter("store_sync.com")
        assert not eng_sync.global_limiter.is_closed
    assert eng_sync.global_limiter.is_closed
    assert eng_sync.get_domain_limiter("store_sync.com").is_closed

    # Async context manager
    async def _test_async():
        async with _make_engine() as eng_async:
            eng_async.get_domain_limiter("store_async.com")
            assert not eng_async.global_limiter.is_closed
        assert eng_async.global_limiter.is_closed
        assert eng_async.get_domain_limiter("store_async.com").is_closed

    asyncio.run(_test_async())


def test_12_in_flight_thread_releases_permit_via_context_manager_post_shutdown():
    """Verify that an OS thread inside with limiter.acquire_sync_context() exits cleanly after shutdown."""
    engine = _make_engine()
    limiter = engine.get_domain_limiter("vatanbilgisayar.com")

    acquired_evt = threading.Event()
    release_evt = threading.Event()
    thread_error = None

    def worker():
        nonlocal thread_error
        try:
            with limiter.acquire_sync_context():
                acquired_evt.set()
                release_evt.wait(timeout=2.0)
        except Exception as e:
            thread_error = e

    t = threading.Thread(target=worker)
    t.start()
    assert acquired_evt.wait(timeout=2.0)
    assert limiter.active_count == 1

    # Main thread shuts down engine while worker holds permit
    engine.close()
    assert limiter.is_closed

    # Worker finishes its work and exits context manager
    release_evt.set()
    t.join(timeout=2.0)
    assert not t.is_alive()
    assert thread_error is None
    assert limiter.active_count == 0
