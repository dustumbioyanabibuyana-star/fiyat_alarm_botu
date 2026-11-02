"""
Comprehensive test suite for Phase 3: Per-Store Observability, Metrics & Dashboard Integration.

Verifies:
- Per-store metric isolation (Store A vs Store B)
- HTTP success vs parser error separation
- Latency telemetry (P50, P95, sample count, last latency)
- Skipped requests tracking under OPEN circuit
- Circuit open reason lifecycle (OPEN -> HALF_OPEN preservation -> CLOSED clearance)
- Read-only thread-safe snapshot behavior under concurrent access
- FastAPI `/api/store-health` endpoint JSON contract
- SSR Dashboard template rendering with Store Health cards
"""

import threading
import time
from unittest.mock import MagicMock
import pytest
from fastapi.testclient import TestClient

from database import Database
from scrapers.base import DomainCircuitBreaker
from web_dashboard import create_app


@pytest.fixture(autouse=True)
def reset_circuit_breaker():
    """Ensure a clean singleton state before every test."""
    cb = DomainCircuitBreaker()
    cb.reset_all()
    yield cb
    cb.reset_all()


@pytest.fixture
def test_db(tmp_path):
    """Initializes a temporary database with seed products."""
    db_file = tmp_path / "store_health_test.db"
    db = Database(str(db_file))
    db.init_db()
    db.upsert_product(
        url="https://vatanbilgisayar.com/gpu-5080",
        title="MSI RTX 5080",
        store="Vatan",
        normal_price=60000.0,
        category="Ekran Kartı",
    )
    db.upsert_product(
        url="https://itopya.com/gaming-pc-1",
        title="İtopya Gaming PC",
        store="İtopya",
        normal_price=35000.0,
        category="Hazır Sistem",
    )
    return db


@pytest.fixture
def mock_engine():
    """Creates a mock scraper engine with known categories, products, and store labels."""
    engine = MagicMock()
    engine.categories = [
        {"url": "https://www.vatanbilgisayar.com/ekran-karti/"},
        {"url": "https://www.itopya.com/hazir-sistemler/"},
        {"url": "https://www.gaming.gen.tr/kategori/islemci/"},
    ]
    engine.products = [
        {"url": "https://vatanbilgisayar.com/gpu-5080"},
        {"url": "https://sinerji.gen.tr/hazir-sistem-x"},
    ]
    engine.get_store_label.side_effect = lambda domain: {
        "vatanbilgisayar.com": "Vatan Bilgisayar",
        "itopya.com": "İtopya",
        "gaming.gen.tr": "Gaming.gen.tr",
        "sinerji.gen.tr": "Sinerji",
    }.get(domain, domain.capitalize())
    return engine


@pytest.fixture
def client(test_db, mock_engine):
    """FastAPI TestClient with injected test_db and mock_engine."""
    app = create_app(db=test_db, engine=mock_engine)
    return TestClient(app)


# ---------------------------------------------------------------------------
# Test 1: Store metric isolation
# ---------------------------------------------------------------------------
def test_store_metric_isolation():
    cb = DomainCircuitBreaker()
    cb.record_success("https://www.itopya.com/item1", latency_ms=120.0)
    cb.record_success("https://itopya.com/item2", latency_ms=180.0)

    cb.record_failure("https://vatanbilgisayar.com/item1", "Timeout connecting to host")

    itopya_metrics = cb.get_metrics("itopya.com")
    vatan_metrics = cb.get_metrics("vatanbilgisayar.com")

    assert itopya_metrics["total_requests"] == 2
    assert itopya_metrics["successful_requests"] == 2
    assert itopya_metrics["failed_requests"] == 0
    assert itopya_metrics["consecutive_failures"] == 0
    assert itopya_metrics["circuit_state"] == DomainCircuitBreaker.STATE_CLOSED

    assert vatan_metrics["total_requests"] == 1
    assert vatan_metrics["successful_requests"] == 0
    assert vatan_metrics["failed_requests"] == 1
    assert vatan_metrics["consecutive_failures"] == 1


