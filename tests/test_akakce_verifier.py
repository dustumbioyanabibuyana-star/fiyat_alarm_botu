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


def test_is_prebuilt_system_detection():
    """Verifies that OEM prebuilt PCs and store bundles are properly detected."""
    from hardware_parser import is_prebuilt_system, extract_hardware_spec

    # 1. Retailer OEM Packages & Gaming PCs
    dh_ant = "DH-ANT /INTEL Core Ultra 5 250KF Plus/ GIGABYTE GeForce RTX 5070 12GB / 16GB DDR5 / 500GB M.2 SSD / OEM PAKET"
    assert is_prebuilt_system(dh_ant, "OEM Paketler") is True
    assert is_prebuilt_system("DRAGON-5090 V2 /AMD Ryzen 9 9900X3D/ MSI GeForce RTX 5080 16GB / OEM PAKET", "OEM Paket") is True
    assert is_prebuilt_system("PLANET-WARRIOR / AMD Ryzen 5 7500F / ASUS RTX 4070 SUPER / GAMING PC", "Hazır Sistem") is True

    # 2. Standalone components must NOT be prebuilts
    assert is_prebuilt_system("AMD Ryzen 7 9800X3D Sekiz Çekirdek 4.7 GHz İşlemci", "İşlemci") is False
    assert is_prebuilt_system("Gigabyte GeForce RTX 5070 Windforce OC 12GB Ekran Kartı", "Ekran Kartı") is False
    assert is_prebuilt_system("MSI MPG 271QRX QD-OLED 360Hz Gaming Monitor", "Monitör") is False

    # 3. Laptops must NOT be classified as prebuilt desktop systems
    laptop_title = "Asus ROG Strix G16 G614JIR-N4003 Intel Core i9 14900HX 32GB 1TB SSD RTX 4070 FreeDOS Gaming Laptop"
    assert is_prebuilt_system(laptop_title, "Laptop") is False


def test_prebuilt_system_akakce_query_and_verify_skipped():
    """Verifies that Akakçe querying and verification are strictly bypassed for prebuilt OEM PCs."""
    from akakce_verifier import build_akakce_search_query, verify_product_price

    dh_ant = "DH-ANT /INTEL Core Ultra 5 250KF Plus/ GIGABYTE GeForce RTX 5070 12GB / 16GB DDR5 / 500GB M.2 SSD / OEM PAKET"
    q, tm, sk = build_akakce_search_query(dh_ant, "OEM Paketler")
    assert q == "" and tm == "" and sk == "", "Prebuilt system should return empty search query"

    res = verify_product_price(dh_ant, "OEM Paketler", 124433.62)
    assert res is None, "verify_product_price must return None for prebuilt PC"


def test_prebuilt_system_keyboard_does_not_hijack_akakce_link():
    """Verifies that prebuilt PCs do not have Akakçe link hijacked to a single GPU model page, and include GPU/CPU buttons."""
    from notifier import TelegramNotifier
    from hardware_parser import extract_hardware_spec

    notifier = TelegramNotifier()
    title = "DH-ANT /INTEL Core Ultra 5 250KF Plus/ GIGABYTE GeForce RTX 5070 12GB / 16GB DDR5 / 500GB M.2 SSD / OEM PAKET"
    spec = extract_hardware_spec(title, "OEM Paketler")

    kbd = notifier.create_deal_keyboard(
        product_url="https://itopya.com/p",
        product_id=1,
        title=title,
        category="OEM Paketler",
        hardware_spec=spec,
        akakce_benchmark=None,
    )

    all_buttons = [b for row in kbd["inline_keyboard"] for b in row]
    akakce_btn = next((b for b in all_buttons if b["text"] == "🔍 Akakçe"), None)
    assert akakce_btn is not None
    assert "rtx-5070" not in akakce_btn["url"].lower(), "Akakçe button must NOT link to a single GPU part page"
    assert any("RTX 5070" in b["text"] for b in all_buttons), "GPU reference button should be present"
    assert any("Core Ultra 5" in b["text"] for b in all_buttons), "CPU reference button should be present"


