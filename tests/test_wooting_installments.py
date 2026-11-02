import pytest
from notifier import TelegramNotifier


@pytest.fixture
def notifier():
    return TelegramNotifier(bot_token="123456:ABC-DEF1234ghIkl-zyx57W2v1u123ew11", chat_id="987654321")


def test_non_wooting_product_has_no_installment_line(notifier):
    product = {
        "title": "ASUS ROG Swift OLED PG27AQDM 26.5 240Hz 0.03ms",
        "url": "https://www.vatanbilgisayar.com/asus-rog-swift.html",
        "store": "Vatan Bilgisayar",
        "category": "Monitör",
    }
    msg = notifier.format_price_drop_message(product, old_price=35000.0, new_price=32000.0)
    assert "💳" not in msg
    assert "Taksit" not in msg


def test_wooting_on_n11_has_pesin_fiyatina_3_taksit(notifier):
    product = {
        "title": "Wooting 80HE TenZ Takeover Lekker Hall Effect Analog Klavye",
        "url": "https://www.n11.com/urun/wooting-80he-tenz-129309249",
        "store": "N11",
        "category": "Klavye",
    }
    msg = notifier.format_price_drop_message(product, old_price=17500.0, new_price=16540.68)
    assert "💳 <b>Taksit:</b> Peşin Fiyatına 3 Taksit" in msg
    assert "5.513,56 TL" in msg


def test_wooting_on_gaming_gen_shows_no_free_installment(notifier):
    product = {
        "title": "Wooting 80HE TenZ Takeover Lekker Klavye",
        "url": "https://www.gaming.gen.tr/urun/898005/wooting-80he/",
        "store": "Gaming.gen.tr",
        "category": "Klavye",
    }
    msg = notifier.format_price_drop_message(product, old_price=16000.0, new_price=15459.0)
    assert "💳 <b>Taksit:</b> Vade farksız taksit yok" in msg


def test_wooting_on_laptop_com_shows_no_free_installment(notifier):
    product = {
        "title": "Wooting 80HE TenZ Takeover Lekker Klavye",
        "url": "https://www.laptop.com.tr/urun/524048/wooting-80he/",
        "store": "Laptop.com.tr",
        "category": "Klavye",
    }
    msg = notifier.format_price_drop_message(product, old_price=16000.0, new_price=15459.0)
    assert "💳 <b>Taksit:</b> Vade farksız taksit yok" in msg


def test_wooting_on_trendyol_shows_3_6_installments(notifier):
    product = {
        "title": "Wooting 80HE TenZ Takeover Lekker Klavye",
        "url": "https://www.trendyol.com/wooting/80he-p-1120981725",
        "store": "Trendyol",
        "category": "Klavye",
    }
    msg = notifier.format_price_drop_message(product, old_price=17000.0, new_price=16709.0)
    assert "💳 <b>Taksit:</b> Peşin Fiyatına 3-6 Taksit" in msg
    assert "5.569,67 TL" in msg


def test_wooting_on_hepsiburada_shows_installments(notifier):
    product = {
        "title": "Wooting 80HE TenZ Takeover Lekker Klavye",
        "url": "https://www.hepsiburada.com/wooting-80he-pm-HBC0000DFMZHM",
        "store": "Hepsiburada",
        "category": "Klavye",
    }
    msg = notifier.format_price_drop_message(product, old_price=17500.0, new_price=16720.47)
    assert "💳 <b>Taksit:</b> Peşin Fiyatına 3-6 Taksit" in msg


def test_wooting_on_amazon_shows_installments(notifier):
    product = {
        "title": "Wooting 80HE TenZ Takeover Lekker Klavye",
        "url": "https://www.amazon.com.tr/dp/B0GVCQ45Q5",
        "store": "Amazon",
        "category": "Klavye",
    }
    msg = notifier.format_price_drop_message(product, old_price=17000.0, new_price=16619.0)
    assert "💳 <b>Taksit:</b> Peşin Fiyatına 3-6 Taksit (Prime / Anlaşmalı Kartlar" in msg


def test_wooting_custom_installment_text_override(notifier):
    product = {
        "title": "Wooting 80HE TenZ Takeover Lekker Klavye",
        "url": "https://www.n11.com/urun/wooting-80he",
        "store": "N11",
        "category": "Klavye",
        "installment_text": "Özel Kampanya Peşin Fiyatına 12 Taksit",
    }
    msg = notifier.format_price_drop_message(product, old_price=17000.0, new_price=16000.0)
    assert "💳 <b>Taksit:</b> Özel Kampanya Peşin Fiyatına 12 Taksit" in msg


from discord_notifier import DiscordNotifier


def test_discord_wooting_installment():
    dn = DiscordNotifier(webhook_url='https://discord.com/api/webhooks/test/test', enabled=True)
    product = {
        'title': 'Wooting 80HE TenZ Takeover Lekker Klavye',
        'url': 'https://www.n11.com/urun/wooting-80he-129',
        'store': 'N11',
        'category': 'Klavye',
    }
    embed = dn.build_price_drop_embed(product, old_price=17500.0, new_price=16540.68)
    installment_fields = [f for f in embed['fields'] if 'Taksit' in f['name']]
    assert len(installment_fields) == 1
    assert 'Peşin Fiyatına 3 Taksit' in installment_fields[0]['value']


def test_discord_non_wooting_no_installment():
    dn = DiscordNotifier(webhook_url='https://discord.com/api/webhooks/test/test', enabled=True)
    product = {
        'title': 'MSI RTX 4070 Ti Super Ekran Kartı',
        'url': 'https://www.vatanbilgisayar.com/msi-rtx.html',
        'store': 'Vatan Bilgisayar',
        'category': 'Ekran Kartı',
    }
    embed = dn.build_price_drop_embed(product, old_price=38000.0, new_price=35000.0)
    installment_fields = [f for f in embed['fields'] if 'Taksit' in f['name']]
    assert len(installment_fields) == 0