# ---------------------------------------------------------------------------
# Test 2: Successful HTTP request count & latency tracking
# ---------------------------------------------------------------------------
def test_successful_http_request_and_latency_tracking():
    cb = DomainCircuitBreaker()
    curr_time = 1700000000.0
    cb.set_time_fn(lambda: curr_time)

    cb.record_success("gaming.gen.tr", latency_ms=250.0)
    m = cb.get_metrics("gaming.gen.tr")

    assert m["total_requests"] == 1
    assert m["successful_requests"] == 1
    assert m["last_latency_ms"] == 250.0
    assert m["latency_sample_count"] == 1
    assert m["p50_latency_ms"] == 250.0
    assert m["last_success_at"] is not None


# ---------------------------------------------------------------------------
# Test 3: Network failure counting (timeout, 503, 5xx)
# ---------------------------------------------------------------------------
def test_network_failure_counting():
    cb = DomainCircuitBreaker()
    cb.record_failure("tebilon.com", "ReadTimeout after 15s")
    cb.record_failure("tebilon.com", "503 Service Unavailable")
    cb.record_failure("tebilon.com", "HTTP 502 Bad Gateway")

    m = cb.get_metrics("tebilon.com")
    assert m["total_requests"] == 3
    assert m["failed_requests"] == 3
    assert m["timeout_count"] == 1
    assert m["http_503_count"] == 1
    assert m["http_5xx_count"] == 2  # 503 and 502
    assert m["consecutive_failures"] == 3
    assert m["circuit_state"] == DomainCircuitBreaker.STATE_OPEN


# ---------------------------------------------------------------------------
# Test 4: Parser error separation
# ---------------------------------------------------------------------------
def test_parser_error_separation():
    cb = DomainCircuitBreaker()
    # HTTP succeeded
    cb.record_success("hepsiburada.com", latency_ms=100.0)
    # Parser failed to extract price
    cb.record_parser_error("hepsiburada.com")

    m = cb.get_metrics("hepsiburada.com")
    assert m["total_requests"] == 1
    assert m["successful_requests"] == 1
    assert m["failed_requests"] == 0
    assert m["parser_error_count"] == 1
    assert m["consecutive_failures"] == 0
    assert m["circuit_state"] == DomainCircuitBreaker.STATE_CLOSED
    assert m["success_rate_pct"] == 100.0


# ---------------------------------------------------------------------------
# Test 5: skipped_requests_open counted on OPEN rejections without inflating total_requests
# ---------------------------------------------------------------------------
def test_skipped_requests_open_counter():
    cb = DomainCircuitBreaker()
    curr_time = 1700000000.0
    cb.set_time_fn(lambda: curr_time)

    # Force circuit to OPEN with 403 challenge
    cb.record_failure("vatanbilgisayar.com", "403 Forbidden Cloudflare", cooldown_seconds=180)
    cb.record_failure("vatanbilgisayar.com", "403 Forbidden Cloudflare", cooldown_seconds=180)

    m = cb.get_metrics("vatanbilgisayar.com")
    assert m["circuit_state"] == DomainCircuitBreaker.STATE_OPEN
    assert m["total_requests"] == 2
    assert m["skipped_requests_open"] == 0

    # 3 scraping attempts arrive while circuit is OPEN
    allowed1, reason1, _ = cb.can_request("vatanbilgisayar.com")
    allowed2, reason2, _ = cb.can_request("vatanbilgisayar.com")
    allowed3, reason3, _ = cb.can_request("vatanbilgisayar.com")

    assert allowed1 is False
    assert allowed2 is False
    assert allowed3 is False

    m_after = cb.get_metrics("vatanbilgisayar.com")
    # total_requests MUST NOT increment because no real HTTP request was fired
    assert m_after["total_requests"] == 2
    assert m_after["skipped_requests_open"] == 3


# ---------------------------------------------------------------------------
# Test 6: Zero double-counting across scraping and Anti-Phantom passes
# ---------------------------------------------------------------------------
def test_zero_double_counting():
    cb = DomainCircuitBreaker()
    url = "https://www.itopya.com/product-abc"

    # Simulated pass: can_request check + successful scrape
    allowed, _, _ = cb.can_request(url)
    assert allowed is True
    cb.record_success(url, latency_ms=85.0)

    m = cb.get_metrics(url)
    assert m["total_requests"] == 1
    assert m["successful_requests"] == 1
    assert m["skipped_requests_open"] == 0


