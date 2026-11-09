"""
Tests for Anti-Phantom Redirect & Category Fallback Soft-404 Protection.
Guarantees that:
1. is_generic_category_title correctly identifies generic category headings and not-found phrases.
2. HepsiburadaScraper.parse_product_page rejects category fallback pages, 404 text, and generic titles.
3. PriceTrackerEngine rejects discounts for generic category titles and prevents phantom glitch alerts.
"""
import pytest
from unittest.mock import MagicMock
from scrapers.base import is_generic_category_title
from scrapers.hepsiburada import HepsiburadaScraper
from main import PriceTrackerEngine


class TestGenericCategoryTitleDetection:
    @pytest.mark.parametrize("title", [
        "RAM Bellek",
        "Bilgisayar RAM",
        "Ekran Kartı",
        "Ekran Kartları",
        "İşlemci",
        "İşlemciler",
        "Oyuncu Monitörü",
        "Oyuncu Monitörleri",
        "Anakart",
        "SSD",
        "Laptop",
        "💻 RAM Bellek Fiyatları ve Modelleri | Bilgisayar RAM",
        "Ekran Kartı Fiyatları ve Modelleri",
        "İşlemci Fiyatları ve Modelleri",
        "Aradığınız ürün bulunamadı",
        "Sayfa bulunamadı",
    ])
    def test_generic_titles_flagged(self, title):
        assert is_generic_category_title(title) is True

    @pytest.mark.parametrize("title", [
        "Gskıll 96GB (2x 48GB) Ddr5 6000MHZ CL28 Rgb Dual Kıt Pc Ram Trıdent Z5 Neo",
        "MSI VGA GeForce RTX 5060 8G Ventus 2X OC",
        "AMD Ryzen 7 7800X3D 4.2 GHz 96MB AM5",
        "Asus ROG Swift PG32UCDM 32 OLED 240Hz",
        "Kingston Fury Beast 32GB DDR5 6000MHz",
    ])
    def test_authentic_product_titles_not_flagged(self, title):
        assert is_generic_category_title(title) is False


class TestHepsiburadaSoftRedirectShield:
    @pytest.fixture
    def scraper(self):
        return HepsiburadaScraper()

    def test_canonical_category_redirect_rejected(self, scraper):
        """When Hepsiburada soft-redirects a dead -pm- SKU to category page -c-, return None."""
        html = """
        <html>
            <head>
                <link rel="canonical" href="https://www.hepsiburada.com/bellek-ramler-c-47"/>
                <title>RAM Bellek Fiyatları ve Modelleri | Bilgisayar RAM</title>
            </head>
            <body>
                <h1 data-test-id="header-h1">RAM Bellek</h1>
                <div class="price-module_finalPrice__LtjvY" data-test-id="final-price-1">18.621,62 TL</div>
            </body>
        </html>
        """
        url = "https://www.hepsiburada.com/gskill-96gb-2x-48gb-ddr5-6000mhz-cl28-rgb-dual-kit-pc-ram-trident-z5-neo-f5-6000j2836f48gx2-tz5nr-pm-HBC00008MK3YE"
        assert scraper.parse_product_page(html, url) is None

    def test_not_found_marker_rejected(self, scraper):
        """When Hepsiburada renders 'Aradığınız ürün bulunamadı', return None."""
        html = """
        <html>
            <body>
                <div>Aradığınız ürün bulunamadı. Benzer ürünleri aşağıda bulabilirsiniz.</div>
            </body>
        </html>
        """
        url = "https://www.hepsiburada.com/item-pm-HBC99999"
        assert scraper.parse_product_page(html, url) is None

    def test_generic_title_rejected(self, scraper):
        """When page only has generic category title 'RAM Bellek', return None."""
        html = """
        <html>
            <h1 id="product-name">RAM Bellek</h1>
            <div data-test-id="default-price">18.621,62 TL</div>
        </html>
        """
        url = "https://www.hepsiburada.com/item-pm-HBC99999"
        assert scraper.parse_product_page(html, url) is None


class TestEngineAntiPhantomQualification:
    def test_generic_category_title_rejected_from_discount(self):
        """Engine must never qualify discounts for products with generic category names."""
        engine = PriceTrackerEngine.__new__(PriceTrackerEngine)
        engine.min_discount_percent = 5.0
        engine.min_discount_tl = 100.0
        engine.products = []
        engine.priority_keywords = []
        engine.target_alerts = []

        is_qual, is_vip = engine.is_qualified_discount(
            title="RAM Bellek",
            url="https://www.hepsiburada.com/gskill-ram-pm-HBC00008MK3YE",
            old_price=182550.0,
            new_price=18621.62,
            category="RAM Bellek",
        )
        assert is_qual is False
        assert is_vip is False
