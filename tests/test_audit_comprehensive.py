"""
Comprehensive 7-Scenario Audit Mock Test Suite.
Validates all 7 requirement areas defined in ORIGINAL_REQUEST.md & PROJECT.md:
1. Standard Price Drop & Coupons/Installments (R1.1)
2. Fake Discount Analysis & Median Calculation (R1.2)
3. Rekor Dip / All-Time Low (ATL) Rozetleri & Çapraz Mağaza Uyumu (R1.3)
4. Fiyat Hatası / Glitch / Ani Düşüş Alarmları (R1.4)
5. Hazır Sistem Parça Değişimi (Hardware Drift) (R1.5)
6. Hedef Fiyat / Sniping Alarmları & Donanım Doğrulaması (R1.6)
7. Etkileşimli Butonlar ve Kullanıcı Deneyimi (R1.7)

Guarantees 100% test isolation, dry_run safety, and zero external network calls.
"""

from datetime import datetime, timedelta
import html
import json
import pytest
import requests
from unittest.mock import MagicMock, patch

from analytics import analyze_discount, format_price_tr
from comparison_links import clean_search_query, generate_comparison_links
from database import Database
from main import PriceTrackerEngine, detect_hardware_drift
from notifier import TelegramNotifier
from scrapers.base import ParsedProduct, is_accessory_for_category
from telegram_bot import TelegramBotService


@pytest.fixture
def isolated_db(tmp_path):
    """Provides an isolated SQLite Database instance."""
    db_file = tmp_path / "audit_test.db"
    db = Database(str(db_file))
    db.init_db()
    return db


@pytest.fixture
def mock_notifier():
    """Provides a TelegramNotifier with dry_run=True and mocked network session."""
    session = MagicMock(spec=requests.Session)
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {"ok": True, "result": {"message_id": 1001}}
    mock_resp.text = '{"ok": true}'
    session.post.return_value = mock_resp
    session.get.return_value = mock_resp

    notifier = TelegramNotifier(
        bot_token="123456:AUDIT_TEST_TOKEN",
        chat_id="99887766",
        session=session,
        retry_delay=0.0,
        dry_run=True,
    )
    return notifier


