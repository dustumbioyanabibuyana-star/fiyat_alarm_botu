"""
Unit and regression tests for Trendyol category parsing and URL flight guard handling.
"""

import pytest
from scrapers.trendyol import TrendyolScraper
from scrapers.base import ParsedProduct
from main import PriceTrackerEngine


def test_trendyol_parse_category_page_json_embedded():
    scraper = TrendyolScraper()
    mock_html = """
    <html>
      <head>
        <script>window["__single-search-result__PROPS"]={"data":{"total":2,"products":[{"id":123,"name":"Viper Venom 16GB DDR5 6000MHz","brand":{"name":"Patriot"},"price":{"current":16979.0,"discountedPrice":16979.0},"url":"/patriot/viper-venom-p-123","inStock":true,"merchant":{"name":"TechStore"}},{"id":456,"name":"Vengeance 32GB DDR5 6000MHz","brand":"Corsair","price":{"current":35000.0},"url":"https://www.trendyol.com/corsair/vengeance-p-456?boutiqueId=1","inStock":true,"merchant":{"name":"Trendyol"}}]}};</script>
      </head>
      <body></body>
    </html>
    """
    prods = scraper.parse_category_page(mock_html)
    assert len(prods) == 2
    assert prods[0].title == "Patriot Viper Venom 16GB DDR5 6000MHz"
    assert prods[0].normal_price == 16979.0
    assert prods[0].url == "https://www.trendyol.com/patriot/viper-venom-p-123"
    assert prods[0].seller == "TechStore"
    assert prods[0].is_in_stock is True

    assert prods[1].title == "Corsair Vengeance 32GB DDR5 6000MHz"
    assert prods[1].normal_price == 35000.0
    assert prods[1].url == "https://www.trendyol.com/corsair/vengeance-p-456"
    assert prods[1].seller == "Trendyol"


def test_trendyol_category_pages_do_not_collide_in_flight_guard():
    engine = PriceTrackerEngine.__new__(PriceTrackerEngine)
    import threading
    engine._in_flight_urls = set()
    engine._in_flight_lock = threading.Lock()

    p1 = "https://www.trendyol.com/sr?wc=108545%2C103662&attr=306%7C3094"
    p2 = "https://www.trendyol.com/sr?wc=108545%2C103662&attr=306%7C3094&pi=2"

    with engine.url_flight_guard(p1, is_category=True) as acq1:
        assert acq1 is True
        with engine.url_flight_guard(p2, is_category=True) as acq2:
            assert acq2 is True
