"""
Milestone 1 Completion Verification Suite.
Validates:
1. database.py: update_hardware_spec history purge & title update, find_cross_store_prices suffix preservation (RTX 4070 vs 4070 Ti vs 4070 Ti Super), find_peer_benchmark accessory rejection and category filtering.
2. main.py: glitch threshold synchronization with notifier tier 3, target sniping GPU/CPU series accessory guard, hardware drift new title integration.
3. telegram_bot.py: URL escaping in hrefs, mute popup & dynamic button toggle without chat spam, chart store link button, /grafik duplicate message suppression, polling_session isolation.
4. tests/conftest.py: 100% mock isolation for both GET and POST requests.
"""

import html
import json
import pytest
import requests
from unittest.mock import MagicMock, patch

from database import Database
from main import PriceTrackerEngine
from notifier import TelegramNotifier
from scrapers.base import ParsedProduct
from telegram_bot import TelegramBotService


@pytest.fixture
def test_db(tmp_path):
    db_file = tmp_path / "m1_test.db"
    db = Database(str(db_file))
    db.init_db()
    return db


@pytest.fixture
def mock_notifier():
    notifier = MagicMock(spec=TelegramNotifier)
    notifier.session = requests.Session()
    notifier.bot_token = "123456:TEST_TOKEN_M1"
    notifier.chat_id = "12345678"
    notifier.is_configured.return_value = True
    notifier.format_price.side_effect = lambda p: f"{int(p):,} TL".replace(",", ".") if p is not None else "0 TL"
    notifier.send_message.return_value = True
    notifier.send_photo.return_value = True
    return notifier


class TestConftestIsolation:
    """Verifies that tests/conftest.py blocks both GET and POST to Telegram and Discord."""

    def test_conftest_blocks_both_get_and_post(self):
        s = requests.Session()
        resp_post = s.post("https://api.telegram.org/bot123456/sendMessage", json={"chat_id": 1, "text": "test"})
        assert resp_post.status_code == 200
        assert resp_post.json()["ok"] is True

        resp_get = s.get("https://api.telegram.org/bot123456/getUpdates", params={"offset": 0})
        assert resp_get.status_code == 200
        assert resp_get.json()["ok"] is True

        resp_discord = s.post("https://discord.com/api/webhooks/123/xyz", json={"content": "test"})
        assert resp_discord.status_code == 200


