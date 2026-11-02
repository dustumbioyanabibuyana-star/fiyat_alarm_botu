"""
Tests for FAZ 4.4: Adaptive Scanning Frequency, Rate-Limit & Retry-After Management,
Thundering-Herd 429 Collapse, Single HTTP Probe Guarantee, and Persistent Cooldown Recovery.
"""

import time
import math
import asyncio
from unittest.mock import MagicMock, AsyncMock, patch
from datetime import datetime, timezone, timedelta
import pytest
from fastapi.testclient import TestClient

from scrapers.base import DomainCircuitBreaker, AdaptiveScanScheduler, ParsedProduct
from database import Database
from main import PriceTrackerEngine
from web_dashboard import create_app


class ControlledClock:
    def __init__(self, start_time: float = 1000.0):
        self.current = float(start_time)

    def now(self) -> float:
        return self.current

    def advance(self, seconds: float) -> None:
        self.current += float(seconds)


@pytest.fixture(autouse=True)
def clean_state():
    cb = DomainCircuitBreaker()
    cb.reset_all()
    cb.set_persistence_handlers(None, None)
    sch = AdaptiveScanScheduler()
    sch.reset_all()
    yield
    cb.reset_all()
    cb.set_persistence_handlers(None, None)
    sch.reset_all()


# --- Test 1: Retry-After Numeric Seconds Never Truncated ---
def test_01_retry_after_numeric_seconds_never_truncated():
    cb = DomainCircuitBreaker()
    clock = ControlledClock(10000.0)
    cb.set_time_fn(clock.now)
    domain = "vatanbilgisayar.com"

    # Server sends Retry-After: 1200 seconds (20 minutes)
    tripped = cb.record_failure(domain, "HTTP 429 Too Many Requests", status_code=429, retry_after=1200)
    assert tripped is True

    # Cooldown must be exactly 1200s, NOT truncated to 600s scheduler limit
    allowed, reason, is_probe = cb.can_request(domain)
    assert allowed is False
    assert is_probe is False
    assert "OPEN (1200s)" in reason

    metrics = cb.get_metrics(domain)
    assert metrics["cooldown_remaining_sec"] == 1200
    assert metrics["active_retry_after_sec"] == 1200
    assert "Retry-After: 1200s" in metrics["circuit_open_reason"]

    # Scheduler check
    sch = AdaptiveScanScheduler(base_interval=180.0)
    sch.set_time_fn(clock.now)
    due, sch_reason, rem = sch.is_domain_due(domain)
    assert due is False
    assert rem == 1200.0
    assert "Devre kesici aktif" in sch_reason


# --- Test 2: Retry-After HTTP-Date RFC 7231 Parsing ---
def test_02_retry_after_http_date_rfc7231_parsing():
    cb = DomainCircuitBreaker()
    domain = "amazon.com.tr"

    # Construct RFC 7231 date 300 seconds in the future
    future_dt = datetime.now(timezone.utc) + timedelta(seconds=300)
    rfc_date_str = future_dt.strftime("%a, %d %b %Y %H:%M:%S GMT")

    now_wall = time.time()
    parsed_sec = cb.parse_retry_after(rfc_date_str, now_wall)
    assert parsed_sec is not None
    # Allowed tolerance for test execution duration: 298 - 302s
    assert 295 <= parsed_sec <= 305

    tripped = cb.record_failure(domain, "Rate limited", status_code=429, retry_after=rfc_date_str)
    assert tripped is True
    metrics = cb.get_metrics(domain)
    assert 295 <= metrics["cooldown_remaining_sec"] <= 305


# --- Test 3: Thundering Herd 429 Collapse ---
def test_03_thundering_herd_429_collapse():
    cb = DomainCircuitBreaker()
    clock = ControlledClock(20000.0)
    cb.set_time_fn(clock.now)
    domain = "incehesap.com"

    # Request 1 arrives and gets 429 with 60s Retry-After
    cb.record_failure(domain, "HTTP 429", status_code=429, retry_after=60)
    assert cb.get_consecutive_429(domain) == 1
    assert cb.get_metrics(domain)["cooldown_remaining_sec"] == 60

    # Requests 2, 3, 4, 5 were in flight and arrive within 2 seconds
    clock.advance(0.5)
    cb.record_failure(domain, "HTTP 429 concurrent 2", status_code=429, retry_after=60)
    clock.advance(0.5)
    cb.record_failure(domain, "HTTP 429 concurrent 3", status_code=429, retry_after=60)
    clock.advance(0.5)
    cb.record_failure(domain, "HTTP 429 concurrent 4", status_code=429, retry_after=60)

    # Must collapse into a single rate-limit wave:
    assert cb.get_consecutive_429(domain) == 1
    # Cooldown must not be artificially re-extended past the original wave
    metrics = cb.get_metrics(domain)
    assert metrics["cooldown_remaining_sec"] == 59  # 60 - 1.5s


