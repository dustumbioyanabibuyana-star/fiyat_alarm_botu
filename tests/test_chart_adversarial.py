"""
Adversarial Stress Test Suite for Modernized Matplotlib Chart Generator
Milestone 2 Challenge Verification by Challenger 2.
"""

from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta
import io
import random
from typing import Any, Dict, List
from fastapi.testclient import TestClient
from PIL import Image
import pytest

from chart_generator import generate_price_chart, format_lira
from database import Database
from web_dashboard import create_app


def verify_png(png_bytes: bytes) -> Image.Image:
    """Helper to verify PNG magic header and PIL image integrity."""
    assert isinstance(png_bytes, bytes), "Output is not bytes"
    assert len(png_bytes) > 1000, f"Output too small: {len(png_bytes)} bytes"
    assert png_bytes.startswith(b"\x89PNG\r\n\x1a\n"), "Missing or corrupt PNG magic header"
    
    # Load and verify with Pillow
    stream = io.BytesIO(png_bytes)
    img = Image.open(stream)
    img.verify()
    
    # Re-open for inspection (verify closes the file)
    stream.seek(0)
    img = Image.open(stream)
    assert img.format == "PNG"
    assert img.size[0] > 800 and img.size[1] > 400
    return img


def test_format_lira():
    """Verify Turkish Lira currency formatting."""
    assert format_lira(58000.0) == "58.000 ₺"
    assert format_lira(0.0) == "0 ₺"
    assert format_lira(1234567.89) == "1.234.568 ₺"
    assert format_lira(99.4) == "99 ₺"


def test_empty_history_with_current_price():
    """Empty history with current_price in product."""
    prod = {"store": "Hepsiburada", "title": "Empty History Item", "current_price": 42000.0}
    png = generate_price_chart(prod, [])
    img = verify_png(png)
    assert img.size[0] > 1000


def test_empty_history_with_normal_price_only():
    """Empty history with only normal_price in product."""
    prod = {"store": "Amazon", "title": "Only Normal Price", "normal_price": 35000.0}
    png = generate_price_chart(prod, [])
    verify_png(png)


def test_empty_history_with_zero_price():
    """Adversarial: Empty history with zero price in product."""
    prod = {"store": "Vatan", "title": "Zero Price Item", "current_price": 0.0}
    png = generate_price_chart(prod, [])
    verify_png(png)


def test_empty_history_with_negative_price():
    """Adversarial: Empty history with negative price in product."""
    prod = {"store": "Trendyol", "title": "Negative Price Item", "current_price": -500.0}
    png = generate_price_chart(prod, [])
    verify_png(png)


def test_history_all_zero_or_negative_prices():
    """Adversarial: History contains only zero and negative prices (should skip all and fallback)."""
    prod = {"store": "Vatan", "title": "Invalid Prices History", "current_price": 45000.0}
    hist = [
        {"recorded_at": "2026-10-01 10:00:00", "price": 0.0},
        {"recorded_at": "2026-10-05 10:00:00", "price": -100.0},
        {"recorded_at": "2026-10-10 10:00:00", "price": -50.0},
    ]
    png = generate_price_chart(prod, hist)
    verify_png(png)


def test_single_point_history():
    """Single point history."""
    prod = {"store": "Vatan", "title": "Single Point", "current_price": 50000.0}
    hist = [{"recorded_at": "2026-10-01 10:00:00", "price": 50000.0}]
    png = generate_price_chart(prod, hist)
    verify_png(png)


def test_dense_dataset_500_points():
    """Stress test: 500 historical points over 1 year."""
    prod = {"store": "İtopya", "title": "High Density Data GPU", "current_price": 45000.0}
    base_time = datetime(2025, 10, 1, 0, 0, 0)
    hist: List[Dict[str, Any]] = []
    
    cur_p = 50000.0
    for i in range(500):
        t = base_time + timedelta(hours=i * 18)
        cur_p += random.choice([-250, -100, 0, 50, 150, 300])
        cur_p = max(10000.0, cur_p)
        hist.append({
            "recorded_at": t.strftime("%Y-%m-%d %H:%M:%S"),
            "price": cur_p
        })
        
    png = generate_price_chart(prod, hist)
    img = verify_png(png)
    assert len(png) > 10000


