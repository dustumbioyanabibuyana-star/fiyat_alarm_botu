"""
Birim Testleri: Telegram Buton & Donanım Değişim Alarm Entegrasyonu (`test_notifier_hardware_drift.py`)
Faz: Prebuilt Hardware Drift & Comparison - Task 4
"""

import json
from unittest.mock import MagicMock
import pytest
import requests

from fiyat_alarm_botu.notifier import TelegramNotifier
from fiyat_alarm_botu.scrapers.base import ParsedProduct


@pytest.fixture
def mock_session():
    """Provides a mocked requests.Session."""
    session = MagicMock(spec=requests.Session)
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {"ok": True, "result": {"message_id": 999}}
    mock_resp.text = '{"ok": true}'
    session.post.return_value = mock_resp
    return session


@pytest.fixture
def notifier(mock_session):
    """Provides a configured TelegramNotifier instance with mocked session."""
    return TelegramNotifier(
        bot_token="123456789:ABCdefGHIjklMNOpqrsTUVwxyz",
        chat_id="987654321",
        session=mock_session,
        retry_delay=0.0,
    )


class TestCreateDealKeyboard:
    """Tests for enhanced create_deal_keyboard method."""

    def test_default_without_id_and_title(self, notifier):
        kb = notifier.create_deal_keyboard(product_url="https://example.com/item")
        assert "inline_keyboard" in kb
        rows = kb["inline_keyboard"]
        assert len(rows) == 1
        assert rows[0][0]["text"] == "🛒 Ürüne Git"
        assert rows[0][0]["url"] == "https://example.com/item"

    def test_with_product_id_only(self, notifier):
        kb = notifier.create_deal_keyboard(
            product_url="https://example.com/item",
            product_id=101,
        )
        rows = kb["inline_keyboard"]
        assert len(rows) == 2
        # Row 1: Mute & Chart
        assert rows[0][0]["text"] == "🔕 Bu Ürünü Sustur"
        assert rows[0][0]["callback_data"] == "mute:101"
        assert rows[0][1]["text"] == "📊 Fiyat Grafiği"
        assert rows[0][1]["callback_data"] == "chart:101"
        # Row 2: Store link
        assert rows[1][0]["text"] == "🛒 Ürüne Git"
        assert rows[1][0]["url"] == "https://example.com/item"

    def test_with_title_adds_akakce_and_cimri_row(self, notifier):
        kb = notifier.create_deal_keyboard(
            product_url="https://example.com/item",
            product_id=102,
            title="AMD Ryzen 7 7800X3D İşlemci",
            category="İşlemci",
        )
        rows = kb["inline_keyboard"]
        assert len(rows) == 3
        # Row 0: Mute & Chart
        # Row 1: Akakçe & Cimri
        # Row 2 (En Altta): Store link
        row1 = rows[1]
        assert len(row1) == 2
        assert row1[0]["text"] == "🔍 Akakçe"
        assert "akakce.com" in row1[0]["url"]
        assert "7800X3D" in row1[0]["url"]
        assert row1[1]["text"] == "⚖️ Cimri"
        assert "cimri.com" in row1[1]["url"]
        assert "7800X3D" in row1[1]["url"]
        assert rows[2][0]["text"] == "🛒 Ürüne Git"
        assert rows[2][0]["url"] == "https://example.com/item"

    def test_with_hardware_spec_gpu_adds_fourth_row(self, notifier):
        hardware_spec = {
            "gpu": "RTX 4070 Super",
            "cpu": "Ryzen 5 7600",
            "ram": "32GB",
            "ssd": "1TB",
        }
        kb = notifier.create_deal_keyboard(
            product_url="https://vatanbilgisayar.com/hazir-sistem.html",
            product_id=202,
            title="OEM Hazır Sistem AMD Ryzen 5 7600 RTX 4070 Super",
            category="Hazır Sistem",
            hardware_spec=hardware_spec,
        )
        rows = kb["inline_keyboard"]
        assert len(rows) == 4
        # Row 0: Mute & Chart
        # Row 1: Akakçe & Cimri
        assert rows[1][0]["text"] == "🔍 Akakçe"
        assert rows[1][1]["text"] == "⚖️ Cimri"
        # Row 2: Dedicated GPU Akakçe button
        assert rows[2][0]["text"] == "🎮 RTX 4070 Super Fiyatı (Akakçe)"
        assert "akakce.com" in rows[2][0]["url"]
        assert "RTX" in rows[2][0]["url"]
        # Row 3 (En Altta): Store link
        assert rows[3][0]["text"] == "🛒 Ürüne Git"
        assert rows[3][0]["url"] == "https://vatanbilgisayar.com/hazir-sistem.html"

    def test_with_json_string_hardware_spec(self, notifier):
        spec_json = json.dumps({"gpu": "RX 7800 XT", "cpu": "Ryzen 7 7700"})
        kb = notifier.create_deal_keyboard(
            product_url="https://itopya.com/hazir-sistem",
            title="Gaming PC RX 7800 XT",
            category="Hazır Sistem",
            hardware_spec=spec_json,
        )
        rows = kb["inline_keyboard"]
        # Without product_id:
        # Row 0: Akakçe & Cimri
        # Row 1: GPU Akakçe
        # Row 2 (En Altta): Store link
        assert len(rows) == 3
        assert rows[0][0]["text"] == "🔍 Akakçe"
        assert rows[0][1]["text"] == "⚖️ Cimri"
        assert rows[1][0]["text"] == "🎮 RX 7800 XT Fiyatı (Akakçe)"
        assert "RX" in rows[1][0]["url"]
        assert rows[2][0]["text"] == "🛒 Ürüne Git"
        assert rows[2][0]["url"] == "https://itopya.com/hazir-sistem"

    def test_custom_button_text(self, notifier):
        kb = notifier.create_deal_keyboard(
            product_url="https://example.com/deal",
            button_text="⚡ Fırsatı Yakala",
        )
        assert kb["inline_keyboard"][0][0]["text"] == "⚡ Fırsatı Yakala"


