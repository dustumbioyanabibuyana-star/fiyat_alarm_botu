import asyncio
import time
import pytest
from unittest.mock import AsyncMock, MagicMock, patch

from database import Database
from main import PriceTrackerEngine
from scrapers.base import DomainCircuitBreaker, ParsedProduct


class ControlledClock:
    """Mock clock for deterministic time travel in tests."""
    def __init__(self, start_time: float = 1700000000.0):
        self._current_time = start_time

    def now(self) -> float:
        return self._current_time

    def advance(self, seconds: float) -> None:
        self._current_time += seconds


@pytest.fixture(autouse=True)
def clean_cb():
    breaker = DomainCircuitBreaker()
    breaker.reset_all()
    breaker.set_time_fn(time.time)
    yield breaker
    breaker.reset_all()
    breaker.set_time_fn(time.time)


@pytest.fixture
def mock_engine(tmp_path):
    db_file = tmp_path / "test_tracker.db"
    db = Database(str(db_file))
    db.init_db()

    with patch("main.Database", return_value=db), \
         patch("main.TelegramNotifier"), \
         patch("main.DiscordNotifier"):
        engine = PriceTrackerEngine()
        engine.db = db
        engine.is_baseline_run = False
        yield engine


def test_1_cb_open_store_skips_category_http_requests(mock_engine, clean_cb):
    """Scenario 1: Category scraping skips outbound HTTP request when store circuit is OPEN."""
    breaker = clean_cb
    engine = mock_engine
    domain = "itopya.com"
    cat_url = "https://www.itopya.com/ekran-kartlari"

    # Trip breaker for itopya.com
    for _ in range(3):
        breaker.record_failure(domain, "ConnectionResetError")

    assert breaker.can_request(cat_url)[0] is False

    mock_scraper = MagicMock()
    mock_scraper.fetch_html_async = AsyncMock()
    mock_scraper.parse_category_page = MagicMock(return_value=[])

    with patch.object(engine, "get_scraper_for_url", return_value=mock_scraper):
        engine.categories = [{"url": cat_url, "category": "GPU"}]
        engine.products = []

        stats = asyncio.run(engine.run_cycle_async())

    # Outbound HTTP request must NEVER be made
    mock_scraper.fetch_html_async.assert_not_called()
    mock_scraper.parse_category_page.assert_not_called()


def test_2_cb_open_store_skips_product_http_requests(mock_engine, clean_cb):
    """Scenario 2: Product page scraping skips outbound HTTP request when store circuit is OPEN."""
    breaker = clean_cb
    engine = mock_engine
    domain = "gaming.gen.tr"
    prod_url = "https://www.gaming.gen.tr/urun/rtx-5080-gaming-pc"

    # Trip breaker for gaming.gen.tr
    for _ in range(3):
        breaker.record_failure(domain, "HTTP 503 Service Unavailable")

    mock_scraper = MagicMock()
    mock_scraper.fetch_html_async = AsyncMock()

    with patch.object(engine, "get_scraper_for_url", return_value=mock_scraper):
        engine.categories = []
        engine.products = [{"url": prod_url, "category": "Gaming PC"}]

        stats = asyncio.run(engine.run_cycle_async())

    mock_scraper.fetch_html_async.assert_not_called()


def test_3_cb_store_isolation_healthy_store_scrapes_while_unhealthy_open(mock_engine, clean_cb):
    """Scenario 3: Store A OPEN does not block Store B CLOSED from scraping successfully."""
    breaker = clean_cb
    engine = mock_engine

    down_url = "https://www.laptop.com.tr/kategori/laptop"
    healthy_url = "https://www.vatanbilgisayar.com/ekran-karti"

    # Trip laptop.com.tr
    for _ in range(3):
        breaker.record_failure("laptop.com.tr", "Timeout")

    mock_down_scraper = MagicMock()
    mock_down_scraper.fetch_html_async = AsyncMock()

    mock_healthy_scraper = MagicMock()
    mock_healthy_scraper.fetch_html_async = AsyncMock(return_value="<html>healthy</html>")
    mock_healthy_scraper.parse_category_page = MagicMock(return_value=[
        ParsedProduct(url="https://www.vatanbilgisayar.com/gpu1.html", title="RTX 5070", normal_price=25000.0)
    ])

    def route_scraper(url):
        if "laptop.com.tr" in url:
            return mock_down_scraper
        return mock_healthy_scraper

    with patch.object(engine, "get_scraper_for_url", side_effect=route_scraper):
        engine.categories = [
            {"url": down_url, "category": "Laptop"},
            {"url": healthy_url, "category": "GPU"},
        ]
        engine.products = []

        stats = asyncio.run(engine.run_cycle_async())

    # Down store was skipped
    mock_down_scraper.fetch_html_async.assert_not_called()
    # Healthy store was fetched and parsed
    mock_healthy_scraper.fetch_html_async.assert_called_once()
    assert stats["scanned_categories"] == 1


