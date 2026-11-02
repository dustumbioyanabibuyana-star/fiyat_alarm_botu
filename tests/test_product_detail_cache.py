import asyncio
import time
from unittest.mock import MagicMock, AsyncMock, patch
import pytest

from scrapers.base import ProductDetailCache, ProductCacheEntry, ParsedProduct, DomainCircuitBreaker
from main import PriceTrackerEngine


class FakeTimeClock:
    def __init__(self, start_time: float = 1000.0):
        self.current = start_time

    def time(self) -> float:
        return self.current

    def advance(self, seconds: float):
        self.current += seconds


def test_01_successful_detail_query_creates_cache_entry():
    clock = FakeTimeClock(1000.0)
    cache = ProductDetailCache(default_ttl_seconds=90.0, max_size=100, time_fn=clock.time)

    prod = ParsedProduct(
        url="https://www.hepsiburada.com/asus-rog-strix-p-12345",
        title="ASUS ROG Strix",
        normal_price=15000.0,
        campaign_price=14500.0,
        is_in_stock=True,
    )

    success = cache.put(prod.url, prod, store="hepsiburada")
    assert success is True
    assert len(cache) == 1

    entry = cache.get(prod.url)
    assert entry is not None
    assert entry.url == prod.url
    assert entry.store == "hepsiburada"
    assert entry.effective_price == 14500.0
    assert entry.is_in_stock is True
    assert entry.cached_at == 1000.0
    assert entry.parsed_product.title == "ASUS ROG Strix"

    metrics = cache.get_metrics()
    assert metrics["cache_hits"] == 1
    assert metrics["cache_misses"] == 0
    assert metrics["cache_size"] == 1


def test_02_valid_ttl_prevents_redundant_http_in_direct_product_scrape():
    async def _test():
        clock = FakeTimeClock(1000.0)
        engine = PriceTrackerEngine(db=None)
        engine.detail_cache.set_time_fn(clock.time)

        url = "https://www.vatanbilgisayar.com/rtx-4070-super.html"
        prod = ParsedProduct(
            url=url,
            title="RTX 4070 Super",
            normal_price=25000.0,
            is_in_stock=True,
        )
        # Populate cache
        engine.detail_cache.put(url, prod, store="vatan")

        mock_scraper = MagicMock()
        mock_scraper.fetch_html_async = AsyncMock()
        mock_scraper.parse_product_page = MagicMock()

        engine.get_scraper_for_url = MagicMock(return_value=mock_scraper)
        engine._process_product = MagicMock()
        engine.ui = MagicMock()

        # Direct product scrape call
        await engine._scrape_product_async({"url": url, "category": "GPU"})

        # Assert HTTP was NEVER fetched due to cache hit
        mock_scraper.fetch_html_async.assert_not_called()
        mock_scraper.parse_product_page.assert_not_called()
        engine._process_product.assert_called_once()

        metrics = engine.get_cache_metrics()
        assert metrics["cache_hits"] == 1
        assert metrics["skipped_redundant_fetches"] == 1

    asyncio.run(_test())


def test_03_expired_ttl_triggers_fresh_http_request():
    async def _test():
        clock = FakeTimeClock(1000.0)
        engine = PriceTrackerEngine(db=None)
        engine.detail_cache.set_time_fn(clock.time)

        url = "https://www.itopya.com/amd-ryzen-7800x3d/"
        old_prod = ParsedProduct(url=url, title="Ryzen 7800X3D", normal_price=12000.0)
        engine.detail_cache.put(url, old_prod, store="itopya", ttl_seconds=90.0)

        # Advance clock past TTL (90s)
        clock.advance(95.0)

        mock_scraper = MagicMock()
        fresh_html = "<html>fresh</html>"
        mock_scraper.fetch_html_async = AsyncMock(return_value=fresh_html)
        fresh_prod = ParsedProduct(url=url, title="Ryzen 7800X3D", normal_price=11800.0)
        mock_scraper.parse_product_page = MagicMock(return_value=fresh_prod)

        engine.get_scraper_for_url = MagicMock(return_value=mock_scraper)
        engine._process_product = MagicMock()
        engine.ui = MagicMock()

        await engine._scrape_product_async({"url": url, "category": "CPU"})

        # HTTP should have been executed because cache was expired
        mock_scraper.fetch_html_async.assert_called_once()
        mock_scraper.parse_product_page.assert_called_once()

        metrics = engine.get_cache_metrics()
        assert metrics["cache_expired"] >= 1

        # Verify cache is now refreshed with new price
        cached = engine.detail_cache.peek(url)
        assert cached is not None
        assert cached.effective_price == 11800.0
        assert cached.cached_at == 1095.0

    asyncio.run(_test())


