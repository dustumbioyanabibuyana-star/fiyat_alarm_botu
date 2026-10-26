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