def test_4_cb_anti_phantom_gate_skips_http_and_preserves_db_when_store_open(mock_engine, clean_cb):
    """Scenario 4: Anti-Phantom verification skips HTTP call when store is OPEN, cancels alert, preserves DB."""
    breaker = clean_cb
    engine = mock_engine
    url = "https://www.incehesap.com/quantum-max-oem-paket-fiyati-83739/"

    # Initial verified product in DB: 15,000 TL
    mock_engine.db.upsert_product(
        url=url,
        title="Quantum Max",
        store="İncehesap",
        normal_price=15000.0,
        is_in_stock=True,
        category="Hazır Sistem",
    )

    # Now trip incehesap.com breaker
    for _ in range(3):
        breaker.record_failure("incehesap.com", "Timeout")

    # Category card falsely reports a price drop to 12,000 TL
    candidate_card = ParsedProduct(
        url=url,
        title="Quantum Max",
        normal_price=12000.0,
        is_in_stock=True,
    )

    mock_scraper = MagicMock()
    mock_scraper.fetch_html = MagicMock()

    with patch.object(engine, "get_scraper_for_url", return_value=mock_scraper):
        stats = {"scanned_products": 0, "price_drops": 0, "new_products": 0, "errors": 0}
        engine._process_product(candidate_card, category="Hazır Sistem", stats=stats, is_detail_page=False)

    # 1. Verification HTTP fetch must NEVER be attempted because circuit is OPEN
    mock_scraper.fetch_html.assert_not_called()

    # 2. Alert must be cancelled (0 price drops reported)
    assert stats["price_drops"] == 0

    # 3. Database price & stock must be completely preserved at 15,000 TL
    product_in_db = engine.db.get_product_by_url(url)
    assert product_in_db["current_price"] == 15000.0
    assert product_in_db["is_in_stock"] == 1


def test_5_cb_vip_fastlane_skips_open_and_scrapes_healthy(mock_engine, clean_cb):
    """Scenario 5: VIP fastlane skips targets on OPEN stores while concurrently scraping healthy targets."""
    breaker = clean_cb
    engine = mock_engine

    down_vip = "https://www.tebilon.com/amd-ryzen-7-7800x3d-islemci/"
    healthy_vip = "https://www.sinerji.gen.tr/amd-ryzen-7-9800x3d-islemci/"

    # Trip tebilon.com
    for _ in range(3):
        breaker.record_failure("tebilon.com", "503")

    mock_down_scraper = MagicMock()
    mock_down_scraper.fetch_html_async = AsyncMock()

    mock_healthy_scraper = MagicMock()
    mock_healthy_scraper.fetch_html_async = AsyncMock(return_value="<html>vip html</html>")
    mock_healthy_scraper.parse_product_page = MagicMock(return_value=ParsedProduct(
        url=healthy_vip,
        title="AMD Ryzen 7 9800X3D",
        normal_price=19999.0,
        is_in_stock=True
    ))

    def route_scraper(u):
        if "tebilon.com" in u:
            return mock_down_scraper
        return mock_healthy_scraper

    with patch.object(engine, "get_scraper_for_url", side_effect=route_scraper), \
         patch.object(engine, "get_vip_targets", return_value=[
             {"url": down_vip, "category": "İşlemci", "title": "7800X3D"},
             {"url": healthy_vip, "category": "İşlemci", "title": "9800X3D"},
         ]):
        res = asyncio.run(engine.run_vip_fastlane_async())

    mock_down_scraper.fetch_html_async.assert_not_called()
    mock_healthy_scraper.fetch_html_async.assert_called_once()
    assert res["scanned"] == 1


def test_6_cb_domain_canonicalization_unifies_all_url_variants(clean_cb):
    """Scenario 6: www prefix, http/https, query params, and raw domain all map to identical circuit."""
    breaker = clean_cb

    v1 = "https://www.itopya.com/kategori/ekran-karti"
    v2 = "http://itopya.com/urun/12345?ref=tracker"
    v3 = "www.itopya.com"
    v4 = "itopya.com"

    # All canonical domains must match
    assert breaker.canonical_domain(v1) == "itopya.com"
    assert breaker.canonical_domain(v2) == "itopya.com"
    assert breaker.canonical_domain(v3) == "itopya.com"
    assert breaker.canonical_domain(v4) == "itopya.com"

    # Tripping via v1 must close access across ALL variants
    for _ in range(3):
        breaker.record_failure(v1, "Timeout")

    assert breaker.can_request(v1)[0] is False
    assert breaker.can_request(v2)[0] is False
    assert breaker.can_request(v3)[0] is False
    assert breaker.can_request(v4)[0] is False


