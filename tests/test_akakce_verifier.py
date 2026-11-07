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


SAMPLE_AKAKCE_HTML = """
<div id="APL">
  <ul>
    <li>
      <a href="/islemci/en-ucuz-amd-ryzen-7-7800x3d-sekiz-cekirdek-4-2-ghz-fiyati,334009206.html" title="AMD Ryzen 7 7800X3D Sekiz Çekirdek 4.2 GHz İşlemci">
        AMD Ryzen 7 7800X3D Sekiz Çekirdek 4.2 GHz İşlemci
      </a>
      <span class="pt_v8">15.582,00 TL+248 FİYAT</span>
    </li>
    <li>
      <a href="/islemci/en-ucuz-amd-ryzen-7-9800x3d-sekiz-cekirdek-4-7-ghz-fiyati,812013733.html" title="AMD Ryzen 7 9800X3D Sekiz Çekirdek 4.7 GHz İşlemci">
        AMD Ryzen 7 9800X3D Sekiz Çekirdek 4.7 GHz İşlemci
      </a>
      <span class="pt_v8">22.795,78 TL+123 FİYAT</span>
    </li>
  </ul>
</div>
"""


def test_parse_akakce_search_html_model_guard():
    """Verifies that 7800X3D is rejected when searching for 9800X3D."""
    from akakce_verifier import parse_akakce_search_html

    result = parse_akakce_search_html(SAMPLE_AKAKCE_HTML, target_model="9800X3D")
    assert result is not None
    assert "9800X3D" in result["canonical_model"]
    assert pytest.approx(result["lowest_price"], 0.01) == 22795.78
    assert result["seller_count"] == 123
    assert result["direct_url"].startswith("https://www.akakce.com/islemci/")


def test_parse_akakce_search_html_no_match():
    """Verifies None is returned when target model is not present in results."""
    from akakce_verifier import parse_akakce_search_html

    result = parse_akakce_search_html(SAMPLE_AKAKCE_HTML, target_model="RTX 5090")
    assert result is None


def test_build_akakce_search_query():
    """Verifies clean query, target model, and search key extraction."""
    from akakce_verifier import build_akakce_search_query

    title = "AMD Ryzen 7 9800X3D 4.7GHz 96MB AM5 Tray Fansız Kutusuz İşlemci"
    query, model, search_key = build_akakce_search_query(title, category="İşlemci")
    assert "9800X3D" in query.upper()
    assert "Tray" not in query
    assert "Kutusuz" not in query
    assert "9800X3D" in model.upper()
    assert "9800x3d" in search_key.lower()


def test_verify_product_price_cache_hit(temp_db, monkeypatch):
    """Verifies that a valid cached entry returns immediately without any network calls."""
    from akakce_verifier import verify_product_price

    temp_db.save_market_benchmark(
        search_key="ryzen 7 9800x3d",
        canonical_model="AMD Ryzen 7 9800X3D",
        lowest_price=22795.78,
        direct_url="https://www.akakce.com/islemci/9800x3d.html",
        seller_count=120,
    )

    # Monkeypatch requests to fail if called
    def mock_get(*args, **kwargs):
        raise RuntimeError("Network should not be called on cache hit!")

    import curl_cffi.requests
    monkeypatch.setattr(curl_cffi.requests, "get", mock_get)

    res = verify_product_price(
        title="AMD Ryzen 7 9800X3D İşlemci",
        category="İşlemci",
        current_price=23500.0,
        db=temp_db,
    )
    assert res is not None
    assert pytest.approx(res["lowest_price"], 0.01) == 22795.78
    assert res["direct_url"] == "https://www.akakce.com/islemci/9800x3d.html"