# ============================================================================
# Scenario 1: Standart Fiyat Düşüş Bildirimleri & Kupon/Taksit (R1.1)
# ============================================================================
class TestScenario1_StandardPriceDropAndCouponsInstallments:
    """
    Validates standard price drop formatting, coupon net price clarity,
    universal installment guidance, and retail vs marketplace seller badges.
    """

    def test_standard_price_drop_formatting(self, mock_notifier):
        product = {
            "id": 10,
            "title": "Asus TUF Gaming VG27AQML1A 27 inç 260Hz Monitör",
            "url": "https://www.vatanbilgisayar.com/asus-tuf-vg27aqml1a.html",
            "store": "Vatan Bilgisayar",
            "category": "Monitör",
            "current_price": 14999.0,
        }
        old_price = 19999.0
        new_price = 14999.0

        rendered = mock_notifier.format_price_drop_message(
            product=product,
            old_price=old_price,
            new_price=new_price,
        )

        # Percentage calculation: (19999 - 14999) / 19999 = 25.0%
        assert "(%25.0)" in rendered
        assert "🔥 <b>SICAK FIRSAT (%25.0)</b>" in rendered
        assert "<s>19.999 TL</s>" in rendered
        assert "🔥 <b>Yeni:</b> <b>14.999 TL</b>" in rendered
        assert "(-5.000 TL, %25.0)" in rendered
        assert "🏪 <b>Vatan Bilgisayar</b> | Monitör" in rendered

    def test_coupon_formatting_net_price_prominence(self, mock_notifier):
        product = {
            "id": 11,
            "title": "Samsung Odyssey G7 28 inç 4K 144Hz Monitör",
            "url": "https://www.hepsiburada.com/samsung-odyssey-g7-pm-12345",
            "store": "Hepsiburada",
            "category": "Monitör",
            "coupon_discount": 1500.0,
            "coupon_description": "Sepette 1500 TL Kupon İndirimi",
        }
        old_price = 22000.0
        new_price = 18500.0  # Effective price after coupon

        rendered = mock_notifier.format_price_drop_message(
            product=product,
            old_price=old_price,
            new_price=new_price,
        )

        assert "🔥 <b>Net Fiyat (Kupon Dahil):</b> <b>18.500 TL</b>" in rendered
        assert "<s>22.000 TL</s>" in rendered
        assert "🎟️ <b>KUPON Avantajı:</b> -1.500 TL (Sepette 1500 TL Kupon İndirimi)" in rendered
        assert "(-3.500 TL, %15.9)" in rendered

    def test_universal_installment_guidance_over_5000_tl(self, mock_notifier):
        # 1. Hepsiburada >= 5,000 TL
        prod_hb = {
            "id": 12,
            "title": "Gainward RTX 4070 Ti Super Phantom",
            "url": "https://www.hepsiburada.com/gainward-4070-ti-super",
            "store": "Hepsiburada",
            "category": "Ekran Kartı",
        }
        msg_hb = mock_notifier.format_price_drop_message(prod_hb, old_price=36000.0, new_price=31999.0)
        assert "💳 <b>Taksit:</b> Peşin Fiyatına 3-6 Taksit" in msg_hb

        # 2. Amazon >= 5,000 TL
        prod_amz = {
            "id": 13,
            "title": "AMD Ryzen 9 9900X İşlemci",
            "url": "https://www.amazon.com.tr/dp/B0D12345",
            "store": "Amazon",
            "category": "İşlemci",
        }
        msg_amz = mock_notifier.format_price_drop_message(prod_amz, old_price=22000.0, new_price=18999.0)
        assert "💳 <b>Taksit:</b> Peşin Fiyatına 3-6 Taksit (Prime / Anlaşmalı Kartlar)" in msg_amz

        # 3. Suppress negative 'vade farksız yok' text for standard non-Wooting items
        assert "Vade farksız taksit yok" not in msg_hb
        assert "Vade farksız taksit yok" not in msg_amz

        # 4. Explicit installment_text takes precedence
        prod_custom = {
            "id": 14,
            "title": "Özel Taksitli Laptop",
            "url": "https://www.hepsiburada.com/laptop",
            "store": "Hepsiburada",
            "installment_text": "World'e Özel Peşin Fiyatına 9 Taksit",
        }
        msg_custom = mock_notifier.format_price_drop_message(prod_custom, old_price=40000.0, new_price=35000.0)
        assert "💳 <b>Taksit:</b> World'e Özel Peşin Fiyatına 9 Taksit" in msg_custom

    def test_marketplace_seller_badges(self, mock_notifier):
        # Hepsiburada: Official vs Marketplace
        assert "Hepsiburada (Resmi Satıcı) ✅" in mock_notifier._format_seller_badge("Hepsiburada", "Hepsiburada")
        badge_hb_market = mock_notifier._format_seller_badge("Hepsiburada", "Elit Teknoloji")
        assert "⚠️ <b>Satıcı:</b> Elit Teknoloji (Pazaryeri Satıcısı)" in badge_hb_market

        # Amazon: Official vs Marketplace
        assert "Amazon (Resmi Satıcı) ✅" in mock_notifier._format_seller_badge("Amazon", "Amazon.com.tr")
        badge_amz_market = mock_notifier._format_seller_badge("Amazon", "Global Fast Sales")
        assert "⚠️ <b>Satıcı:</b> Global Fast Sales (Pazaryeri Satıcısı)" in badge_amz_market

        # Trendyol: Official vs Marketplace
        assert "Trendyol (Resmi Satıcı) ✅" in mock_notifier._format_seller_badge("Trendyol", "Trendyol")
        badge_ty_market = mock_notifier._format_seller_badge("Trendyol", "Kuzey Bilişim")
        assert "⚠️ <b>Satıcı:</b> Kuzey Bilişim (Pazaryeri Satıcısı)" in badge_ty_market

        # N11, Teknosa, Idefix marketplace checks
        assert "N11 (Resmi Satıcı) ✅" in mock_notifier._format_seller_badge("N11", "N11")
        assert "(Pazaryeri Satıcısı)" in mock_notifier._format_seller_badge("N11", "Bizim Depo")
        assert "Teknosa (Resmi Satıcı) ✅" in mock_notifier._format_seller_badge("Teknosa", "Teknosa")
        assert "(Pazaryeri Satıcısı)" in mock_notifier._format_seller_badge("Teknosa", "Akın Bilişim")
        assert "Idefix (Resmi Satıcı) ✅" in mock_notifier._format_seller_badge("Idefix", "Idefix")
        assert "(Pazaryeri Satıcısı)" in mock_notifier._format_seller_badge("Idefix", "Kitap Dünyası")

        # Redundant seller badge suppression (e.g. Vatan Bilgisayar on Vatan)
        assert mock_notifier._format_seller_badge("Vatan Bilgisayar", "Vatan Bilgisayar") == ""