# --- Test 4: Exponential Backoff and Positive Jitter Without Retry-After ---
def test_04_exponential_backoff_and_positive_jitter_without_retry_after():
    cb = DomainCircuitBreaker()
    clock = ControlledClock(30000.0)
    cb.set_time_fn(clock.now)
    domain = "itopya.com"

    # Wave 1: base backoff 60s + jitter (5-15s) => 65 to 75s
    cb.record_failure(domain, "Rate limit without header", status_code=429, retry_after=None)
    assert cb.get_consecutive_429(domain) == 1
    rem1 = cb.get_metrics(domain)["cooldown_remaining_sec"]
    assert 65 <= rem1 <= 75

    # Advance clock past cooldown to HALF_OPEN
    clock.advance(rem1 + 1)
    allowed, reason, is_probe = cb.can_request(domain)
    assert allowed is True and is_probe is True

    # Probe fails with 429 => Wave 2: base backoff 120s + jitter (5-15s) => 125 to 135s
    cb.record_failure(domain, "Probe failed with 429", status_code=429, retry_after=None)
    assert cb.get_consecutive_429(domain) == 2
    rem2 = cb.get_metrics(domain)["cooldown_remaining_sec"]
    assert 125 <= rem2 <= 135


# --- Test 5: HALF_OPEN Single HTTP Probe Guarantee & Concurrency ---
def test_05_half_open_strictly_single_http_probe_guarantee():
    cb = DomainCircuitBreaker()
    clock = ControlledClock(40000.0)
    cb.set_time_fn(clock.now)
    domain = "mediamarkt.com.tr"

    # Trip to OPEN with 180s cooldown (3 consecutive failures)
    for _ in range(3):
        cb.record_failure(domain, "Network error", cooldown_seconds=180)
    clock.advance(181)

    # 10 concurrent requests arrive when domain is in HALF_OPEN
    results = [cb.can_request(domain) for _ in range(10)]

    # Exactly ONE caller must get probe permission; the other 9 must be rejected immediately
    probe_grants = [r for r in results if r[0] is True and r[2] is True]
    rejected_calls = [r for r in results if r[0] is False and r[2] is False]

    assert len(probe_grants) == 1
    assert len(rejected_calls) == 9
    assert "HALF_OPEN (Probe in flight)" in rejected_calls[0][1]

    # Probe succeeds: resets circuit to CLOSED
    cb.record_success(domain, latency_ms=120.0)
    allowed, reason, is_probe = cb.can_request(domain)
    assert allowed is True
    assert reason == "CLOSED"
    assert is_probe is False


# --- Test 6: Warm-up Hysteresis Progression & Backoff Reset ---
def test_06_warmup_hysteresis_progression_and_backoff_reset():
    cb = DomainCircuitBreaker()
    sch = AdaptiveScanScheduler(base_interval=180.0)
    clock = ControlledClock(50000.0)
    cb.set_time_fn(clock.now)
    sch.set_time_fn(clock.now)
    domain = "sinerji.gen.tr"

    # Domain experiences 429
    cb.record_failure(domain, "429 Rate limited", status_code=429, retry_after=120)
    sch.record_result(domain, latency_ms=150.0, is_success=False, is_429=True, retry_after=120)
    assert cb.get_consecutive_429(domain) == 1

    # Scheduler drops to DEGRADED (450s)
    m = sch.get_metrics(domain)
    assert m["schedule_mode"] == "DEGRADED"
    assert m["current_interval_sec"] == 450

    # Advance clock and probe succeeds in Circuit Breaker
    clock.advance(125)
    allowed, _, is_probe = cb.can_request(domain)
    assert is_probe is True
    cb.record_success(domain, latency_ms=100.0)

    # Post-cycle clean iterations for warm-up:
    # Iteration 1 & 2: Clean cycle, but < 3 clean cycles => Remains DEGRADED
    sch.mark_domain_cycle_completed(domain, cycle_had_errors=False, cycle_had_429=False, targets_executed=5)
    assert sch.get_metrics(domain)["schedule_mode"] == "DEGRADED"

    sch.mark_domain_cycle_completed(domain, cycle_had_errors=False, cycle_had_429=False, targets_executed=5)
    assert sch.get_metrics(domain)["schedule_mode"] == "DEGRADED"

    # Iteration 3: 3rd clean cycle => Advances to CONSERVATIVE (270s)
    sch.mark_domain_cycle_completed(domain, cycle_had_errors=False, cycle_had_429=False, targets_executed=5)
    assert sch.get_metrics(domain)["schedule_mode"] == "CONSERVATIVE"
    assert sch.get_metrics(domain)["current_interval_sec"] == 270

    # 5 more clean cycles in CONSERVATIVE with low latency => Advances to NORMAL (180s)
    for _ in range(5):
        sch.record_result(domain, latency_ms=80.0, is_success=True)
        sch.mark_domain_cycle_completed(domain, cycle_had_errors=False, cycle_had_429=False, targets_executed=5)

    assert sch.get_metrics(domain)["schedule_mode"] == "NORMAL"
    assert sch.get_metrics(domain)["current_interval_sec"] == 180

    # Consecutive 429 reset check
    cb.reset_consecutive_429(domain)
    assert cb.get_consecutive_429(domain) == 0