def test_04_anti_phantom_always_bypasses_cache():
    clock = FakeTimeClock(1000.0)
    engine = PriceTrackerEngine(db=None)
    engine.detail_cache.set_time_fn(clock.time)
    engine.is_baseline_run = False
    engine.circuit_breaker.reset_all()

    url = "https://www.hepsiburada.com/ram-32gb-p-999"
    # Seed cache with older verified 2000 TL
    cached_prod = ParsedProduct(url=url, title="RAM 32GB", normal_price=2000.0)
    engine.detail_cache.put(url, cached_prod, store="hepsiburada")

    # DB record says old price was 2000 TL
    engine.db.get_product_by_url = MagicMock(return_value={"url": url, "current_price": 2000.0, "lowest_price": 2000.0, "is_in_stock": 1})
    engine.db.upsert_product = MagicMock(return_value=({
        "id": 1,
        "url": url,
        "title": "RAM 32GB",
        "current_price": 1500.0,
        "lowest_price": 1500.0,
        "is_in_stock": 1,
    }, False, True))
    engine.notifier.notify_price_drop = MagicMock()

    # Category card says price dropped to 1500 TL (candidate drop)
    card_prod = ParsedProduct(url=url, title="RAM 32GB", normal_price=1500.0)

    mock_scraper = MagicMock()
    mock_scraper.fetch_html = MagicMock(return_value="<html>live detail</html>")
    live_verified_prod = ParsedProduct(url=url, title="RAM 32GB", normal_price=1500.0, is_in_stock=True)
    mock_scraper.parse_product_page = MagicMock(return_value=live_verified_prod)
    engine.get_scraper_for_url = MagicMock(return_value=mock_scraper)

    stats = {"price_drops": 0, "new_products": 0, "restocks": 0, "scanned_products": 0}

    # Execute _process_product from category listing (is_detail_page=False)
    engine._process_product(card_prod, category="RAM", stats=stats, is_detail_page=False)

    # 1. Anti-Phantom Gate MUST have bypassed cache
    metrics = engine.get_cache_metrics()
    assert metrics["anti_phantom_cache_bypasses"] == 1
    assert metrics["cache_bypasses"] == 1

    # 2. Live HTTP fetch must have occurred!
    mock_scraper.fetch_html.assert_called_once_with(url)

    # 3. Cache must now be updated with the live verified product
    cached_new = engine.detail_cache.peek(url)
    assert cached_new is not None
    assert cached_new.effective_price == 1500.0


def test_05_vip_fastlane_does_not_blindly_skip_due_to_normal_90s_ttl():
    async def _test():
        clock = FakeTimeClock(1000.0)
        engine = PriceTrackerEngine(db=None)
        engine.detail_cache.set_time_fn(clock.time)

        url = "https://www.gaming.gen.tr/hazir-sistem-vip/"
        # Seed cache 30s ago (valid under 90s TTL)
        old_prod = ParsedProduct(url=url, title="VIP Gaming System", normal_price=30000.0)
        engine.detail_cache.put(url, old_prod, store="gaming.gen.tr")
        clock.advance(30.0)  # cached_at is 1000.0, now is 1030.0 (30s old, > 10s)

        engine.get_vip_targets = MagicMock(return_value=[{"url": url, "category": "VIP"}])

        mock_scraper = MagicMock()
        mock_scraper.fetch_html_async = AsyncMock(return_value="<html>vip</html>")
        live_prod = ParsedProduct(url=url, title="VIP Gaming System", normal_price=29500.0)
        mock_scraper.parse_product_page = MagicMock(return_value=live_prod)
        engine.get_scraper_for_url = MagicMock(return_value=mock_scraper)
        engine._process_product = MagicMock()

        res = await engine.run_vip_fastlane_async()

        # VIP Fastlane MUST NOT blindly skip due to normal 90s TTL!
        metrics = engine.get_cache_metrics()
        assert metrics["vip_cache_bypasses"] == 1
        assert metrics["cache_bypasses"] == 1
        mock_scraper.fetch_html_async.assert_called_once()
        assert res["successful"] == 1

    asyncio.run(_test())


