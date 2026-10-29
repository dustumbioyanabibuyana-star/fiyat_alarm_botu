import io
import time
import pytest
from unittest.mock import MagicMock
from scrapers.base import DomainCircuitBreaker, get_dynamic_referer
from database import Database
from web_dashboard import create_app, BulkAddRequest
from fastapi.testclient import TestClient


def test_domain_circuit_breaker():
    breaker = DomainCircuitBreaker()
    domain = "test-store.com"

    # Initially available
    breaker.record_success(domain)
    is_avail, rem = breaker.is_available(domain)
    assert is_avail is True
    assert rem == 0

    # First failure does not trip
    tripped = breaker.record_failure(domain, "403 Forbidden", cooldown_seconds=10)
    assert tripped is False
    is_avail, _ = breaker.is_available(domain)
    assert is_avail is True

    # Second failure trips breaker
    tripped2 = breaker.record_failure(domain, "403 Forbidden", cooldown_seconds=10)
    assert tripped2 is True
    is_avail, rem = breaker.is_available(domain)
    assert is_avail is False
    assert 5 <= rem <= 10

    # Success resets breaker immediately
    breaker.record_success(domain)
    is_avail, rem = breaker.is_available(domain)
    assert is_avail is True
    assert rem == 0


def test_dynamic_referer_generator():
    url1 = "https://www.hepsiburada.com/ekran-kartlari-c-204"
    ref1 = get_dynamic_referer(url1)
    assert ref1.startswith("http")
    assert "hepsiburada.com" in ref1 or "google.com" in ref1

    url2 = "https://www.amazon.com.tr/s?k=rtx+5080"
    ref2 = get_dynamic_referer(url2)
    assert ref2.startswith("http")
    assert "amazon.com.tr" in ref2 or "google.com" in ref2


def test_web_dashboard_export_csv(tmp_path):
    db_file = tmp_path / "test_csv.db"
    db = Database(str(db_file))
    db.init_db()

    # Seed one product with correct signature
    db.upsert_product(
        url="https://www.amazon.com.tr/dp/B0TEST01",
        title="Test GPU 5080",
        store="Amazon",
        normal_price=95000.0,
        campaign_price=90000.0,
        is_in_stock=True,
        category="Ekran Kartı",
    )

    app = create_app(db=db, engine=MagicMock())
    client = TestClient(app)

    res = client.get("/api/export-csv")
    assert res.status_code == 200
    assert "text/csv" in res.headers["content-type"]
    assert "fiyat_alarm_urunler.csv" in res.headers["content-disposition"]
    
    # Check UTF-8 BOM and headers
    text = res.content.decode("utf-8-sig")
    assert "ID;Mağaza;Ürün Başlığı;Kategori" in text or "ID;Magaza;Urun Basligi;Kategori" in text
    assert "Test GPU 5080" in text
    assert "90000,00" in text


def test_web_dashboard_bulk_add(tmp_path):
    db_file = tmp_path / "test_bulk.db"
    db = Database(str(db_file))
    db.init_db()

    mock_engine = MagicMock()
    mock_engine.products = []

    app = create_app(db=db, engine=mock_engine)
    client = TestClient(app)

    urls = [
        "https://www.amazon.com.tr/dp/B0BULK01",
        "https://www.hepsiburada.com/bulk-gpu-pm-01",
        "invalid-not-a-url",
    ]
    res = client.post("/api/bulk-add", json={"urls": urls, "category": "Test Ekran Kartı"})
    assert res.status_code == 200
    data = res.json()
    assert data["success"] is True
    assert data["added"] == 2
    assert data["failed"] == 1
    assert data["total"] == 3

    # Check targets saved to DB
    targets = db.get_custom_targets()
    assert len(targets) == 2


def test_tiered_scheduling_logic(tmp_path):
    from main import PriceTrackerEngine
    cfg_file = tmp_path / "config.yaml"
    import yaml
    with open(cfg_file, "w", encoding="utf-8") as f:
        yaml.dump({"categories": [], "products": []}, f)

    engine = PriceTrackerEngine(config_path=str(cfg_file), db_path=str(tmp_path / "tier.db"))
    engine.is_baseline_run = False

    # VIP target: runs every cycle
    vip_target = {"url": "https://www.amazon.com.tr/s?k=5090", "tier": "vip"}
    engine.current_cycle = 1
    assert engine.is_target_due(vip_target) is True
    engine.current_cycle = 2
    assert engine.is_target_due(vip_target) is True

    # Standard target with interval 2
    std_target = {"url": "https://www.vatan.com/cat", "tier": "standard", "cycle_interval": 2}
    engine.current_cycle = 1
    assert engine.is_target_due(std_target) is True
    engine.current_cycle = 2
    assert engine.is_target_due(std_target) is False
    engine.current_cycle = 3
    assert engine.is_target_due(std_target) is True

    # Relaxed target with interval 3
    rel_target = {"url": "https://www.teknosa.com/chair", "tier": "relaxed", "cycle_interval": 3}
    engine.current_cycle = 1
    assert engine.is_target_due(rel_target) is True
    engine.current_cycle = 2
    assert engine.is_target_due(rel_target) is False
    engine.current_cycle = 3
    assert engine.is_target_due(rel_target) is False
    engine.current_cycle = 4
    assert engine.is_target_due(rel_target) is True
