import yaml
import pytest
from main import PriceTrackerEngine
from database import Database

@pytest.fixture
def temp_db(tmp_path):
    db_file = str(tmp_path / "test.db")
    db = Database(db_file)
    db.init_db()
    return db

def test_category_custom_min_discount_threshold(tmp_path, temp_db):
    config = {
        "settings": {
            "min_discount_percent": 5.0,
            "min_discount_tl": 250.0,
        },
        "priority_keywords": ["wooting"],
        "categories": [
            {
                "url": "https://www.amazon.com.tr/s?k=oyuncu+kulakl%C4%B1%C4%9F%C4%B1",
                "category": "Oyuncu Kulaklığı",
                "min_discount_percent": 70.0,
            },
            {
                "url": "https://www.amazon.com.tr/s?k=ekran+karti",
                "category": "Ekran Kartı",
            }
        ],
        "products": []
    }
    cfg_file = str(tmp_path / "config.yaml")
    with open(cfg_file, "w", encoding="utf-8") as f:
        yaml.dump(config, f)

    engine = PriceTrackerEngine(config_path=cfg_file, db=temp_db)

    # 1. Broad category (Oyuncu Kulaklığı): 10% drop -> MUST NOT qualify
    qual, is_vip = engine.is_qualified_discount(
        title="SteelSeries Arctis Nova Pro",
        url="https://www.amazon.com.tr/dp/B0DUMMY1",
        old_price=10000.0,
        new_price=9000.0,  # 10% drop
        category="Oyuncu Kulaklığı"
    )
    assert qual is False, "10% drop on 70% threshold category must be rejected"

    # 2. Broad category (Oyuncu Kulaklığı): 50% drop -> MUST NOT qualify
    qual, is_vip = engine.is_qualified_discount(
        title="SteelSeries Arctis Nova Pro",
        url="https://www.amazon.com.tr/dp/B0DUMMY1",
        old_price=10000.0,
        new_price=5000.0,  # 50% drop
        category="Oyuncu Kulaklığı"
    )
    assert qual is False, "50% drop on 70% threshold category must be rejected"

    # 3. Boundary check: 69.9% drop -> MUST NOT qualify
    qual, is_vip = engine.is_qualified_discount(
        title="SteelSeries Arctis Nova Pro",
        url="https://www.amazon.com.tr/dp/B0DUMMY1",
        old_price=10000.0,
        new_price=3010.0,  # 69.9% drop
        category="Oyuncu Kulaklığı"
    )
    assert qual is False, "69.9% drop on 70% threshold category must be rejected"

    # 4. Boundary check: 70.0% drop -> MUST qualify as price error!
    qual, is_vip = engine.is_qualified_discount(
        title="SteelSeries Arctis Nova Pro",
        url="https://www.amazon.com.tr/dp/B0DUMMY1",
        old_price=10000.0,
        new_price=3000.0,  # 70.0% drop (saving 7000 TL)
        category="Oyuncu Kulaklığı"
    )
    assert qual is True, "70.0% drop on 70% threshold category must qualify"

    # 5. Standard category (Ekran Kartı): 10% drop -> MUST qualify normally
    qual, is_vip = engine.is_qualified_discount(
        title="MSI GeForce RTX 5070 12GB Gaming Trio",
        url="https://www.amazon.com.tr/dp/B0DUMMY2",
        old_price=20000.0,
        new_price=18000.0,  # 10% drop (saving 2000 TL)
        category="Ekran Kartı"
    )
    assert qual is True, "Standard 10% drop on standard category must qualify"

    # 6. VIP product override: Wooting keyboard inside 70% category -> VIP rules win!
    qual, is_vip = engine.is_qualified_discount(
        title="Wooting 80HE TenZ Special",
        url="https://www.amazon.com.tr/dp/B0DUMMY3",
        old_price=12000.0,
        new_price=11999.0,  # 1 TL drop
        category="Oyuncu Kulaklığı"
    )
    assert qual is True and is_vip is True, "VIP product must always qualify regardless of category threshold"