# ============================================================================
# Scenario 2: Sahte / Şişirilmiş İndirim Analizi (R1.2)
# ============================================================================
class TestScenario2_FakeDiscountAnalysisAndMedianCalculation:
    """
    Validates minimum history threshold, store median labeling,
    zero-diff phrasing, temporal window sanitization, and header suppression.
    """

    def test_minimum_history_threshold_under_three_points(self, isolated_db):
        prod, _, _ = isolated_db.upsert_product(
            url="https://vatan.com/new-gpu",
            title="MSI RTX 5070 Gaming Slim",
            store="Vatan",
            normal_price=38000.0,
            category="Ekran Kartı",
        )
        prod_id = prod["id"]

        # Only 1 or 2 historical entries exist
        res = analyze_discount(
            db=isolated_db,
            product_id=prod_id,
            new_price=35000.0,
            claimed_old_price=45000.0,
        )

        assert res["is_fake"] is False
        assert res["compact_badge"] == "🆕 <b>YENİ ÜRÜN:</b> Fiyat takibi başlatıldı"
        assert "SAHTE İNDİRİM" not in res["compact_badge"]
        assert "SAHTE İNDİRİM" not in res["verdict"]

    def test_store_median_distinction_on_fake_discount(self, isolated_db):
        prod, _, _ = isolated_db.upsert_product(
            url="https://hepsiburada.com/fake-deal-item",
            title="Philips Hue Lightstrip Plus 2M",
            store="Hepsiburada",
            normal_price=1500.0,
        )
        prod_id = prod["id"]

        # Insert 3 historical entries establishing median at 1,500 TL
        with isolated_db._get_connection() as conn:
            conn.execute("INSERT INTO price_history (product_id, price, campaign_name) VALUES (?, ?, ?)", (prod_id, 1500.0, "Taban"))
            conn.execute("INSERT INTO price_history (product_id, price, campaign_name) VALUES (?, ?, ?)", (prod_id, 1500.0, "P1"))
            conn.execute("INSERT INTO price_history (product_id, price, campaign_name) VALUES (?, ?, ?)", (prod_id, 1500.0, "P2"))
            conn.commit()

        # Retailer artificially hikes shelf price to 2,800 TL and advertises 'sale' at 1,750 TL
        res = analyze_discount(
            db=isolated_db,
            product_id=prod_id,
            new_price=1750.0,
            claimed_old_price=2800.0,
        )

        assert res["is_fake"] is True
        assert res["median_type"] == "store"
        assert "Mağaza medyanı: 1.500 TL" in res["compact_badge"]
        assert "Normalden pahalı (+250 TL)" in res["compact_badge"]
        assert "normal mağaza medyanına" in res["verdict"]

    def test_zero_diff_phrasing_when_price_equals_median(self, isolated_db):
        prod, _, _ = isolated_db.upsert_product(
            url="https://vatan.com/zero-diff-item",
            title="Logitech G Pro X Superlight 2",
            store="Vatan",
            normal_price=4500.0,
        )
        prod_id = prod["id"]

        # 3 points establishing exact median at 4,500 TL
        with isolated_db._get_connection() as conn:
            conn.execute("INSERT INTO price_history (product_id, price, campaign_name) VALUES (?, ?, ?)", (prod_id, 4500.0, "M1"))
            conn.execute("INSERT INTO price_history (product_id, price, campaign_name) VALUES (?, ?, ?)", (prod_id, 4500.0, "M2"))
            conn.execute("INSERT INTO price_history (product_id, price, campaign_name) VALUES (?, ?, ?)", (prod_id, 4500.0, "M3"))
            conn.commit()

        # Retailer claims fake drop from 6,000 TL to 4,500 TL (exact median, diff = 0)
        res = analyze_discount(
            db=isolated_db,
            product_id=prod_id,
            new_price=4500.0,
            claimed_old_price=6000.0,
        )

        assert res["is_fake"] is True
        assert "Normal medyan fiyatta" in res["compact_badge"]
        assert "(0 TL)" not in res["compact_badge"]
        assert "+0 TL" not in res["compact_badge"]
        assert "Liste fiyatı suni olarak yüksek tutulmuş, ürün standart medyan seviyesinde." in res["verdict"]

    def test_temporal_window_no_self_referencing_today(self, isolated_db):
        now = datetime.now()
        prod, _, _ = isolated_db.upsert_product(
            url="https://vatan.com/temporal-item",
            title="Kingston Fury Beast 32GB DDR5",
            store="Vatan",
            normal_price=3500.0,
        )
        prod_id = prod["id"]

        # Insert 3 historical entries 10 days ago at 3,500 TL
        date_10d_ago = (now - timedelta(days=10)).isoformat()
        with isolated_db._get_connection() as conn:
            conn.execute("INSERT INTO price_history (product_id, price, recorded_at) VALUES (?, ?, ?)", (prod_id, 4000.0, date_10d_ago))
            conn.execute("INSERT INTO price_history (product_id, price, recorded_at) VALUES (?, ?, ?)", (prod_id, 3800.0, date_10d_ago))
            conn.execute("INSERT INTO price_history (product_id, price, recorded_at) VALUES (?, ?, ?)", (prod_id, 3500.0, date_10d_ago))
            # Current snapshot inserted just now
            conn.execute("INSERT INTO price_history (product_id, price, recorded_at) VALUES (?, ?, ?)", (prod_id, 3200.0, now.isoformat()))
            conn.commit()

        res = analyze_discount(
            db=isolated_db,
            product_id=prod_id,
            new_price=3200.0,
            claimed_old_price=4000.0,
            exclude_current=True,
        )

        # Must not self-reference current record as 'Bugün' or '0 gün önce'
        assert "0 gün önce" not in res["compact_badge"]
        assert "Bugün" not in res["compact_badge"]
        assert "Tüm zamanların en ucuzu!" in res["compact_badge"]

    def test_header_suppression_when_is_fake_is_true(self, mock_notifier):
        prod = {
            "id": 15,
            "title": "Şişirilmiş Fiyatlı Kulaklık",
            "url": "https://vatan.com/kulaklik",
            "store": "Vatan",
            "category": "Kulaklık",
        }
        fake_analysis = {
            "is_fake": True,
            "median_price": 2000.0,
            "compact_badge": "⚠️ <b>SAHTE İNDİRİM:</b> Normal medyan fiyatta | Mağaza medyanı: 2.000 TL",
        }

        # Even with a 30% saving that would normally trigger Tier 2 or Hot Deal:
        msg = mock_notifier.format_price_drop_message(
            product=prod,
            old_price=3000.0,
            new_price=2100.0,
            fake_analysis=fake_analysis,
        )

        assert "⚠️ <b>[ŞÜPHELİ / SUNİ İNDİRİM UYARISI]</b>" in msg
        assert "🔥 <b>SICAK FIRSAT" not in msg
        assert "🚨 <b>[FİYAT HATASI" not in msg


