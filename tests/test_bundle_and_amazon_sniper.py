import pytest
from unittest.mock import Mock
from scrapers.base import ParsedProduct
from scrapers.amazon import AmazonScraper
from main import PriceTrackerEngine


def test_bundle_target_alert_multi_word_and_hardware_spec():
    """Verifies that multi-word target alerts (e.g. '5080 bundle') correctly match
    products with separated keywords and validate against extracted hardware specs.
    """
    bot = PriceTrackerEngine(config_path="config.yaml")
    bot.target_alerts = [
        {
            "keyword": "5080 bundle",
            "min_price": 35000,
            "max_price": 140000,
            "label": "RTX 5080 Bundle Avı",
        }
    ]
    bot.notifier = Mock()
    bot.notifier.send_target_hit = Mock()
    bot.db = Mock()
    bot.db.get_product_by_url.return_value = None
    bot.db.find_peer_benchmark.return_value = None
    bot.db.record_alerted_target = Mock()
    bot.db.upsert_product.return_value = (
        {
            "id": 999,
            "title": "ASUS ROG STRIX X870-A GAMING WIFI + ROG-ASTRAL-RTX5080-O16G-GAMING Bundle",
            "url": "https://www.amazon.com.tr/dp/B0GTMZSXN1",
            "current_price": 117216.0,
            "store": "Amazon",
            "is_in_stock": True,
        },
        False,
        False,
    )

    parsed = ParsedProduct(
        url="https://www.amazon.com.tr/dp/B0GTMZSXN1",
        title="ASUS ROG STRIX X870-A GAMING WIFI + ROG-ASTRAL-RTX5080-O16G-GAMING Bundle",
        normal_price=117216.0,
        is_in_stock=True,
    )

    stats = {"scanned_products": 0, "price_drops": 0, "new_products": 0}
    bot._process_product(parsed, category="Bundle", stats=stats)

    assert bot.notifier.send_target_hit.called
    rule_used = bot.notifier.send_target_hit.call_args[0][1]
    assert rule_used["keyword"] == "5080 bundle"


def test_cpu_bundle_bypasses_pure_cpu_guard_when_bundle_keyword_present():
    """Verifies that '7800x3d bundle' target alert matches motherboard + CPU bundle,
    whereas regular '7800x3d' continues to guard strictly against bundles.
    """
    bot = PriceTrackerEngine(config_path="config.yaml")
    bot.notifier = Mock()
    bot.notifier.send_target_hit = Mock()
    bot.db = Mock()
    bot.db.get_product_by_url.return_value = None
    bot.db.find_peer_benchmark.return_value = None
    bot.db.record_alerted_target = Mock()
    bot.db.upsert_product.return_value = (
        {
            "id": 998,
            "title": "ASUS B650M-AYW WIFI AM5 ANAKART + Amd Ryzen 7 7800X3D AM5 ANAKART+İŞLEMCİ BUNDLE",
            "url": "https://www.amazon.com.tr/dp/B0GDQLWNL5",
            "current_price": 24239.75,
            "store": "Amazon",
            "is_in_stock": True,
        },
        False,
        False,
    )

    parsed = ParsedProduct(
        url="https://www.amazon.com.tr/dp/B0GDQLWNL5",
        title="ASUS B650M-AYW WIFI AM5 ANAKART + Amd Ryzen 7 7800X3D AM5 ANAKART+İŞLEMCİ BUNDLE",
        normal_price=24239.75,
        is_in_stock=True,
    )

    # 1. Test regular pure CPU rule (should be skipped because it is a bundle)
    bot.target_alerts = [
        {
            "keyword": "7800x3d",
            "min_price": 0,
            "max_price": 16000,
            "label": "7800X3D Avı (Sadece İşlemci)",
        }
    ]
    stats = {"scanned_products": 0, "price_drops": 0, "new_products": 0}
    bot._process_product(parsed, category="Bundle", stats=stats)
    assert not bot.notifier.send_target_hit.called

    # 2. Test bundle CPU rule (should hit!)
    bot.target_alerts = [
        {
            "keyword": "7800x3d bundle",
            "min_price": 15000,
            "max_price": 28000,
            "label": "7800X3D Bundle Avı",
        }
    ]
    bot._alerted_targets.clear()
    bot._cycle_seen_prices.clear()
    bot._process_product(parsed, category="Bundle", stats=stats)
    assert bot.notifier.send_target_hit.called


def test_amazon_scraper_parses_out_of_stock_hardware_card():
    """Verifies that an Amazon search card for high-demand hardware with no buy box price
    is preserved as an out-of-stock product with price 0.0 instead of being discarded.
    """
    html = """
    <div data-component-type="s-search-result" data-asin="B0GTMZSXN1">
        <h2><a href="/dp/B0GTMZSXN1"><span>ASUS ROG STRIX X870-A + ROG-ASTRAL-RTX5080 Bundle</span></a></h2>
        <div>Şu anda mevcut değil.</div>
    </div>
    """
    scraper = AmazonScraper()
    products = scraper.parse_category_page(html)

    assert len(products) == 1
    prod = products[0]
    assert prod.url == "https://www.amazon.com.tr/dp/B0GTMZSXN1"
    assert "RTX5080" in prod.title
    assert prod.normal_price == 0.0
    assert prod.is_in_stock is False


def test_b0gtmzsxn1_is_included_in_vip_fastlane_targets():
    """Verifies that the bundle ASIN B0GTMZSXN1 is actively selected as a VIP fastlane target."""
    bot = PriceTrackerEngine(config_path="config.yaml")
    vip_targets = bot.get_vip_targets()
    vip_urls = [t.get("url") for t in vip_targets]
    assert any("B0GTMZSXN1" in u for u in vip_urls)