def test_7_cb_http_error_classification_in_engine(mock_engine, clean_cb):
    """Scenario 7: _record_circuit_breaker_error correctly classifies status codes & Retry-After."""
    breaker = clean_cb
    engine = mock_engine
    domain = "trendyol.com"

    # A) HTTP 429 with Retry-After: 75
    class MockResponse429:
        status_code = 429
        headers = {"Retry-After": "75"}

    class MockExc429(Exception):
        response = MockResponse429()

    tripped = engine._record_circuit_breaker_error(domain, MockExc429("Rate limit hit"))
    assert tripped is True
    metrics = breaker.get_metrics(domain)
    assert metrics["circuit_state"] == "OPEN"
    assert metrics["cooldown_remaining_sec"] == 75
    assert metrics["http_429_count"] == 1

    # B) Reset and test 404 does NOT trip
    breaker.reset_all()
    class MockResponse404:
        status_code = 404
        headers = {}

    class MockExc404(Exception):
        response = MockResponse404()

    for _ in range(5):
        tripped404 = engine._record_circuit_breaker_error(domain, MockExc404("Not Found"))
        assert tripped404 is False

    assert breaker.can_request(domain)[0] is True
    assert breaker.get_metrics(domain)["http_404_count"] == 5

    # C) Parser error does NOT trip
    tripped_parse = engine._record_circuit_breaker_error(domain, Exception("Missing price selector"), is_parser_error=True)
    assert tripped_parse is False
    assert breaker.can_request(domain)[0] is True
    assert breaker.get_metrics(domain)["parser_error_count"] == 1


def test_8_cb_half_open_probe_safe_release_on_unexpected_exception(mock_engine, clean_cb):
    """Scenario 8: If a probe task encounters an unhandled exception or cancellation, lock is safely released."""
    breaker = clean_cb
    clock = ControlledClock(50000.0)
    breaker.set_time_fn(clock.now)
    engine = mock_engine
    url = "https://www.mediamarkt.com.tr/urun/123"

    # Trip breaker
    for _ in range(3):
        breaker.record_failure(url, "Timeout")

    # Fast forward past 180s into HALF_OPEN
    clock.advance(181)

    mock_scraper = MagicMock()
    # Simulate an unexpected critical crash during network execution
    mock_scraper.fetch_html_async = AsyncMock(side_effect=RuntimeError("Critical network loop abort!"))

    with patch.object(engine, "get_scraper_for_url", return_value=mock_scraper):
        engine.categories = []
        engine.products = [{"url": url, "category": "TV"}]

        # Run cycle; exception is caught by engine's error handler
        asyncio.run(engine.run_cycle_async())

    # The probe lock MUST NOT be hanging!
    metrics = breaker.get_metrics(url)
    assert metrics["is_probing"] is False
    # Next backoff level (360s) must be in effect
    assert metrics["circuit_state"] == "OPEN"
    assert metrics["cooldown_remaining_sec"] == 360

    # Next attempt must be rejected cleanly with OPEN without deadlocking
    allowed, reason, is_probe = breaker.can_request(url)
    assert allowed is False
    assert "OPEN (360s)" in reason
    assert is_probe is False


def test_9_cb_cooldown_and_alert_deduplication_preserved(mock_engine, clean_cb):
    """Scenario 9: Six-hour alert cooldown & deduplication remains 100% functional with circuit breaker active."""
    breaker = clean_cb
    engine = mock_engine
    url = "https://www.vatanbilgisayar.com/asus-rtx-5090.html"

    # Baseline seed at 90,000 TL
    mock_engine.db.upsert_product(
        url=url,
        title="ASUS RTX 5090",
        store="Vatan Bilgisayar",
        normal_price=90000.0,
        is_in_stock=True,
        category="Ekran Kartı",
    )

    # Drop to 80,000 TL (valid 10,000 TL drop)
    drop_prod = ParsedProduct(
        url=url,
        title="ASUS RTX 5090",
        normal_price=80000.0,
        is_in_stock=True,
    )

    stats1 = {"scanned_products": 0, "price_drops": 0, "new_products": 0, "errors": 0}
    engine._process_product(drop_prod, category="Ekran Kartı", stats=stats1, is_detail_page=True)

    # First alert should trigger
    assert stats1["price_drops"] == 1
    engine.notifier.send_price_drop.assert_called_once()

    # Second encounter within same cycle or cooldown
    engine.notifier.send_price_drop.reset_mock()
    stats2 = {"scanned_products": 0, "price_drops": 0, "new_products": 0, "errors": 0}
    engine._process_product(drop_prod, category="Ekran Kartı", stats=stats2, is_detail_page=True)

    # Cooldown blocks repeat alert!
    assert stats2["price_drops"] == 0
    engine.notifier.send_price_drop.assert_not_called()


def test_10_cb_sync_run_cycle_respects_circuit_breaker(mock_engine, clean_cb):
    """Scenario 10: Synchronous run_cycle fallback also obeys circuit breaker and skips OPEN stores."""
    breaker = clean_cb
    engine = mock_engine
    cat_url = "https://www.teknosa.com/bilgisayar-c-102"

    for _ in range(3):
        breaker.record_failure("teknosa.com", "ConnectionResetError")

    mock_scraper = MagicMock()
    mock_scraper.fetch_html = MagicMock()

    with patch.object(engine, "get_scraper_for_url", return_value=mock_scraper):
        engine.categories = [{"url": cat_url, "category": "PC"}]
        engine.products = []

        stats = engine.run_cycle()

    mock_scraper.fetch_html.assert_not_called()
    assert stats["scanned_categories"] == 0