# ============================================================================
# Scenario 3: Rekor Dip / ATL Rozetleri & Çapraz Mağaza Uyumu (R1.3)
# ============================================================================
class TestScenario3_ATLVsStoreLowAndSuffixPreservation:
    """
    Validates cross-store ATL downgrade when competitor is cheaper/equal,
    and cross-store model token suffix preservation (Ti, XT, Super, GRE).
    """

    def test_cross_store_atl_downgrade_when_competitor_is_cheaper_or_equal(self, mock_notifier):
        prod = {
            "id": 20,
            "title": "Zotac Gaming GeForce RTX 4070 Twin Edge 12GB",
            "url": "https://vatan.com/zotac-4070",
            "store": "Vatan",
            "category": "Ekran Kartı",
        }

        # Case A: Competitor (Hepsiburada) is cheaper at 21,500 TL
        cross_matches_cheaper = [
            {"store": "Hepsiburada", "price": 21500.0, "title": "Zotac RTX 4070 12GB"},
            {"store": "İtopya", "price": 23500.0, "title": "Zotac RTX 4070 12GB"},
        ]
        fake_analysis_atl = {
            "is_fake": False,
            "compact_badge": "🏆 <b>REKOR DİP:</b> Tüm zamanların en ucuzu!",
        }
        msg_a = mock_notifier.format_price_drop_message(
            product=prod,
            old_price=25000.0,
            new_price=22000.0,
            is_all_time_low=True,
            cross_store_matches=cross_matches_cheaper,
            fake_analysis=fake_analysis_atl,
        )
        assert "🏪 <b>VATAN DİP FİYATI</b>" in msg_a
        assert "🔥 <b>TÜM ZAMANLARIN EN DİP FİYATI (ATL)</b>" not in msg_a
        assert "🏷️ <b>MAĞAZA DİBİ:</b> Vatan'daki en düşük fiyat!" in msg_a
        assert "Piyasada daha uygun: Hepsiburada 21.500 TL" in msg_a

        # Case B: Competitor (Tebilon) is equal within 0.50 TL tolerance (22,000.40 TL)
        cross_matches_equal = [
            {"store": "Tebilon", "price": 22000.40, "title": "Zotac RTX 4070 12GB"}
        ]
        msg_b = mock_notifier.format_price_drop_message(
            product=prod,
            old_price=25000.0,
            new_price=22000.0,
            is_all_time_low=True,
            cross_store_matches=cross_matches_equal,
            fake_analysis=fake_analysis_atl,
        )
        assert "🏪 <b>VATAN DİP FİYATI</b>" in msg_b
        assert "🔥 <b>TÜM ZAMANLARIN EN DİP FİYATI (ATL)</b>" not in msg_b

        # Case C: All competitors are more expensive (True Market ATL)
        cross_matches_pricier = [
            {"store": "İtopya", "price": 24000.0, "title": "Zotac RTX 4070 12GB"}
        ]
        msg_c = mock_notifier.format_price_drop_message(
            product=prod,
            old_price=25000.0,
            new_price=22000.0,
            is_all_time_low=True,
            cross_store_matches=cross_matches_pricier,
            fake_analysis=fake_analysis_atl,
        )
        assert "🔥 <b>TÜM ZAMANLARIN EN DİP FİYATI (ATL)</b>" in msg_c
        assert "🏪 <b>VATAN DİP FİYATI</b>" not in msg_c

    def test_cross_store_model_token_suffix_preservation(self, isolated_db):
        # Insert distinct hardware variants across stores
        isolated_db.upsert_product(
            url="https://vatan.com/4070-base",
            title="Asus Dual GeForce RTX 4070 12GB OC",
            store="Vatan",
            normal_price=23000.0,
            category="Ekran Kartı",
        )
        isolated_db.upsert_product(
            url="https://tebilon.com/4070-super",
            title="Galax GeForce RTX 4070 SUPER 12GB 1-Click OC",
            store="Tebilon",
            normal_price=26500.0,
            category="Ekran Kartı",
        )
        isolated_db.upsert_product(
            url="https://itopya.com/4070-ti",
            title="MSI GeForce RTX 4070 Ti Ventus 3X 12GB",
            store="İtopya",
            normal_price=30000.0,
            category="Ekran Kartı",
        )
        isolated_db.upsert_product(
            url="https://incehesap.com/4070-ti-super",
            title="Gigabyte GeForce RTX 4070 Ti Super Windforce 16GB",
            store="İncehesap",
            normal_price=34000.0,
            category="Ekran Kartı",
        )

        # 1. RTX 4070 Ti Super search must match ONLY RTX 4070 Ti Super
        matches_ti_super = isolated_db.find_cross_store_prices(
            title="Gainward Panther RTX 4070 Ti Super 16GB",
            current_store="GamingGen",
            category="Ekran Kartı",
        )
        assert len(matches_ti_super) == 1
        assert matches_ti_super[0]["store"] == "İncehesap"
        assert "Ti Super" in matches_ti_super[0]["title"]

        # 2. Base RTX 4070 search must match ONLY Base RTX 4070
        matches_base = isolated_db.find_cross_store_prices(
            title="Palit GeForce RTX 4070 Dual 12GB",
            current_store="GamingGen",
            category="Ekran Kartı",
        )
        assert len(matches_base) == 1
        assert matches_base[0]["store"] == "Vatan"
        assert "SUPER" not in matches_base[0]["title"]
        assert "Ti" not in matches_base[0]["title"]

        # 3. Radeon GRE vs XT vs XTX suffix preservation
        isolated_db.upsert_product(
            url="https://vatan.com/7900-gre",
            title="Sapphire Pulse AMD Radeon RX 7900 GRE 16GB",
            store="Vatan",
            normal_price=23000.0,
            category="Ekran Kartı",
        )
        isolated_db.upsert_product(
            url="https://itopya.com/7900-xt",
            title="XFX Speedster MERC310 AMD Radeon RX 7900 XT 20GB",
            store="İtopya",
            normal_price=30000.0,
            category="Ekran Kartı",
        )
        matches_gre = isolated_db.find_cross_store_prices(
            title="PowerColor Fighter Radeon RX 7900 GRE 16GB",
            current_store="GamingGen",
            category="Ekran Kartı",
        )
        assert len(matches_gre) == 1
        assert matches_gre[0]["store"] == "Vatan"
        assert "GRE" in matches_gre[0]["title"]


