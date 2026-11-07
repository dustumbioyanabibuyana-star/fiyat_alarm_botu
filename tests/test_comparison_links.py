"""
Birim Testleri: Sıfır Riskli Harici Karşılaştırma Bağlantı Üreteci (`comparison_links.py`)

Test Kapsamı:
1. Sıfır Ağ I/O İlkesi (Zero Network I/O Invariant): Asla harici istek modülü içermez.
2. Başlık Temizleme (`clean_search_query`): Mağaza gürültüsü ve OEM etiketlerini temizler.
3. Karşılaştırma Bağlantıları Üretimi (`generate_comparison_links`): Akakçe, Cimri, Google Alışveriş ve GPU/CPU linkleri.
"""

import ast
from pathlib import Path
import pytest
from urllib.parse import quote_plus

# Test edilecek modülü içe aktar (TDD kırmızı aşamasında ImportError verecektir)
import fiyat_alarm_botu.comparison_links as cl


class TestZeroNetworkIOInvariant:
    """Modülün kesinlikle hiçbir ağ / istek kütüphanesi ithal etmediğini AST üzerinden doğrular."""

    def test_no_network_libraries_imported(self):
        source_path = Path(cl.__file__)
        tree = ast.parse(source_path.read_text(encoding="utf-8"))

        forbidden_modules = {
            "requests",
            "urllib.request",
            "httpx",
            "aiohttp",
            "socket",
            "http.client",
            "urllib3",
            "selenium",
            "playwright",
        }

        imported_names = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imported_names.add(alias.name)
            elif isinstance(node, ast.ImportFrom):
                if node.module:
                    imported_names.add(node.module)

        for forbidden in forbidden_modules:
            for imported in imported_names:
                assert not (
                    imported == forbidden or imported.startswith(f"{forbidden}.")
                ), f"YASAK MODÜL TESPİT EDİLDİ: '{imported}' comparison_links.py içinde kullanılamaz! (Sıfır Ağ I/O İlkesi)"


