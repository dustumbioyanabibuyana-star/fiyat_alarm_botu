"""Regression tests verifying P0, P1, and P2 audit fixes."""

from concurrent.futures import ThreadPoolExecutor
from unittest.mock import MagicMock

import yaml
from fastapi.testclient import TestClient

from akakce_verifier import parse_akakce_search_html
from database import Database
from hardware_parser import extract_hardware_spec
from main import PriceTrackerEngine
from notifier import TelegramNotifier
from scrapers.base import ParsedProduct
from scrapers.teknosa import TeknosaScraper
from telegram_bot import TelegramBotService
from web_dashboard import create_app


def _write_min_config(tmp_path):
    cfg = {
        "telegram": {"bot_token": "", "chat_id": ""},
        "settings": {
            "check_interval_seconds": 60,
            "min_discount_percent": 15,
            "database_path": str(tmp_path / "test_engine.db"),
            "alert_on_new_product": False,
        },
        "target_alerts": [],
        "categories": [
            {
                "url": "https://www.amazon.com.tr/s?k=televizyon",
                "category": "Televizyon",
                "min_discount_percent": 70,
            },
            {
                "url": "https://www.vatanbilgisayar.com/televizyon/",
                "category": "Televizyon",
            },
        ],
        "products": [],
    }
    cfg_path = tmp_path / "config.yaml"
    cfg_path.write_text(yaml.safe_dump(cfg, allow_unicode=True), encoding="utf-8")
    return str(cfg_path)


def test_p0_1_generic_title_redirect_does_not_raise_unbound_local(tmp_path):
    cfg_path = _write_min_config(tmp_path)
    engine = PriceTrackerEngine(config_path=cfg_path)
    engine.db.upsert_product(
        url="https://www.hepsiburada.com/gskill-ram-p-HBCV00001234",
        title="G.Skill 32GB DDR5 RAM",
        store="Hepsiburada",
        normal_price=8000.0,
        is_in_stock=True,
        category="RAM",
    )

    stats = {
        "scanned_products": 0,
        "new_products": 0,
        "price_drops": 0,
        "campaign_alerts": 0,
        "restock_alerts": 0,
        "errors": 0,
    }
    redirected = ParsedProduct(
        url="https://www.hepsiburada.com/gskill-ram-p-HBCV00001234",
        title="RAM Bellek",
        normal_price=1000.0,
        is_in_stock=True,
    )
    engine._process_product(redirected, category="RAM", stats=stats)

    updated = engine.db.get_product_by_url(redirected.url)
    assert updated is not None
    assert updated["is_in_stock"] == 0
    assert updated["title"] == "G.Skill 32GB DDR5 RAM"
    assert stats["scanned_products"] == 1


def test_p0_2_canonical_id_is_domain_scoped_and_concurrent_upsert_safe(tmp_path):
    db = Database(str(tmp_path / "canon_isolation.db"))
    db.init_db()

    p_inc, _, _ = db.upsert_product(
        url="https://www.incehesap.com/test-urun-fiyati-123456/",
        title="Incehesap Mouse 123456",
        store="İncehesap",
        normal_price=1200.0,
    )
    p_ty, _, _ = db.upsert_product(
        url="https://www.trendyol.com/marka/baska-urun-p-123456",
        title="Trendyol Klavye p-123456",
        store="Trendyol",
        normal_price=2400.0,
    )
    assert p_inc["id"] != p_ty["id"]
    assert db.get_product_by_url("https://www.incehesap.com/test-urun-fiyati-123456/")["id"] == p_inc["id"]
    assert db.get_product_by_url("https://www.trendyol.com/marka/baska-urun-p-123456")["id"] == p_ty["id"]

    # Concurrent upserts for the same canonical URL should not raise UNIQUE constraint errors
    url = "https://www.amazon.com.tr/dp/B0CONCUR01"

    def _worker(idx: int):
        prod, _, _ = db.upsert_product(
            url=url,
            title="Concurrent Monitor",
            store="Amazon",
            normal_price=15000.0 + idx,
        )
        return prod["id"]

    with ThreadPoolExecutor(max_workers=6) as pool:
        ids = list(pool.map(_worker, range(12)))

    assert len(set(ids)) == 1