def test_parse_akakce_search_html_accessory_filtered():
    """Verifies that accessories (screen protectors, cables) are ignored when searching for TV/monitors."""
    from akakce_verifier import parse_akakce_search_html

    html_with_accessory = """
    <div id="APL">
      <ul>
        <li>
          <a href="/tv-ekran-koruyucu/en-ucuz-nunamax-43-109-ekran-fiyati,837669949.html" title="Nunamax 43'' 109 EKRAN TV EKRAN KORUYUCU">
            Nunamax 43'' 109 EKRAN TV EKRAN KORUYUCU
          </a>
          <span class="pt_v8">849,15 TL+1 FİYAT</span>
        </li>
      </ul>
    </div>
    """
    res = parse_akakce_search_html(html_with_accessory, query="TCL 55P8K 55 inç UHD Google Smart QLED TV")
    assert res is None, "Accessory screen protector must be filtered out when searching for a TV"


def test_parse_akakce_search_html_model_code_enforced():
    """Verifies that unrelated products (like a TCL TV) are rejected when searching for monitor MS27UC."""
    from akakce_verifier import parse_akakce_search_html

    html_mismatch = """
    <div id="APL">
      <ul>
        <li>
          <a href="/televizyon/tcl-50p7l.html" title="TCL 50P7L Premium 4K Ultra HD 50 Ekran Uydu Alıcılı Google Smart QLED TV">
            TCL 50P7L Premium 4K Ultra HD 50" 127 Ekran Uydu Alıcılı Google Smart QLED TV
          </a>
          <span class="pt_v8">22.309,03 TL+23 FİYAT</span>
        </li>
      </ul>
    </div>
    """
    res = parse_akakce_search_html(html_mismatch, query="ASUS ZenScreen Smart MS27UC 27 60Hz 5ms")
    assert res is None, "TCL TV must be rejected when searching for ASUS monitor MS27UC"


def test_parse_akakce_search_html_tv_remote_filtered():
    """Verifies that TV remote controls (kumanda) and compatible accessories are strictly filtered."""
    from akakce_verifier import parse_akakce_search_html

    html_remote = """
    <div id="APL">
      <ul>
        <li>
          <a href="/kumanda/tcl-65p8k.html" title="Tcl İle Uyumlu Model 65P8k Mikrofonlu Google Qled Tv Kumandası">
            Tcl İle Uyumlu Model 65P8k Mikrofonlu Google Qled Tv Kumandası
          </a>
          <span class="pt_v9">810,00 TL+1 FİYAT</span>
        </li>
        <li>
          <a href="/televizyon/tcl-65p8k.html" title="TCL 65P8K 4K Ultra HD 65 165 Ekran Uydu Alıcılı Google Smart QLED TV">
            TCL 65P8K 4K Ultra HD 65" 165 Ekran Uydu Alıcılı Google Smart QLED TV
          </a>
          <span class="pt_v9">44.998,10 TL+25 FİYAT</span>
        </li>
      </ul>
    </div>
    """
    res = parse_akakce_search_html(html_remote, query="TCL 65P8K 144 Hz TV", source_price=49999.0)
    assert res is not None
    assert "Kumandası" not in res["canonical_model"]
    assert "TCL 65P8K" in res["canonical_model"]
    assert pytest.approx(res["lowest_price"], 0.01) == 44998.10
    assert res["seller_count"] == 25


def test_parse_akakce_search_html_brand_guard():
    """Verifies that cross-brand matches (e.g. Acer laptop when searching for Lenovo) are strictly rejected."""
    from akakce_verifier import parse_akakce_search_html

    html_cross_brand = """
    <div id="APL">
      <ul>
        <li>
          <a href="/laptop/acer-nitro-5050.html" title="Acer Nitro V 15 ANV15-52-504A i5-13420H 8 GB 512 GB SSD RTX5050 15.6 Gaming Laptop">
            Acer Nitro V 15 ANV15-52-504A i5-13420H 8 GB 512 GB SSD RTX5050 15.6" Gaming Laptop
          </a>
          <span class="pt_v9">51.848,99 TL+6 FİYAT</span>
        </li>
      </ul>
    </div>
    """
    # Searching for Lenovo laptop with source_brand="Lenovo"
    res = parse_akakce_search_html(html_cross_brand, query="Lenovo LOQ 15IRX10 RTX5050", source_brand="Lenovo")
    assert res is None, "Acer laptop candidate must be rejected when source_brand is Lenovo"


