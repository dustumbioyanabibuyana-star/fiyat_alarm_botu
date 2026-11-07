import os
import sqlite3
import pytest
from datetime import datetime, timedelta
from database import Database


@pytest.fixture
def temp_db(tmp_path):
    db_file = tmp_path / "test_tracker.db"
    db = Database(str(db_file))
    db.init_db()
    return db


def test_market_benchmarks_table_created(temp_db):
    """Verifies market_benchmarks table and indices exist in initialized DB."""
    with temp_db._get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='market_benchmarks'")
        row = cursor.fetchone()
        assert row is not None, "market_benchmarks table must be created in init_db"


def test_save_and_get_market_benchmark_fresh(temp_db):
    """Verifies saving and retrieving a market benchmark within TTL."""
    temp_db.save_market_benchmark(
        search_key="amd ryzen 7 9800x3d",
        canonical_model="AMD Ryzen 7 9800X3D",
        lowest_price=22795.78,
        direct_url="https://www.akakce.com/islemci/en-ucuz-amd-ryzen-7-9800x3d-sekiz-cekirdek-4-7-ghz-fiyati,812013733.html",
        seller_count=124,
        source="akakce"
    )

    bench = temp_db.get_market_benchmark("amd ryzen 7 9800x3d", max_age_hours=2)
    assert bench is not None
    assert bench["canonical_model"] == "AMD Ryzen 7 9800X3D"
    assert pytest.approx(bench["lowest_price"], 0.01) == 22795.78
    assert bench["seller_count"] == 124
    assert "812013733.html" in bench["direct_url"]
    assert bench["source"] == "akakce"


def test_get_market_benchmark_expired_ttl(temp_db):
    """Verifies expired cache entries are ignored when exceeding max_age_hours."""
    # Insert entry with older updated_at
    past_time = (datetime.now() - timedelta(hours=3)).strftime("%Y-%m-%d %H:%M:%S")
    with temp_db._get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO market_benchmarks (search_key, canonical_model, lowest_price, seller_count, direct_url, source, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, ("rtx 5080", "RTX 5080", 55000.0, 45, "https://akakce.com/rtx5080.html", "akakce", past_time))
        conn.commit()

    bench = temp_db.get_market_benchmark("rtx 5080", max_age_hours=2)
    assert bench is None, "Expired benchmark should return None"

    # But querying with max_age_hours=4 should return it
    bench_old = temp_db.get_market_benchmark("rtx 5080", max_age_hours=4)
    assert bench_old is not None
    assert bench_old["canonical_model"] == "RTX 5080"
