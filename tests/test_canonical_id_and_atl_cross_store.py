"""
Unit & Integration Tests for Canonical Product ID Matching & Cross-Store ATL Formatting
(Addressing User Issues: Slug mutations on prebuilts & ATL contradiction when competitor is cheaper)
"""

import pytest
import sqlite3
from unittest.mock import MagicMock
from database import Database, extract_canonical_store_id
from notifier import TelegramNotifier
from analytics import analyze_discount


def test_extract_canonical_store_id():
    """Verify persistent store IDs are extracted across different retailers."""
    # 1. Itopya
    url_itopya = "https://www.itopya.com/dragon-5090-v2-amd-ryzen-9-9900x3d-msi-geforce-rtx-5080-16gb-32gb-ddr5-1tb-m2-ssd-oem-paket_h31626"
    assert extract_canonical_store_id(url_itopya) == "itopya:_h31626"
    
    # 2. Incehesap
    url_incehesap = "https://www.incehesap.com/hyper-edge-oem-paket-fiyati-76197/"
    assert extract_canonical_store_id(url_incehesap) == "incehesap:76197"
    
    # 3. Amazon
    url_amazon = "https://www.amazon.com.tr/MSI-271QRX-QD-OLED-Monit%C3%B6r/dp/B0DGH7YZ12"
    assert extract_canonical_store_id(url_amazon) == "amazon:B0DGH7YZ12"
    
    # 4. Hepsiburada
    url_hb = "https://www.hepsiburada.com/msi-mag-271qrx-qd-oled-pm-HBC000078XYZ"
    assert extract_canonical_store_id(url_hb) == "hepsiburada:HBC000078XYZ"
    
    # 5. Trendyol
    url_ty = "https://www.trendyol.com/msi/mag-271qrx-p-12345678"
    assert extract_canonical_store_id(url_ty) == "trendyol:12345678"


def test_database_canonical_slug_migration(tmp_path):
    """Verify that a product whose URL slug mutates is matched by canonical ID and updated in-place."""
    db_file = str(tmp_path / "test_migration.db")
    db = Database(db_path=db_file)
    db.init_db()
    
    old_url = "https://www.itopya.com/dragon-5090-v2-amd-ryzen-9-9900x3d-msi-geforce-rtx-5090-32gb-32gb-ddr5-1tb-m2-ssd-oem-paket_h31626"
    new_url = "https://www.itopya.com/dragon-5090-v2-amd-ryzen-9-9900x3d-msi-geforce-rtx-5080-16gb-32gb-ddr5-1tb-m2-ssd-oem-paket_h31626"
    
    # 1. First scrape with old RTX 5090 URL
    prod1, is_new1, is_drop1 = db.upsert_product(
        url=old_url,
        title="DRAGON-5090 V2 / RTX 5090",
        store="İtopya",
        normal_price=280000.0,
        hardware_spec={"gpu": "RTX 5090", "cpu": "Ryzen 9 9900X3D"}
    )
    assert is_new1 is True
    assert prod1["url"] == old_url
    
    # 2. Query with new URL should find the existing product by canonical ID _h31626
    found = db.get_product_by_url(new_url)
    assert found is not None
    assert found["id"] == prod1["id"]
    
    # 3. Upsert with new URL should update in-place without creating a duplicate row
    prod2, is_new2, is_drop2 = db.upsert_product(
        url=new_url,
        title="DRAGON-5090 V2 / RTX 5080",
        store="İtopya",
        normal_price=240000.0,
        hardware_spec={"gpu": "RTX 5080", "cpu": "Ryzen 9 9900X3D"}
    )
    assert is_new2 is False
    assert prod2["id"] == prod1["id"]
    assert prod2["url"] == new_url
    
    # Verify only 1 product exists in the table
    all_prods = db.get_all_products()
    assert len(all_prods) == 1


