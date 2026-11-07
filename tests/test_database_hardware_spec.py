import sqlite3
import pytest
from fiyat_alarm_botu.database import Database


@pytest.fixture
def temp_db(tmp_path):
    """Clean temporary SQLite database instance."""
    db_file = tmp_path / "test_hardware_spec.db"
    db = Database(db_path=str(db_file))
    db.init_db()
    return db


def test_migration_adds_hardware_spec_column(tmp_path):
    """Test that init_db safely alters an existing table lacking hardware_spec."""
    db_file = tmp_path / "legacy_tracker.db"
    # Create legacy table without hardware_spec
    with sqlite3.connect(str(db_file)) as conn:
        conn.execute("""
            CREATE TABLE products (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                url TEXT UNIQUE NOT NULL,
                store TEXT NOT NULL,
                title TEXT NOT NULL,
                category TEXT DEFAULT '',
                current_price REAL NOT NULL,
                normal_price REAL NOT NULL,
                campaign_price REAL,
                campaign_name TEXT,
                lowest_price REAL NOT NULL,
                is_in_stock INTEGER NOT NULL DEFAULT 1,
                first_seen_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                last_checked_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
        """)
        conn.commit()

    db = Database(db_path=str(db_file))
    db.init_db()

    with sqlite3.connect(str(db_file)) as conn:
        cursor = conn.cursor()
        cursor.execute("PRAGMA table_info(products);")
        cols = [row[1] for row in cursor.fetchall()]

    assert "hardware_spec" in cols


def test_upsert_new_product_with_dict_hardware_spec(temp_db):
    """Upsert new product storing hardware_spec as a dictionary."""
    spec_data = {
        "gpu": "RTX 4060",
        "cpu": "Ryzen 5 7500F",
        "ram": "16 GB DDR5",
        "ssd": "1 TB NVMe",
    }
    prod, is_new, is_drop = temp_db.upsert_product(
        url="https://www.gaminggen.tr/test-system-1",
        title="Gaming Gen V1 Ready System",
        store="GamingGen",
        normal_price=27999.0,
        hardware_spec=spec_data,
    )

    assert is_new is True
    assert is_drop is False
    assert prod["hardware_spec"] == spec_data

    fetched = temp_db.get_product_by_url("https://www.gaminggen.tr/test-system-1")
    assert fetched is not None
    assert fetched["hardware_spec"] == spec_data
    assert fetched["hardware_spec"]["gpu"] == "RTX 4060"


def test_upsert_new_product_with_str_hardware_spec(temp_db):
    """Upsert new product with raw string hardware_spec."""
    spec_str = "Custom Non-JSON Specification"
    prod, is_new, _ = temp_db.upsert_product(
        url="https://www.itopya.com/test-custom-spec",
        title="Custom Rig",
        store="Itopya",
        normal_price=35000.0,
        hardware_spec=spec_str,
    )

    assert is_new is True
    fetched = temp_db.get_product_by_url("https://www.itopya.com/test-custom-spec")
    assert fetched is not None
    assert fetched["hardware_spec"] == spec_str


def test_upsert_without_hardware_spec_defaults_empty(temp_db):
    """Upsert product without hardware_spec returns an empty dict or clean default."""
    prod, is_new, _ = temp_db.upsert_product(
        url="https://www.sinerji.gen.tr/test-no-spec",
        title="Standard Monitor",
        store="Sinerji",
        normal_price=5000.0,
    )

    assert is_new is True
    fetched = temp_db.get_product_by_url("https://www.sinerji.gen.tr/test-no-spec")
    assert fetched is not None
    assert fetched["hardware_spec"] == {}


def test_upsert_preserves_existing_hardware_spec_when_none_passed(temp_db):
    """Re-upserting without passing hardware_spec must not overwrite existing spec."""
    spec = {"gpu": "RTX 4070 SUPER", "cpu": "Ryzen 7 7800X3D"}
    temp_db.upsert_product(
        url="https://www.tebilon.com/test-preserve-spec",
        title="High End Rig",
        store="Tebilon",
        normal_price=60000.0,
        hardware_spec=spec,
    )

    # Routine poll update without hardware_spec
    updated, is_new, is_drop = temp_db.upsert_product(
        url="https://www.tebilon.com/test-preserve-spec",
        title="High End Rig",
        store="Tebilon",
        normal_price=59000.0,  # Price drop
        hardware_spec=None,
    )

    assert is_new is False
    assert is_drop is True
    assert updated["current_price"] == 59000.0

    fetched = temp_db.get_product_by_url("https://www.tebilon.com/test-preserve-spec")
    assert fetched["hardware_spec"] == spec


def test_upsert_updates_existing_hardware_spec(temp_db):
    """Passing a new hardware_spec in upsert updates the stored spec."""
    old_spec = {"gpu": "RTX 4060", "cpu": "i5-13400F"}
    new_spec = {"gpu": "RTX 4060 Ti", "cpu": "i5-14400F"}

    temp_db.upsert_product(
        url="https://www.vatanbilgisayar.com/test-spec-change",
        title="OEM Hazır Sistem",
        store="Vatan",
        normal_price=30000.0,
        hardware_spec=old_spec,
    )

    temp_db.upsert_product(
        url="https://www.vatanbilgisayar.com/test-spec-change",
        title="OEM Hazır Sistem v2",
        store="Vatan",
        normal_price=32000.0,
        hardware_spec=new_spec,
    )

    fetched = temp_db.get_product_by_url("https://www.vatanbilgisayar.com/test-spec-change")
    assert fetched["hardware_spec"] == new_spec


