import pytest
from unittest.mock import MagicMock, patch
from main import PriceTrackerEngine
from scrapers.base import ParsedProduct


def test_new_product_peer_glitch_requires_anti_phantom_verification():
    engine = PriceTrackerEngine(db=None, dashboard_enabled=False)
    engine.circuit_breaker.reset_all()
    engine.is_baseline_run = False
    engine.notifier = MagicMock()
    engine.ui = MagicMock()

    url = "https://www.vatanbilgisayar.com/new-gpu-card.html"
    card_prod = ParsedProduct(url=url, title="RTX 5080 16GB", normal_price=25000.0, is_in_stock=True)

    # Mock DB: this is a new product (is_new=True)
    engine.db.get_product_by_url = MagicMock(return_value=None)
    engine.db.upsert_product = MagicMock(return_value=({
        "id": 101, "url": url, "title": "RTX 5080 16GB", "current_price": 25000.0, "lowest_price": 25000.0, "is_in_stock": 1, "store": "Vatan"
    }, True, False))

    # Peer benchmark exists at 50,000 TL (so 25,000 is 50% cheaper -> peer glitch!)
    engine.db.find_peer_benchmark = MagicMock(return_value={"min_price": 50000.0, "title": "RTX 5080 16GB"})

    # Case 1: Phantom glitch - live detail page actually shows 50,000 TL!
    mock_scraper = MagicMock()
    mock_scraper.fetch_html = MagicMock(return_value="<html>live detail</html>")
    live_real_prod = ParsedProduct(url=url, title="RTX 5080 16GB", normal_price=50000.0, is_in_stock=True)
    mock_scraper.parse_product_page = MagicMock(return_value=live_real_prod)
    engine.get_scraper_for_url = MagicMock(return_value=mock_scraper)

    stats = {"price_drops": 0, "new_products": 0, "restocks": 0, "scanned_products": 0}
    # Execute from category card (is_detail_page=False)
    engine._process_product(card_prod, category="Ekran Kartı", stats=stats, is_detail_page=False)

    # The phantom price was 25000 on card, but 50000 on detail page -> NO price drop alert should be sent!
    assert engine.notifier.send_price_drop.call_count == 0


def test_new_product_peer_glitch_confirmed_sends_alert():
    engine = PriceTrackerEngine(db=None, dashboard_enabled=False)
    engine.circuit_breaker.reset_all()
    engine.is_baseline_run = False
    engine.notifier = MagicMock()
    engine.ui = MagicMock()

    url = "https://www.vatanbilgisayar.com/genuine-gpu-glitch.html"
    card_prod = ParsedProduct(url=url, title="RTX 5080 16GB", normal_price=25000.0, is_in_stock=True)

    engine.db.get_product_by_url = MagicMock(return_value=None)
    engine.db.upsert_product = MagicMock(return_value=({
        "id": 102, "url": url, "title": "RTX 5080 16GB", "current_price": 25000.0, "lowest_price": 25000.0, "is_in_stock": 1, "store": "Vatan"
    }, True, False))

    engine.db.find_peer_benchmark = MagicMock(return_value={"min_price": 50000.0, "title": "RTX 5080 16GB"})

    # Live detail page confirms the 25,000 TL price!
    mock_scraper = MagicMock()
    mock_scraper.fetch_html = MagicMock(return_value="<html>live detail</html>")
    live_real_prod = ParsedProduct(url=url, title="RTX 5080 16GB", normal_price=25000.0, is_in_stock=True)
    mock_scraper.parse_product_page = MagicMock(return_value=live_real_prod)
    engine.get_scraper_for_url = MagicMock(return_value=mock_scraper)

    stats = {"price_drops": 0, "new_products": 0, "restocks": 0, "scanned_products": 0}
    engine._process_product(card_prod, category="Ekran Kartı", stats=stats, is_detail_page=False)

    # Genuine glitch confirmed on live detail page -> price drop alert must be sent!
    assert engine.notifier.send_price_drop.call_count == 1