# ---------------------------------------------------------------------------
# Test 7: P50 and P95 latency calculation accuracy
# ---------------------------------------------------------------------------
def test_p50_p95_latency_calculation():
    cb = DomainCircuitBreaker()
    domain = "sinerji.gen.tr"

    # Feed 20 deterministic latencies: 50, 100, 150, ..., 1000 ms
    for i in range(1, 21):
        cb.record_success(domain, latency_ms=float(i * 50))

    m = cb.get_metrics(domain)
    assert m["latency_sample_count"] == 20
    # Sorted: [50, 100, 150, ..., 500 (idx 9), 550 (idx 10), ..., 1000 (idx 19)]
    # p50 idx = 20 * 0.50 = 10 -> 550.0 ms
    # p95 idx = min(19, int(20 * 0.95)) = 19 -> 1000.0 ms
    assert m["p50_latency_ms"] == 550.0
    assert m["p95_latency_ms"] == 1000.0


# ---------------------------------------------------------------------------
# Test 7B: All real HTTP attempts (success, 4xx, 5xx, timeout, parser) sampled in latency, skipped excluded
# ---------------------------------------------------------------------------
def test_all_real_http_attempts_included_in_latency_sampling():
    cb = DomainCircuitBreaker()
    domain = "itopya.com"

    # 1. Successful HTTP 200
    cb.record_success(domain, latency_ms=100.0)
    cb.record_success(domain, latency_ms=200.0)

    # 2. HTTP 403 security challenge with measured network latency
    cb.record_failure(domain, "403 Forbidden Cloudflare", status_code=403, latency_ms=150.0)

    # 3. HTTP 503 backend error with measured network latency
    cb.record_failure(domain, "503 Service Unavailable", status_code=503, latency_ms=300.0)

    # 4. Timeout error with measured elapsed time
    cb.record_failure(domain, "ReadTimeout after 15.0s", latency_ms=15000.0)

    # 5. Parser error after real HTTP fetch
    cb.record_parser_error(domain, latency_ms=80.0)

    # At this point, circuit is OPEN due to consecutive failures.
    # 6. Skipped requests during OPEN (never sent to network)
    allowed1, _, _ = cb.can_request(domain)
    allowed2, _, _ = cb.can_request(domain)
    assert allowed1 is False
    assert allowed2 is False

    m = cb.get_metrics(domain)

    # Verify that exactly the 6 real HTTP attempts were sampled into latency
    assert m["latency_sample_count"] == 6
    assert m["skipped_requests_open"] == 2
    assert m["last_latency_ms"] == 80.0

    # Latencies sorted: [80.0, 100.0, 150.0, 200.0, 300.0, 15000.0]
    # sample_count = 6
    # p50 idx = int(6 * 0.50) = 3 -> 200.0 ms
    # p95 idx = min(5, int(6 * 0.95)) = min(5, 5) -> 15000.0 ms
    assert m["p50_latency_ms"] == 200.0
    assert m["p95_latency_ms"] == 15000.0

    # HTTP success count remains strictly isolated
    assert m["successful_requests"] == 2


# ---------------------------------------------------------------------------
# Test 8: GET /api/store-health returns valid JSON with summary and stores
# ---------------------------------------------------------------------------
def test_api_store_health_endpoint(client):
    cb = DomainCircuitBreaker()
    cb.record_success("https://vatanbilgisayar.com/item", latency_ms=110.0)

    response = client.get("/api/store-health")
    assert response.status_code == 200
    data = response.json()

    assert "summary" in data
    assert "stores" in data
    summary = data["summary"]
    assert "total_monitored_stores" in summary
    assert "healthy_stores" in summary
    assert "open_stores" in summary
    assert "half_open_stores" in summary
    assert "total_http_requests" in summary
    assert "total_skipped_requests" in summary

    stores = data["stores"]
    assert len(stores) >= 1
    vatan = next((s for s in stores if s["domain"] == "vatanbilgisayar.com"), None)
    assert vatan is not None
    assert vatan["store_name"] == "Vatan Bilgisayar"
    assert vatan["circuit_state"] == "CLOSED"
    assert vatan["successful_requests"] == 1


# ---------------------------------------------------------------------------
# Test 9: GET /api/store-health read is strictly read-only and idempotent
# ---------------------------------------------------------------------------
def test_api_store_health_read_only_idempotent(client):
    cb = DomainCircuitBreaker()
    cb.record_success("itopya.com", latency_ms=75.0)

    res1 = client.get("/api/store-health").json()
    res2 = client.get("/api/store-health").json()

    assert res1 == res2
    m = cb.get_metrics("itopya.com")
    assert m["total_requests"] == 1
    assert m["successful_requests"] == 1


