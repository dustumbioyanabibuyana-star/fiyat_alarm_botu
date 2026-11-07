"""
Birim Testleri: Ana Motor Entegrasyonu & Donanım Sapma Kalkanı (`test_engine_hardware_drift.py`)
Faz: Prebuilt Hardware Drift & Comparison - Task 5

Test Senaryoları:
1. Hazır sistem GPU downgrade/swap (5070 -> 5060) sahte fiyat düşüş alarmını engeller ve send_hardware_drift tetikler.
2. Hazır sistem CPU değişimi (i7 14700F -> i5 14400F) ile sahte fiyat düşüş alarmı engellenir.
3. Çoklu bileşen değişimi (GPU, RAM, SSD) toplu olarak tespit edilir ve taban fiyat sıfırlanır.
4. Donanım değişimi olmayan gerçek indirimde normal send_price_drop tetiklenir ve hardware_spec iletilir.
5. Veritabanında hardware_spec bulunmayan eski kayıtlarda başlıktan donanım çözümlenerek drift tespit edilir.
6. İlk taramada (baseline) donanım özellikleri ayrıştırılır ve veritabanına kaydedilir, drift tetiklenmez.
7. Anti-Phantom gate ile kategori kartından gelen GPU değişimi canlı sayfada doğrulanıp drift kalkanı devreye girer.
8. Fiyatı değişmeyen ancak donanımı düşürülen sistemde hızlı geçiş (fast-path) engellenip drift uyarısı verilir.
9. Donanım içermeyen kategorilerde (ör. Fare, Klavye) drift kontrolü indirimleri engellemez.
"""

import json
from unittest.mock import MagicMock, patch
import pytest
import yaml

from fiyat_alarm_botu.database import Database
from fiyat_alarm_botu.main import PriceTrackerEngine
from fiyat_alarm_botu.scrapers.base import ParsedProduct


@pytest.fixture
def temp_config_file(tmp_path):
    """Geçici test konfigürasyon dosyası oluşturur."""
    config_data = {
        "telegram": {
            "bot_token": "123456:ABC-DEF1234ghIkl-zyx57W2v1u123ew11",
            "chat_id": "987654321",
        },
        "settings": {
            "interval_seconds": 60,
            "min_discount_tl": 500.0,
            "min_discount_percent": 3.0,
            "request_timeout_seconds": 5,
        },
        "categories": [
            {
                "url": "https://www.itopya.com/hazir-sistemler/",
                "category": "Hazır Sistem",
            }
        ],
        "products": [],
    }
    cfg_file = tmp_path / "test_config.yaml"
    with open(cfg_file, "w", encoding="utf-8") as f:
        yaml.safe_dump(config_data, f)
    return str(cfg_file)


@pytest.fixture
def temp_db(tmp_path):
    """Testler için temiz ve izole SQLite veritabanı döner."""
    db_path = str(tmp_path / "test_drift_engine.db")
    db = Database(db_path)
    db.init_db()
    return db


@pytest.fixture
def engine(temp_config_file, temp_db):
    """Hazır yapılandırılmış PriceTrackerEngine döner."""
    eng = PriceTrackerEngine(config_path=temp_config_file, db=temp_db)
    eng.is_baseline_run = False
    return eng


