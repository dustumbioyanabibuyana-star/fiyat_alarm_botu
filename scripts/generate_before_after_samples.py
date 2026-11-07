"""
Script: generate_before_after_samples.py
Executes real codebase methods across all 7 audit scenarios in dry-run mode
to produce exact, genuine rendered HTML notification samples for documentation.
"""

from datetime import datetime, timedelta
import html
import json
import os
import sys

# Ensure repository root is on sys.path
sys.path.insert(0, os.path.abspath(os.path.dirname(os.path.dirname(__file__))))

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

from analytics import analyze_discount, format_price_tr
from comparison_links import clean_search_query, generate_comparison_links
from database import Database
from main import PriceTrackerEngine, detect_hardware_drift
from notifier import TelegramNotifier
from scrapers.base import ParsedProduct, is_accessory_for_category
from telegram_bot import TelegramBotService


def main():
    notifier = TelegramNotifier(
        bot_token="SAMPLE_BOT_TOKEN",
        chat_id="SAMPLE_CHAT_ID",
        dry_run=True,
    )
    print("=== NOTIFIER INITIALIZED (DRY RUN) ===")
    
    # -------------------------------------------------------------------------
    # SCENARIO 1: Standard Price Drop & Coupon / Installment
    # -------------------------------------------------------------------------
    # 1A: Standard Price Drop
    p1a = {
        "id": 101,
        "title": "Asus TUF Gaming VG27AQML1A 27 inç 260Hz 1ms 2K IPS Monitör",
        "url": "https://www.vatanbilgisayar.com/asus-tuf-gaming-vg27aqml1a.html",
        "store": "Vatan Bilgisayar",
        "category": "Monitör",
        "current_price": 14999.0,
    }
    rendered_1a = notifier.format_price_drop_message(p1a, old_price=19999.0, new_price=14999.0)
    kb_1a = notifier.create_deal_keyboard(p1a["url"], product_id=101, title=p1a["title"], category="Monitör")
    
    # 1B: Coupon Discount
    p1b = {
        "id": 102,
        "title": "Samsung Odyssey G7 28 inç 4K 144Hz 1ms IPS Gaming Monitör",
        "url": "https://www.hepsiburada.com/samsung-odyssey-g7-pm-12345",
        "store": "Hepsiburada",
        "seller": "Hepsiburada",
        "category": "Monitör",
        "coupon_discount": 1500.0,
        "coupon_description": "Sepette 1500 TL Kupon İndirimi",
        "current_price": 18500.0,
    }
    rendered_1b = notifier.format_price_drop_message(p1b, old_price=22000.0, new_price=18500.0)
    
    # 1C: Marketplace Seller & Installment
    p1c = {
        "id": 103,
        "title": "Gainward GeForce RTX 4070 Ti Super Phantom 16GB GDDR6X",
        "url": "https://www.hepsiburada.com/gainward-rtx-4070-ti-super",
        "store": "Hepsiburada",
        "seller": "Elit Teknoloji",
        "category": "Ekran Kartı",
        "current_price": 31999.0,
    }
    rendered_1c = notifier.format_price_drop_message(p1c, old_price=36000.0, new_price=31999.0)

    # -------------------------------------------------------------------------
    # SCENARIO 2: Fake Discount & Median Calculation
    # -------------------------------------------------------------------------
    temp_db_path = "temp_samples.db"
    if os.path.exists(temp_db_path):
        os.remove(temp_db_path)
    db_fake = Database(temp_db_path)
    db_fake.init_db()
    
    # 2A: New Product (<3 points)
    prod2a, _, _ = db_fake.upsert_product(
        url="https://vatan.com/rtx-5070-new",
        title="MSI GeForce RTX 5070 Gaming Slim 12G",
        store="Vatan Bilgisayar",
        normal_price=38000.0,
        category="Ekran Kartı",
    )
    analysis_2a = analyze_discount(db_fake, prod2a["id"], new_price=35000.0, claimed_old_price=45000.0)
    rendered_2a = notifier.format_price_drop_message(prod2a, old_price=45000.0, new_price=35000.0, fake_analysis=analysis_2a)
    
    # 2B: Zero-Diff Phrasing (Price == Median)
    prod2b, _, _ = db_fake.upsert_product(
        url="https://vatan.com/mouse-zero-diff",
        title="Logitech G Pro X Superlight 2 Kablosuz Gaming Mouse",
        store="Vatan Bilgisayar",
        normal_price=4500.0,
    )
    with db_fake._get_connection() as conn:
        conn.execute("INSERT INTO price_history (product_id, price, campaign_name) VALUES (?, ?, ?)", (prod2b["id"], 4500.0, "M1"))
        conn.execute("INSERT INTO price_history (product_id, price, campaign_name) VALUES (?, ?, ?)", (prod2b["id"], 4500.0, "M2"))
        conn.execute("INSERT INTO price_history (product_id, price, campaign_name) VALUES (?, ?, ?)", (prod2b["id"], 4500.0, "M3"))
        conn.commit()
    analysis_2b = analyze_discount(db_fake, prod2b["id"], new_price=4500.0, claimed_old_price=6000.0)
    rendered_2b = notifier.format_price_drop_message(prod2b, old_price=6000.0, new_price=4500.0, fake_analysis=analysis_2b)
    
    # 2C: Fake Discount (Spike > 10% above median, price > median)
    prod2c, _, _ = db_fake.upsert_product(
        url="https://hepsiburada.com/led-strip",
        title="Philips Hue Lightstrip Plus 2M Akıllı Led Şerit",
        store="Hepsiburada",
        seller="Aydınlatma Dünyası",
        normal_price=1500.0,
    )
    with db_fake._get_connection() as conn:
        conn.execute("INSERT INTO price_history (product_id, price, campaign_name) VALUES (?, ?, ?)", (prod2c["id"], 1500.0, "M1"))
        conn.execute("INSERT INTO price_history (product_id, price, campaign_name) VALUES (?, ?, ?)", (prod2c["id"], 1500.0, "M2"))
        conn.execute("INSERT INTO price_history (product_id, price, campaign_name) VALUES (?, ?, ?)", (prod2c["id"], 1500.0, "M3"))
        conn.commit()
    analysis_2c = analyze_discount(db_fake, prod2c["id"], new_price=1750.0, claimed_old_price=2800.0)
    rendered_2c = notifier.format_price_drop_message(prod2c, old_price=2800.0, new_price=1750.0, fake_analysis=analysis_2c)

    # -------------------------------------------------------------------------
    # SCENARIO 3: ATL vs Store Low & Cross-Store Suffix Preservation
    # -------------------------------------------------------------------------
    p3 = {
        "id": 301,
        "title": "Zotac Gaming GeForce RTX 4070 Twin Edge 12GB GDDR6X",
        "url": "https://www.vatanbilgisayar.com/zotac-rtx-4070-twin-edge.html",
        "store": "Vatan Bilgisayar",
        "category": "Ekran Kartı",
        "current_price": 22000.0,
    }
    # Competitor is cheaper at 21,500 TL
    cross_cheaper = [
        {"store": "Hepsiburada", "price": 21500.0, "title": "Zotac RTX 4070 12GB"},
        {"store": "İtopya", "price": 23500.0, "title": "Zotac RTX 4070 12GB"},
    ]
    analysis_atl = {
        "is_fake": False,
        "compact_badge": "🏆 <b>REKOR DİP:</b> Tüm zamanların en ucuzu!",
    }
    rendered_3_store_low = notifier.format_price_drop_message(
        p3,
        old_price=25000.0,
        new_price=22000.0,
        is_all_time_low=True,
        cross_store_matches=cross_cheaper,
        fake_analysis=analysis_atl,
    )
    
    # True Market ATL (All competitors are higher)
    cross_pricier = [
        {"store": "Hepsiburada", "price": 24500.0, "title": "Zotac RTX 4070 12GB"},
        {"store": "İtopya", "price": 23500.0, "title": "Zotac RTX 4070 12GB"},
    ]
    rendered_3_true_atl = notifier.format_price_drop_message(
        p3,
        old_price=25000.0,
        new_price=22000.0,
        is_all_time_low=True,
        cross_store_matches=cross_pricier,
        fake_analysis=analysis_atl,
    )

    # -------------------------------------------------------------------------
    # SCENARIO 4: Glitch Guard & Accessory Filtering
    # -------------------------------------------------------------------------
    # Genuine High-Value Glitch: Corsair RM850x (6,000 TL -> 3,600 TL, -2,400 TL, -40%)
    p4_glitch = {
        "id": 401,
        "title": "Corsair RM850x 850W 80+ Gold Tam Modüler Güç Kaynağı",
        "url": "https://www.vatanbilgisayar.com/corsair-rm850x-850w.html",
        "store": "Vatan Bilgisayar",
        "category": "Güç Kaynağı",
        "current_price": 3600.0,
    }
    rendered_4_glitch = notifier.format_price_drop_message(
        p4_glitch,
        old_price=6000.0,
        new_price=3600.0,
        is_glitch=True,
    )

    # -------------------------------------------------------------------------
    # SCENARIO 5: Prebuilt Hardware Drift
    # -------------------------------------------------------------------------
    p5 = {
        "id": 501,
        "title": "ARES-5060 AMD Ryzen 5 7500F RTX 5060 Hazır Sistem",
        "url": "https://www.gaming.gen.tr/ares-gaming-pc",
        "store": "Gaming.gen.tr",
        "category": "Hazır Sistem",
    }
    old_spec5 = {"gpu": "RTX 5070", "cpu": "Ryzen 7 7800X3D", "ssd": "1TB NVMe SSD"}
    new_spec5 = {"gpu": "RTX 5060", "cpu": "Ryzen 5 7500F", "ssd": "512GB NVMe SSD"}
    changes5 = [
        "GPU: RTX 5070 ➔ RTX 5060",
        "CPU: Ryzen 7 7800X3D ➔ Ryzen 5 7500F",
        "SSD: 1TB NVMe SSD ➔ 512GB NVMe SSD",
    ]
    # In dry-run notifier, capture send_hardware_drift message
    notifier.send_hardware_drift(
        product=p5,
        old_spec=old_spec5,
        new_spec=new_spec5,
        changes=changes5,
        new_price=45000.0,
        old_price=65000.0,
    )
    rendered_5 = notifier.sent_messages[-1]["text"]

    # -------------------------------------------------------------------------
    # SCENARIO 6: Sniping Spec Verification & Marketing Mismatch
    # -------------------------------------------------------------------------
    p6 = {
        "id": 601,
        "title": "SUPER DRAGON-4080 AMD Ryzen 5 7500F OEM Gaming PC",
        "url": "https://www.itopya.com/super-dragon-gaming-pc",
        "store": "İtopya",
        "category": "Hazır Sistem",
        "current_price": 24999.0,
        "hardware_spec": {
            "gpu": "RTX 4060",
            "cpu": "Ryzen 5 7500F",
            "ram": "16GB DDR5",
            "ssd": "512GB NVMe SSD",
        },
    }
    rule6 = {
        "keyword": "4060",
        "max_price": 26000.0,
        "label": "RTX 4060 Hazır Sistem Avcısı",
    }
    notifier.send_target_hit(product=p6, target_rule=rule6)
    rendered_6 = notifier.sent_messages[-1]["text"]

    # -------------------------------------------------------------------------
    # SCENARIO 7: Interactive Deal Keyboard & Bot UX
    # -------------------------------------------------------------------------
    spec7 = {
        "gpu": "RTX 5080",
        "cpu": "Ryzen 9 9900X3D",
        "ram": "32GB DDR5",
        "ssd": "2TB NVMe SSD",
    }
    kb_7 = notifier.create_deal_keyboard(
        product_url="https://www.itopya.com/godlike-rtx5080-pc",
        product_id=701,
        title="Godlike Ultra Gaming PC AMD Ryzen 9 9900X3D RTX 5080",
        category="Hazır Sistem",
        hardware_spec=spec7,
    )

    if os.path.exists(temp_db_path):
        try:
            os.remove(temp_db_path)
        except Exception:
            pass

    print("\n--- SAMPLES COMPILED SUCCESSFULLY ---")
    for k, v in [
        ("1A (Standard)", rendered_1a),
        ("1B (Coupon)", rendered_1b),
        ("1C (Marketplace & Installment)", rendered_1c),
        ("2A (New Product <3)", rendered_2a),
        ("2B (Zero Diff Median)", rendered_2b),
        ("2C (Fake Discount)", rendered_2c),
        ("3 (Store Low Downgrade)", rendered_3_store_low),
        ("3 (True Market ATL)", rendered_3_true_atl),
        ("4 (Glitch Tier 3)", rendered_4_glitch),
        ("5 (Drift Alert)", rendered_5),
        ("6 (Sniping Mismatch)", rendered_6),
    ]:
        print(f"\n==================== {k} ====================")
        print(v)
    
    print("\n==================== 7 (Keyboard) ====================")
    print(json.dumps(kb_7, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
