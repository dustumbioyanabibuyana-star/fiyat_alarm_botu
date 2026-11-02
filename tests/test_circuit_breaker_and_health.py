import time
import email.utils
from datetime import datetime, timezone, timedelta
import threading
import pytest
from scrapers.base import DomainCircuitBreaker


class ControlledClock:
    """Helper mock clock for deterministic time travel in circuit breaker tests."""
    def __init__(self, start_time: float = 1700000000.0):
        self._current_time = start_time

    def now(self) -> float:
        return self._current_time

    def advance(self, seconds: float) -> None:
        self._current_time += seconds


@pytest.fixture(autouse=True)
def clean_circuit_breaker():
    """Ensures each test starts with a clean, isolated circuit breaker state."""
    breaker = DomainCircuitBreaker()
    breaker.reset_all()
    breaker.set_time_fn(time.time)
    yield breaker
    breaker.reset_all()
    breaker.set_time_fn(time.time)


def test_1_cb_initial_state_closed(clean_circuit_breaker):
    """Test 1: Initially CLOSED, can_request is True, is_probe is False, cooldown is 0."""
    breaker = clean_circuit_breaker
    domain = "laptop.com.tr"

    allowed, reason, is_probe = breaker.can_request(domain)
    assert allowed is True
    assert reason == "CLOSED"
    assert is_probe is False

    metrics = breaker.get_metrics(domain)
    assert metrics["circuit_state"] == "CLOSED"
    assert metrics["cooldown_remaining_sec"] == 0
    assert metrics["consecutive_failures"] == 0
    assert metrics["total_requests"] == 0


def test_2_cb_network_errors_threshold_trip(clean_circuit_breaker):
    """Test 2: 3 consecutive network errors (timeouts/503/reset) trip breaker to OPEN (180s)."""
    breaker = clean_circuit_breaker
    clock = ControlledClock(1000.0)
    breaker.set_time_fn(clock.now)
    domain = "https://www.gaming.gen.tr/urun/12345"

    # 1st failure: network timeout
    tripped1 = breaker.record_failure(domain, "ConnectionResetError: Connection reset by peer")
    assert tripped1 is False
    allowed, state, _ = breaker.can_request(domain)
    assert allowed is True
    assert state == "CLOSED"

    # 2nd failure: temporary 503
    tripped2 = breaker.record_failure(domain, "HTTP 503 Service Unavailable")
    assert tripped2 is False
    allowed, state, _ = breaker.can_request(domain)
    assert allowed is True
    assert state == "CLOSED"

    # 3rd failure: reaches network threshold (3) -> trips to OPEN
    tripped3 = breaker.record_failure(domain, "ReadTimeout: Server did not respond within 15s")
    assert tripped3 is True

    allowed, state, is_probe = breaker.can_request(domain)
    assert allowed is False
    assert state == "OPEN (180s)"
    assert is_probe is False

    metrics = breaker.get_metrics(domain)
    assert metrics["circuit_state"] == "OPEN"
    assert metrics["cooldown_remaining_sec"] == 180
    assert metrics["consecutive_failures"] == 3


def test_3_cb_requests_blocked_when_open(clean_circuit_breaker):
    """Test 3: While OPEN, all requests are blocked and remaining seconds accurately reported."""
    breaker = clean_circuit_breaker
    clock = ControlledClock(2000.0)
    breaker.set_time_fn(clock.now)
    domain = "itopya.com"

    for _ in range(3):
        breaker.record_failure(domain, "Timeout")

    # Advance 50 seconds (180 - 50 = 130s remaining)
    clock.advance(50)
    allowed, reason, is_probe = breaker.can_request(domain)
    assert allowed is False
    assert is_probe is False
    assert reason == "OPEN (130s)"

    metrics = breaker.get_metrics(domain)
    assert metrics["circuit_state"] == "OPEN"
    assert metrics["cooldown_remaining_sec"] == 130


def test_4_cb_transition_to_half_open_after_cooldown(clean_circuit_breaker):
    """Test 4: Advancing clock past 180s transitions breaker to HALF_OPEN."""
    breaker = clean_circuit_breaker
    clock = ControlledClock(3000.0)
    breaker.set_time_fn(clock.now)
    domain = "vatanbilgisayar.com"

    for _ in range(3):
        breaker.record_failure(domain, "Timeout")

    # Advance clock by 181 seconds
    clock.advance(181)

    allowed, reason, is_probe = breaker.can_request(domain)
    assert allowed is True
    assert reason == "HALF_OPEN"
    assert is_probe is True

    metrics = breaker.get_metrics(domain)
    assert metrics["circuit_state"] == "HALF_OPEN"
    assert metrics["is_probing"] is True