# ---------------------------------------------------------------------------
# Test 10: Unvisited store (0 requests) displays cleanly without errors or false 100% claims
# ---------------------------------------------------------------------------
def test_unvisited_store_clean_display(client):
    cb = DomainCircuitBreaker()
    # Ingest only gaming.gen.tr, leave sinerji.gen.tr unvisited (comes from mock_engine)
    cb.record_success("gaming.gen.tr", latency_ms=140.0)

    res = client.get("/api/store-health")
    assert res.status_code == 200
    stores = res.json()["stores"]

    sinerji = next((s for s in stores if s["domain"] == "sinerji.gen.tr"), None)
    assert sinerji is not None
    assert sinerji["total_requests"] == 0
    assert sinerji["successful_requests"] == 0
    assert sinerji["success_rate_pct"] == 0.0
    assert sinerji["latency_sample_count"] == 0
    assert sinerji["circuit_state"] == "CLOSED"


# ---------------------------------------------------------------------------
# Test 11: circuit_open_reason preserved during HALF_OPEN
# ---------------------------------------------------------------------------
def test_circuit_open_reason_preserved_during_half_open():
    cb = DomainCircuitBreaker()
    curr_time = 1000.0
    cb.set_time_fn(lambda: curr_time)

    # Trip to OPEN with specific reason
    reason_msg = "Cloudflare Turnstile CAPTCHA detected"
    cb.record_failure("vatanbilgisayar.com", reason_msg, cooldown_seconds=180)
    cb.record_failure("vatanbilgisayar.com", reason_msg, cooldown_seconds=180)

    m_open = cb.get_metrics("vatanbilgisayar.com")
    assert m_open["circuit_state"] == DomainCircuitBreaker.STATE_OPEN
    assert reason_msg in m_open["circuit_open_reason"]

    # Advance time beyond cooldown into HALF_OPEN
    curr_time = 1200.0
    allowed, probe_reason, is_probe = cb.can_request("vatanbilgisayar.com")
    assert allowed is True
    assert "HALF_OPEN" in probe_reason
    assert is_probe is True

    m_half = cb.get_metrics("vatanbilgisayar.com")
    assert m_half["circuit_state"] == DomainCircuitBreaker.STATE_HALF_OPEN
    # Invariant: open reason MUST still be preserved for operator visibility during probing
    assert reason_msg in m_half["circuit_open_reason"]


# ---------------------------------------------------------------------------
# Test 12: circuit_open_reason cleared on transition to CLOSED
# ---------------------------------------------------------------------------
def test_circuit_open_reason_cleared_on_closed():
    cb = DomainCircuitBreaker()
    curr_time = 1000.0
    cb.set_time_fn(lambda: curr_time)

    cb.record_failure("itopya.com", "503 Backend Timeout", cooldown_seconds=180)
    cb.record_failure("itopya.com", "503 Backend Timeout", cooldown_seconds=180)
    cb.record_failure("itopya.com", "503 Backend Timeout", cooldown_seconds=180)

    # Advance time to allow probe
    curr_time = 1200.0
    allowed, _, _ = cb.can_request("itopya.com")
    assert allowed is True

    # Probe succeeds!
    cb.record_success("itopya.com", latency_ms=90.0)

    m = cb.get_metrics("itopya.com")
    assert m["circuit_state"] == DomainCircuitBreaker.STATE_CLOSED
    assert m["circuit_open_reason"] is None
    assert m["consecutive_failures"] == 0


# ---------------------------------------------------------------------------
# Test 13: circuit_open_reason updated on failed probe (HALF_OPEN -> OPEN)
# ---------------------------------------------------------------------------
def test_circuit_open_reason_updated_on_probe_failure():
    cb = DomainCircuitBreaker()
    curr_time = 1000.0
    cb.set_time_fn(lambda: curr_time)

    cb.record_failure("vatanbilgisayar.com", "Initial 503 Outage", cooldown_seconds=180)
    cb.record_failure("vatanbilgisayar.com", "Initial 503 Outage", cooldown_seconds=180)
    cb.record_failure("vatanbilgisayar.com", "Initial 503 Outage", cooldown_seconds=180)

    # Advance time into HALF_OPEN
    curr_time = 1200.0
    cb.can_request("vatanbilgisayar.com")

    # Probe fails with a new error
    new_reason = "Connection refused by peer (TCP RST)"
    cb.record_failure("vatanbilgisayar.com", new_reason)

    m = cb.get_metrics("vatanbilgisayar.com")
    assert m["circuit_state"] == DomainCircuitBreaker.STATE_OPEN
    assert new_reason in m["circuit_open_reason"]
    assert m["is_probing"] is False