class TestSendHardwareDrift:
    """Tests for send_hardware_drift alert formatting and delivery."""

    def test_send_hardware_drift_full_flow(self, notifier, mock_session):
        product = {
            "id": 555,
            "title": "Thunder V2 Hazır Sistem AMD Ryzen 5 7500F RTX 4060",
            "url": "https://www.itopya.com/thunder-v2-hazir-sistem.html",
            "store": "İtopya",
            "category": "Hazır Sistem",
        }
        old_spec = {"gpu": "RTX 4060", "cpu": "Ryzen 5 7500F"}
        new_spec = {"gpu": "RTX 4070", "cpu": "Ryzen 5 7500F"}
        changes = ["Ekran Kartı: RTX 4060 ➔ RTX 4070"]
        new_price = 34999.0

        success = notifier.send_hardware_drift(
            product=product,
            old_spec=old_spec,
            new_spec=new_spec,
            changes=changes,
            new_price=new_price,
        )
        assert success is True

        mock_session.post.assert_called_once()
        payload = mock_session.post.call_args[1]["json"]

        assert payload["chat_id"] == "987654321"
        assert payload["parse_mode"] == "HTML"
        text = payload["text"]

        # Assert mandatory HTML header & elements
        assert "🔄 <b>[HAZIR SİSTEM PARÇA DEĞİŞİMİ TESPİT EDİLDİ]</b>" in text
        assert '<a href="https://www.itopya.com/thunder-v2-hazir-sistem.html"><b>Thunder V2 Hazır Sistem AMD Ryzen 5 7500F RTX 4060</b></a>' in text
        assert "🏪 <b>İtopya</b> | <b>Hazır Sistem</b>" in text
        assert "⚠️ <b>Sistem içerisindeki ana donanım güncellendi:</b>" in text
        assert "• Ekran Kartı: RTX 4060 ➔ RTX 4070" in text
        assert "💰 <b>Yeni Konfigürasyon Fiyatı:</b> <b>34.999 TL</b>" in text
        assert "📌 <i>Eski konfigürasyon fiyat geçmişi sıfırlandı; bu yeni donanım için takip başlatıldı.</i>" in text

        # Assert attached keyboard (En altta Ürüne Git)
        reply_markup = payload["reply_markup"]
        assert "inline_keyboard" in reply_markup
        rows = reply_markup["inline_keyboard"]
        assert len(rows) == 4
        assert rows[0][0]["callback_data"] == "mute:555"
        assert rows[1][0]["text"] == "🔍 Akakçe"
        assert rows[1][1]["text"] == "⚖️ Cimri"
        assert rows[2][0]["text"] == "🎮 RTX 4070 Fiyatı (Akakçe)"
        assert rows[3][0]["text"] == "🛒 Ürüne Git"
        assert rows[3][0]["url"] == "https://www.itopya.com/thunder-v2-hazir-sistem.html"

    def test_send_hardware_drift_with_old_price_increase(self, notifier, mock_session):
        product = {
            "id": 556,
            "title": "Thunder Max Hazır Sistem",
            "url": "https://www.incehesap.com/thunder-max.html",
            "store": "İncehesap",
            "category": "Hazır Sistem",
        }
        old_spec = {"gpu": "RTX 5060 Ti", "ssd": "128 GB SSD"}
        new_spec = {"gpu": "RTX 5060 Ti", "ssd": "256 GB SSD"}
        changes = ["SSD: 128 GB SSD ➔ 256 GB SSD"]

        notifier.send_hardware_drift(
            product=product,
            old_spec=old_spec,
            new_spec=new_spec,
            changes=changes,
            new_price=84999.0,
            old_price=79999.0,
        )
        payload = mock_session.post.call_args[1]["json"]
        text = payload["text"]
        assert "❌ <b>Eski Konfigürasyon Fiyatı:</b> <s>79.999 TL</s>" in text
        assert "📈 <b>Yeni Konfigürasyon Fiyatı:</b> <b>84.999 TL</b> (+5.000 TL, +%6.3)" in text

    def test_send_hardware_drift_with_old_price_decrease(self, notifier, mock_session):
        product = {
            "id": 557,
            "title": "Thunder Max Hazır Sistem",
            "url": "https://www.incehesap.com/thunder-max.html",
            "store": "İncehesap",
            "category": "Hazır Sistem",
        }
        old_spec = {"gpu": "RTX 5070", "cpu": "Ryzen 7 7800X3D"}
        new_spec = {"gpu": "RTX 5060 Ti", "cpu": "Ryzen 5 7500F"}
        changes = ["Ekran Kartı: RTX 5070 ➔ RTX 5060 Ti"]

        notifier.send_hardware_drift(
            product=product,
            old_spec=old_spec,
            new_spec=new_spec,
            changes=changes,
            new_price=64999.0,
            old_price=84999.0,
        )
        payload = mock_session.post.call_args[1]["json"]
        text = payload["text"]
        assert "❌ <b>Eski Konfigürasyon Fiyatı:</b> <s>84.999 TL</s>" in text
        assert "🔥 <b>Yeni Konfigürasyon Fiyatı:</b> <b>64.999 TL</b> (-20.000 TL, -%23.5)" in text

    def test_send_hardware_drift_with_old_price_unchanged(self, notifier, mock_session):
        product = {
            "id": 558,
            "title": "Thunder Max Hazır Sistem",
            "url": "https://www.incehesap.com/thunder-max.html",
            "store": "İncehesap",
            "category": "Hazır Sistem",
        }
        old_spec = {"ram": "16 GB"}
        new_spec = {"ram": "32 GB"}
        changes = ["RAM: 16 GB ➔ 32 GB"]

        notifier.send_hardware_drift(
            product=product,
            old_spec=old_spec,
            new_spec=new_spec,
            changes=changes,
            new_price=84999.0,
            old_price=84999.0,
        )
        payload = mock_session.post.call_args[1]["json"]
        text = payload["text"]
        assert "❌ <b>Eski Konfigürasyon Fiyatı:</b> <s>84.999 TL</s>" in text
        assert "💰 <b>Yeni Konfigürasyon Fiyatı:</b> <b>84.999 TL</b> (Fiyat Değişmedi)" in text

    def test_send_hardware_drift_parsed_product(self, notifier, mock_session):
        parsed = ParsedProduct(
            url="https://www.vatanbilgisayar.com/oem-pc.html",
            title="OEM Gaming PC Intel i5 13400F RTX 4060 Ti",
            normal_price=29999.0,
            campaign_price=27999.0,
        )
        setattr(parsed, "store", "Vatan Bilgisayar")
        setattr(parsed, "category", "Hazır Sistem")
        old_spec = {"gpu": "RTX 4060 Ti", "cpu": "i5 13400F"}
        new_spec = {"gpu": "RTX 4060", "cpu": "i3 13100F"}
        changes = [
            "Ekran Kartı: RTX 4060 Ti ➔ RTX 4060",
            "İşlemci: i5 13400F ➔ i3 13100F",
        ]
        new_price = 22499.0

        success = notifier.send_hardware_drift(
            product=parsed,
            old_spec=old_spec,
            new_spec=new_spec,
            changes=changes,
            new_price=new_price,
        )
        assert success is True

        payload = mock_session.post.call_args[1]["json"]
        text = payload["text"]
        assert "• Ekran Kartı: RTX 4060 Ti ➔ RTX 4060" in text
        assert "• İşlemci: i5 13400F ➔ i3 13100F" in text
        assert "22.499 TL" in text
        assert "Vatan Bilgisayar" in text

    def test_send_hardware_drift_unconfigured(self, mock_session):
        unconfigured = TelegramNotifier(bot_token="", chat_id="", session=mock_session)
        success = unconfigured.send_hardware_drift(
            product={"title": "Test PC", "url": "https://test.com"},
            old_spec={"gpu": "RTX 4060"},
            new_spec={"gpu": "RTX 4070"},
            changes=["GPU changed"],
            new_price=30000.0,
        )
        assert success is False
        mock_session.post.assert_not_called()

    def test_send_hardware_drift_api_failure(self, notifier, mock_session):
        mock_resp = MagicMock()
        mock_resp.status_code = 500
        mock_resp.text = "Internal Server Error"
        mock_session.post.return_value = mock_resp

        success = notifier.send_hardware_drift(
            product={"title": "Test PC", "url": "https://test.com"},
            old_spec={"gpu": "RTX 4060"},
            new_spec={"gpu": "RTX 4070"},
            changes=["GPU changed"],
            new_price=30000.0,
        )
        assert success is False

    def test_send_hardware_drift_html_escaping(self, notifier, mock_session):
        product = {
            "title": "Custom <Gaming> & 'Special' PC",
            "url": "https://example.com/custom?a=1&b=2",
            "store": "AT&T / Gamer's Store",
        }
        changes = ["Bileşen: <script>alert(1)</script> ➔ Normal"]
        success = notifier.send_hardware_drift(
            product=product,
            old_spec={},
            new_spec={},
            changes=changes,
            new_price=15000.0,
        )
        assert success is True
        payload = mock_session.post.call_args[1]["json"]
        text = payload["text"]
        assert "<script>" not in text
        assert "&lt;script&gt;" in text
        assert "Custom &lt;Gaming&gt;" in text