class TestEngineHardwareDriftShield:
    """Hazır sistem donanım sapma tespiti ve sahte indirim engelleme testleri."""

    def test_gpu_downgrade_prevents_fake_price_drop_and_triggers_drift_alert(self, engine, temp_db):
        """
        Kritik Senaryo:
        RTX 5070 hazır sistem 65.000 TL iken, satıcı kasayı RTX 5060 ile değiştirip 48.000 TL yaptı.
        Fiyat 17.000 TL düşmüş görünse de bu gerçek bir indirim değil, donanım downgrade'idir.
        Motor:
        1. send_price_drop çağırmamalıdır (sahte indirim alarmı engellenmeli).
        2. send_hardware_drift çağırmalıdır.
        3. update_hardware_spec ile taban fiyatı 48.000 TL'ye sıfırlamalıdır.
        """
        url = "https://www.itopya.com/apex-titan-gaming-pc.html"
        initial_spec = {
            "gpu": "RTX 5070",
            "cpu": "Ryzen 7 7800X3D",
            "ram": "32GB",
            "ssd": "1TB SSD",
        }
        temp_db.upsert_product(
            url=url,
            title="Apex Titan AMD Ryzen 7 7800X3D RTX 5070 32GB 1TB SSD Hazır Sistem",
            store="İtopya",
            normal_price=65000.0,
            is_in_stock=True,
            category="Hazır Sistem",
            hardware_spec=initial_spec,
        )

        downgraded = ParsedProduct(
            url=url,
            title="Apex Titan AMD Ryzen 7 7800X3D RTX 5060 32GB 1TB SSD Hazır Sistem",
            normal_price=48000.0,
            is_in_stock=True,
        )

        stats = {
            "scanned_categories": 0,
            "scanned_products": 0,
            "price_drops": 0,
            "new_products": 0,
            "restocks": 0,
            "errors": 0,
        }

        with patch.object(engine.notifier, "send_price_drop") as mock_send_drop, \
             patch.object(engine.notifier, "send_hardware_drift", return_value=True) as mock_send_drift:

            engine._process_product(
                downgraded,
                category="Hazır Sistem",
                stats=stats,
                is_detail_page=True,
            )

            # Sahte indirim alarmı engellenmeli!
            mock_send_drop.assert_not_called()
            assert stats["price_drops"] == 0

            # Donanım sapma alarmı gönderilmeli!
            mock_send_drift.assert_called_once()
            call_args = mock_send_drift.call_args[0]
            prod_arg, old_s, new_s, changes, new_price = call_args

            assert old_s.get("gpu") == "RTX 5070"
            assert new_s.get("gpu") == "RTX 5060"
            assert any("RTX 5070" in c and "RTX 5060" in c for c in changes)
            assert new_price == 48000.0
            assert mock_send_drift.call_args.kwargs.get("old_price") == 65000.0

            # Veritabanında taban fiyat sıfırlanmış olmalı
            saved = temp_db.get_product_by_url(url)
            assert saved["current_price"] == 48000.0
            assert saved["lowest_price"] == 48000.0
            saved_spec = json.loads(saved["hardware_spec"]) if isinstance(saved["hardware_spec"], str) else saved["hardware_spec"]
            assert saved_spec.get("gpu") == "RTX 5060"

            # price_history tablosunda DONANIM_GUNCELLEMESI_TABAN kaydı olmalı
            hist = temp_db.get_product_history(saved["id"])
            assert any(h["campaign_name"] in ("DONANIM_GUNCELLEMESI", "DONANIM_GUNCELLEMESI_TABAN") for h in hist)

    def test_cpu_swap_triggers_hardware_drift_and_blocks_discount(self, engine, temp_db):
        """İşlemci değişimi (i7 14700F -> i5 14400F) ile oluşan fiyat düşüşünde sapma tespit edilir."""
        url = "https://www.sinerji.gen.tr/sinerji-v3-gaming-pc.html"
        initial_spec = {"gpu": "RTX 4070 SUPER", "cpu": "i7 14700F"}
        temp_db.upsert_product(
            url=url,
            title="Sinerji V3 Intel Core i7 14700F RTX 4070 SUPER Hazır Sistem",
            store="Sinerji",
            normal_price=55000.0,
            is_in_stock=True,
            category="Hazır Sistem",
            hardware_spec=initial_spec,
        )

        cpu_downgraded = ParsedProduct(
            url=url,
            title="Sinerji V3 Intel Core i5 14400F RTX 4070 SUPER Hazır Sistem",
            normal_price=44000.0,
            is_in_stock=True,
        )

        stats = {"scanned_products": 0, "price_drops": 0, "new_products": 0, "restocks": 0, "errors": 0}

        with patch.object(engine.notifier, "send_price_drop") as mock_send_drop, \
             patch.object(engine.notifier, "send_hardware_drift", return_value=True) as mock_send_drift:

            engine._process_product(
                cpu_downgraded,
                category="Hazır Sistem",
                stats=stats,
                is_detail_page=True,
            )

            mock_send_drop.assert_not_called()
            mock_send_drift.assert_called_once()
            changes = mock_send_drift.call_args[0][3]
            assert any("14700F" in c and "14400F" in c for c in changes)

    def test_multi_component_drift_reports_all_changes(self, engine, temp_db):
        """GPU, RAM ve SSD aynı anda değiştirildiğinde tüm değişimler tespit edilir."""
        url = "https://www.incehesap.com/titan-pro-gaming-pc.html"
        old_spec = {"gpu": "RTX 4070", "cpu": "Ryzen 5 7600", "ram": "32 GB DDR5", "ssd": "1TB SSD"}
        temp_db.upsert_product(
            url=url,
            title="Titan Pro AMD Ryzen 5 7600 RTX 4070 32GB DDR5 1TB SSD Hazır Sistem",
            store="İncehesap",
            normal_price=42000.0,
            is_in_stock=True,
            category="Hazır Sistem",
            hardware_spec=old_spec,
        )

        new_prod = ParsedProduct(
            url=url,
            title="Titan Pro AMD Ryzen 5 7600 RTX 4060 16GB DDR5 512GB SSD Hazır Sistem",
            normal_price=29000.0,
            is_in_stock=True,
        )

        stats = {"scanned_products": 0, "price_drops": 0, "new_products": 0, "restocks": 0, "errors": 0}

        with patch.object(engine.notifier, "send_price_drop") as mock_send_drop, \
             patch.object(engine.notifier, "send_hardware_drift", return_value=True) as mock_send_drift:

            engine._process_product(new_prod, category="OEM", stats=stats, is_detail_page=True)

            mock_send_drop.assert_not_called()
            mock_send_drift.assert_called_once()
            changes = mock_send_drift.call_args[0][3]
            assert any("Ekran Kartı" in c for c in changes)
            assert any("RAM" in c for c in changes)
            assert any("SSD" in c for c in changes)

    def test_genuine_price_drop_without_drift_triggers_send_price_drop(self, engine, temp_db):
        """Donanım bileşenleri değişmeyen gerçek fiyat düşüşünde send_price_drop hardware_spec ile çağrılır."""
        url = "https://www.itopya.com/apex-titan-rtx5070.html"
        spec = {"gpu": "RTX 5070", "cpu": "Ryzen 7 7800X3D"}
        temp_db.upsert_product(
            url=url,
            title="Apex Titan AMD Ryzen 7 7800X3D RTX 5070 Hazır Sistem",
            store="İtopya",
            normal_price=65000.0,
            is_in_stock=True,
            category="Hazır Sistem",
            hardware_spec=spec,
        )

        discounted = ParsedProduct(
            url=url,
            title="Apex Titan AMD Ryzen 7 7800X3D RTX 5070 Hazır Sistem",
            normal_price=57000.0,  # 8.000 TL indirim
            is_in_stock=True,
        )

        stats = {"scanned_products": 0, "price_drops": 0, "new_products": 0, "restocks": 0, "errors": 0}

        with patch.object(engine.notifier, "send_price_drop", return_value=True) as mock_send_drop, \
             patch.object(engine.notifier, "send_hardware_drift") as mock_send_drift:

            engine._process_product(discounted, category="Hazır Sistem", stats=stats, is_detail_page=True)

            mock_send_drift.assert_not_called()
            mock_send_drop.assert_called_once()
            assert stats["price_drops"] == 1

            # send_price_drop çağrısında hardware_spec aktarılmış olmalı
            kwargs = mock_send_drop.call_args[1]
            passed_spec = kwargs.get("hardware_spec")
            assert passed_spec is not None
            assert passed_spec.get("gpu") == "RTX 5070"

    def test_legacy_db_row_without_hardware_spec_extracts_from_title(self, engine, temp_db):
        """Veritabanında hardware_spec sütunu boş olan eski kayıtlarda başlıktan tespit yapılır."""
        url = "https://www.vatanbilgisayar.com/vatan-pc-5070.html"
        # hardware_spec belirtilmeden eski kayıt oluştur
        temp_db.upsert_product(
            url=url,
            title="OEM Gaming PC AMD Ryzen 5 7500F RTX 5070",
            store="Vatan Bilgisayar",
            normal_price=60000.0,
            is_in_stock=True,
            category="Masaüstü Bilgisayar",
        )

        # Yeni gelen üründe GPU 5060'a düşmüş
        new_prod = ParsedProduct(
            url=url,
            title="OEM Gaming PC AMD Ryzen 5 7500F RTX 5060",
            normal_price=42000.0,
            is_in_stock=True,
        )

        stats = {"scanned_products": 0, "price_drops": 0, "new_products": 0, "restocks": 0, "errors": 0}

        with patch.object(engine.notifier, "send_price_drop") as mock_send_drop, \
             patch.object(engine.notifier, "send_hardware_drift", return_value=True) as mock_send_drift:

            engine._process_product(new_prod, category="Masaüstü Bilgisayar", stats=stats, is_detail_page=True)

            mock_send_drop.assert_not_called()
            mock_send_drift.assert_called_once()
            changes = mock_send_drift.call_args[0][3]
            assert any("RTX 5070" in c and "RTX 5060" in c for c in changes)

    def test_baseline_run_persists_spec_without_drift(self, engine, temp_db):
        """İlk taban taramasında (baseline_run) donanım çözümlenip kaydedilir, alarm üretilmez."""
        engine.is_baseline_run = True
        url = "https://www.itopya.com/yeni-sistem-5080.html"
        prod = ParsedProduct(
            url=url,
            title="Apex Ultra AMD Ryzen 7 9800X3D RTX 5080 32GB 2TB SSD Hazır Sistem",
            normal_price=95000.0,
            is_in_stock=True,
        )

        stats = {"scanned_products": 0, "price_drops": 0, "new_products": 0, "restocks": 0, "errors": 0}

        with patch.object(engine.notifier, "send_price_drop") as mock_send_drop, \
             patch.object(engine.notifier, "send_hardware_drift") as mock_send_drift:

            engine._process_product(prod, category="Hazır Sistem", stats=stats, is_detail_page=True)

            mock_send_drop.assert_not_called()
            mock_send_drift.assert_not_called()
            assert stats["new_products"] == 1

            saved = temp_db.get_product_by_url(url)
            assert saved is not None
            saved_spec = json.loads(saved["hardware_spec"]) if isinstance(saved["hardware_spec"], str) else saved["hardware_spec"]
            assert saved_spec.get("gpu") == "RTX 5080"
            assert saved_spec.get("cpu") == "Ryzen 7 9800X3D"

    def test_drift_when_price_is_unchanged_bypasses_fast_path(self, engine, temp_db):
        """Fiyatı değişmeyen (aynı kalan) ancak GPU'su düşürülen sistemde hızlı geçiş engellenip drift uyarısı verilir."""
        url = "https://www.itopya.com/sabit-fiyat-pc.html"
        spec = {"gpu": "RTX 5070", "cpu": "Ryzen 5 7600"}
        temp_db.upsert_product(
            url=url,
            title="Gaming PC AMD Ryzen 5 7600 RTX 5070",
            store="İtopya",
            normal_price=50000.0,
            is_in_stock=True,
            category="Hazır Sistem",
            hardware_spec=spec,
        )

        # Fiyat aynı 50.000 TL, ama GPU RTX 5060 olmuş!
        downgraded_same_price = ParsedProduct(
            url=url,
            title="Gaming PC AMD Ryzen 5 7600 RTX 5060",
            normal_price=50000.0,
            is_in_stock=True,
        )

        stats = {"scanned_products": 0, "price_drops": 0, "new_products": 0, "restocks": 0, "errors": 0}

        with patch.object(engine.notifier, "send_price_drop") as mock_send_drop, \
             patch.object(engine.notifier, "send_hardware_drift", return_value=True) as mock_send_drift:

            engine._process_product(downgraded_same_price, category="Hazır Sistem", stats=stats, is_detail_page=True)

            mock_send_drop.assert_not_called()
            mock_send_drift.assert_called_once()
            changes = mock_send_drift.call_args[0][3]
            assert any("RTX 5070" in c and "RTX 5060" in c for c in changes)

    def test_anti_phantom_gate_integration_with_drift(self, engine, temp_db):
        """Kategori kartında fiyat düşüşü ve GPU downgrade olduğunda canlı sayfa doğrulanıp drift tetiklenir."""
        url = "https://www.incehesap.com/phantom-apex-gaming-pc.html"
        initial_spec = {"gpu": "RTX 5070", "cpu": "Ryzen 7 7800X3D"}
        temp_db.upsert_product(
            url=url,
            title="Apex Quantum AMD Ryzen 7 7800X3D RTX 5070 Hazır Sistem",
            store="İncehesap",
            normal_price=60000.0,
            is_in_stock=True,
            category="Hazır Sistem",
            hardware_spec=initial_spec,
        )

        card_prod = ParsedProduct(
            url=url,
            title="Apex Quantum AMD Ryzen 7 7800X3D RTX 5060 Hazır Sistem",
            normal_price=45000.0,
            is_in_stock=True,
        )

        live_page_prod = ParsedProduct(
            url=url,
            title="Apex Quantum AMD Ryzen 7 7800X3D RTX 5060 Hazır Sistem",
            normal_price=45000.0,
            is_in_stock=True,
        )

        stats = {"scanned_products": 0, "price_drops": 0, "new_products": 0, "restocks": 0, "errors": 0}

        with patch.object(engine.incehesap_scraper, "fetch_html", return_value="<html>live</html>"), \
             patch.object(engine.incehesap_scraper, "parse_product_page", return_value=live_page_prod), \
             patch.object(engine.notifier, "send_price_drop") as mock_send_drop, \
             patch.object(engine.notifier, "send_hardware_drift", return_value=True) as mock_send_drift:

            engine._process_product(card_prod, category="Hazır Sistem", stats=stats, is_detail_page=False)

            # Sahte indirim gönderilmemeli, drift alarmı gitmeli!
            mock_send_drop.assert_not_called()
            mock_send_drift.assert_called_once()

    def test_non_system_category_allows_normal_price_drop(self, engine, temp_db):
        """Hazır sistem olmayan ve GPU içermeyen kategorilerde drift kontrolü normal fiyat düşüşünü engellemez."""
        url = "https://www.vatanbilgisayar.com/logitech-g-pro-x-mouse.html"
        temp_db.upsert_product(
            url=url,
            title="Logitech G PRO X Superlight Kablosuz Oyuncu Mouse",
            store="Vatan Bilgisayar",
            normal_price=4500.0,
            is_in_stock=True,
            category="Oyuncu Faresi",
        )

        discounted_mouse = ParsedProduct(
            url=url,
            title="Logitech G PRO X Superlight Kablosuz Oyuncu Mouse",
            normal_price=3500.0,  # 1.000 TL indirim
            is_in_stock=True,
        )

        stats = {"scanned_products": 0, "price_drops": 0, "new_products": 0, "restocks": 0, "errors": 0}

        with patch.object(engine.notifier, "send_price_drop", return_value=True) as mock_send_drop, \
             patch.object(engine.notifier, "send_hardware_drift") as mock_send_drift:

            engine._process_product(discounted_mouse, category="Oyuncu Faresi", stats=stats, is_detail_page=True)

            mock_send_drift.assert_not_called()
            mock_send_drop.assert_called_once()
            assert stats["price_drops"] == 1