def test_06_vip_fastlane_ultra_fresh_reuse():
    async def _test():
        clock = FakeTimeClock(1000.0)
        engine = PriceTrackerEngine(db=None)
        engine.detail_cache.set_time_fn(clock.time)

        url = "https://www.gaming.gen.tr/hazir-sistem-fresh/"
        fresh_prod = ParsedProduct(url=url, title="Fresh VIP System", normal_price=30000.0)
        engine.detail_cache.put(url, fresh_prod, store="gaming.gen.tr")
        clock.advance(4.0)  # 4 seconds old (< 10s ultra-fresh)

        engine.get_vip_targets = MagicMock(return_value=[{"url": url, "category": "VIP"}])

        mock_scraper = MagicMock()
        mock_scraper.fetch_html_async = AsyncMock()
        engine.get_scraper_for_url = MagicMock(return_value=mock_scraper)
        engine._process_product = MagicMock()

        res = await engine.run_vip_fastlane_async()

        # Ultra-fresh (< 10s) reuses cache and avoids redundant HTTP
        mock_scraper.fetch_html_async.assert_not_called()
        assert res["successful"] == 1

        metrics = engine.get_cache_metrics()
        assert metrics["cache_hits"] == 1
        assert metrics["skipped_redundant_fetches"] == 1
        assert metrics["vip_cache_bypasses"] == 0

    asyncio.run(_test())


def test_07_http_429_and_5xx_never_written_to_cache():
    async def _test():
        engine = PriceTrackerEngine(db=None)
        url = "https://www.incehesap.com/error-product-1/"

        mock_scraper = MagicMock()
        mock_scraper.fetch_html_async = AsyncMock(return_value=None)
        engine.get_scraper_for_url = MagicMock(return_value=mock_scraper)
        engine.ui = MagicMock()

        await engine._scrape_product_async({"url": url, "category": "GPU"})

        assert engine.detail_cache.peek(url) is None
        assert len(engine.detail_cache) == 0

    asyncio.run(_test())


def test_08_parser_errors_never_written_to_cache():
    async def _test():
        engine = PriceTrackerEngine(db=None)
        url = "https://www.incehesap.com/broken-parse-product-2/"

        mock_scraper = MagicMock()
        mock_scraper.fetch_html_async = AsyncMock(return_value="<html>malformed body</html>")
        mock_scraper.parse_product_page = MagicMock(return_value=None)  # Parser fails
        engine.get_scraper_for_url = MagicMock(return_value=mock_scraper)
        engine.ui = MagicMock()

        await engine._scrape_product_async({"url": url, "category": "GPU"})

        assert engine.detail_cache.peek(url) is None
        assert len(engine.detail_cache) == 0

    asyncio.run(_test())


def test_09_different_stores_with_similar_paths_never_collide():
    cache = ProductDetailCache(default_ttl_seconds=90.0)

    url_hb = "https://www.hepsiburada.com/product-identical-slug"
    url_it = "https://www.itopya.com/product-identical-slug"

    prod_hb = ParsedProduct(url=url_hb, title="HB Item", normal_price=100.0)
    prod_it = ParsedProduct(url=url_it, title="Itopya Item", normal_price=200.0)

    cache.put(url_hb, prod_hb, store="hepsiburada")
    cache.put(url_it, prod_it, store="itopya")

    assert len(cache) == 2

    entry_hb = cache.get(url_hb)
    entry_it = cache.get(url_it)

    assert entry_hb is not None
    assert entry_hb.effective_price == 100.0
    assert entry_hb.store == "hepsiburada"

    assert entry_it is not None
    assert entry_it.effective_price == 200.0
    assert entry_it.store == "itopya"


def test_10_url_normalization_strips_tracking_params_cleanly():
    cache = ProductDetailCache(default_ttl_seconds=90.0)

    url_raw = "https://www.amazon.com.tr/dp/B0XYZ123?utm_source=facebook&utm_medium=cpc&ref=adgroup_1&tag=afftag-21"
    url_clean = "https://amazon.com.tr/dp/b0xyz123?ref=search"

    key1 = cache.normalize_url(url_raw)
    key2 = cache.normalize_url(url_clean)

    assert key1 == key2
    assert key1 == "amazon.com.tr:/dp/b0xyz123"

    prod = ParsedProduct(url=url_raw, title="Amazon Gadget", normal_price=999.0)
    cache.put(url_raw, prod, store="amazon")

    # Retrieving with url_clean should HIT the cache entry!
    entry = cache.get(url_clean)
    assert entry is not None
    assert entry.parsed_product.title == "Amazon Gadget"


