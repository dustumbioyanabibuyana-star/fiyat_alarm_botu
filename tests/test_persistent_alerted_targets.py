import pytest
from unittest.mock import MagicMock, patch
from scrapers.base import ParsedProduct
from database import Database
from main import PriceTrackerEngine


def test_alerted_targets_persistence(tmp_path):
    db_file = str(tmp_path / "test_targets.db")
    db = Database(db_file)
    db.init_db()

    url = "https://www.vatanbilgisayar.com/rtx-5090-target.html"
    kw = "5090"

    # Step 1: Record alerted target in DB
    assert hasattr(db, "record_alerted_target")
    assert hasattr(db, "get_alerted_targets")
    assert len(db.get_alerted_targets()) == 0

    db.record_alerted_target(url, kw, 150000.0)
    alerted = db.get_alerted_targets()
    assert (url, kw) in alerted

    # Step 2: Initialize engine with this DB - should load persistent alerted targets
    engine = PriceTrackerEngine(db=db, dashboard_enabled=False)
    assert (url, kw) in engine._alerted_targets

    # Step 3: Trigger scanning with product matching the rule
    engine.notifier = MagicMock()
    engine.ui = MagicMock()
    engine.is_baseline_run = False
    engine.target_alerts = [{"keyword": kw, "max_price": 200000.0}]

    product = ParsedProduct(url=url, title="MSI RTX 5090 Suprim", normal_price=150000.0, is_in_stock=True)
    stats = {"price_drops": 0, "new_products": 0, "restocks": 0, "scanned_products": 0}
    engine._process_product(product, category="Ekran Kartı", stats=stats, is_detail_page=True)

    # Should NOT send target alert because it was loaded from persistent DB!
    assert engine.notifier.send_target_hit.call_count == 0

    # Step 4: A new product matching target should alert and record to DB
    new_url = "https://www.vatanbilgisayar.com/rtx-5090-asus.html"
    new_prod = ParsedProduct(url=new_url, title="ASUS RTX 5090 TUF", normal_price=160000.0, is_in_stock=True)
    engine._process_product(new_prod, category="Ekran Kartı", stats=stats, is_detail_page=True)

    assert engine.notifier.send_target_hit.call_count == 1
    assert (new_url, kw) in engine._alerted_targets
    assert (new_url, kw) in db.get_alerted_targets()