class TestSendPriceDropWithComparisonLinks:
    """Tests that send_price_drop includes comparison links when title & hardware_spec are present."""

    def test_send_price_drop_keyboard_includes_comparison_buttons(self, notifier, mock_session):
        product = {
            "id": 99,
            "title": "AMD Ryzen 7 7800X3D 4.2GHz 96MB AM5 İşlemci",
            "url": "https://www.vatanbilgisayar.com/7800x3d.html",
            "store": "Vatan Bilgisayar",
            "category": "İşlemci",
            "normal_price": 16000.0,
            "current_price": 14000.0,
        }
        success = notifier.send_price_drop(
            product=product,
            old_price=16000.0,
            new_price=14000.0,
        )
        assert success is True
        payload = mock_session.post.call_args[1]["json"]
        reply_markup = payload["reply_markup"]
        rows = reply_markup["inline_keyboard"]
        # Row 0: Mute & Chart (id=99)
        assert rows[0][0]["callback_data"] == "mute:99"
        # Row 1: Akakçe & Cimri
        assert rows[1][0]["text"] == "🔍 Akakçe"
        assert rows[1][1]["text"] == "⚖️ Cimri"
        # Row 2 (En Altta): Store link
        assert rows[2][0]["text"] == "🛒 Ürüne Git"
        assert rows[2][0]["url"] == "https://www.vatanbilgisayar.com/7800x3d.html"