def test_target_alert_hardware_spec_validation():
    """Verify that a prebuilt PC named DRAGON-5090 does NOT trigger an RTX 5090 target alert when its GPU is RTX 5080."""
    from main import PriceTrackerEngine
    
    engine = PriceTrackerEngine(config_path="config.yaml")
    engine.target_alerts = [
        {"keyword": "5090", "max_price": 250000.0, "min_price": 50000.0}
    ]
    engine.notifier = MagicMock()
    engine.db = MagicMock()
    engine.db.get_product_by_url.return_value = None
    engine.db.find_peer_benchmark.return_value = None
    engine.db.upsert_product.return_value = ({"id": 1, "url": "test", "store": "İtopya", "title": "test", "current_price": 240260.84, "lowest_price": 240260.84, "is_in_stock": 1, "category": "Hazır Sistem"}, True, False)
    engine._alerted_targets = set()
    
    parsed = MagicMock()
    parsed.url = "https://www.itopya.com/dragon-5090-v2..._h31626"
    parsed.title = "DRAGON-5090 V2 /AMD Ryzen 9 9900X3D/ MSI GeForce RTX 5080 16GB / 32GB DDR5 / 1TB M.2 SSD / OEM PAKET"
    parsed.effective_price = 240260.84
    parsed.is_in_stock = True
    parsed.normal_price = 240260.84
    parsed.campaign_price = None
    parsed.coupon_discount = 0.0
    
    # Spec correctly parsed as RTX 5080
    spec = {"gpu": "RTX 5080", "cpu": "Ryzen 9 9900X3D"}
    setattr(parsed, "hardware_spec", spec)
    
    stats = {"scanned_products": 0, "new_products": 0, "restocks": 0, "price_drops": 0}
    
    # Run evaluation
    engine._process_product(parsed, category="Hazır Sistem", stats=stats, is_detail_page=True)
    
    # Notifier send_target_hit should NOT be called for 5090!
    assert engine.notifier.send_target_hit.call_count == 0


def test_target_alert_hits_when_gpu_matches():
    """Verify that target alert DOES trigger when the prebuilt PC GPU genuinely matches the keyword."""
    from main import PriceTrackerEngine
    
    engine = PriceTrackerEngine(config_path="config.yaml")
    engine.target_alerts = [
        {"keyword": "5080", "max_price": 250000.0, "min_price": 50000.0}
    ]
    engine.notifier = MagicMock()
    engine.db = MagicMock()
    engine.db.get_product_by_url.return_value = None
    engine.db.find_peer_benchmark.return_value = None
    engine.db.upsert_product.return_value = ({"id": 1, "url": "test", "store": "İtopya", "title": "test", "current_price": 240260.84, "lowest_price": 240260.84, "is_in_stock": 1, "category": "Hazır Sistem"}, True, False)
    engine._alerted_targets = set()
    
    parsed = MagicMock()
    parsed.url = "https://www.itopya.com/dragon-5090-v2..._h31626"
    parsed.title = "DRAGON-5090 V2 /AMD Ryzen 9 9900X3D/ MSI GeForce RTX 5080 16GB / 32GB DDR5 / 1TB M.2 SSD / OEM PAKET"
    parsed.effective_price = 240260.84
    parsed.is_in_stock = True
    parsed.normal_price = 240260.84
    parsed.campaign_price = None
    parsed.coupon_discount = 0.0
    
    spec = {"gpu": "RTX 5080", "cpu": "Ryzen 9 9900X3D"}
    setattr(parsed, "hardware_spec", spec)
    
    stats = {"scanned_products": 0, "new_products": 0, "restocks": 0, "price_drops": 0}
    
    engine._process_product(parsed, category="Hazır Sistem", stats=stats, is_detail_page=True)
    
    # Notifier send_target_hit SHOULD be called for 5080!
    assert engine.notifier.send_target_hit.call_count == 1


def test_cross_store_cheaper_downgrades_atl_to_store_dip():
    """Verify that when a competitor store is cheaper, header and badge are contextualized to store dip."""
    notifier = TelegramNotifier()
    
    product = {
        "id": 10,
        "title": "MSI 26.5” MPG 271QRX QD-OLED",
        "url": "https://www.amazon.com.tr/dp/B0DGH7YZ12",
        "store": "Amazon",
        "category": "Oyuncu Monitörü"
    }
    
    cross_store_cheaper = [
        {"store": "Hepsiburada", "price": 30699.0},
        {"store": "Trendyol", "price": 42970.03}
    ]
    
    fake_analysis = {
        "is_fake": False,
        "compact_badge": "🏆 <b>REKOR DİP:</b> Tüm zamanların en ucuzu!"
    }
    
    msg = notifier.format_price_drop_message(
        product=product,
        old_price=42970.03,
        new_price=30999.0,
        is_lowest=True,
        is_all_time_low=True,
        fake_analysis=fake_analysis,
        cross_store_matches=cross_store_cheaper
    )
    
    # 1. Header MUST NOT claim global ATL
    assert "TÜM ZAMANLARIN EN DİP FİYATI (ATL)" not in msg
    assert "AMAZON DİP FİYATI" in msg
    
    # 2. Badge MUST NOT claim "Tüm zamanların en ucuzu!"
    assert "Tüm zamanların en ucuzu!" not in msg
    assert "MAĞAZA DİBİ" in msg
    assert "Hepsiburada" in msg
    assert "30.699 TL" in msg