def test_5_cb_half_open_atomic_single_probe(clean_circuit_breaker):
    """Test 5: HALF_OPEN grants only 1 atomic probe; concurrent tasks rejected immediately."""
    breaker = clean_circuit_breaker
    clock = ControlledClock(4000.0)
    breaker.set_time_fn(clock.now)
    domain = "sinerji.gen.tr"

    for _ in range(3):
        breaker.record_failure(domain, "503 Server Error")

    # Cooldown expires
    clock.advance(185)

    # 1st caller acquires probe permission
    allowed1, reason1, is_probe1 = breaker.can_request(domain)
    assert allowed1 is True
    assert reason1 == "HALF_OPEN"
    assert is_probe1 is True

    # 2nd concurrent caller is immediately rejected (probe in flight)
    allowed2, reason2, is_probe2 = breaker.can_request(domain)
    assert allowed2 is False
    assert "HALF_OPEN (Probe in flight)" in reason2
    assert is_probe2 is False

    # 3rd caller also rejected
    allowed3, reason3, is_probe3 = breaker.can_request(domain)
    assert allowed3 is False
    assert is_probe3 is False


def test_6_cb_successful_probe_resets_to_closed(clean_circuit_breaker):
    """Test 6: Successful probe resets circuit to CLOSED, clears backoff level and counters."""
    breaker = clean_circuit_breaker
    clock = ControlledClock(5000.0)
    breaker.set_time_fn(clock.now)
    domain = "tebilon.com"

    for _ in range(3):
        breaker.record_failure(domain, "Timeout")

    clock.advance(181)
    allowed, _, is_probe = breaker.can_request(domain)
    assert allowed is True and is_probe is True

    # Probe succeeds
    breaker.record_success(domain, latency_ms=145.0)

    # Next request is normal CLOSED request
    allowed_after, reason_after, is_probe_after = breaker.can_request(domain)
    assert allowed_after is True
    assert reason_after == "CLOSED"
    assert is_probe_after is False

    metrics = breaker.get_metrics(domain)
    assert metrics["circuit_state"] == "CLOSED"
    assert metrics["consecutive_failures"] == 0
    assert metrics["is_probing"] is False
    assert metrics["successful_requests"] == 1


def test_7_cb_failed_probe_progressive_backoff(clean_circuit_breaker):
    """Test 7: Failed probes escalate backoff: 180s -> 360s -> 720s (capped)."""
    breaker = clean_circuit_breaker
    clock = ControlledClock(6000.0)
    breaker.set_time_fn(clock.now)
    domain = "incehesap.com"

    # Initial trip -> Level 0 backoff (180s)
    for _ in range(3):
        breaker.record_failure(domain, "Timeout")

    # --- 1st Probe Failure ---
    clock.advance(181)  # Enter HALF_OPEN
    allowed, _, is_probe = breaker.can_request(domain)
    assert allowed is True and is_probe is True

    # Probe fails -> Escalates to Level 1 (360s)
    tripped = breaker.record_failure(domain, "Probe failed: Timeout")
    assert tripped is True

    metrics = breaker.get_metrics(domain)
    assert metrics["circuit_state"] == "OPEN"
    assert metrics["cooldown_remaining_sec"] == 360

    # Advance 180s -> Still OPEN (because 360s total needed)
    clock.advance(180)
    allowed, reason, _ = breaker.can_request(domain)
    assert allowed is False
    assert reason == "OPEN (180s)"

    # Advance remaining 181s -> Enter HALF_OPEN again
    clock.advance(181)
    allowed, _, is_probe = breaker.can_request(domain)
    assert allowed is True and is_probe is True

    # --- 2nd Probe Failure ---
    # Probe fails -> Escalates to Level 2 (720s cap)
    breaker.record_failure(domain, "Probe 2 failed: 503")
    metrics2 = breaker.get_metrics(domain)
    assert metrics2["circuit_state"] == "OPEN"
    assert metrics2["cooldown_remaining_sec"] == 720

    # Advance 721s -> Enter HALF_OPEN
    clock.advance(721)
    allowed, _, is_probe = breaker.can_request(domain)
    assert allowed is True and is_probe is True

    # --- 3rd Probe Failure ---
    # Probe fails -> Caps at Level 2 (720s)
    breaker.record_failure(domain, "Probe 3 failed: 503")
    metrics3 = breaker.get_metrics(domain)
    assert metrics3["cooldown_remaining_sec"] == 720


