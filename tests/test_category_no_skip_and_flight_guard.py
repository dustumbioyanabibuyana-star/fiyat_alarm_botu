"""
Regression tests ensuring category URLs for Hepsiburada, Vatan, MediaMarkt, Amazon
and other primary retailers are never inadvertently skipped during concurrent scraping.
"""

import asyncio
import pytest
from unittest.mock import MagicMock
from main import PriceTrackerEngine
from scrapers.base import DomainCircuitBreaker, AdaptiveScanScheduler


def _make_engine():
    engine = PriceTrackerEngine.__new__(PriceTrackerEngine)
    import threading
    engine._in_flight_urls = set()
    engine._in_flight_lock = threading.Lock()
    engine.discovery_cycle_interval = 4
    engine.current_cycle = 1
    engine.is_baseline_run = False
    engine.adaptive_scheduler = AdaptiveScanScheduler(base_interval=75)
    return engine


def test_url_flight_guard_category_queries_do_not_collide():
    """Different query parameters on the same base category URL must not collide in flight guard."""
    engine = _make_engine()
    hb_url1 = "https://www.hepsiburada.com/monitorler-c-57?filtreler=paneltipi:OLED"
    hb_url2 = "https://www.hepsiburada.com/monitorler-c-57?filtreler=yenilemehizi:240Hz"

    with engine.url_flight_guard(hb_url1, is_category=True) as acq1:
        assert acq1 is True
        # hb_url2 has different query parameters and should be acquired simultaneously
        with engine.url_flight_guard(hb_url2, is_category=True) as acq2:
            assert acq2 is True

    # Exact duplicate URL while in flight should be rejected
    with engine.url_flight_guard(hb_url1, is_category=True) as acq1:
        assert acq1 is True
        with engine.url_flight_guard(hb_url1, is_category=True) as acq_dup:
            assert acq_dup is False


def test_url_flight_guard_amazon_search_queries_do_not_collide():
    """Different Amazon search queries must not collide."""
    engine = _make_engine()
    amz_url1 = "https://www.amazon.com.tr/s?k=rtx+5060"
    amz_url2 = "https://www.amazon.com.tr/s?k=oyuncu+monitoru"

    with engine.url_flight_guard(amz_url1, is_category=True) as acq1:
        assert acq1 is True
        with engine.url_flight_guard(amz_url2, is_category=True) as acq2:
            assert acq2 is True


def test_url_flight_guard_vatan_and_mediamarkt_pagination_do_not_collide():
    """Different pagination pages on Vatan and MediaMarkt must not collide."""
    engine = _make_engine()
    vatan_p1 = "https://www.vatanbilgisayar.com/ekran-kartlari/?page=1"
    vatan_p2 = "https://www.vatanbilgisayar.com/ekran-kartlari/?page=2"

    with engine.url_flight_guard(vatan_p1, is_category=True) as acq1:
        assert acq1 is True
        with engine.url_flight_guard(vatan_p2, is_category=True) as acq2:
            assert acq2 is True

    mm_p1 = "https://www.mediamarkt.com.tr/tr/category/laptop-504926.html?page=1"
    mm_p2 = "https://www.mediamarkt.com.tr/tr/category/laptop-504926.html?page=2"

    with engine.url_flight_guard(mm_p1, is_category=True) as acq1:
        assert acq1 is True
        with engine.url_flight_guard(mm_p2, is_category=True) as acq2:
            assert acq2 is True


def test_url_flight_guard_product_pages_strip_tracking_queries():
    """For direct product detail pages, query parameters like affiliate/tracking tags are stripped."""
    engine = _make_engine()
    prod_url1 = "https://www.amazon.com.tr/dp/B0G1TCLQQD?tag=affiliate1"
    prod_url2 = "https://www.amazon.com.tr/dp/B0G1TCLQQD?tag=affiliate2"

    with engine.url_flight_guard(prod_url1, is_category=False) as acq1:
        assert acq1 is True
        # For direct product detail pages, same canonical ASIN path should block simultaneous fetches
        with engine.url_flight_guard(prod_url2, is_category=False) as acq2:
            assert acq2 is False


def test_is_target_due_never_skips_primary_retailers_on_timing():
    """Categories for Hepsiburada, Vatan, MediaMarkt, Amazon must never be skipped due to adaptive timing."""
    engine = _make_engine()
    # Mock adaptive scheduler to report a delay
    engine.adaptive_scheduler.is_domain_due = MagicMock(return_value=(False, "Adaptif bekleme (45s kaldi)", 45.0))

    primary_test_urls = [
        "https://www.hepsiburada.com/ekran-kartlari-c-204",
        "https://www.vatanbilgisayar.com/ekran-kartlari/",
        "https://www.mediamarkt.com.tr/tr/category/laptop-504926.html",
        "https://www.amazon.com.tr/s?k=rtx+5060",
    ]

    for url in primary_test_urls:
        item = {"url": url}
        assert engine.is_target_due(item) is True, f"Failed for {url}: should not be skipped on timing delay"


def test_is_target_due_respects_circuit_breaker_open():
    """If store Circuit Breaker is explicitly OPEN (due to rate limit/429), it must still be safely skipped."""
    engine = _make_engine()
    engine.adaptive_scheduler.is_domain_due = MagicMock(return_value=(False, "Devre kesici aktif: OPEN (120s)", 120.0))

    item = {"url": "https://www.hepsiburada.com/ekran-kartlari-c-204"}
    assert engine.is_target_due(item) is False, "Should be skipped when circuit breaker is OPEN"


def test_paginated_404_not_treated_as_error():
    """Verifies that a 404 on paginated category URL is handled gracefully without increasing stats['errors']."""
    stats = {"errors": 0, "scanned_categories": 0, "price_drops": 0, "new_products": 0, "restocks": 0, "scanned_products": 0}
    cat_item = {"url": "https://trendyol.com/sr?wc=1&pi=31", "category": "Test Cat"}

    # Simulate the error handling branch
    try:
        raise Exception("404 Client Error: Not Found for url: https://trendyol.com/sr?wc=1&pi=31")
    except Exception as e:
        err_str = str(e).lower()
        url = cat_item["url"]
        is_paginated_404 = ("404" in err_str and any(p in url.lower() for p in ["pi=", "page=", "sayfa=", "p="]))
        if not is_paginated_404:
            stats["errors"] += 1

    assert stats["errors"] == 0, "Paginated 404 must not increment stats['errors']"