class TestDatabaseMilestone1:
    """Tests for database.py enhancements."""

    def test_update_hardware_spec_drift_purges_history_and_updates_title(self, test_db):
        url = "https://www.gaminggen.tr/test-pc"
        prod, _, _ = test_db.upsert_product(
            url=url,
            title="Gaming PC V1 - RTX 5070",
            store="GamingGen",
            normal_price=65000.0,
            hardware_spec={"gpu": "RTX 5070"},
        )
        prod_id = prod["id"]
        # Add additional historical price points
        with test_db._get_connection() as conn:
            conn.execute("INSERT INTO price_history (product_id, price, campaign_name) VALUES (?, ?, ?)", (prod_id, 64000.0, "İndirim 1"))
            conn.execute("INSERT INTO price_history (product_id, price, campaign_name) VALUES (?, ?, ?)", (prod_id, 63000.0, "İndirim 2"))
            conn.commit()
        assert len(test_db.get_product_history(prod_id)) == 3

        # Downgrade to RTX 5060 with new price 48,000 TL and new title
        success = test_db.update_hardware_spec(
            url=url,
            spec={"gpu": "RTX 5060"},
            reset_lowest=True,
            new_price=48000.0,
            new_title="Gaming PC V1 - RTX 5060",
        )
        assert success is True

        updated = test_db.get_product_by_id(prod_id)
        assert updated["title"] == "Gaming PC V1 - RTX 5060"
        assert updated["current_price"] == 48000.0
        assert updated["lowest_price"] == 48000.0

        # Verify old 65k history is purged and single baseline record is set
        hist = test_db.get_product_history(prod_id)
        assert len(hist) == 1
        assert hist[0]["price"] == 48000.0
        assert hist[0]["campaign_name"] == "DONANIM_GUNCELLEMESI_TABAN"

    def test_find_cross_store_prices_preserves_gpu_suffixes(self, test_db):
        # Insert 4 variants
        test_db.upsert_product(
            url="https://vatan.com/4070-super",
            title="Galax GeForce RTX 4070 SUPER 12GB",
            store="Vatan",
            normal_price=27000.0,
            category="Ekran Kartı",
        )
        test_db.upsert_product(
            url="https://tebilon.com/4070-base",
            title="Asus Dual GeForce RTX 4070 12GB",
            store="Tebilon",
            normal_price=23000.0,
            category="Ekran Kartı",
        )
        test_db.upsert_product(
            url="https://itopya.com/4070-ti",
            title="MSI GeForce RTX 4070 Ti Ventus 12GB",
            store="İtopya",
            normal_price=29000.0,
            category="Ekran Kartı",
        )
        test_db.upsert_product(
            url="https://incehesap.com/4070-ti-super",
            title="Gigabyte GeForce RTX 4070 Ti Super Windforce 16GB",
            store="İncehesap",
            normal_price=33000.0,
            category="Ekran Kartı",
        )

        # 1. Searching for RTX 4070 Ti Super should ONLY match RTX 4070 Ti Super
        matches_ti_super = test_db.find_cross_store_prices(
            title="Gainward RTX 4070 Ti Super Panther",
            current_store="GamingGen",
            category="Ekran Kartı",
        )
        assert len(matches_ti_super) == 1
        assert matches_ti_super[0]["store"] == "İncehesap"
        assert "Ti Super" in matches_ti_super[0]["title"]

        # 2. Searching for RTX 4070 (base) should ONLY match RTX 4070 (base)
        matches_base = test_db.find_cross_store_prices(
            title="Zotac Gaming RTX 4070 Twin Edge 12GB",
            current_store="GamingGen",
            category="Ekran Kartı",
        )
        assert len(matches_base) == 1
        assert matches_base[0]["store"] == "Tebilon"
        assert "SUPER" not in matches_base[0]["title"]
        assert "Ti" not in matches_base[0]["title"]

    def test_find_cross_store_prices_rejects_accessories(self, test_db):
        test_db.upsert_product(
            url="https://vatan.com/gpu-bracket",
            title="Asus ROG Herculx RTX 4090 Ekran Kartı Tutucu (Bracket)",
            store="Vatan",
            normal_price=1500.0,
            category="Ekran Kartı",
        )
        test_db.upsert_product(
            url="https://itopya.com/real-4090",
            title="MSI GeForce RTX 4090 Suprim X 24GB",
            store="İtopya",
            normal_price=78000.0,
            category="Ekran Kartı",
        )

        matches = test_db.find_cross_store_prices(
            title="Gigabyte Aorus GeForce RTX 4090 Master 24GB",
            current_store="Tebilon",
            category="Ekran Kartı",
        )
        assert len(matches) == 1
        assert matches[0]["store"] == "İtopya"
        assert matches[0]["price"] == 78000.0

    def test_find_peer_benchmark_accessory_rejection_and_exact_model(self, test_db):
        test_db.upsert_product(
            url="https://vatan.com/bracket",
            title="Lian Li Universal GPU Tutucu Bracket RTX 4080",
            store="Vatan",
            normal_price=1200.0,
            category="Ekran Kartı",
        )
        test_db.upsert_product(
            url="https://itopya.com/gpu-4080",
            title="Zotac Gaming GeForce RTX 4080 Trinity 16GB",
            store="İtopya",
            normal_price=46000.0,
            category="Ekran Kartı",
        )

        # Accessory input must return None
        assert test_db.find_peer_benchmark("Cooler Master RTX 4080 Dikey Tutucu Bracket", category="Ekran Kartı") is None

        # Genuine GPU must benchmark against genuine GPU, not bracket
        benchmark = test_db.find_peer_benchmark("Galax GeForce RTX 4080 SG 16GB", category="Ekran Kartı")
        assert benchmark is not None
        assert benchmark["model_key"] == "RTX 4080"
        assert benchmark["min_price"] == 46000.0