# --- Test 7: FAST Mode Does Not Artificially Drop Below 180s Base ---
def test_07_fast_mode_does_not_artificially_drop_below_180s():
    sch = AdaptiveScanScheduler(base_interval=180.0)
    domain = "tebilon.com"

    # Simulate 12 consecutive exceptionally fast, zero-error cycles
    for _ in range(12):
        sch.record_result(domain, latency_ms=45.0, is_success=True)
        sch.mark_domain_cycle_completed(domain, cycle_had_errors=False, cycle_had_429=False, targets_executed=10)

    m = sch.get_metrics(domain)
    assert m["schedule_mode"] == "FAST"
    # User constraint: FAST mode maintains 180s base interval without premature drop to 90s
    assert m["current_interval_sec"] == 180
    assert m["ewma_latency_ms"] < 300.0


# --- Test 8: Store Cooldown Persistence Across Application Restart ---
def test_08_store_cooldown_persistence_across_restart(tmp_path):
    db_file = str(tmp_path / "cooldown_test.db")
    db = Database(db_file)
    db.init_db()

    cb = DomainCircuitBreaker()
    cb.set_persistence_handlers(on_save=db.save_store_cooldown, on_clear=db.clear_store_cooldown)

    domain = "gaming.gen.tr"
    # Save a 429 with 400 seconds cooldown
    now_wall = time.time()
    db.save_store_cooldown(domain, cooldown_until_ts=now_wall + 400, reason="HTTP 429 (400s)")

    # Verify database recorded the active cooldown
    active = db.get_active_store_cooldowns(now_ts=now_wall)
    assert domain in active
    assert active[domain]["cooldown_until_ts"] > now_wall

    # Simulate bot crash/restart: create new PriceTrackerEngine with the same database
    engine = PriceTrackerEngine(db=db)
    # The active cooldown must be restored into circuit breaker on startup
    allowed, reason, is_probe = engine.circuit_breaker.can_request(domain)
    assert allowed is False
    assert is_probe is False
    assert "OPEN" in reason

    # An expired record should be cleaned up automatically and NOT cause OPEN
    expired_domain = "old-store.com"
    db.save_store_cooldown(expired_domain, cooldown_until_ts=now_wall - 100, reason="Old expired")
    active_after = db.get_active_store_cooldowns(now_ts=now_wall)
    assert expired_domain not in active_after


# --- Test 9: VIP Fastlane Strictly Respects Rate Limits ---
def test_09_vip_fastlane_strictly_respects_rate_limits(tmp_path):
    async def _test():
        db_file = str(tmp_path / "test09.db")
        clean_db = Database(db_file)
        clean_db.init_db()
        engine = PriceTrackerEngine(db=clean_db)
        engine.ui = MagicMock()
        engine.db = clean_db
        engine.db.get_all_products = MagicMock(return_value=[])

        # Target 1 on Rate-limited store (Vatan)
        # Target 2 on Healthy store (Amazon)
        engine.products = [
            {"url": "https://www.vatanbilgisayar.com/9800x3d.html", "vip": True},
            {"url": "https://www.amazon.com.tr/dp/B0D5090GPU", "vip": True},
        ]

        # Vatan receives 429
        engine.circuit_breaker.record_failure("vatanbilgisayar.com", "HTTP 429", status_code=429, retry_after=180)

        mock_fetch = AsyncMock(return_value="<html>healthy</html>")
        mock_scraper = MagicMock()
        mock_scraper.fetch_html_async = mock_fetch
        mock_scraper.parse_product_page = MagicMock(return_value=ParsedProduct(url="https://www.amazon.com.tr/dp/B0D5090GPU", title="GPU", normal_price=50000.0))
        engine.get_scraper_for_url = MagicMock(return_value=mock_scraper)
        engine._process_product = MagicMock()

        stats = await engine.run_vip_fastlane_async()

        # Vatan must be skipped due to Circuit Breaker (cb_skipped == 1), Amazon checked successfully!
        assert stats["cb_skipped"] == 1
        assert stats["successful"] == 1
        # Vatan was never requested on HTTP level
        for call in mock_fetch.call_args_list:
            assert "vatanbilgisayar.com" not in call[0][0]

    asyncio.run(_test())


