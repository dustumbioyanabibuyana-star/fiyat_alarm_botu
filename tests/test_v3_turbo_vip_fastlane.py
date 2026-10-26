import asyncio
from unittest.mock import MagicMock, patch
import pytest

from main import PriceTrackerEngine
from scrapers.base import ParsedProduct


@pytest.fixture
def mock_engine(tmp_path):
    db_file = tmp_path / "test_tracker.db"
    config_data = {
        "check_interval_seconds": 60,
        "min_discount_percent": 5.0,
        "min_discount_tl": 100.0,
        "target_alerts": [],
        "categories": [],
        "products": [
            {
                "url": "https://www.hepsiburada.com/amd-ryzen-7-9800x3d-4-7-ghz-96-mb-cache-am5-islemci-pm-HBC00007GWW1Y",
                "category": "İşlemci",
                "vip": True,
                "min_drop_tl": 1.0,
            },
            {
                "url": "https://www.hepsiburada.com/amd-ryzen-7-7800x3d-4-2-ghz-96-mb-cache-am5-islemci-pm-HBC000054T5U1",
                "category": "İşlemci",
                "vip": True,
                "min_drop_tl": 1.0,
            },
            {
                "url": "https://www.vatanbilgisayar.com/asus-rtx-5090.html",
                "category": "Ekran Kartı",
            },
            {
                "url": "https://www.amazon.com.tr/dp/B0DUMMYNORMAL",
                "category": "Monitör",
            },
        ],
    }
    cfg_file = tmp_path / "config.yaml"
    import yaml
    with open(cfg_file, "w", encoding="utf-8") as f:
        yaml.dump(config_data, f)

    engine = PriceTrackerEngine(config_path=str(cfg_file), db_path=str(db_file))
    return engine


def test_get_vip_targets(mock_engine):
    targets = mock_engine.get_vip_targets()
    assert len(targets) == 3
    urls = [t["url"] for t in targets]
    assert any("9800x3d" in u for u in urls)
    assert any("7800x3d" in u for u in urls)
    assert any("rtx-5090" in u for u in urls)
    # The normal monitor should NOT be a VIP target
    assert not any("B0DUMMYNORMAL" in u for u in urls)


def test_run_vip_fastlane_async(mock_engine):
    async def _test():
        # Setup mock parsed product
        mock_prod = ParsedProduct(
            title="AMD Ryzen 7 9800X3D İşlemci",
            url="https://www.hepsiburada.com/amd-ryzen-7-9800x3d-4-7-ghz-96-mb-cache-am5-islemci-pm-HBC00007GWW1Y",
            normal_price=18999.0,
            campaign_price=None,
            is_in_stock=True,
        )

        with patch.object(mock_engine.hepsiburada_scraper, "fetch_html_async", return_value="<html>mock</html>"), \
             patch.object(mock_engine.hepsiburada_scraper, "parse_product_page", return_value=mock_prod), \
             patch.object(mock_engine.vatan_scraper, "fetch_html_async", return_value="<html>mock</html>"), \
             patch.object(mock_engine.vatan_scraper, "parse_product_page", return_value=None):

            stats = await mock_engine.run_vip_fastlane_async()
            assert stats["scanned"] >= 2  # The 2 Hepsiburada VIP targets returned products
            assert stats["errors"] == 0

    asyncio.run(_test())


def test_run_cycle_async_uses_fetch_html_async(mock_engine):
    async def _test():
        mock_engine.products = [{"url": "https://www.vatanbilgisayar.com/gpu-test.html", "category": "Ekran Kartı"}]
        mock_cat_prod = ParsedProduct(
            title="Test GPU",
            url="https://www.vatanbilgisayar.com/gpu-test.html",
            normal_price=15000.0,
            is_in_stock=True,
        )

        with patch.object(mock_engine.vatan_scraper, "fetch_html_async", return_value="<html>mock</html>") as mock_fetch, \
             patch.object(mock_engine.vatan_scraper, "parse_product_page", return_value=mock_cat_prod):

            mock_engine.is_baseline_run = True
            stats = await mock_engine.run_cycle_async()
            assert mock_fetch.called
            assert stats["errors"] == 0

    asyncio.run(_test())


def test_deep_pagination_rotation(mock_engine):
    mock_engine.is_baseline_run = False
    mock_engine.discovery_cycle_interval = 4

    p1 = {'url': 'https://www.hepsiburada.com/monitorler?sayfa=1'}
    p3 = {'url': 'https://www.hepsiburada.com/monitorler?sayfa=3'}
    p4 = {'url': 'https://www.hepsiburada.com/monitorler?sayfa=4'}
    p5 = {'url': 'https://www.hepsiburada.com/monitorler?sayfa=5'}
    p8 = {'url': 'https://www.hepsiburada.com/monitorler?sayfa=8'}

    # Pages 1-3 run every cycle
    for cycle in range(1, 10):
        mock_engine.current_cycle = cycle
        assert mock_engine.is_target_due(p1) is True
        assert mock_engine.is_target_due(p3) is True

    # Page 4 runs in cycle 1, 5, 9...
    # Page 5 runs in cycle 2, 6, 10...
    # Page 8 runs in cycle 1, 5, 9...
    mock_engine.current_cycle = 1
    assert mock_engine.is_target_due(p4) is True
    assert mock_engine.is_target_due(p5) is False
    assert mock_engine.is_target_due(p8) is True

    mock_engine.current_cycle = 2
    assert mock_engine.is_target_due(p4) is False
    assert mock_engine.is_target_due(p5) is True
    assert mock_engine.is_target_due(p8) is False


def test_stale_card_cache_prevents_re_verification(mock_engine):
    mock_engine.is_baseline_run = False
    card_prod = ParsedProduct(
        title='Vatan Hazir Sistem',
        url='https://www.vatanbilgisayar.com/oem-sistem-test.html',
        normal_price=20000.0,
        is_in_stock=True,
    )
    # Seed DB with higher old price so card looks like a price drop
    mock_engine.db.upsert_product(
        url=card_prod.url,
        title=card_prod.title,
        store='Vatan',
        normal_price=25000.0,
        is_in_stock=True,
    )
    mock_engine._product_cache = {card_prod.url: dict(mock_engine.db.get_product_by_url(card_prod.url))}

    stats = {'scanned_products': 0, 'price_drops': 0}
    # When live page fails or returns None, it should cache in _stale_card_cache
    with patch.object(mock_engine.vatan_scraper, 'fetch_html', return_value='<html>invalid</html>'), \
         patch.object(mock_engine.vatan_scraper, 'parse_product_page', return_value=None) as mock_parse:
        mock_engine._process_product(card_prod, category='Hazır Sistem', stats=stats)
        assert mock_parse.call_count == 1
        assert mock_engine._stale_card_cache.get(card_prod.url) == 20000.0

        # Second cycle with same card price should hit cache and NOT call parse_product_page again
        mock_engine._process_product(card_prod, category='Hazır Sistem', stats=stats)
        assert mock_parse.call_count == 1