# ============================================================================
# Scenario 4: Fiyat Hatası / Glitch / Ani Düşüş Alarmları (R1.4)
# ============================================================================
class TestScenario4_GlitchGuardAndAccessoryFiltering:
    """
    Validates glitch threshold synchronization (Tier 3 requires saving >= 1000 TL),
    and accessory immunity across GPU and Monitor categories.
    """

    def test_glitch_threshold_requires_minimum_1000_tl_savings(self, tmp_path):
        config_file = tmp_path / "config_glitch.yaml"
        config_file.write_text("telegram:\n  bot_token: ''\n  chat_id: ''\npriority_keywords: []\ntarget_alerts: []\ncategories: []\nproducts: []\n", encoding="utf-8")
        db_file = tmp_path / "glitch.db"
        engine = PriceTrackerEngine(config_path=str(config_file), db_path=str(db_file))

        # Cheap accessory / item: 80 TL dropping to 48 TL (40% discount, 32 TL savings)
        # Must NOT qualify as glitch or hot deal!
        is_qual, is_vip = engine.is_qualified_discount(
            title="Type-C to USB Kablo 1M",
            url="https://vatan.com/cable",
            old_price=80.0,
            new_price=48.0,
        )
        assert is_qual is False
        assert is_vip is False
        assert TelegramNotifier.get_alert_tier(saving_tl=32.0, discount_pct=40.0) != 3

        # High-value item: 6,000 TL dropping to 3,600 TL (40% discount, 2,400 TL savings >= 1,000 TL)
        is_qual_high, _ = engine.is_qualified_discount(
            title="Corsair RM850x 850W PSU",
            url="https://vatan.com/psu",
            old_price=6000.0,
            new_price=3600.0,
        )
        assert is_qual_high is True
        assert TelegramNotifier.get_alert_tier(saving_tl=2400.0, discount_pct=40.0) == 3

    def test_accessory_and_category_isolation_in_peer_benchmarks(self, isolated_db):
        # 1. GPU category: Bracket vs genuine GPU
        isolated_db.upsert_product(
            url="https://vatan.com/bracket-4090",
            title="Cooler Master ARGB Universal GPU Destek Braket RTX 4090",
            store="Vatan",
            normal_price=1100.0,
            category="Ekran Kartı",
        )
        isolated_db.upsert_product(
            url="https://itopya.com/gpu-4090-real",
            title="ASUS TUF Gaming GeForce RTX 4090 OC 24GB",
            store="İtopya",
            normal_price=82000.0,
            category="Ekran Kartı",
        )

        # Accessory search must return None
        assert isolated_db.find_peer_benchmark("DeepCool GPU Tutucu Destek Bracket RTX 4090", category="Ekran Kartı") is None

        # Genuine GPU search must benchmark against ASUS RTX 4090 (82,000 TL), NEVER against the 1,100 TL bracket!
        bench_gpu = isolated_db.find_peer_benchmark("MSI GeForce RTX 4090 Suprim X", category="Ekran Kartı")
        assert bench_gpu is not None
        assert bench_gpu["min_price"] == 82000.0

        # 2. Monitor category: Monitor arm / cable vs genuine monitor via is_accessory_for_category
        arm_title = "North Bayou F80 Amortisörlü Gazlı Monitör Kolu 17-30 inç"
        cable_title = "Paugge Vesa Sertifikalı Displayport 1.4 Kablo 2m"
        real_monitor_title = "AOC 24G2SPU 23.8 inç 165Hz IPS Gaming Monitör"

        assert is_accessory_for_category(arm_title, "Monitör") is True
        assert is_accessory_for_category(cable_title, "Monitör") is True
        assert is_accessory_for_category(real_monitor_title, "Monitör") is False