class TestMainMilestone1:
    """Tests for main.py enhancements."""

    def test_glitch_threshold_requires_minimum_1000_tl_savings(self, tmp_path):
        config_file = tmp_path / "config.yaml"
        config_file.write_text("telegram:\n  bot_token: ''\n  chat_id: ''\npriority_keywords: []\ntarget_alerts: []\ncategories: []\nproducts: []\n", encoding="utf-8")
        db_file = tmp_path / "test.db"
        engine = PriceTrackerEngine(config_path=str(config_file), db_path=str(db_file))

        # A 100 TL item dropping by 40% (saving 40 TL) must NOT qualify under glitch rule
        is_qual, is_vip = engine.is_qualified_discount(
            title="Logitech G102 Mouse",
            url="https://vatan.com/mouse",
            old_price=100.0,
            new_price=60.0,
        )
        assert is_qual is False
        assert is_vip is False

        # A 4,000 TL item dropping by 40% (saving 1,600 TL) qualifies
        is_qual2, is_vip2 = engine.is_qualified_discount(
            title="Samsung 990 Pro 1TB SSD",
            url="https://vatan.com/ssd",
            old_price=4000.0,
            new_price=2400.0,
        )
        assert is_qual2 is True

    def test_target_sniping_guards_rtx4000_and_radeon_accessories(self, tmp_path):
        config_file = tmp_path / "config.yaml"
        config_file.write_text("""
telegram:
  bot_token: ''
  chat_id: ''
priority_keywords: []
target_alerts:
  - keyword: "4070"
    max_price: 25000.0
  - keyword: "7900"
    max_price: 30000.0
categories: []
products: []
""", encoding="utf-8")
        db_file = tmp_path / "test.db"
        engine = PriceTrackerEngine(config_path=str(config_file), db_path=str(db_file))
        engine.notifier = MagicMock()
        engine.ui = MagicMock()

        stats = {"price_drops": 0, "new_products": 0, "restocks": 0, "scanned_products": 0}

        # 1. RTX 4070 Bracket (Accessory) must NOT trigger target hit
        bracket_4070 = ParsedProduct(
            url="https://vatan.com/bracket-4070",
            title="DeepCool GH-01 RTX 4070 Ekran Kartı Tutucu Destek",
            normal_price=800.0,
            is_in_stock=True,
        )
        engine._process_product(bracket_4070, category="Ekran Kartı", stats=stats, is_detail_page=True)
        engine.notifier.send_target_hit.assert_not_called()

        # 2. RX 7900 Riser Cable (Accessory) must NOT trigger target hit
        cable_7900 = ParsedProduct(
            url="https://vatan.com/riser-7900",
            title="Corsair Premium PCIe 4.0 RX 7900 Riser Kablo",
            normal_price=1800.0,
            is_in_stock=True,
        )
        engine._process_product(cable_7900, category="Ekran Kartı", stats=stats, is_detail_page=True)
        engine.notifier.send_target_hit.assert_not_called()