class TestCleanSearchQuery:
    """clean_search_query fonksiyonunun temizleme kurallarını test eder."""

    @pytest.mark.parametrize(
        "raw_title,expected_clean",
        [
            # Hazır sistem ve OEM etiketleri
            ("Hazır Sistem AMD Ryzen 5 7500F RTX 5070", "AMD Ryzen 5 7500F RTX 5070"),
            ("ASUS Dual RTX 5070 12GB OEM Paket", "ASUS Dual RTX 5070 12GB"),
            ("OEM Paket Hazır Sistem RTX 4060 Ti", "RTX 4060 Ti"),
            # Bilgisayar kategori gürültüsü
            ("Gaming Bilgisayar AMD Ryzen 7 7800X3D", "AMD Ryzen 7 7800X3D"),
            ("Oyuncu Bilgisayarı Intel i5-14400F", "Intel i5-14400F"),
            ("Masaüstü Bilgisayar RTX 4070 SUPER", "RTX 4070 SUPER"),
            ("Masaüstü Oyun Bilgisayarı R5 5600", "R5 5600"),
            ("Gaming PC RTX 5080 16GB", "RTX 5080 16GB"),
            # Paketleme ve soğutma etiketleri
            ("AMD Ryzen 7 7800X3D Kutusuz Fansız İşlemci", "AMD Ryzen 7 7800X3D İşlemci"),
            ("AMD Ryzen 5 7600X Tray", "AMD Ryzen 5 7600X"),
            ("AMD Ryzen 5 5600 MPK İşlemci", "AMD Ryzen 5 5600 İşlemci"),
            # İşletim sistemi etiketleri
            ("Dell G15 Gaming Laptop FreeDOS", "Dell G15 Gaming Laptop"),
            ("Lenovo LOQ 15 FreeDos", "Lenovo LOQ 15"),
            ("ASUS ROG Strix W11", "ASUS ROG Strix"),
            ("MSI Raider GE78 Windows 11", "MSI Raider GE78"),
            ("Acer Nitro 16 Windows 11 Pro", "Acer Nitro 16"),
            ("HP Victus 16 Win 11 Home", "HP Victus 16"),
            # Parantez içi gürültü temizleme
            ("AMD Ryzen 7 7800X3D (Tray, Kutusuz, Fansız)", "AMD Ryzen 7 7800X3D"),
            ("LG 27GX700A-B 27\" OLED QHD (FreeDOS)", "LG 27GX700A-B 27\" OLED QHD"),
            ("Intel Core i7-14700K [Kutusuz, Tray]", "Intel Core i7-14700K"),
            # Mağaza filigranları
            ("Vatan Bilgisayar RTX 4070 Super Sistem", "RTX 4070 Super"),
            ("İtopya Hazır Sistem R5 7500F", "R5 7500F"),
            ("İncehesap OEM Paket RX 7800 XT", "RX 7800 XT"),
            # Saf donanım modelleri bozulmadan korunmalı
            ("LG 27GX700A-B", "LG 27GX700A-B"),
            ("Ryzen 7 7800X3D", "Ryzen 7 7800X3D"),
            ("RTX 5070 12GB", "RTX 5070 12GB"),
        ],
    )
    def test_clean_search_query_removes_clutter(self, raw_title, expected_clean):
        result = cl.clean_search_query(raw_title)
        assert result == expected_clean

    def test_clean_search_query_turkish_case_insensitivity(self):
        """Türkçe büyük/küçük harf varyasyonlarının temizlendiğini test eder."""
        assert cl.clean_search_query("HAZIR SİSTEM RTX 5070") == "RTX 5070"
        assert cl.clean_search_query("hazır sistem RTX 5070") == "RTX 5070"
        assert cl.clean_search_query("HAZIR SISTEM RTX 5070") == "RTX 5070"
        assert cl.clean_search_query("OYUNCU BİLGİSAYARI RTX 4060") == "RTX 4060"
        assert cl.clean_search_query("oyuncu bilgisayarı RTX 4060") == "RTX 4060"
        assert cl.clean_search_query("OEM PAKET RTX 4070") == "RTX 4070"
        assert cl.clean_search_query("KUTUSUZ FANSIZ R5 7600") == "R5 7600"

    def test_clean_search_query_delimiters_and_spacing(self):
        """Artık kalan ayraçların ve ardışık boşlukların düzgün temizlendiğini test eder."""
        title = "Hazır Sistem / AMD Ryzen 5 7500F - RTX 5070 | OEM Paket"
        cleaned = cl.clean_search_query(title)
        assert cleaned == "AMD Ryzen 5 7500F - RTX 5070"

    def test_clean_search_query_empty_and_none(self):
        """Boş veya None başlıkların güvenli şekilde boş dize döndürdüğünü test eder."""
        assert cl.clean_search_query("") == ""
        assert cl.clean_search_query(None) == ""
        assert cl.clean_search_query("   ") == ""
        # Yalnızca gürültü içeren başlık
        assert cl.clean_search_query("Hazır Sistem OEM Paket Gaming Bilgisayar") == ""