# ============================================================================
# Scenario 5: Hazır Sistem Parça Değişimi (Hardware Drift) (R1.5)
# ============================================================================
class TestScenario5_PrebuiltHardwareDriftAndPriceReset:
    """
    Validates prebuilt hardware drift detection, price history reset,
    title updating, and prevention of false discount alarms.
    """

    def test_prebuilt_hardware_drift_purges_history_and_resets_baseline(self, isolated_db):
        url = "https://www.itopya.com/vanguard-prebuilt"
        prod, _, _ = isolated_db.upsert_product(
            url=url,
            title="Vanguard Gaming PC - RTX 5070 / Ryzen 7 7800X3D",
            store="İtopya",
            normal_price=64000.0,
            hardware_spec={"gpu": "RTX 5070", "cpu": "Ryzen 7 7800X3D", "ssd": "1TB SSD"},
            category="Hazır Sistem",
        )
        prod_id = prod["id"]

        # Accumulate multiple historical price entries at 64k, 63k, 62k
        with isolated_db._get_connection() as conn:
            conn.execute("INSERT INTO price_history (product_id, price, campaign_name) VALUES (?, ?, ?)", (prod_id, 63000.0, "İndirim 1"))
            conn.execute("INSERT INTO price_history (product_id, price, campaign_name) VALUES (?, ?, ?)", (prod_id, 62000.0, "İndirim 2"))
            conn.commit()
        assert len(isolated_db.get_product_history(prod_id)) == 3

        # Component drift: Downgraded to RTX 5060 and Ryzen 5 7500F with lower price (42,000 TL)
        new_spec = {"gpu": "RTX 5060", "cpu": "Ryzen 5 7500F", "ssd": "512GB SSD"}
        new_title = "Vanguard Gaming PC - RTX 5060 / Ryzen 5 7500F"

        success = isolated_db.update_hardware_spec(
            url=url,
            spec=new_spec,
            reset_lowest=True,
            new_price=42000.0,
            new_title=new_title,
        )
        assert success is True

        # Assert product row has been cleanly updated
        updated_prod = isolated_db.get_product_by_id(prod_id)
        assert updated_prod["title"] == new_title
        assert updated_prod["current_price"] == 42000.0
        assert updated_prod["lowest_price"] == 42000.0

        # Assert all 64k history was purged and replaced with a single clean baseline
        history = isolated_db.get_product_history(prod_id)
        assert len(history) == 1
        assert history[0]["price"] == 42000.0
        assert history[0]["campaign_name"] == "DONANIM_GUNCELLEMESI_TABAN"

    def test_downgrade_does_not_trigger_false_discount_alarm(self, tmp_path, mock_notifier):
        config_file = tmp_path / "config_drift.yaml"
        config_file.write_text("telegram:\n  bot_token: ''\n  chat_id: ''\npriority_keywords: []\ntarget_alerts: []\ncategories: []\nproducts: []\n", encoding="utf-8")
        db_file = tmp_path / "drift_engine.db"
        engine = PriceTrackerEngine(config_path=str(config_file), db_path=str(db_file))
        engine.notifier = mock_notifier
        engine.is_baseline_run = False

        # First scrape: RTX 5070 prebuilt at 65,000 TL
        p1 = ParsedProduct(
            url="https://gaming.gen.tr/ares-pc",
            title="ARES-5070 AMD Ryzen 7 7800X3D RTX 5070 Hazır Sistem",
            normal_price=65000.0,
            is_in_stock=True,
        )
        stats = {"price_drops": 0, "new_products": 0, "restocks": 0, "scanned_products": 0}
        engine._process_product(p1, category="Hazır Sistem", stats=stats, is_detail_page=True)

        # Clear cycle cache to simulate subsequent scanning cycle
        engine._cycle_seen_prices.clear()

        # Store silently downgrades parts to RTX 5060 and sets price to 45,000 TL
        p2 = ParsedProduct(
            url="https://gaming.gen.tr/ares-pc",
            title="ARES-5060 AMD Ryzen 5 7500F RTX 5060 Hazır Sistem",
            normal_price=45000.0,
            is_in_stock=True,
        )
        engine._process_product(p2, category="Hazır Sistem", stats=stats, is_detail_page=True)

        # Verify that price_drops did NOT increment (hardware drift was caught and handled)
        assert stats["price_drops"] == 0

        # Verify captured drift message in dry-run notifier
        drift_msgs = [m for m in mock_notifier.sent_messages if "HAZIR SİSTEM PARÇA DEĞİŞİMİ TESPİT EDİLDİ" in m.get("text", "")]
        assert len(drift_msgs) == 1
        d_text = drift_msgs[0]["text"]
        assert "Eski konfigürasyon fiyat geçmişi sıfırlandı" in d_text
        assert "ARES-5060" in d_text


# ============================================================================
# Scenario 6: Hedef Fiyat / Sniping Alarmları & Donanım Doğrulaması (R1.6)
# ============================================================================
class TestScenario6_SnipingSpecVerificationAndMarketingMismatch:
    """
    Validates marketing title vs actual parsed hardware contradiction warnings,
    and accessory shield for GPU target sniping alerts.
    """

    def test_marketing_title_contradicts_actual_gpu_warning(self, mock_notifier):
        # Prebuilt PC marketing title proclaims RTX 4080, but internal spec reveals RTX 4060
        prod = {
            "id": 50,
            "title": "SUPER DRAGON-4080 AMD Ryzen 5 7500F OEM Gaming PC",
            "url": "https://itopya.com/super-dragon",
            "store": "İtopya",
            "category": "Hazır Sistem",
            "current_price": 24999.0,
            "hardware_spec": {
                "gpu": "RTX 4060",
                "cpu": "Ryzen 5 7500F",
                "ram": "16GB",
                "ssd": "512GB",
            },
        }
        target_rule = {
            "keyword": "4060",
            "max_price": 26000.0,
            "label": "RTX 4060 Hazır Sistem Avcısı",
        }

        mock_notifier.send_target_hit(product=prod, target_rule=target_rule)

        sent_target_hits = [m for m in mock_notifier.sent_messages if "HEDEF FİYAT ALARMI YAKALANDI" in m.get("text", "")]
        assert len(sent_target_hits) == 1
        alert_text = sent_target_hits[0]["text"]

        # Must flag explicit contradiction warning
        assert "⚠️ <b>DİKKAT:</b> Başlıktaki model adı ile gerçek GPU (RTX 4060) farklıdır!" in alert_text
        assert "GPU: RTX 4060 | CPU: Ryzen 5 7500F" in alert_text
        assert "24.999 TL" in alert_text

    def test_sniping_accessory_shield_prevents_false_target_alerts(self, tmp_path, mock_notifier):
        config_file = tmp_path / "config_sniping.yaml"
        config_file.write_text("""
telegram:
  bot_token: ''
  chat_id: ''
priority_keywords: []
target_alerts:
  - keyword: "4080"
    max_price: 35000.0
    label: "RTX 4080 Sniping"
  - keyword: "7900"
    max_price: 28000.0
    label: "RX 7900 Sniping"
categories: []
products: []
""", encoding="utf-8")
        db_file = tmp_path / "sniping.db"
        engine = PriceTrackerEngine(config_path=str(config_file), db_path=str(db_file))
        engine.notifier = mock_notifier
        engine.ui = MagicMock()
        stats = {"price_drops": 0, "new_products": 0, "restocks": 0, "scanned_products": 0}

        # 1. RTX 4080 Bracket (Accessory at 950 TL)
        bracket_4080 = ParsedProduct(
            url="https://vatan.com/bracket-4080",
            title="Lian Li GB-001 RTX 4080 Ekran Kartı Tutucu Destek Bracket",
            normal_price=950.0,
            is_in_stock=True,
        )
        engine._process_product(bracket_4080, category="Ekran Kartı", stats=stats, is_detail_page=True)

        # 2. RX 7900 Riser Cable (Accessory at 1,500 TL)
        cable_7900 = ParsedProduct(
            url="https://vatan.com/riser-7900",
            title="Thermaltake TT Premium PCIe 4.0 RX 7900 Uyumlu Riser Kablo 300mm",
            normal_price=1500.0,
            is_in_stock=True,
        )
        engine._process_product(cable_7900, category="Ekran Kartı", stats=stats, is_detail_page=True)

        # Neither accessory may trigger target hit alerts
        target_messages = [m for m in mock_notifier.sent_messages if "HEDEF FİYAT ALARMI YAKALANDI" in m.get("text", "")]
        assert len(target_messages) == 0