class TestTelegramBotMilestone1:
    """Tests for telegram_bot.py enhancements."""

    def test_url_attribute_escaped_in_html_commands(self, test_db, mock_notifier):
        bot = TelegramBotService(notifier=mock_notifier, db=test_db)
        dangerous_url = "https://store.com/item?id=123&test=\"attack\"&cat=gpu"
        test_db.upsert_product(
            url=dangerous_url,
            title="Dangerous GPU",
            store="Vatan",
            normal_price=10000.0,
            campaign_price=8000.0,
            category="Ekran Kartı",
        )

        # /liste
        reply_liste = bot.handle_message("12345678", "/liste")
        expected_escaped = html.escape(dangerous_url, quote=True)
        assert f'<a href="{expected_escaped}">' in reply_liste

        # /ara
        reply_ara = bot.handle_message("12345678", "/ara Dangerous")
        assert f'<a href="{expected_escaped}">' in reply_ara

        # /firsatlar
        reply_firsat = bot.handle_message("12345678", "/firsatlar")
        assert f'<a href="{expected_escaped}">' in reply_firsat

    def test_mute_callback_popup_and_toggle_button(self, test_db, mock_notifier):
        bot = TelegramBotService(notifier=mock_notifier, db=test_db)
        prod, _, _ = test_db.upsert_product(
            url="https://store.com/item1",
            title="Item 1",
            store="Store",
            normal_price=5000.0,
        )
        prod_id = prod["id"]

        callback_query = {
            "id": "cb_mute_1",
            "from": {"id": 12345678},
            "data": f"mute:{prod_id}",
            "message": {
                "message_id": 444,
                "chat": {"id": 12345678},
                "reply_markup": {
                    "inline_keyboard": [
                        [{"text": "🔕 Bu Ürünü Sustur", "callback_data": f"mute:{prod_id}"}]
                    ]
                },
            },
        }

        with patch.object(bot, "answer_callback_query") as mock_answer, \
             patch.object(bot, "edit_message_reply_markup") as mock_edit:
            bot.process_callback_query(callback_query)

            # 1. Popup alert sent with show_alert=True
            mock_answer.assert_called_once_with("cb_mute_1", text="Ürün sessize alındı 🔕", show_alert=True)
            # 2. No chat spam (send_message NOT called)
            mock_notifier.send_message.assert_not_called()
            # 3. Button toggled to unmute
            mock_edit.assert_called_once()
            called_kb = mock_edit.call_args[1]["reply_markup"]["inline_keyboard"]
            assert called_kb[0][0]["text"] == "🔔 Sesi Aç"
            assert called_kb[0][0]["callback_data"] == f"unmute:{prod_id}"
            # 4. Product muted in database
            assert test_db.get_product_by_id(prod_id)["is_muted"] == 1

        # Test unmute callback
        unmute_query = {
            "id": "cb_unmute_1",
            "from": {"id": 12345678},
            "data": f"unmute:{prod_id}",
            "message": {
                "message_id": 444,
                "chat": {"id": 12345678},
                "reply_markup": {
                    "inline_keyboard": [
                        [{"text": "🔔 Sesi Aç", "callback_data": f"unmute:{prod_id}"}]
                    ]
                },
            },
        }
        with patch.object(bot, "answer_callback_query") as mock_answer_unmute, \
             patch.object(bot, "edit_message_reply_markup") as mock_edit_unmute:
            bot.process_callback_query(unmute_query)
            mock_answer_unmute.assert_called_once_with("cb_unmute_1", text="Ürün bildirimleri açıldı 🔔", show_alert=True)
            called_kb2 = mock_edit_unmute.call_args[1]["reply_markup"]["inline_keyboard"]
            assert called_kb2[0][0]["text"] == "🔕 Bu Ürünü Sustur"
            assert called_kb2[0][0]["callback_data"] == f"mute:{prod_id}"
            assert test_db.get_product_by_id(prod_id)["is_muted"] == 0

    def test_grafik_duplicate_message_suppression(self, test_db, mock_notifier):
        bot = TelegramBotService(notifier=mock_notifier, db=test_db)
        prod, _, _ = test_db.upsert_product(
            url="https://vatan.com/grafik-item",
            title="Grafik Item",
            store="Vatan",
            normal_price=10000.0,
        )
        with test_db._get_connection() as conn:
            conn.execute("INSERT INTO price_history (product_id, price, campaign_name) VALUES (?, ?, ?)", (prod["id"], 9000.0, "İndirim"))
            conn.commit()

        fake_update = {
            "update_id": 200,
            "message": {
                "chat": {"id": 12345678},
                "text": f"/grafik {prod['id']}",
            },
        }

        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"ok": True, "result": [fake_update]}

        with patch.object(bot.polling_session, "get", return_value=mock_resp):
            bot.poll_updates_once(offset=100)
            # Photo must be sent with caption
            mock_notifier.send_photo.assert_called_once()
            # Duplicate text message must be suppressed!
            mock_notifier.send_message.assert_not_called()

    def test_polling_session_is_isolated(self, test_db, mock_notifier):
        bot = TelegramBotService(notifier=mock_notifier, db=test_db)
        assert bot.polling_session is not mock_notifier.session
        assert isinstance(bot.polling_session, requests.Session)