# ---------------------------------------------------------------------------
# Test 14: Thread-safety and consistent snapshot under concurrent updates
# ---------------------------------------------------------------------------
def test_thread_safety_concurrent_snapshot():
    cb = DomainCircuitBreaker()
    domains = ["vatan.com", "itopya.com", "sinerji.gen.tr", "gaming.gen.tr", "tebilon.com"]
    stop_event = threading.Event()
    errors = []

    def writer_worker(idx: int):
        d = domains[idx % len(domains)]
        for i in range(50):
            try:
                if i % 4 == 0:
                    cb.record_failure(d, f"Error {i}")
                else:
                    cb.record_success(d, latency_ms=float(50 + (i * 2)))
                cb.can_request(d)
            except Exception as e:
                errors.append(e)

    def reader_worker():
        while not stop_event.is_set():
            try:
                snapshot = cb.get_all_metrics(known_domains=domains)
                assert "summary" in snapshot
                assert len(snapshot["stores"]) > 0
            except Exception as e:
                errors.append(e)
            time.sleep(0.001)

    threads = []
    # 8 writer threads
    for idx in range(8):
        t = threading.Thread(target=writer_worker, args=(idx,))
        threads.append(t)
    # 2 reader threads
    reader1 = threading.Thread(target=reader_worker)
    reader2 = threading.Thread(target=reader_worker)
    threads.extend([reader1, reader2])

    for t in threads:
        t.start()

    # Wait for writer threads
    for t in threads[:8]:
        t.join()

    stop_event.set()
    reader1.join()
    reader2.join()

    assert len(errors) == 0, f"Thread-safety violations detected: {errors}"


# ---------------------------------------------------------------------------
# Test 15: HTTP success rate reflects HTTP responses, not parser outcomes
# ---------------------------------------------------------------------------
def test_http_success_rate_reflects_http_responses():
    cb = DomainCircuitBreaker()
    domain = "incehesap.com"

    # 10 successful HTTP fetches
    for _ in range(10):
        cb.record_success(domain, latency_ms=115.0)

    # 3 parser extraction errors
    for _ in range(3):
        cb.record_parser_error(domain)

    m = cb.get_metrics(domain)
    assert m["total_requests"] == 10
    assert m["successful_requests"] == 10
    assert m["parser_error_count"] == 3
    # HTTP success rate must remain 100% because all 10 HTTP requests received valid 200 OK
    assert m["success_rate_pct"] == 100.0


# ---------------------------------------------------------------------------
# Test 16: http_5xx_count accurately tracks 500, 502, 503, 504
# ---------------------------------------------------------------------------
def test_http_5xx_counters():
    cb = DomainCircuitBreaker()
    domain = "vatanbilgisayar.com"

    cb.record_failure(domain, "500 Internal Server Error")
    cb.record_failure(domain, "502 Bad Gateway")
    cb.record_failure(domain, "503 Service Unavailable")
    cb.record_failure(domain, "504 Gateway Timeout")

    m = cb.get_metrics(domain)
    assert m["http_5xx_count"] == 4
    assert m["http_503_count"] == 1
    assert m["failed_requests"] == 4


# ---------------------------------------------------------------------------
# Test 17: Dashboard index route `/` renders HTML with store_health context without error
# ---------------------------------------------------------------------------
def test_dashboard_index_renders_store_health_context(client):
    cb = DomainCircuitBreaker()
    cb.record_success("vatanbilgisayar.com", latency_ms=120.0)

    response = client.get("/")
    assert response.status_code == 200
    html = response.text

    # Verify Store Health HTML section and IDs
    assert "Magaza Saglik & Devre Kesici Kalkani" in html
    assert 'id="shSummaryBadge"' in html
    assert 'id="storeHealthGrid"' in html
    assert 'id="shTotalHttpReqs"' in html
    assert 'id="shTotalSkippedReqs"' in html
    assert "updateStoreHealth" in html