def test_cross_store_more_expensive_preserves_global_atl():
    """Verify that when the current store is truly the lowest across all competitors, global ATL is preserved."""
    notifier = TelegramNotifier()
    
    product = {
        "id": 10,
        "title": "MSI 26.5” MPG 271QRX QD-OLED",
        "url": "https://www.amazon.com.tr/dp/B0DGH7YZ12",
        "store": "Amazon",
        "category": "Oyuncu Monitörü"
    }
    
    # Amazon at 29.999 TL is strictly cheaper than Hepsiburada (30.699 TL)
    cross_store = [
        {"store": "Hepsiburada", "price": 30699.0},
        {"store": "Trendyol", "price": 42970.03}
    ]
    
    fake_analysis = {
        "is_fake": False,
        "compact_badge": "🏆 <b>REKOR DİP:</b> Tüm zamanların en ucuzu!"
    }
    
    msg = notifier.format_price_drop_message(
        product=product,
        old_price=42970.03,
        new_price=29999.0,
        is_lowest=True,
        is_all_time_low=True,
        fake_analysis=fake_analysis,
        cross_store_matches=cross_store
    )
    
    # Global ATL is preserved
    assert "TÜM ZAMANLARIN EN DİP FİYATI (ATL)" in msg
    assert "Tüm zamanların en ucuzu!" in msg


def test_filament_and_accessories_rejected_for_gpu():
    """Verify that 3D printer filaments, monitors, keyboards, etc. cannot enter GPU category."""
    from scrapers.base import is_valid_category_product, is_accessory_for_category

    # 1. 3D Printer filament MUST be rejected for Ekran Kartı
    filament_title = "Beta PLA Matte 1.75mm Filament Ash Grey"
    assert is_valid_category_product(filament_title, "Ekran Kartı") is False
    assert is_accessory_for_category(filament_title, "Ekran Kartı") is True

    # 2. Genuine graphics cards with attached model numbers MUST be accepted
    assert is_valid_category_product("Palit RTX5060TI 16GB Oc White 128BIT Gddr7", "Ekran Kartı") is True
    assert is_valid_category_product("Asus RTX5060 8gb DUAL-RTX5060-O8G Gddr7", "Ekran Kartı") is True
    assert is_valid_category_product("MSI GeForce RTX 5090 32GB Gaming X Trio", "Ekran Kartı") is True

    # 3. Miscategorized hardware in GPU category MUST be rejected
    assert is_valid_category_product("AOC 27G50Z 27″ 260Hz Fast IPS Oyuncu Monitörü", "Ekran Kartı") is False
    assert is_valid_category_product("GamePower Nama RGB Mekanik Hot Swap Gaming Klavye", "Ekran Kartı") is False
    assert is_valid_category_product("MageGee Scout 12.000DPI Gaming Mouse", "Ekran Kartı") is False
    assert is_valid_category_product("Havit Gamenote SK772BT Bluetooth Soundbar", "Ekran Kartı") is False

    # 4. RAM and SSD validation
    assert is_valid_category_product("CRUCIAL PRO 16G (1x16G) DDR5-5600", "RAM Bellek") is True
    assert is_valid_category_product("Samsung 990 PRO 2TB PCIe 4.0 NVMe M.2 SSD", "SSD") is True



def test_vga_cables_and_accessories_rejected_for_monitor():
    """Verify that cables, stands, and mounts are rejected for Monitor category."""
    from scrapers.base import is_accessory_for_category, is_valid_category_product

    cables = [
        "Bk Gift S-LINK SL-VGA10, 15Pin, İki Ucu Erkek, 10mt, VGA Kablosu",
        "S-Link SL-HDMI20 4K Ultra HD HDMI Kablo 2 Metre",
        "Paugge Vesa Sertifikalı Displayport 1.4 Kablo 2m",
        "North Bayou NB F80 Amortisörlü 17-30'' Monitör Kolu",
        "ScreenBar E-Reading LED Monitör Işığı Lambası",
    ]
    for c in cables:
        assert is_accessory_for_category(c, "Oyuncu Monitörü") is True
        assert is_valid_category_product(c, "Oyuncu Monitörü") is False

    valid_monitors = [
        "AOC AGON PRO AG276QGS2 27″ 360Hz 1ms Fast IPS Gaming Monitör",
        'MSI 26.5" MPG 271QRX QD-OLED 360Hz 0.03ms Gaming Monitör',
        'ASUS ROG Swift PG27AQDM 27 240Hz 0.03ms OLED Oyuncu Monitörü',
    ]
    for m in valid_monitors:
        assert is_accessory_for_category(m, "Oyuncu Monitörü") is False
        assert is_valid_category_product(m, "Oyuncu Monitörü") is True
