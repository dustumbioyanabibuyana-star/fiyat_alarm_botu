import pytest
from unittest.mock import MagicMock
from database import Database
from main import PriceTrackerEngine


def test_db_get_product_count_query(tmp_path):
    db_file = str(tmp_path / "test_count.db")
    db = Database(db_file)
    db.init_db()

    # Step 1: get_product_count must exist on Database
    assert hasattr(db, "get_product_count")
    assert db.get_product_count() == 0

    # Step 2: Add 3 products
    for i in range(3):
        db.upsert_product(
            url=f"https://www.vatanbilgisayar.com/item-{i}.html",
            title=f"Item {i}",
            store="Vatan",
            normal_price=1000.0 * (i + 1),
            is_in_stock=True,
        )

    assert db.get_product_count() == 3


def test_engine_uses_get_product_count_without_loading_all_products(tmp_path):
    db_file = str(tmp_path / "test_count_engine.db")
    db = Database(db_file)
    db.init_db()

    for i in range(5):
        db.upsert_product(
            url=f"https://www.vatanbilgisayar.com/item-{i}.html",
            title=f"Item {i}",
            store="Vatan",
            normal_price=1000.0 * (i + 1),
            is_in_stock=True,
        )

    # Spy on get_all_products to ensure _get_product_count does NOT invoke it
    db.get_all_products = MagicMock(side_effect=RuntimeError("get_all_products should not be called!"))

    engine = PriceTrackerEngine(db=db, dashboard_enabled=False)
    count = engine._get_product_count()
    assert count == 5
    assert db.get_all_products.call_count == 0