def test_p0_3_dashboard_security_url_validation_csv_escape_and_no_inline_onclick(tmp_path):
    db = Database(str(tmp_path / "dash_sec.db"))
    db.init_db()
    db.upsert_product(
        url="https://www.vatanbilgisayar.com/test-gpu.html",
        title='=CMD("calc")\'";<script>alert(1)</script>',
        store="Vatan",
        normal_price=30000.0,
        campaign_price=25000.0,
    )
    app = create_app(db=db, engine=None)
    client = TestClient(app)

    bad_add = client.post("/api/add", json={"url": "javascript:alert(1)", "category": "Test"})
    assert bad_add.status_code == 400

    bad_bulk = client.post("/api/bulk-add", json={"urls": ["javascript:alert(1)"], "category": "Test"})
    assert bad_bulk.status_code == 200
    assert bad_bulk.json()["added"] == 0
    assert bad_bulk.json()["failed"] == 1

    csv_resp = client.get("/api/export-csv")
    assert csv_resp.status_code == 200
    assert "'=CMD(" in csv_resp.text

    html_resp = client.get("/")
    assert html_resp.status_code == 200
    assert 'onclick="openChart(' not in html_resp.text
    assert 'data-chart-id="' in html_resp.text
    assert 'function escapeHtml(' in html_resp.text
    assert 'function safeHttpUrl(' in html_resp.text


def test_p0_4_teknosa_zero_price_rejected_and_session_inherited():
    mock_session = MagicMock()
    scraper = TeknosaScraper(session=mock_session)
    assert scraper.session is mock_session

    zero_html = """
    <html><body>
      <h1 class="pdp-title">Samsung Odyssey Monitor</h1>
      <span class="prc">0 TL</span>
    </body></html>
    """
    assert scraper.parse_product_page(zero_html, "https://www.teknosa.com/samsung-p-123") is None


def test_p1_1_store_scoped_category_min_discount_does_not_collide(tmp_path):
    cfg_path = _write_min_config(tmp_path)
    engine = PriceTrackerEngine(config_path=cfg_path)

    # Amazon Televizyon has 70% threshold -> 20% rejected, 75% accepted
    amz_tv_url = "https://www.amazon.com.tr/dp/B0TVTEST01"
    vatan_tv_url = "https://www.vatanbilgisayar.com/samsung-55q70d-televizyon.html"
    assert engine.is_qualified_discount(
        title="Samsung 55Q70D 4K QLED TV",
        url=amz_tv_url,
        old_price=10000.0,
        new_price=8000.0,
        category="Televizyon",
    )[0] is False
    assert engine.is_qualified_discount(
        title="Samsung 55Q70D 4K QLED TV",
        url=amz_tv_url,
        old_price=10000.0,
        new_price=2400.0,
        category="Televizyon",
    )[0] is True

    # Vatan Televizyon falls back to global 15% -> 20% accepted
    assert engine.is_qualified_discount(
        title="Samsung 55Q70D 4K QLED TV",
        url=vatan_tv_url,
        old_price=10000.0,
        new_price=8000.0,
        category="Televizyon",
    )[0] is True


def test_p1_4_and_p1_7_runtime_alarm_persists_across_reload_and_ekle_domain_check(tmp_path):
    cfg_path = _write_min_config(tmp_path)
    engine = PriceTrackerEngine(config_path=cfg_path)
    notifier = TelegramNotifier(bot_token="", chat_id="")
    bot = TelegramBotService(notifier=notifier, db=engine.db, engine=engine)

    msg = bot._cmd_alarm(["rtx", "5080", "45000"])
    assert "Hedef Fiyat Avcısı Alarmı Kuruldu" in msg
    assert any(r["keyword"] == "rtx 5080" and r["max_price"] == 45000.0 for r in bot._target_alerts)

    engine._load_config(cfg_path)
    assert any(r["keyword"] == "rtx 5080" and r["max_price"] == 45000.0 for r in engine.target_alerts)

    spoof_resp = bot._cmd_ekle(["https://n11.com.evil.com/fake-item"])
    assert "Desteklenmeyen mağaza domaini" in spoof_resp


def test_p2_akakce_seller_count_fallback_and_mobile_ryzen_parser():
    html = """
    <ul id="APL">
      <li>
        <a href="/laptop/en-ucuz-apple-macbook-air-m3-fiyati,111.html" title="MacBook Air M3 16GB 256GB">
          <h3 class="pn_v8">MacBook Air M3 16GB 256GB</h3>
          <span class="pt_v8">42.999 TL</span>
          <span class="sc_v8">18 satıcı</span>
        </a>
      </li>
    </ul>
    """
    cand = parse_akakce_search_html(
        html=html,
        target_model="",
        query="MacBook Air M3",
        source_brand="Apple",
        source_price=45000.0,
    )
    assert cand is not None
    assert cand["seller_count"] == 18

    spec_hs = extract_hardware_spec("ASUS TUF A15 Ryzen 7 8845HS 16GB DDR5 512GB SSD RTX 4060", "Laptop")
    spec_ai = extract_hardware_spec("ASUS Zenbook S 16 Ryzen AI 9 HX 370 32GB 1TB SSD", "Laptop")
    assert spec_hs.get("cpu") == "Ryzen 7 8845HS"
    assert spec_ai.get("cpu") == "Ryzen AI 9 370"