def test_verify_product_price_network_mock(temp_db, monkeypatch):
    """Verifies network fetching when cache misses, and subsequent DB persistence."""
    from akakce_verifier import verify_product_price

    class MockResponse:
        status_code = 200
        text = SAMPLE_AKAKCE_HTML

    import curl_cffi.requests
    monkeypatch.setattr(curl_cffi.requests, "get", lambda *args, **kwargs: MockResponse())

    res = verify_product_price(
        title="AMD Ryzen 7 9800X3D İşlemci",
        category="İşlemci",
        current_price=24000.0,
        db=temp_db,
    )
    assert res is not None
    assert pytest.approx(res["lowest_price"], 0.01) == 22795.78
    assert res["seller_count"] == 123

    # Check that it was saved into temp_db
    cached = temp_db.get_market_benchmark("ryzen 7 9800x3d", max_age_hours=2)
    assert cached is not None
    assert pytest.approx(cached["lowest_price"], 0.01) == 22795.78


def test_verify_product_price_fail_safe(temp_db, monkeypatch):
    """Verifies that network errors/timeouts return None without raising exceptions."""
    from akakce_verifier import verify_product_price

    def mock_get_fail(*args, **kwargs):
        raise TimeoutError("Connection to Akakçe timed out")

    import curl_cffi.requests
    monkeypatch.setattr(curl_cffi.requests, "get", mock_get_fail)

    res = verify_product_price(
        title="Bilinmeyen Ürün Test Model",
        category="Donanım",
        current_price=1000.0,
        db=temp_db,
    )
    assert res is None, "Fail-safe must return None on exception"


def test_analyze_discount_with_akakce_cheaper_warning(temp_db):
    """Verifies that analyze_discount flags fake/expensive discount if Akakçe has cheaper sellers."""
    from analytics import analyze_discount

    # Insert fake product & history
    product_row, _, _ = temp_db.upsert_product("https://amazon.com/p1", "Amazon", "AMD Ryzen 7 9800X3D", "İşlemci", 25000.0, 30000.0)
    product_id = product_row["id"]
    temp_db.record_history(product_id, 30000.0)
    temp_db.record_history(product_id, 29000.0)
    temp_db.record_history(product_id, 28000.0)

    akakce_bench = {
        "lowest_price": 22795.78,
        "seller_count": 123,
        "direct_url": "https://akakce.com/islemci/9800x3d.html",
        "is_cheaper_than_store": True,
        "is_store_lowest": False,
    }

    analysis = analyze_discount(
        temp_db,
        product_id=product_id,
        new_price=25000.0,
        claimed_old_price=30000.0,
        akakce_benchmark=akakce_bench,
    )

    assert analysis["is_fake"] is True
    assert "AKAKÇE UYARISI" in analysis["compact_badge"]
    assert "22.795" in analysis["compact_badge"]


def test_analyze_discount_with_akakce_market_record(temp_db):
    """Verifies that analyze_discount awards market record if store price beats Akakçe lowest."""
    from analytics import analyze_discount

    product_row, _, _ = temp_db.upsert_product("https://amazon.com/p2", "Amazon", "AMD Ryzen 7 9800X3D", "İşlemci", 22000.0, 26000.0)
    product_id = product_row["id"]
    temp_db.record_history(product_id, 26000.0)
    temp_db.record_history(product_id, 25000.0)
    temp_db.record_history(product_id, 24000.0)

    akakce_bench = {
        "lowest_price": 22795.78,
        "seller_count": 123,
        "direct_url": "https://akakce.com/islemci/9800x3d.html",
        "is_cheaper_than_store": False,
        "is_store_lowest": True,
    }

    analysis = analyze_discount(
        temp_db,
        product_id=product_id,
        new_price=22000.0,
        claimed_old_price=26000.0,
        akakce_benchmark=akakce_bench,
    )

    assert analysis["is_fake"] is False
    assert "TÜM PİYASANIN EN UCUZU" in analysis["compact_badge"]
    assert "22.795" in analysis["compact_badge"]