class TestGenerateComparisonLinks:
    """generate_comparison_links fonksiyonunun URL üretimini test eder."""

    def test_standard_product_links(self):
        title = "LG 27GX700A-B 27\" OLED QHD Gaming Monitör"
        links = cl.generate_comparison_links(title)

        clean_q = cl.clean_search_query(title)
        expected_akakce = f"https://www.akakce.com/arama/?q={quote_plus(clean_q)}"
        expected_cimri = f"https://www.cimri.com/arama?q={quote_plus(clean_q)}"
        expected_google = f"https://www.google.com/search?tbm=shop&q={quote_plus(clean_q)}"

        assert links["akakce"] == expected_akakce
        assert links["cimri"] == expected_cimri
        assert links["google_shopping"] == expected_google
        assert "akakce_gpu" not in links
        assert "akakce_cpu" not in links

    def test_ready_system_with_gpu_and_cpu(self):
        title = "Hazır Sistem AMD Ryzen 5 7500F / RTX 5070 OEM Paket"
        hardware_spec = {
            "gpu": "RTX 5070",
            "cpu": "Ryzen 5 7500F",
            "ram": "32 GB DDR5",
            "ssd": "1 TB SSD",
        }

        links = cl.generate_comparison_links(title, hardware_spec=hardware_spec)

        clean_q = cl.clean_search_query(title)
        assert links["akakce"] == f"https://www.akakce.com/arama/?q={quote_plus(clean_q)}"
        assert links["cimri"] == f"https://www.cimri.com/arama?q={quote_plus(clean_q)}"
        assert links["google_shopping"] == f"https://www.google.com/search?tbm=shop&q={quote_plus(clean_q)}"

        # Hazır sistem özel GPU/CPU bağlantıları
        assert links["akakce_gpu"] == "https://www.akakce.com/arama/?q=RTX+5070"
        assert links["akakce_cpu"] == "https://www.akakce.com/arama/?q=Ryzen+5+7500F"

    def test_ready_system_with_gpu_only(self):
        title = "RTX 5080 Gaming PC"
        hardware_spec = {"gpu": "RTX 5080", "cpu": None}

        links = cl.generate_comparison_links(title, hardware_spec=hardware_spec)
        assert links["akakce_gpu"] == "https://www.akakce.com/arama/?q=RTX+5080"
        assert "akakce_cpu" not in links

    def test_ready_system_with_cpu_only(self):
        title = "AMD Ryzen 7 7800X3D Masaüstü Bilgisayar"
        hardware_spec = {"gpu": None, "cpu": "Ryzen 7 7800X3D"}

        links = cl.generate_comparison_links(title, hardware_spec=hardware_spec)
        assert "akakce_gpu" not in links
        assert links["akakce_cpu"] == "https://www.akakce.com/arama/?q=Ryzen+7+7800X3D"

    def test_hardware_spec_as_json_string(self):
        title = "Sistem R5 7500F RTX 4060"
        json_spec = '{"gpu": "RTX 4060", "cpu": "Ryzen 5 7500F"}'

        links = cl.generate_comparison_links(title, hardware_spec=json_spec)
        assert links["akakce_gpu"] == "https://www.akakce.com/arama/?q=RTX+4060"
        assert links["akakce_cpu"] == "https://www.akakce.com/arama/?q=Ryzen+5+7500F"

    def test_empty_or_none_title_safe(self):
        links = cl.generate_comparison_links("")
        assert links["akakce"] == "https://www.akakce.com/arama/?q="
        assert links["cimri"] == "https://www.cimri.com/arama?q="
        assert links["google_shopping"] == "https://www.google.com/search?tbm=shop&q="

    def test_clean_marketplace_store_clutter(self):
        assert cl.clean_search_query("Hepsiburada ASUS Dual RTX 4070") == "ASUS Dual RTX 4070"
        assert cl.clean_search_query("Trendyol AMD Ryzen 7 7800X3D") == "AMD Ryzen 7 7800X3D"
        assert cl.clean_search_query("Amazon.com.tr MSI B650 Gaming Plus") == "MSI B650 Gaming Plus"
        assert cl.clean_search_query("MediaMarkt LG OLED TV") == "LG OLED TV"
        assert cl.clean_search_query("Teknosa Samsung 990 Pro") == "Samsung 990 Pro"

    def test_clean_category_aware_monitor_and_quotes(self):
        raw = 'LG 27GX700A-B 27" Gaming Monitör / OLED'
        cleaned = cl.clean_search_query(raw, category="Oyuncu Monitörü")
        assert '"' not in cleaned
        assert '/' not in cleaned
        assert "Monitör" not in cleaned
        assert "27GX700A-B" in cleaned
        links = cl.generate_comparison_links(raw, category="Oyuncu Monitörü")
        assert "%22" not in links["akakce"]
        assert "%2F" not in links["akakce"]