def test_parse_akakce_search_html_price_sanity_guard():
    """Verifies that extreme price discrepancies (< 20% of store price on high-value items) are rejected."""
    from akakce_verifier import parse_akakce_search_html

    html_accessory_cheap = """
    <div id="APL">
      <ul>
        <li>
          <a href="/laptop-canta/lenovo.html" title="Lenovo Uyumlu 15.6 Su Geçirmez Sırt Çantası">
            Lenovo Uyumlu 15.6" Su Geçirmez Sırt Çantası
          </a>
          <span class="pt_v9">950,00 TL+4 FİYAT</span>
        </li>
      </ul>
    </div>
    """
    res = parse_akakce_search_html(html_accessory_cheap, query="Lenovo LOQ 15IRX10", source_price=75000.0)
    assert res is None, "Sub-20% price candidate must be rejected as an accessory or false match"


def test_extract_brand_and_laptop_mpn():
    """Verifies brand and MPN extraction for major laptop brands."""
    from hardware_parser import extract_brand, extract_laptop_model_or_mpn

    assert extract_brand("LENOVO LOQ 15IRX10") == "Lenovo"
    assert extract_brand("ASUS TUF Gaming A15") == "Asus"
    assert extract_brand("CASPER Excalibur G880") == "Casper"
    assert extract_brand("MacBook Pro MJ2G4TU/A") == "Apple"
    assert extract_brand("ACER Nitro V 15") == "Acer"
    assert extract_brand("TCL 65P8K") == "TCL"

    assert extract_laptop_model_or_mpn("LENOVO LOQ 15IRX10 ... 83JE00WGTR") == "Lenovo 83JE00WGTR"
    assert extract_laptop_model_or_mpn("ASUS TUF Gaming A15 FA506NCG-HN265 ...") == "Asus FA506NCG-HN265"
    assert extract_laptop_model_or_mpn("MacBook Pro MJ2G4TU/A M5 Pro ...") == "MJ2G4TU/A"
    assert extract_laptop_model_or_mpn("CASPER Excalibur G880.1362-DF60A-C ...") == "Casper G880"


def test_parse_akakce_search_html_monitor_brand_and_inch_guard():
    """Verifies that an NPC 27-inch monitor is strictly rejected when querying for Spardox 49-inch monitor."""
    from akakce_verifier import parse_akakce_search_html

    html_mismatched_monitor = """
    <div id="APL">
      <ul>
        <li>
          <a href="/monitor/npc-md2729.html" title="Npc MD2729-K3 27 İnç 280Hz 1ms Fullhd Wled Speaker 1500R Va Curved Oyuncu Monitörü">
            Npc MD2729-K3 27 İnç 280Hz 1ms Fullhd Wled Speaker 1500R Va Curved Oyuncu Monitörü
          </a>
          <span class="pt_v9">7.950,00 TL+8 FİYAT</span>
        </li>
      </ul>
    </div>
    """
    res = parse_akakce_search_html(
        html_mismatched_monitor,
        query="Spardox SG-49165CRQA 49",
        target_model="SG-49165CRQA",
        source_brand="Spardox",
        source_price=33799.0
    )
    assert res is None, "NPC 27-inch monitor must be rejected when searching for Spardox 49-inch monitor"


def test_extract_model_identifiers_excludes_curvature_and_speakers():
    """Verifies that curvature radius (1500R) and speakers (2XHOPARLOR) are excluded from model codes."""
    from akakce_verifier import extract_model_identifiers

    codes = extract_model_identifiers("Spardox SG-49165CRQA 49 1ms 165Hz 1500R Curved 2xhoparlor Dual Qhd Gaming Monitor")
    assert "SG-49165CRQA" in codes
    assert "1500R" not in codes
    assert "2XHOPARLOR" not in codes
    assert "DUAL" not in codes


def test_monitor_screen_inch_and_model_extraction():
    """Verifies screen size (inch) and manufacturer model code extraction for gaming monitors."""
    from hardware_parser import extract_brand, extract_screen_inch, extract_monitor_model

    title = 'Spardox SG-49165CRQA 49" 1ms 165Hz 1500R Curved 2xhoparlör Dual Qhd Gaming Monitör'
    assert extract_brand(title) == "Spardox"
    assert extract_brand("SpardoxSG-49165CRQA 49") == "Spardox"
    assert extract_screen_inch(title) == 49.0
    assert extract_monitor_model(title) == "SG-49165CRQA"

    npc_title = 'Npc MD2729-K3 27 İnç 280Hz 1ms Fullhd Wled Speaker 1500R Va Curved Oyuncu Monitörü'
    assert extract_brand(npc_title) == "Npc"
    assert extract_screen_inch(npc_title) == 27.0
    assert extract_monitor_model(npc_title) == "MD2729-K3"