def test_notifier_direct_akakce_button():
    """Verifies that notifier creates direct product link button when akakce_benchmark has direct_url."""
    from notifier import TelegramNotifier

    notifier = TelegramNotifier()
    akakce_bench = {
        "lowest_price": 22795.78,
        "seller_count": 123,
        "direct_url": "https://www.akakce.com/islemci/en-ucuz-amd-ryzen-7-9800x3d-fiyati,812013733.html",
    }

    kb = notifier.create_deal_keyboard(
        product_url="https://amazon.com.tr/dp/B0XXX",
        title="AMD Ryzen 7 9800X3D İşlemci",
        category="İşlemci",
        akakce_benchmark=akakce_bench,
    )

    found_akakce = False
    for row in kb["inline_keyboard"]:
        for btn in row:
            if btn.get("text") == "🔍 Akakçe":
                assert btn["url"] == akakce_bench["direct_url"]
                found_akakce = True
    assert found_akakce, "Direct Akakçe URL button must be present in inline keyboard"


def test_main_process_product_akakce_integration(temp_db, monkeypatch):
    """Verifies that main._process_product queries Akakçe verification and attaches it to notification."""
    import main
    from main import PriceTrackerEngine
    from scrapers.base import ParsedProduct

    bot = PriceTrackerEngine(db=temp_db)
    bot.is_baseline_run = False

    # Pre-populate product in DB with old high price
    prod_row, _, _ = temp_db.upsert_product(
        url="https://vatan.com/p_9800",
        title="AMD Ryzen 7 9800X3D İşlemci",
        store="Vatan",
        normal_price=30000.0,
        category="İşlemci",
    )
    temp_db.record_history(prod_row["id"], 30000.0)
    temp_db.record_history(prod_row["id"], 29000.0)

    # Mock akakce_verifier.verify_product_price
    called_akakce = []
    def mock_verify(*args, **kwargs):
        called_akakce.append(kwargs)
        return {
            "lowest_price": 22795.78,
            "seller_count": 120,
            "direct_url": "https://akakce.com/islemci/9800x3d.html",
            "is_cheaper_than_store": False,
            "is_store_lowest": True,
        }

    import akakce_verifier
    monkeypatch.setattr(akakce_verifier, "verify_product_price", mock_verify)

    # Mock notifier.send_price_drop
    sent_notifications = []
    monkeypatch.setattr(bot.notifier, "send_price_drop", lambda *args, **kwargs: sent_notifications.append(kwargs))

    # New scraped product with price drop to 22000 TL
    scraped = ParsedProduct(
        url="https://vatan.com/p_9800",
        title="AMD Ryzen 7 9800X3D İşlemci",
        normal_price=22000.0,
        is_in_stock=True,
    )

    stats = {"price_drops": 0, "new_products": 0, "restocks": 0, "scanned_products": 0}
    bot._process_product(scraped, category="İşlemci", stats=stats, is_detail_page=True)

    assert len(called_akakce) == 1, "verify_product_price should be called when price drop alert is triggered"
    assert len(sent_notifications) == 1, "send_price_drop should be called"
    assert sent_notifications[0].get("akakce_benchmark") is not None
    assert sent_notifications[0]["akakce_benchmark"]["lowest_price"] == 22795.78


def test_format_price_drop_message_includes_akakce_in_piyasa():
    """Verifies that format_price_drop_message includes Akakçe lowest price in Piyasa section."""
    from notifier import TelegramNotifier

    notifier = TelegramNotifier()
    prod = {
        "id": 1,
        "title": "AMD Ryzen 7 9800X3D İşlemci",
        "url": "https://vatan.com/p",
        "store": "Vatan",
        "category": "İşlemci",
    }
    akakce_bench = {
        "lowest_price": 22795.78,
        "seller_count": 122,
        "direct_url": "https://akakce.com/islemci/9800x3d.html",
        "is_cheaper_than_store": False,
        "is_store_lowest": True,
    }

    msg = notifier.format_price_drop_message(
        product=prod,
        old_price=26000.0,
        new_price=22000.0,
        akakce_benchmark=akakce_bench,
    )
    assert "Akakçe: 22.795,78 TL (122 satıcı)" in msg
    assert "💡 <b>Piyasa:</b>" in msg