def test_update_hardware_spec_not_found(temp_db):
    """update_hardware_spec returns False when product url is not found."""
    res = temp_db.update_hardware_spec(
        url="https://notfound.com/item",
        spec={"gpu": "RTX 5090"},
        reset_lowest=True,
        new_price=100000.0,
    )
    assert res is False


def test_update_hardware_spec_without_reset_lowest(temp_db):
    """Updating spec without reset_lowest updates spec only and leaves prices intact."""
    temp_db.upsert_product(
        url="https://www.gaminggen.tr/test-spec-update-only",
        title="Gaming PC",
        store="GamingGen",
        normal_price=30000.0,
        campaign_price=27000.0,
        hardware_spec={"gpu": "RTX 4060"},
    )

    res = temp_db.update_hardware_spec(
        url="https://www.gaminggen.tr/test-spec-update-only",
        spec={"gpu": "RTX 4060", "ram": "32 GB"},
        reset_lowest=False,
        new_price=28000.0,
    )
    assert res is True

    fetched = temp_db.get_product_by_url("https://www.gaminggen.tr/test-spec-update-only")
    assert fetched["hardware_spec"] == {"gpu": "RTX 4060", "ram": "32 GB"}
    assert fetched["current_price"] == 27000.0
    assert fetched["lowest_price"] == 27000.0

    history = temp_db.get_product_history(fetched["id"])
    assert len(history) == 1
    assert history[0]["campaign_name"] != "DONANIM_GUNCELLEMESI"


def test_update_hardware_spec_with_reset_lowest_and_new_price(temp_db):
    """
    When hardware changes (drift), reset_lowest resets lowest_price and current_price
    to new_price and records history with 'DONANIM_GUNCELLEMESI'.
    """
    temp_db.upsert_product(
        url="https://www.tebilon.com/test-drift-system",
        title="Tebilon Legend PC",
        store="Tebilon",
        normal_price=40000.0,
        campaign_price=25000.0,
        hardware_spec={"gpu": "RTX 4060", "cpu": "Ryzen 5 5600"},
    )

    # Lowest price was 25000.0 for the old weaker spec.
    # Now upgraded to RTX 4070 with price 38000.0.
    new_spec = {"gpu": "RTX 4070", "cpu": "Ryzen 5 7500F"}
    success = temp_db.update_hardware_spec(
        url="https://www.tebilon.com/test-drift-system",
        spec=new_spec,
        reset_lowest=True,
        new_price=38000.0,
    )
    assert success is True

    fetched = temp_db.get_product_by_url("https://www.tebilon.com/test-drift-system")
    assert fetched["hardware_spec"] == new_spec
    assert fetched["current_price"] == 38000.0
    assert fetched["lowest_price"] == 38000.0  # Reset!

    history = temp_db.get_product_history(fetched["id"])
    assert len(history) == 1  # Prior history purged to establish fresh baseline!
    latest_history = history[-1]
    assert latest_history["price"] == 38000.0
    assert latest_history["campaign_name"] == "DONANIM_GUNCELLEMESI_TABAN"


def test_update_hardware_spec_with_new_title(temp_db):
    """When hardware drift occurs, update_hardware_spec updates product title."""
    temp_db.upsert_product(
        url="https://www.tebilon.com/test-drift-title",
        title="Old System RTX 4060",
        store="Tebilon",
        normal_price=30000.0,
        campaign_price=28000.0,
        hardware_spec={"gpu": "RTX 4060"},
    )
    new_spec = {"gpu": "RTX 4070"}
    success = temp_db.update_hardware_spec(
        url="https://www.tebilon.com/test-drift-title",
        spec=new_spec,
        reset_lowest=True,
        new_price=35000.0,
        new_title="New System RTX 4070",
    )
    assert success is True
    fetched = temp_db.get_product_by_url("https://www.tebilon.com/test-drift-title")
    assert fetched["title"] == "New System RTX 4070"
    assert fetched["current_price"] == 35000.0
    assert fetched["lowest_price"] == 35000.0


def test_update_hardware_spec_reset_lowest_without_new_price(temp_db):
    """If reset_lowest=True but new_price is None, prices are not modified."""
    temp_db.upsert_product(
        url="https://www.itopya.com/test-reset-no-price",
        title="Itopya Rig",
        store="Itopya",
        normal_price=30000.0,
        campaign_price=26000.0,
        hardware_spec={"gpu": "RTX 4060"},
    )

    success = temp_db.update_hardware_spec(
        url="https://www.itopya.com/test-reset-no-price",
        spec={"gpu": "RTX 4060 Ti"},
        reset_lowest=True,
        new_price=None,
    )
    assert success is True

    fetched = temp_db.get_product_by_url("https://www.itopya.com/test-reset-no-price")
    assert fetched["current_price"] == 26000.0
    assert fetched["lowest_price"] == 26000.0
    assert fetched["hardware_spec"] == {"gpu": "RTX 4060 Ti"}