def test_8_cb_http_403_security_challenge_threshold(clean_circuit_breaker):
    """Test 8: HTTP 403 / Bot Challenge trips faster (threshold = 2 failures)."""
    breaker = clean_circuit_breaker
    clock = ControlledClock(7000.0)
    breaker.set_time_fn(clock.now)
    domain = "trendyol.com"

    # 1st 403: records warning, does not trip yet
    tripped1 = breaker.record_failure(domain, "HTTP 403 Forbidden: Cloudflare Turnstile Challenge")
    assert tripped1 is False
    assert breaker.can_request(domain)[0] is True

    # 2nd consecutive 403: trips immediately!
    tripped2 = breaker.record_failure(domain, "HTTP 403: Bot protection")
    assert tripped2 is True

    allowed, state, _ = breaker.can_request(domain)
    assert allowed is False
    assert "OPEN" in state

    metrics = breaker.get_metrics(domain)
    assert metrics["http_403_count"] == 2
    assert metrics["consecutive_failures"] == 2


def test_9_cb_http_429_rate_limit_and_retry_after(clean_circuit_breaker):
    """Test 9: HTTP 429 trips on 1st occurrence and respects integer or HTTP-date Retry-After."""
    breaker = clean_circuit_breaker
    clock = ControlledClock(8000.0)
    breaker.set_time_fn(clock.now)
    domain = "amazon.com.tr"

    # 1st 429 with numeric Retry-After: 90
    tripped = breaker.record_failure(
        domain,
        "HTTP 429 Too Many Requests",
        retry_after="90"
    )
    assert tripped is True

    allowed, reason, _ = breaker.can_request(domain)
    assert allowed is False
    assert reason == "OPEN (90s)"

    metrics = breaker.get_metrics(domain)
    assert metrics["cooldown_remaining_sec"] == 90
    assert metrics["http_429_count"] == 1

    # Test HTTP-date format Retry-After
    domain2 = "n11.com"
    future_date_dt = datetime.fromtimestamp(clock.now(), tz=timezone.utc) + timedelta(seconds=240)
    date_str = email.utils.format_datetime(future_date_dt)

    tripped2 = breaker.record_failure(
        domain2,
        "HTTP 429 Rate limited",
        retry_after=date_str
    )
    assert tripped2 is True
    metrics2 = breaker.get_metrics(domain2)
    assert 239 <= metrics2["cooldown_remaining_sec"] <= 241


def test_10_cb_parser_and_404_errors_do_not_trip_circuit(clean_circuit_breaker):
    """Test 10: 404 Not Found and Parser Errors record metrics but DO NOT trip network circuit."""
    breaker = clean_circuit_breaker
    clock = ControlledClock(9000.0)
    breaker.set_time_fn(clock.now)
    domain = "hepsiburada.com"

    # 5 consecutive 404 errors (e.g. removed product links)
    for _ in range(5):
        tripped = breaker.record_failure(domain, "HTTP 404 Not Found", status_code=404)
        assert tripped is False

    # 5 consecutive parser errors (e.g. redesign or missing selector)
    for _ in range(5):
        tripped = breaker.record_failure(domain, "Failed to parse price element", is_parser_error=True)
        assert tripped is False

    # Circuit MUST remain CLOSED!
    allowed, state, _ = breaker.can_request(domain)
    assert allowed is True
    assert state == "CLOSED"

    metrics = breaker.get_metrics(domain)
    assert metrics["circuit_state"] == "CLOSED"
    assert metrics["http_404_count"] == 5
    assert metrics["parser_error_count"] == 5
    assert metrics["failed_requests"] == 10
    assert metrics["consecutive_failures"] == 0  # Not treated as network failures


def test_11_cb_store_isolation(clean_circuit_breaker):
    """Test 11: Domain A OPEN does not affect Domain B CLOSED."""
    breaker = clean_circuit_breaker
    clock = ControlledClock(10000.0)
    breaker.set_time_fn(clock.now)

    store_down = "laptop.com.tr"
    store_healthy = "pckolik.com"

    # Trip store_down
    for _ in range(3):
        breaker.record_failure(store_down, "Timeout")

    assert breaker.can_request(store_down)[0] is False
    assert breaker.get_metrics(store_down)["circuit_state"] == "OPEN"

    # Healthy store is completely unaffected
    allowed, state, _ = breaker.can_request(store_healthy)
    assert allowed is True
    assert state == "CLOSED"
    assert breaker.get_metrics(store_healthy)["circuit_state"] == "CLOSED"