# --- Test 10: Multi-Category Load Pacing and Domain Semaphore Invariant ---
def test_10_multi_category_load_pacing_and_domain_semaphore(tmp_path):
    async def _test():
        db_file = str(tmp_path / "test10.db")
        clean_db = Database(db_file)
        clean_db.init_db()
        engine = PriceTrackerEngine(db=clean_db)
        engine.ui = MagicMock()
        engine.db = clean_db
        engine.db.get_all_products = MagicMock(return_value=[])
        engine.db.batch_update_last_checked = MagicMock()

        max_concurrent_vatan = 0
        current_concurrent_vatan = 0
        lock = asyncio.Lock()

        async def mock_fetch(url, session=None):
            nonlocal max_concurrent_vatan, current_concurrent_vatan
            if "vatan" in url:
                async with lock:
                    current_concurrent_vatan += 1
                    if current_concurrent_vatan > max_concurrent_vatan:
                        max_concurrent_vatan = current_concurrent_vatan
                await asyncio.sleep(0.04)
                async with lock:
                    current_concurrent_vatan -= 1
            return "<html><body>OK</body></html>"

        mock_scraper = MagicMock()
        mock_scraper.fetch_html_async = AsyncMock(side_effect=mock_fetch)
        mock_scraper.parse_category_page = MagicMock(return_value=[])
        engine.get_scraper_for_url = MagicMock(return_value=mock_scraper)

        # 25 Vatan categories and 5 Amazon categories
        engine.categories = [{"url": f"https://www.vatanbilgisayar.com/cat-{i}", "category": f"Cat{i}"} for i in range(25)]
        engine.categories.extend([{"url": f"https://www.amazon.com.tr/cat-{i}", "category": f"Cat{i}"} for i in range(5)])
        engine.products = []

        stats = await engine.run_cycle_async()

        # Vatan semaphore limit is 10: concurrent requests must NEVER exceed 10!
        assert max_concurrent_vatan <= 10
        assert stats["scanned_categories"] == 30

    asyncio.run(_test())


# --- Test 11: Web Dashboard API Separation & Parity ---
def test_11_web_dashboard_separate_circuit_breaker_and_scheduler_metrics():
    engine = PriceTrackerEngine(db=None)
    engine.ui = MagicMock()
    engine.db = MagicMock()
    engine.db.get_all_products = MagicMock(return_value=[])
    engine.db.get_top_discounts = MagicMock(return_value=[])
    app = create_app(db=engine.db, engine=engine)
    client = TestClient(app)

    # 1. Store health API
    res_sh = client.get("/api/store-health")
    assert res_sh.status_code == 200
    sh_data = res_sh.json()
    assert "summary" in sh_data
    assert "stores" in sh_data

    if sh_data["stores"]:
        store = sh_data["stores"][0]
        # Verifies distinct, unmerged separation of circuit_breaker and adaptive_scheduler
        assert "circuit_breaker" in store
        assert "adaptive_scheduler" in store
        assert "state" in store["circuit_breaker"]
        assert "schedule_mode" in store["adaptive_scheduler"]
        assert "current_interval_sec" in store["adaptive_scheduler"]

    # 2. Adaptive schedule standalone API
    res_sch = client.get("/api/adaptive-schedule")
    assert res_sch.status_code == 200
    sch_data = res_sch.json()
    assert "adaptive_scheduling" in sch_data

    # 3. Overall stats API
    res_stats = client.get("/api/stats")
    assert res_stats.status_code == 200
    stats_data = res_stats.json()
    assert "total_products" in stats_data


def test_14_adaptive_scheduler_get_all_metrics_reentrant_no_deadlock():
    """Validates that AdaptiveScanScheduler.get_all_metrics() is completely re-entrant and does not deadlock."""
    scheduler = AdaptiveScanScheduler(base_interval=180.0)
    scheduler.record_result("itopya.com", latency_ms=120.0, is_success=True)
    scheduler.record_result("vatanbilgisayar.com", latency_ms=250.0, is_success=True)
    scheduler.record_result("hepsiburada.com", latency_ms=80.0, is_success=True)

    # Must complete instantaneously without deadlocking
    metrics = scheduler.get_all_metrics()
    assert isinstance(metrics, dict)
    assert "itopya.com" in metrics
    assert "vatanbilgisayar.com" in metrics
    assert "hepsiburada.com" in metrics
    assert metrics["itopya.com"]["total_requests"] == 1
    assert metrics["itopya.com"]["successful_requests"] == 1