def test_extreme_price_spikes():
    """Stress test: Extreme price spikes (1 TL to 100,000,000 TL)."""
    prod = {"store": "Vatan", "title": "Extreme Price Spikes", "current_price": 100000000.0}
    hist = [
        {"recorded_at": "2026-01-01 10:00:00", "price": 1.0},
        {"recorded_at": "2026-02-01 10:00:00", "price": 100000000.0},
        {"recorded_at": "2026-03-01 10:00:00", "price": 5.0},
        {"recorded_at": "2026-04-01 10:00:00", "price": 50000000.0},
        {"recorded_at": "2026-05-01 10:00:00", "price": 100000000.0},
    ]
    png = generate_price_chart(prod, hist)
    verify_png(png)


def test_flat_prices_across_all_dates():
    """Stress test: Identical flat prices across all dates."""
    prod = {"store": "Teknosa", "title": "Flat Price Item", "current_price": 29999.0}
    base_time = datetime(2026, 8, 1, 10, 0, 0)
    hist = [
        {"recorded_at": (base_time + timedelta(days=i)).strftime("%Y-%m-%d %H:%M:%S"), "price": 29999.0}
        for i in range(30)
    ]
    png = generate_price_chart(prod, hist)
    verify_png(png)


def test_current_price_equals_lowest_price_badge():
    """Current price is record lowest (tests collision avoidance single unified badge)."""
    prod = {"store": "Vatan", "title": "All Time Low", "current_price": 40000.0}
    hist = [
        {"recorded_at": "2026-10-01 10:00:00", "price": 60000.0},
        {"recorded_at": "2026-10-10 10:00:00", "price": 50000.0},
        {"recorded_at": "2026-10-20 10:00:00", "price": 40000.0},  # Latest is lowest
    ]
    png = generate_price_chart(prod, hist)
    verify_png(png)


def test_current_price_higher_than_lowest():
    """Current price is higher than record lowest (separate badges)."""
    prod = {"store": "Vatan", "title": "Price Rebound", "current_price": 55000.0}
    hist = [
        {"recorded_at": "2026-10-01 10:00:00", "price": 60000.0},
        {"recorded_at": "2026-10-10 10:00:00", "price": 38000.0},  # Dip at index 1
        {"recorded_at": "2026-10-20 10:00:00", "price": 55000.0},  # Rebound
    ]
    png = generate_price_chart(prod, hist)
    verify_png(png)


def test_dip_at_first_point():
    """Dip price is at index 0."""
    prod = {"store": "Vatan", "title": "Dip At Start", "current_price": 70000.0}
    hist = [
        {"recorded_at": "2026-10-01 10:00:00", "price": 30000.0},  # Dip at index 0
        {"recorded_at": "2026-10-10 10:00:00", "price": 50000.0},
        {"recorded_at": "2026-10-20 10:00:00", "price": 70000.0},
    ]
    png = generate_price_chart(prod, hist)
    verify_png(png)


def test_dip_at_middle_point():
    """Dip price is at middle point."""
    prod = {"store": "Vatan", "title": "Dip In Middle", "current_price": 60000.0}
    hist = [
        {"recorded_at": "2026-10-01 10:00:00", "price": 50000.0},
        {"recorded_at": "2026-10-05 10:00:00", "price": 45000.0},
        {"recorded_at": "2026-10-10 10:00:00", "price": 35000.0},  # Dip in middle
        {"recorded_at": "2026-10-15 10:00:00", "price": 48000.0},
        {"recorded_at": "2026-10-20 10:00:00", "price": 60000.0},
    ]
    png = generate_price_chart(prod, hist)
    verify_png(png)


def test_identical_timestamps_multiple_entries():
    """Adversarial: Multiple price updates at the exact same second."""
    prod = {"store": "Tebilon", "title": "Same Timestamp Entries", "current_price": 45000.0}
    hist = [
        {"recorded_at": "2026-10-10 12:00:00", "price": 48000.0},
        {"recorded_at": "2026-10-10 12:00:00", "price": 46000.0},
        {"recorded_at": "2026-10-10 12:00:00", "price": 45000.0},
    ]
    png = generate_price_chart(prod, hist)
    verify_png(png)