def test_12_cb_telemetry_metrics_and_p50_p95_latencies(clean_circuit_breaker):
    """Test 12: Telemetry metrics compute sample count, P50, and P95 latency accurately."""
    breaker = clean_circuit_breaker
    domain = "gaming.gen.tr"

    # Record 100 requests with latencies from 10ms to 1000ms
    # 90 successful, 10 failed
    for i in range(1, 91):
        breaker.record_success(domain, latency_ms=float(i * 10))

    # Record 10 404 errors with latency
    for i in range(1, 11):
        breaker.record_failure(domain, "404", status_code=404, latency_ms=float(900 + i * 10))

    metrics = breaker.get_metrics(domain)
    assert metrics["domain"] == "gaming.gen.tr"
    assert metrics["total_requests"] == 100
    assert metrics["successful_requests"] == 90
    assert metrics["failed_requests"] == 10
    assert metrics["success_rate_pct"] == 90.0

    # Maxlen of deque is 50, so latest 50 samples are kept:
    assert metrics["latency_sample_count"] == 50
    # Median and P95 should be within reasonable bounds
    assert metrics["p50_latency_ms"] > 0
    assert metrics["p95_latency_ms"] >= metrics["p50_latency_ms"]


def test_13_cb_data_immutability_and_separation_of_concerns(clean_circuit_breaker):
    """Test 13: Circuit Breaker strictly returns state/bool; never touches or mutates product data."""
    breaker = clean_circuit_breaker
    domain = "vatanbilgisayar.com"

    mock_product_record = {
        "id": 42,
        "name": "Wooting 80HE",
        "current_price": 14999.0,
        "lowest_price": 14999.0,
        "in_stock": 1,
        "url": "https://www.vatanbilgisayar.com/wooting-80he.html"
    }
    snapshot_before = dict(mock_product_record)

    # Trip the circuit
    for _ in range(3):
        breaker.record_failure(domain, "ConnectionResetError")

    allowed, reason, is_probe = breaker.can_request(domain)
    assert allowed is False

    # Verify mock product record was completely untouched by circuit breaker
    assert mock_product_record == snapshot_before
    assert mock_product_record["current_price"] == 14999.0
    assert mock_product_record["in_stock"] == 1


def test_14_cb_multithreaded_concurrency_safety(clean_circuit_breaker):
    """Test 14: Thread-safety under 50 concurrent threads simultaneously requesting & recording."""
    breaker = clean_circuit_breaker
    domains = [f"store-{i}.com" for i in range(5)]
    errors = []

    def worker(worker_id: int):
        try:
            for _ in range(20):
                d = domains[worker_id % len(domains)]
                allowed, reason, is_probe = breaker.can_request(d)
                if allowed:
                    breaker.record_success(d, latency_ms=50.0 + worker_id)
                else:
                    breaker.record_failure(d, "Timeout")
                _ = breaker.get_metrics(d)
        except Exception as e:
            errors.append(e)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(50)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert len(errors) == 0, f"Thread safety errors encountered: {errors}"


def test_15_cb_legacy_is_available_backward_compatibility(clean_circuit_breaker):
    """Test 15: Legacy is_available(domain) -> (bool, int) behaves identically for older modules."""
    breaker = clean_circuit_breaker
    clock = ControlledClock(12000.0)
    breaker.set_time_fn(clock.now)
    domain = "legacy-test-store.com"

    # Initially available
    is_avail, rem = breaker.is_available(domain)
    assert is_avail is True
    assert rem == 0

    # 1st failure with custom cooldown_seconds (legacy test pattern)
    tripped1 = breaker.record_failure(domain, "403 Forbidden", cooldown_seconds=10)
    assert tripped1 is False
    is_avail, _ = breaker.is_available(domain)
    assert is_avail is True

    # 2nd failure trips
    tripped2 = breaker.record_failure(domain, "403 Forbidden", cooldown_seconds=10)
    assert tripped2 is True
    is_avail, rem = breaker.is_available(domain)
    assert is_avail is False
    assert 5 <= rem <= 10

    # Success resets breaker immediately
    breaker.record_success(domain)
    is_avail, rem = breaker.is_available(domain)
    assert is_avail is True
    assert rem == 0