# ============================================================================
# Scenario 7: Etkileşimli Butonlar ve Kullanıcı Deneyimi (R1.7)
# ============================================================================
class TestScenario7_InteractiveButtonsAndBotUX:
    """
    Validates interactive inline keyboards (GPU & CPU Akakçe buttons),
    mute/unmute callback UX (alert popup, button toggle, zero chat spam),
    chart callback store purchase links, URL escaping, and dry-run safety.
    """

    def test_interactive_deal_keyboard_includes_gpu_and_cpu_buttons(self, mock_notifier):
        spec = {
            "gpu": "RTX 5080",
            "cpu": "Ryzen 9 9900X3D",
            "ram": "32GB",
            "ssd": "2TB",
        }
        keyboard = mock_notifier.create_deal_keyboard(
            product_url="https://itopya.com/godlike-pc",
            product_id=77,
            title="Godlike PC AMD Ryzen 9 9900X3D RTX 5080",
            category="Hazır Sistem",
            hardware_spec=spec,
        )

        rows = keyboard["inline_keyboard"]
        # Row 0: Mute & Chart
        assert rows[0][0]["callback_data"] == "mute:77"
        assert rows[0][1]["callback_data"] == "chart:77"

        # Row 1: Akakçe & Cimri general product search
        assert rows[1][0]["text"] == "🔍 Akakçe"
        assert rows[1][1]["text"] == "⚖️ Cimri"

        # Row 2: Dedicated GPU & CPU component search buttons
        assert rows[2][0]["text"] == "🎮 RTX 5080 Fiyatı (Akakçe)"
        assert "RTX+5080" in rows[2][0]["url"]
        assert rows[2][1]["text"] == "🧠 Ryzen 9 9900X3D Fiyatı (Akakçe)"
        assert "Ryzen+9+9900X3D" in rows[2][1]["url"]

        # Final Row: Store link (Ergonomic mobile thumb reach)
        assert rows[3][0]["text"] == "🛒 Ürüne Git"
        assert rows[3][0]["url"] == "https://itopya.com/godlike-pc"

    def test_mute_callback_popup_and_dynamic_toggle_zero_spam(self, isolated_db, mock_notifier):
        bot = TelegramBotService(notifier=mock_notifier, db=isolated_db)
        prod, _, _ = isolated_db.upsert_product(
            url="https://vatan.com/mute-target",
            title="Susturulacak Monitör",
            store="Vatan",
            normal_price=12000.0,
        )
        prod_id = prod["id"]
        assert prod["is_muted"] == 0

        mute_query = {
            "id": "cb_query_mute_88",
            "from": {"id": 99887766},
            "data": f"mute:{prod_id}",
            "message": {
                "message_id": 555,
                "chat": {"id": 99887766},
                "reply_markup": {
                    "inline_keyboard": [
                        [{"text": "🔕 Bu Ürünü Sustur", "callback_data": f"mute:{prod_id}"}],
                        [{"text": "🛒 Ürüne Git", "url": "https://vatan.com/mute-target"}],
                    ]
                },
            },
        }

        with patch.object(bot, "answer_callback_query") as mock_answer, \
             patch.object(bot, "edit_message_reply_markup") as mock_edit:
            bot.process_callback_query(mute_query)

            # 1. Answer callback with show_alert=True
            mock_answer.assert_called_once_with("cb_query_mute_88", text="Ürün sessize alındı 🔕", show_alert=True)
            # 2. Zero chat spam: send_message was NOT called
            assert len([m for m in mock_notifier.sent_messages if m.get("type") == "message"]) == 0
            # 3. Dynamic toggle: button toggled to unmute
            mock_edit.assert_called_once()
            called_kb = mock_edit.call_args[1]["reply_markup"]["inline_keyboard"]
            assert called_kb[0][0]["text"] == "🔔 Sesi Aç"
            assert called_kb[0][0]["callback_data"] == f"unmute:{prod_id}"
            # 4. DB persisted
            assert isolated_db.get_product_by_id(prod_id)["is_muted"] == 1

        # Test subsequent unmute callback
        unmute_query = {
            "id": "cb_query_unmute_88",
            "from": {"id": 99887766},
            "data": f"unmute:{prod_id}",
            "message": {
                "message_id": 555,
                "chat": {"id": 99887766},
                "reply_markup": {
                    "inline_keyboard": [
                        [{"text": "🔔 Sesi Aç", "callback_data": f"unmute:{prod_id}"}],
                    ]
                },
            },
        }
        with patch.object(bot, "answer_callback_query") as mock_answer_unmute, \
             patch.object(bot, "edit_message_reply_markup") as mock_edit_unmute:
            bot.process_callback_query(unmute_query)
            mock_answer_unmute.assert_called_once_with("cb_query_unmute_88", text="Ürün bildirimleri açıldı 🔔", show_alert=True)
            called_kb2 = mock_edit_unmute.call_args[1]["reply_markup"]["inline_keyboard"]
            assert called_kb2[0][0]["text"] == "🔕 Bu Ürünü Sustur"
            assert called_kb2[0][0]["callback_data"] == f"mute:{prod_id}"
            assert isolated_db.get_product_by_id(prod_id)["is_muted"] == 0

    def test_chart_callback_includes_store_link_button(self, isolated_db, mock_notifier):
        bot = TelegramBotService(notifier=mock_notifier, db=isolated_db)
        prod, _, _ = isolated_db.upsert_product(
            url="https://www.hepsiburada.com/chart-item",
            title="Grafikli Monitör",
            store="Hepsiburada",
            normal_price=15000.0,
        )
        prod_id = prod["id"]
        with isolated_db._get_connection() as conn:
            conn.execute("INSERT INTO price_history (product_id, price, campaign_name) VALUES (?, ?, ?)", (prod_id, 14000.0, "İndirim"))
            conn.commit()

        chart_query = {
            "id": "cb_chart_10",
            "from": {"id": 99887766},
            "data": f"chart:{prod_id}",
        }

        with patch.object(bot, "answer_callback_query") as mock_answer, \
             patch("telegram_bot.generate_price_chart", return_value=b"FAKE_PNG_BYTES"):
            bot.process_callback_query(chart_query)
            mock_answer.assert_called_once_with("cb_chart_10", text="Fiyat grafiği hazırlanıyor 📊")

            # Check sent photo in dry-run notifier
            photos = [m for m in mock_notifier.sent_messages if m.get("type") == "photo"]
            assert len(photos) == 1
            photo_payload = photos[0]
            assert "Fiyat Değişim Geçmişi" in photo_payload["caption"]
            reply_kb = photo_payload["reply_markup"]["inline_keyboard"]
            assert reply_kb[0][0]["text"] == "🛒 Hepsiburada'da Gör"
            assert reply_kb[0][0]["url"] == "https://www.hepsiburada.com/chart-item"

    def test_url_attribute_safety_and_escaping(self, isolated_db, mock_notifier):
        bot = TelegramBotService(notifier=mock_notifier, db=isolated_db)
        malicious_url = 'https://store.com/item?id=42&search="test"&attack=<script>alert(1)</script>'
        isolated_db.upsert_product(
            url=malicious_url,
            title="Safe Escaped Item",
            store="Store",
            normal_price=1000.0,
            campaign_price=800.0,
        )

        escaped_expected = html.escape(malicious_url, quote=True)

        # 1. /liste command
        resp_liste = bot.handle_message("99887766", "/liste")
        assert f'<a href="{escaped_expected}">' in resp_liste
        assert "<script>" not in resp_liste

        # 2. /firsatlar command
        resp_firsat = bot.handle_message("99887766", "/firsatlar")
        assert f'<a href="{escaped_expected}">' in resp_firsat
        assert "<script>" not in resp_firsat

    def test_dry_run_invariant_zero_external_network_calls(self):
        # A mock session whose .post and .get would raise an exception if invoked
        exploding_session = MagicMock()
        exploding_session.post.side_effect = AssertionError("EXTERNAL NETWORK POST CALLED IN DRY RUN!")
        exploding_session.get.side_effect = AssertionError("EXTERNAL NETWORK GET CALLED IN DRY RUN!")

        dry_notifier = TelegramNotifier(
            bot_token="test_token",
            chat_id="123456",
            session=exploding_session,
            dry_run=True,
        )

        assert dry_notifier.is_configured() is True

        # Send text message
        res_msg = dry_notifier.send_message("<b>Dry run test</b>", parse_mode="HTML")
        assert res_msg is True
        assert len(dry_notifier.sent_messages) == 1
        assert dry_notifier.sent_messages[0]["text"] == "<b>Dry run test</b>"

        # Send photo
        res_photo = dry_notifier.send_photo(photo_bytes=b"fake_image", caption="Dry photo")
        assert res_photo is True
        assert len(dry_notifier.sent_messages) == 2
        assert dry_notifier.sent_messages[1]["caption"] == "Dry photo"

        # Exploding session was never touched
        exploding_session.post.assert_not_called()
        exploding_session.get.assert_not_called()