def test_11_cache_eviction_prevents_unbounded_memory_growth():
    clock = FakeTimeClock(1000.0)
    # Set capacity = 3
    cache = ProductDetailCache(default_ttl_seconds=50.0, max_size=3, time_fn=clock.time)

    # Insert 3 products
    for i in range(1, 4):
        p = ParsedProduct(url=f"https://example.com/p{i}", title=f"P{i}", normal_price=100.0 * i)
        cache.put(p.url, p)

    assert len(cache) == 3
    metrics = cache.get_metrics()
    assert metrics["cache_evictions"] == 0

    # Advance clock so p1 and p2 expire
    clock.advance(60.0)

    # Insert p4
    p4 = ParsedProduct(url="https://example.com/p4", title="P4", normal_price=400.0)
    cache.put(p4.url, p4)

    # Eviction should have run
    assert len(cache) <= 3
    metrics = cache.get_metrics()
    assert metrics["cache_evictions"] >= 1


def test_12_cache_hit_does_not_create_duplicate_entries_in_price_history():
    engine = PriceTrackerEngine(db=None)

    url = "https://www.vatanbilgisayar.com/unchanged-product.html"
    prod = ParsedProduct(url=url, title="Unchanged Prod", normal_price=5000.0, is_in_stock=True)
    engine.detail_cache.put(url, prod, store="vatan")

    # Mock DB returning old price identical to effective price
    engine.db.get_product_by_url = MagicMock(return_value={
        "url": url,
        "current_price": 5000.0,
        "lowest_price": 5000.0,
        "is_in_stock": 1,
        "category": "Hardware"
    })
    engine.db.upsert_product = MagicMock()
    engine._unchanged_urls = []

    stats = {"price_drops": 0, "new_products": 0, "restocks": 0, "scanned_products": 0}

    # Process cached product
    engine._process_product(prod, category="Hardware", stats=stats, is_detail_page=True)

    # Database upsert (and price_history write) MUST NOT be called!
    engine.db.upsert_product.assert_not_called()
    assert url in engine._unchanged_urls
    assert stats["scanned_products"] == 1


def test_13_clean_interoperability_with_url_flight_guard():
    engine = PriceTrackerEngine(db=None)
    url = "https://www.itopya.com/shared-url-flight-test/"

    # 1. Background task acquires flight guard
    with engine.url_flight_guard(url) as acquired1:
        assert acquired1 is True

        # 2. Concurrent task tries to acquire flight guard for identical normalized URL
        with engine.url_flight_guard(url) as acquired2:
            assert acquired2 is False

        # Put into cache while in flight
        prod = ParsedProduct(url=url, title="Flight Guard Item", normal_price=1000.0)
        engine.detail_cache.put(url, prod)

    # 3. Once released, third task checks cache
    entry = engine.detail_cache.get(url)
    assert entry is not None
    assert entry.parsed_product.title == "Flight Guard Item"


def test_14_cache_status_api_endpoints():
    engine = PriceTrackerEngine(db=None)
    engine.db = MagicMock()
    engine.db.get_all_products = MagicMock(return_value=[])
    engine.db.get_top_discounts = MagicMock(return_value=[])

    # Put an item into cache
    prod = ParsedProduct(url="https://example.com/item-1", title="Item 1", normal_price=100.0)
    engine.detail_cache.put(prod.url, prod)

    from web_dashboard import create_app
    from fastapi.testclient import TestClient

    app = create_app(db=engine.db, engine=engine)
    client = TestClient(app)

    # Test /api/cache-status
    res = client.get("/api/cache-status")
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "ok"
    assert data["product_cache"]["cache_size"] == 1
    assert data["product_cache"]["default_ttl_seconds"] == 90.0

    # Test /api/stats includes product_cache
    res_stats = client.get("/api/stats")
    assert res_stats.status_code == 200
    stats_data = res_stats.json()
    assert "product_cache" in stats_data
    assert stats_data["product_cache"]["cache_size"] == 1