def test_date_formats_and_disorder():
    """Adversarial: Various date formats, ISO-8601 with T and milliseconds, datetime objects, invalid strings, out-of-order."""
    prod = {"store": "Tebilon", "title": "Diverse Dates Item", "current_price": 31000.0}
    hist = [
        {"recorded_at": "2026-10-15T14:30:00.123456", "price": 33000.0}, # ISO with T and microseconds
        {"first_seen_at": "2026-09-01", "price": 39000.0},                # YYYY-MM-DD
        {"recorded_at": datetime(2026, 10, 5, 12, 0, 0), "price": 36000.0}, # datetime object
        {"recorded_at": "corrupted-date-not-valid", "price": 32000.0},    # Invalid string fallback
        {"recorded_at": None, "price": 31500.0},                           # None fallback
        {"recorded_at": "2026-10-20 18:00:00", "price": 31000.0},         # Standard
    ]
    png = generate_price_chart(prod, hist)
    verify_png(png)


def test_very_long_title_truncation():
    """Title exceeding 55 characters should be safely truncated with '...' without crash."""
    prod = {
        "store": "Gaming.Gen.TR",
        "title": "A" * 200,
        "current_price": 25000.0
    }
    hist = [
        {"recorded_at": "2026-10-01 10:00:00", "price": 27000.0},
        {"recorded_at": "2026-10-10 10:00:00", "price": 25000.0},
    ]
    png = generate_price_chart(prod, hist)
    verify_png(png)


def test_thread_safety_concurrent_calls():
    """
    Stress test: 10 concurrent threads generating charts simultaneously.
    Verifies that _chart_lock prevents matplotlib GUI state race conditions or data corruption.
    """
    num_threads = 10
    results = []

    def worker_task(thread_id: int):
        prod = {
            "store": f"Store-{thread_id}",
            "title": f"Concurrent Product {thread_id}",
            "current_price": float(10000 + thread_id * 500)
        }
        hist = [
            {"recorded_at": f"2026-10-0{i+1} 10:00:00", "price": float(12000 - i * 300 + thread_id * 50)}
            for i in range(8)
        ]
        return generate_price_chart(prod, hist)

    with ThreadPoolExecutor(max_workers=num_threads) as executor:
        futures = [executor.submit(worker_task, i) for i in range(num_threads)]
        for f in as_completed(futures):
            results.append(f.result())

    assert len(results) == num_threads
    for png in results:
        verify_png(png)


def test_web_dashboard_chart_integration(tmp_path):
    """
    Integration stress test: FastAPI endpoint /api/chart/{product_id}
    Tests product with history, product with empty history, 404 response, and concurrent API requests.
    """
    db_file = tmp_path / "dash_adv_test.db"
    db = Database(str(db_file))
    db.init_db()

    # Product 1: Multiple history points
    p1, _, _ = db.upsert_product(
        url="https://vatanbilgisayar.com/p1",
        title="Product With History",
        store="Vatan",
        normal_price=50000.0,
    )
    db.record_history(p1["id"], 55000.0, "Norm", "2026-10-01 10:00:00")
    db.record_history(p1["id"], 48000.0, "Disc", "2026-10-10 10:00:00")

    # Product 2: Zero history points
    p2, _, _ = db.upsert_product(
        url="https://vatanbilgisayar.com/p2",
        title="Product Zero History",
        store="Vatan",
        normal_price=20000.0,
    )

    app = create_app(db=db)
    client = TestClient(app)

    # 1. Product with history
    resp1 = client.get(f"/api/chart/{p1['id']}")
    assert resp1.status_code == 200
    assert resp1.headers["content-type"] == "image/png"
    verify_png(resp1.content)

    # 2. Product without history
    resp2 = client.get(f"/api/chart/{p2['id']}")
    assert resp2.status_code == 200
    assert resp2.headers["content-type"] == "image/png"
    verify_png(resp2.content)

    # 3. Product not found
    resp404 = client.get("/api/chart/999999")
    assert resp404.status_code == 404
    assert resp404.json() == {"detail": "Ürün bulunamadı"}

    # 4. Concurrent requests across threads
    def fetch_chart(prod_id: int):
        return client.get(f"/api/chart/{prod_id}")

    with ThreadPoolExecutor(max_workers=5) as pool:
        futures = [pool.submit(fetch_chart, p1["id"]) for _ in range(5)] + \
                  [pool.submit(fetch_chart, p2["id"]) for _ in range(5)]
        for f in as_completed(futures):
            res = f.result()
            assert res.status_code == 200
            assert res.headers["content-type"] == "image/png"
            verify_png(res.content)
