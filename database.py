import time
import json
import logging
logger = logging.getLogger(__name__)
"""
Database module for Fiyat Alarm Botu (SQLite Persistence & Price History).
Handles storage of products, price history, lowest price tracking, and price drop detection.
"""

import os
import re
import sqlite3
import threading
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Tuple, Any, Union


def _parse_hardware_spec(raw: Any) -> Union[Dict[str, Any], str]:
    """
    Parses hardware_spec from database.
    Returns dict if valid JSON object, raw string if not JSON, or {} if empty/None.
    """
    if raw is None or raw == "":
        return {}
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str):
        trimmed = raw.strip()
        if not trimmed:
            return {}
        try:
            val = json.loads(trimmed)
            if isinstance(val, dict):
                return val
            return trimmed
        except (json.JSONDecodeError, TypeError):
            return trimmed
    return str(raw)


def extract_model_token(title: str) -> Optional[str]:
    """
    Extracts a representative hardware model token from product title for peer benchmarking.
    Prioritizes high-value GPUs first, then enthusiast CPUs.
    Examples:
        'MSI GeForce RTX 5090 SUPRIM LIQUID 32GB' -> 'RTX 5090'
        'ASUS ROG Strix RTX 4080 Super 16GB' -> 'RTX 4080 SUPER'
        'AMD Ryzen 7 7800X3D 4.2GHz' -> '7800X3D'
    """
    patterns = [
        # RTX 50xx series
        r'\b(RTX\s*5090|RTX\s*5080|RTX\s*5070\s*TI|RTX\s*5070|RTX\s*5060\s*TI|RTX\s*5060)\b',
        # RTX 40xx series
        r'\b(RTX\s*4090|RTX\s*4080\s*SUPER|RTX\s*4080|RTX\s*4070\s*TI\s*SUPER|RTX\s*4070\s*TI|RTX\s*4070\s*SUPER|RTX\s*4070|RTX\s*4060\s*TI|RTX\s*4060)\b',
        # Radeon RX 7xxx series
        r'\b(RX\s*7900\s*XTX|RX\s*7900\s*XT|RX\s*7900\s*GRE|RX\s*7800\s*XT|RX\s*7700\s*XT|RX\s*7600\s*XT|RX\s*7600)\b',
        # AMD X3D / Ryzen processors
        r'\b(9800X3D|7800X3D|7950X3D|7900X3D|9950X|9900X|9700X|7700X|7600X)\b',
        # Intel Core processors
        r'\b(14900KS|14900KF|14900K|14700KF|14700K|14600KF|14600K|13900KS|13900KF|13900K|13700KF|13700K)\b',
    ]
    title_upper = title.upper()
    for pat in patterns:
        m = re.search(pat, title_upper, re.IGNORECASE)
        if m:
            return " ".join(m.group(1).upper().split())
    return None


def extract_canonical_store_id(url: str) -> Optional[str]:
    """
    Extracts persistent product ID / SKU from retailer URLs where title slug might mutate
    (e.g., when a prebuilt PC swaps a component).
    Returns a normalized key (e.g., 'itopya:_h31626', 'incehesap:76197', etc.) or None.
    """
    if not url:
        return None
    url_clean = url.split("?")[0].rstrip("/")
    # 1. Itopya: ..._h31626
    m = re.search(r'(_h\d+)$', url_clean, re.I)
    if m:
        return f"itopya:{m.group(1).lower()}"
    # 2. Incehesap: ...-fiyati-76197
    m = re.search(r'-fiyati-(\d+)$', url_clean, re.I)
    if m:
        return f"incehesap:{m.group(1)}"
    # 3. GamingGen: .../urun/(\d+)
    m = re.search(r'/urun/(\d+)', url_clean, re.I)
    if m:
        return f"gaminggen:{m.group(1)}"
    # 4. Amazon: /dp/B0...
    m = re.search(r'/(?:dp|gp/product)/([A-Z0-9]{10})', url, re.I)
    if m:
        return f"amazon:{m.group(1).upper()}"
    # 5. Hepsiburada: -pm-HBC000...
    m = re.search(r'-pm-([A-Za-z0-9]+)', url_clean, re.I)
    if m:
        return f"hepsiburada:{m.group(1).upper()}"
    # 6. Trendyol: -p-123456
    m = re.search(r'-p-(\d+)', url_clean, re.I)
    if m:
        return f"trendyol:{m.group(1)}"
    # 7. Tebilon: -(\d+)$ or /urun/...-(\d+)
    m = re.search(r'tebilon\.com/.*?-(?:p-)?(\d+)$', url_clean, re.I)
    if m:
        return f"tebilon:{m.group(1)}"
    return None


def _find_by_canonical_id(cursor: sqlite3.Cursor, canon_id: str) -> Optional[sqlite3.Row]:
    """
    Finds an existing product matching canonical store ID strictly within its own store domain
    and exact canonical ID equality (preventing cross-store substring LIKE collisions).
    """
    if not canon_id or ":" not in canon_id:
        return None
    prefix, raw_id = canon_id.split(":", 1)
    domain_hints = {
        "itopya": "itopya.com",
        "incehesap": "incehesap.com",
        "gaminggen": "gaming.gen.tr",
        "amazon": "amazon.",
        "hepsiburada": "hepsiburada.com",
        "trendyol": "trendyol.com",
        "tebilon": "tebilon.com",
    }
    domain_hint = domain_hints.get(prefix)
    if domain_hint:
        cursor.execute(
            "SELECT * FROM products WHERE url LIKE ? AND url LIKE ? ORDER BY id DESC",
            (f"%{domain_hint}%", f"%{raw_id}%"),
        )
    else:
        cursor.execute(
            "SELECT * FROM products WHERE url LIKE ? ORDER BY id DESC",
            (f"%{raw_id}%",),
        )
    for candidate in cursor.fetchall():
        if extract_canonical_store_id(candidate["url"]) == canon_id:
            return candidate
    return None


class Database:
    """Manages SQLite operations for products and their price history."""

    def __init__(self, db_path: str = "fiyat_alarm_botu/price_tracker.db") -> None:
        self.db_path = db_path
        self._write_lock = threading.RLock()
        if self.db_path != ":memory:":
            abs_dir = os.path.dirname(os.path.abspath(self.db_path))
            if abs_dir:
                os.makedirs(abs_dir, exist_ok=True)

    def _get_connection(self) -> sqlite3.Connection:
        """Helper to get a SQLite connection with Row factory enabled, busy timeout, and foreign keys enforced."""
        conn = sqlite3.connect(self.db_path, timeout=30.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.execute("PRAGMA busy_timeout = 30000;")
        conn.execute("PRAGMA synchronous = NORMAL;")
        conn.execute("PRAGMA cache_size = -64000;")
        conn.execute("PRAGMA temp_store = MEMORY;")
        return conn

    def _recover_malformed_db(self) -> None:
        """Backs up malformed database file and resets tables."""
        if self.db_path == ":memory:" or not os.path.exists(self.db_path):
            return
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        corrupted_backup = f"{self.db_path}.corrupted_{timestamp}"
        try:
            for ext in ["-wal", "-shm", "-journal"]:
                wal_f = self.db_path + ext
                if os.path.exists(wal_f):
                    os.remove(wal_f)
            os.rename(self.db_path, corrupted_backup)
        except Exception:
            pass

    def init_db(self) -> None:
        """Initializes database tables and indexes if they do not exist with automatic recovery."""
        try:
            self._do_init_db()
        except sqlite3.DatabaseError as e:
            if "malformed" in str(e).lower() and self.db_path != ":memory:":
                self._recover_malformed_db()
                self._do_init_db()
            else:
                raise

    def _do_init_db(self) -> None:
        """Internal worker to execute DDL migrations."""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            if self.db_path != ":memory:":
                cursor.execute("PRAGMA journal_mode=WAL;")
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS products (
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
                    last_checked_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    is_muted INTEGER NOT NULL DEFAULT 0,
                    seller TEXT DEFAULT '',
                    coupon_discount REAL DEFAULT 0.0,
                    coupon_description TEXT DEFAULT '',
                    hardware_spec TEXT DEFAULT ''
                );
            """)

            cursor.execute("""
                CREATE TABLE IF NOT EXISTS price_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    product_id INTEGER NOT NULL,
                    price REAL NOT NULL,
                    campaign_name TEXT,
                    recorded_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (product_id) REFERENCES products (id) ON DELETE CASCADE
                );
            """)

            cursor.execute("""
                CREATE TABLE IF NOT EXISTS custom_targets (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    url TEXT UNIQUE NOT NULL,
                    category TEXT DEFAULT '',
                    target_price REAL,
                    added_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );
            """)

            # Non-destructive migration for is_muted column
            cursor.execute("PRAGMA table_info(products);")
            cols = [row[1] for row in cursor.fetchall()]
            if "is_muted" not in cols:
                cursor.execute("ALTER TABLE products ADD COLUMN is_muted INTEGER NOT NULL DEFAULT 0;")
            if "seller" not in cols:
                cursor.execute("ALTER TABLE products ADD COLUMN seller TEXT DEFAULT '';")
            if "coupon_discount" not in cols:
                cursor.execute("ALTER TABLE products ADD COLUMN coupon_discount REAL DEFAULT 0.0;")
            if "coupon_description" not in cols:
                cursor.execute("ALTER TABLE products ADD COLUMN coupon_description TEXT DEFAULT '';")
            if "last_alerted_price" not in cols:
                cursor.execute("ALTER TABLE products ADD COLUMN last_alerted_price REAL DEFAULT NULL;")
            if "last_alerted_at" not in cols:
                cursor.execute("ALTER TABLE products ADD COLUMN last_alerted_at TIMESTAMP DEFAULT NULL;")
            if "hardware_spec" not in cols:
                cursor.execute("ALTER TABLE products ADD COLUMN hardware_spec TEXT DEFAULT '';")

            cursor.execute("""
                CREATE TABLE IF NOT EXISTS store_cooldowns (
                    domain TEXT PRIMARY KEY,
                    cooldown_until_ts REAL NOT NULL,
                    reason TEXT DEFAULT '',
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );
            """)
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_store_cooldowns_ts ON store_cooldowns(cooldown_until_ts);")
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_products_url ON products(url);")
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_history_product_id ON price_history(product_id);")
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_custom_targets_url ON custom_targets(url);")

            cursor.execute("""
                CREATE TABLE IF NOT EXISTS alerted_targets (
                    url TEXT NOT NULL,
                    keyword TEXT NOT NULL,
                    price REAL NOT NULL,
                    alerted_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY (url, keyword)
                );
            """)
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_alerted_targets_lookup ON alerted_targets(url, keyword);")

            cursor.execute("""
                CREATE TABLE IF NOT EXISTS market_benchmarks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    search_key TEXT UNIQUE NOT NULL,
                    canonical_model TEXT NOT NULL,
                    lowest_price REAL NOT NULL,
                    seller_count INTEGER DEFAULT 1,
                    direct_url TEXT DEFAULT '',
                    source TEXT DEFAULT 'akakce',
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );
            """)
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_market_benchmarks_key ON market_benchmarks(search_key);")
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_market_benchmarks_updated ON market_benchmarks(updated_at);")
            conn.commit()

    def record_history(
        self,
        product_id: int,
        price: float,
        campaign_name: Optional[str] = None,
        recorded_at: Optional[str] = None
    ) -> None:
        """Records a price snapshot into price_history table."""
        if recorded_at is None:
            recorded_at = datetime.now().isoformat()

        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                INSERT INTO price_history (product_id, price, campaign_name, recorded_at)
                VALUES (?, ?, ?, ?)
            """, (product_id, price, campaign_name, recorded_at))
            conn.commit()

    def get_product_history(self, product_id: int) -> List[Dict[str, Any]]:
        """Returns price history records for a specific product ID in ascending order."""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                SELECT id, product_id, price, campaign_name, recorded_at
                FROM price_history
                WHERE product_id = ?
                ORDER BY id ASC
            """, (product_id,))
            return [dict(row) for row in cursor.fetchall()]

    def get_product_by_url(self, url: str) -> Optional[Dict[str, Any]]:
        """Returns product record by url if exists, else checks canonical store ID if slug mutated."""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM products WHERE url = ?", (url,))
            row = cursor.fetchone()
            if not row:
                canon_id = extract_canonical_store_id(url)
                if canon_id:
                    row = _find_by_canonical_id(cursor, canon_id)
            if not row:
                return None
            res = dict(row)
            res["hardware_spec"] = _parse_hardware_spec(res.get("hardware_spec"))
            return res

    def update_last_checked(self, url: str) -> None:
        """Updates last_checked_at timestamp for a product without modifying price or history."""
        now_str = datetime.now().isoformat()
        with self._write_lock:
            with self._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute("UPDATE products SET last_checked_at = ? WHERE url = ?", (now_str, url))
                if cursor.rowcount == 0:
                    canon_id = extract_canonical_store_id(url)
                    if canon_id:
                        matched = _find_by_canonical_id(cursor, canon_id)
                        if matched is not None:
                            cursor.execute(
                                "UPDATE products SET last_checked_at = ? WHERE id = ?",
                                (now_str, matched["id"]),
                            )
                conn.commit()

    def batch_update_last_checked(self, urls: List[str]) -> None:
        """Efficiently batch-updates last_checked_at timestamp for multiple products in a single transaction."""
        if not urls:
            return
        now_str = datetime.now().isoformat()
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.executemany("UPDATE products SET last_checked_at = ? WHERE url = ?", [(now_str, u) for u in urls])
            conn.commit()

    def record_alert(self, product_id_or_url: Union[int, str], price: float) -> None:
        """Records an alert event timestamp and price for deduplication / cooldown."""
        now_str = datetime.now().isoformat()
        with self._get_connection() as conn:
            cursor = conn.cursor()
            if isinstance(product_id_or_url, int):
                cursor.execute(
                    "UPDATE products SET last_alerted_price = ?, last_alerted_at = ? WHERE id = ?",
                    (float(price), now_str, product_id_or_url)
                )
            else:
                cursor.execute(
                    "UPDATE products SET last_alerted_price = ?, last_alerted_at = ? WHERE url = ?",
                    (float(price), now_str, str(product_id_or_url))
                )
            conn.commit()

    def get_last_alert(self, product_id_or_url: Union[int, str]) -> Optional[Dict[str, Any]]:
        """Retrieves last alerted price and timestamp for a product."""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            if isinstance(product_id_or_url, int):
                cursor.execute(
                    "SELECT last_alerted_price, last_alerted_at FROM products WHERE id = ?",
                    (product_id_or_url,)
                )
            else:
                cursor.execute(
                    "SELECT last_alerted_price, last_alerted_at FROM products WHERE url = ?",
                    (str(product_id_or_url),)
                )
            row = cursor.fetchone()
            if row and row["last_alerted_price"] is not None and row["last_alerted_at"]:
                return {
                    "price": float(row["last_alerted_price"]),
                    "alerted_at": row["last_alerted_at"],
                }
            return None

    def get_all_products(self) -> List[Dict[str, Any]]:
        """Returns all products in database."""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM products ORDER BY id DESC")
            return [dict(row) for row in cursor.fetchall()]

    def upsert_product(
        self,
        url: str,
        title: str,
        store: str,
        normal_price: float,
        campaign_price: Optional[float] = None,
        campaign_name: Optional[str] = None,
        is_in_stock: bool = True,
        category: str = "",
        seller: Optional[str] = None,
        coupon_discount: Optional[float] = None,
        coupon_description: Optional[str] = None,
        hardware_spec: Optional[Union[Dict[str, Any], str]] = None,
    ) -> Tuple[Dict[str, Any], bool, bool]:
        """
        Inserts or updates product data.
        Calculates effective price, lowest price, price drop flag, and maintains history.

        Returns:
            Tuple[product_dict, is_new_product, is_price_drop]
        """
        base_price = (
            campaign_price
            if (campaign_price is not None and campaign_price > 0)
            else normal_price
        )
        c_disc_val = float(coupon_discount) if (coupon_discount is not None and coupon_discount > 0) else 0.0
        effective_price = max(0.0, base_price - c_disc_val) if base_price > 0 else 0.0
        now_str = datetime.now().isoformat()
        stock_int = 1 if is_in_stock else 0

        if hardware_spec is not None:
            if isinstance(hardware_spec, dict):
                serialized_spec = json.dumps(hardware_spec, ensure_ascii=False)
            else:
                serialized_spec = str(hardware_spec)
        else:
            serialized_spec = None

        with self._write_lock:
            with self._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute("BEGIN IMMEDIATE")
                cursor.execute("SELECT * FROM products WHERE url = ?", (url,))
                existing = cursor.fetchone()

                if existing is None:
                    canon_id = extract_canonical_store_id(url)
                    if canon_id:
                        matched = _find_by_canonical_id(cursor, canon_id)
                        if matched is not None:
                            try:
                                # Existing product with mutated URL slug detected. Migrate URL in-place.
                                cursor.execute("UPDATE products SET url = ? WHERE id = ?", (url, matched["id"]))
                                existing = matched
                            except sqlite3.IntegrityError:
                                cursor.execute("SELECT * FROM products WHERE url = ?", (url,))
                                existing = cursor.fetchone()

                if existing is None:
                    is_new_product = True
                    is_price_drop = False
                    has_valid_price = bool(effective_price is not None and effective_price > 0)
                    lowest_price = effective_price if has_valid_price else 0.0
                    current_price = effective_price if has_valid_price else 0.0
                    spec_to_store = serialized_spec if serialized_spec is not None else ""

                    cursor.execute("""
                        INSERT INTO products (
                            url, store, seller, title, category,
                            current_price, normal_price, campaign_price, campaign_name,
                            lowest_price, is_in_stock, first_seen_at, last_checked_at,
                            coupon_discount, coupon_description, hardware_spec
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """, (
                        url, store, seller or "", title, category,
                        current_price, normal_price, campaign_price, campaign_name,
                        lowest_price, stock_int, now_str, now_str,
                        c_disc_val, coupon_description or "", spec_to_store
                    ))
                    product_id = cursor.lastrowid

                    # Initial history record only if price is valid (> 0)
                    if has_valid_price:
                        cursor.execute("""
                            INSERT INTO price_history (product_id, price, campaign_name, recorded_at)
                            VALUES (?, ?, ?, ?)
                        """, (product_id, effective_price, campaign_name, now_str))

                else:
                    is_new_product = False
                    old_current_price = existing["current_price"]
                    old_lowest_price = existing["lowest_price"]
                    old_stock = existing["is_in_stock"]
                    product_id = existing["id"]
                    old_spec_raw = existing["hardware_spec"] if "hardware_spec" in existing.keys() and existing["hardware_spec"] is not None else ""
                    spec_to_store = serialized_spec if serialized_spec is not None else old_spec_raw

                    has_valid_price = bool(effective_price is not None and effective_price > 0)

                    # Ultra-fast path for completely unchanged products (99% of catalog in polling)
                    is_unchanged = (
                        has_valid_price
                        and old_current_price == effective_price
                        and old_stock == stock_int
                        and existing["normal_price"] == normal_price
                        and existing["campaign_price"] == campaign_price
                        and existing["campaign_name"] == campaign_name
                        and (seller is None or existing["seller"] == seller)
                        and (existing["coupon_discount"] or 0.0) == c_disc_val
                        and (hardware_spec is None or old_spec_raw == serialized_spec)
                    )
                    if is_unchanged:
                        cursor.execute(
                            "UPDATE products SET last_checked_at = ? WHERE id = ?",
                            (now_str, product_id)
                        )
                        conn.commit()
                        updated_row = dict(existing)
                        updated_row["last_checked_at"] = now_str
                        updated_row["hardware_spec"] = _parse_hardware_spec(updated_row.get("hardware_spec"))
                        return (updated_row, False, False)

                    if has_valid_price:
                        is_price_drop = bool(
                            old_current_price is not None
                            and old_current_price > 0
                            and effective_price < old_current_price
                        )
                        new_lowest_price = (
                            min(old_lowest_price, effective_price)
                            if (old_lowest_price is not None and old_lowest_price > 0)
                            else effective_price
                        )
                        saved_current_price = effective_price
                    else:
                        is_price_drop = False
                        new_lowest_price = old_lowest_price
                        saved_current_price = (
                            old_current_price
                            if (old_current_price is not None and old_current_price > 0)
                            else 0.0
                        )

                    prod_category = category if category else existing["category"]

                    cursor.execute("""
                        UPDATE products SET
                            title = ?,
                            store = ?,
                            category = ?,
                            current_price = ?,
                            normal_price = ?,
                            campaign_price = ?,
                            campaign_name = ?,
                            lowest_price = ?,
                            is_in_stock = ?,
                            last_checked_at = ?,
                            seller = CASE WHEN ? IS NOT NULL AND ? != '' THEN ? ELSE seller END,
                            coupon_discount = ?,
                            coupon_description = ?,
                            hardware_spec = ?
                        WHERE id = ?
                    """, (
                        title, store, prod_category,
                        saved_current_price, normal_price, campaign_price, campaign_name,
                        new_lowest_price, stock_int, now_str,
                        seller, seller, seller,
                        c_disc_val, coupon_description or "",
                        spec_to_store,
                        product_id
                    ))

                    # Record history only if valid price changed and avoid micro-flapping churn
                    if has_valid_price and effective_price != old_current_price:
                        cutoff_str = (datetime.now() - timedelta(minutes=10)).isoformat()
                        cursor.execute(
                            "SELECT price FROM price_history WHERE product_id = ? AND recorded_at >= ? ORDER BY id DESC LIMIT 5",
                            (product_id, cutoff_str)
                        )
                        recent_prices = [float(r["price"]) for r in cursor.fetchall()]
                        should_record_history = not any(abs(effective_price - p) < 0.01 for p in recent_prices)

                        if should_record_history:
                            cursor.execute("""
                                INSERT INTO price_history (product_id, price, campaign_name, recorded_at)
                                VALUES (?, ?, ?, ?)
                            """, (product_id, effective_price, campaign_name, now_str))

                conn.commit()

                if existing is not None:
                    updated_row = dict(existing)
                    updated_row["url"] = url
                    updated_row["title"] = title
                    updated_row["store"] = store
                    updated_row["category"] = prod_category
                    updated_row["current_price"] = saved_current_price
                    updated_row["normal_price"] = normal_price
                    updated_row["campaign_price"] = campaign_price
                    updated_row["campaign_name"] = campaign_name
                    updated_row["lowest_price"] = new_lowest_price
                    updated_row["is_in_stock"] = stock_int
                    updated_row["last_checked_at"] = now_str
                    if seller:
                        updated_row["seller"] = seller
                    updated_row["coupon_discount"] = c_disc_val
                    updated_row["coupon_description"] = coupon_description or ""
                    updated_row["hardware_spec"] = _parse_hardware_spec(spec_to_store)
                    updated_row["last_alerted_price"] = existing["last_alerted_price"] if "last_alerted_price" in existing.keys() else None
                    updated_row["last_alerted_at"] = existing["last_alerted_at"] if "last_alerted_at" in existing.keys() else None
                else:
                    cursor.execute("SELECT * FROM products WHERE id = ?", (product_id,))
                    row = cursor.fetchone()
                    updated_row = dict(row) if row else {}
                    if "hardware_spec" in updated_row:
                        updated_row["hardware_spec"] = _parse_hardware_spec(updated_row["hardware_spec"])

        return (updated_row, is_new_product, is_price_drop)

    def update_hardware_spec(
        self,
        url: str,
        spec: Union[Dict[str, Any], str],
        reset_lowest: bool = True,
        new_price: Optional[float] = None,
        new_title: Optional[str] = None
    ) -> bool:
        """
        Updates hardware_spec for the product with given URL.
        If reset_lowest is True and new_price is provided:
            - Purges prior price_history for this product to prevent false massive drop alarms.
            - Sets lowest_price = new_price, current_price = new_price.
            - Updates title if new_title is provided.
            - Inserts baseline record into price_history with price = new_price, campaign_name = 'DONANIM_GUNCELLEMESI_TABAN'.
        Returns True on success, False if product not found.
        """
        if isinstance(spec, dict):
            spec_str = json.dumps(spec, ensure_ascii=False)
        elif spec is None:
            spec_str = ""
        else:
            spec_str = str(spec)

        now_str = datetime.now().isoformat()

        with self._write_lock:
            with self._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute("SELECT id, current_price, lowest_price FROM products WHERE url = ?", (url,))
                row = cursor.fetchone()
                if not row:
                    canon_id = extract_canonical_store_id(url)
                    if canon_id:
                        matched = _find_by_canonical_id(cursor, canon_id)
                        if matched is not None:
                            try:
                                cursor.execute("UPDATE products SET url = ? WHERE id = ?", (url, matched["id"]))
                                conn.commit()
                                row = matched
                            except sqlite3.IntegrityError:
                                cursor.execute("SELECT id, current_price, lowest_price FROM products WHERE url = ?", (url,))
                                row = cursor.fetchone()
                if not row:
                    return False

                product_id = row["id"]

                if reset_lowest and new_price is not None:
                    new_price_float = float(new_price)
                    # Purge prior price history for this product on hardware drift
                    cursor.execute("DELETE FROM price_history WHERE product_id = ?", (product_id,))

                    if new_title:
                        cursor.execute("""
                            UPDATE products
                            SET hardware_spec = ?,
                                title = ?,
                                current_price = ?,
                                lowest_price = ?,
                                last_checked_at = ?
                            WHERE id = ?
                        """, (spec_str, str(new_title), new_price_float, new_price_float, now_str, product_id))
                    else:
                        cursor.execute("""
                            UPDATE products
                            SET hardware_spec = ?,
                                current_price = ?,
                                lowest_price = ?,
                                last_checked_at = ?
                            WHERE id = ?
                        """, (spec_str, new_price_float, new_price_float, now_str, product_id))

                    cursor.execute("""
                        INSERT INTO price_history (product_id, price, campaign_name, recorded_at)
                        VALUES (?, ?, ?, ?)
                    """, (product_id, new_price_float, "DONANIM_GUNCELLEMESI_TABAN", now_str))
                else:
                    if new_title:
                        cursor.execute("""
                            UPDATE products
                            SET hardware_spec = ?,
                                title = ?,
                                last_checked_at = ?
                            WHERE id = ?
                        """, (spec_str, str(new_title), now_str, product_id))
                    else:
                        cursor.execute("""
                            UPDATE products
                            SET hardware_spec = ?,
                                last_checked_at = ?
                            WHERE id = ?
                        """, (spec_str, now_str, product_id))

                conn.commit()
                return True

    def find_peer_benchmark(
        self,
        title: str,
        category: str = "",
        exclude_url: Optional[str] = None
    ) -> Optional[Dict[str, Any]]:
        """
        Finds the lowest price among existing products in database sharing the same hardware model.
        Used to detect severe below-market pricing on newly listed products (Zero History Price Errors).
        Enforces category filtering and accessory rejection (brackets, cables, filaments).
        """
        # Handle exclude_url passed positionally as second parameter
        if category and (category.startswith("http://") or category.startswith("https://")):
            exclude_url = category
            category = ""

        accessory_keywords = [
            "tutucu", "bracket", "destek", "holder", "kablo", "cable",
            "riser", "dikey aparat", "vida", "vidasi", "filament", "stand",
            "kolu", "mount", "adaptör", "adaptor", "dönüştürücü", "donusturucu",
            "termal macun", "thermal paste", "termal pad", "thermal pad",
            "fan çoklayıcı", "splitter", "dock", "docking", "hub", "kılıf",
            "su bloğu", "su blogu", "water block", "backplate", "arka plaka",
            "anti-sag", "anti sag", "braketi", "braketler", "tutucusu",
            "bükülme önleyici", "bukulme onleyici", "kontak çerçevesi", "contact frame"
        ]
        title_lower = title.lower()
        if any(ak in title_lower for ak in accessory_keywords):
            return None

        model_key = extract_model_token(title)
        if not model_key:
            return None

        words = model_key.split()
        sql_like = "%" + "%".join(words) + "%"

        with self._get_connection() as conn:
            cursor = conn.cursor()
            query_conds = ["UPPER(title) LIKE UPPER(?)", "current_price > 0"]
            params: List[Any] = [sql_like]

            if exclude_url:
                query_conds.append("url != ?")
                params.append(exclude_url)

            # Exclude prebuilt OEM systems and accessories from benchmark candidates
            for junk in ["hazır sistem", "hazir sistem", "oem paket", "gaming pc", "masaüstü"]:
                query_conds.append("LOWER(title) NOT LIKE ?")
                params.append(f"%{junk}%")

            for ak in ["tutucu", "bracket", "destek", "holder", "kablo", "cable", "riser", "filament", "stand", "kolu", "mount", "aparat"]:
                query_conds.append("LOWER(title) NOT LIKE ?")
                params.append(f"%{ak}%")

            if category:
                cat_lower = category.lower()
                query_conds.append("(category = '' OR LOWER(category) LIKE ? OR LOWER(category) = LOWER(?))")
                params.append(f"%{cat_lower}%")
                params.append(category)

            where_clause = " AND ".join(query_conds)
            cursor.execute(f"""
                SELECT current_price, lowest_price, title, url, category
                FROM products
                WHERE {where_clause}
            """, tuple(params))

            rows = cursor.fetchall()
            if not rows:
                return None

            valid_prices = []
            for r in rows:
                cand_title = str(r["title"] or "")
                cand_lower = cand_title.lower()
                if any(ak in cand_lower for ak in accessory_keywords):
                    continue
                cand_model = extract_model_token(cand_title)
                if cand_model and cand_model != model_key:
                    continue
                p = float(r["current_price"]) if r["current_price"] else 0.0
                if p > 0:
                    valid_prices.append(p)

            if not valid_prices:
                return None

            min_price = min(valid_prices)
            avg_price = sum(valid_prices) / len(valid_prices)

            return {
                "model_key": model_key,
                "count": len(valid_prices),
                "min_price": min_price,
                "avg_price": avg_price,
            }

    def delete_product(self, url_or_id: Union[int, str]) -> bool:
        """Deletes a product and its associated price history by id or url."""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            is_id = False
            if isinstance(url_or_id, int):
                is_id = True
            elif isinstance(url_or_id, str) and url_or_id.isdigit():
                is_id = True

            if is_id:
                cursor.execute("DELETE FROM products WHERE id = ?", (int(url_or_id),))
            else:
                cursor.execute("DELETE FROM products WHERE url = ?", (str(url_or_id),))
            conn.commit()
            return cursor.rowcount > 0

    def search_products(self, query: str, limit: int = 15) -> List[Dict[str, Any]]:
        """Searches products by title or url."""
        pattern = f"%{query.strip()}%"
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                SELECT * FROM products
                WHERE title LIKE ? OR url LIKE ?
                ORDER BY current_price ASC
                LIMIT ?
            """, (pattern, pattern, limit))
            return [dict(r) for r in cursor.fetchall()]

    def add_custom_target(
        self,
        url: str,
        category: str = "",
        target_price: Optional[float] = None
    ) -> bool:
        """Adds a custom tracking target (product or category) if not already present."""
        clean_url = url.strip()
        with self._get_connection() as conn:
            cursor = conn.cursor()
            try:
                cursor.execute("""
                    INSERT INTO custom_targets (url, category, target_price)
                    VALUES (?, ?, ?)
                """, (clean_url, category.strip(), target_price))
                conn.commit()
                return True
            except sqlite3.IntegrityError:
                return False

    def get_custom_targets(self) -> List[Dict[str, Any]]:
        """Returns all dynamically tracked custom targets."""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM custom_targets ORDER BY id ASC")
            return [dict(r) for r in cursor.fetchall()]

    def delete_custom_target(self, url_or_id: Union[int, str]) -> bool:
        """Removes a custom tracking target by url or id."""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            is_id = isinstance(url_or_id, int) or (isinstance(url_or_id, str) and url_or_id.isdigit())
            if is_id:
                cursor.execute("DELETE FROM custom_targets WHERE id = ?", (int(url_or_id),))
            else:
                cursor.execute("DELETE FROM custom_targets WHERE url = ?", (str(url_or_id),))
            conn.commit()
            return cursor.rowcount > 0

    def get_product_by_id(self, product_id: int) -> Optional[Dict[str, Any]]:
        """Returns product record by its primary key ID."""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM products WHERE id = ?", (product_id,))
            row = cursor.fetchone()
            if not row:
                return None
            res = dict(row)
            res["hardware_spec"] = _parse_hardware_spec(res.get("hardware_spec"))
            return res

    def mute_product(self, product_id: int) -> None:
        """Mutes a product so it stops sending price drop notifications."""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("UPDATE products SET is_muted = 1 WHERE id = ?", (product_id,))
            conn.commit()

    def unmute_product(self, product_id: int) -> None:
        """Unmutes a product to resume price drop notifications."""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("UPDATE products SET is_muted = 0 WHERE id = ?", (product_id,))
            conn.commit()

    def get_top_discounts(self, limit: int = 10, hours: int = 24) -> List[Dict[str, Any]]:
        """
        Returns top discounted products ordered by absolute TL savings,
        filtering for in-stock, unmuted products where current_price < normal_price.
        """
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                SELECT id, url, store, title, category, current_price, normal_price,
                       campaign_price, campaign_name,
                       (normal_price - current_price) as saving,
                       ROUND(((normal_price - current_price) / normal_price) * 100.0, 1) as discount_pct
                FROM products
                WHERE is_muted = 0
                  AND is_in_stock = 1
                  AND current_price > 0
                  AND normal_price > current_price
                ORDER BY saving DESC
                LIMIT ?
            """, (limit,))
            return [dict(row) for row in cursor.fetchall()]

    def find_cross_store_prices(self, title: str, current_store: str, category: str = "", limit: int = 3) -> List[Dict[str, Any]]:
        """
        Finds matching/identical products in other stores based on distinctive hardware keywords.
        Returns list of dicts with keys: 'store', 'price', 'title', 'url'.
        Prebuilt systems / OEM packages are strictly excluded from cross-store price comparison.
        Preserves model suffixes (ti, xt, super, gre, plus) to prevent cross-variant false matching.
        """
        import re
        cat_lower = (category or "").lower()
        title_lower = title.lower()

        # Prebuilt systems / OEM packages must NEVER be benchmarked against cross-store items
        is_prebuilt = any(s in cat_lower for s in ["hazır sistem", "hazir sistem", "oem paket", "oyun bilgisayarı", "masaüstü"]) or any(s in title_lower for s in ["hazır sistem", "hazir sistem", "oem paket", "gaming pc", "masaüstü pc", "oem sistem"])
        if is_prebuilt:
            return []

        # Accessories must not match standalone components
        accessory_keywords = [
            "tutucu", "bracket", "destek", "holder", "kablo", "cable",
            "riser", "dikey aparat", "vida", "vidasi", "filament", "stand",
            "kolu", "mount", "adaptör", "adaptor", "dönüştürücü", "donusturucu",
            "termal macun", "thermal paste", "termal pad", "thermal pad",
            "fan çoklayıcı", "splitter", "dock", "docking", "hub", "kılıf",
            "su bloğu", "su blogu", "water block", "backplate", "arka plaka",
            "anti-sag", "anti sag", "braketi", "braketler", "tutucusu",
            "bükülme önleyici", "bukulme onleyici", "kontak çerçevesi", "contact frame"
        ]
        is_accessory = any(ak in title_lower for ak in accessory_keywords)

        # Detect model token if GPU/CPU
        model_key = extract_model_token(title)

        words_in_title = set(re.findall(r"[A-Za-z0-9\-]+", title_lower))

        if model_key:
            strong_tokens = [t.lower() for t in model_key.split()]
        else:
            tokens = [t.lower() for t in re.findall(r"[A-Za-z0-9\-]+", title) if len(t) >= 2]
            strong_tokens = [t for t in tokens if (any(c.isdigit() for c in t) and len(t) >= 3) or t in ["ti", "xt", "super", "gre", "plus"]]
            if not strong_tokens:
                strong_tokens = [t for t in tokens if len(t) >= 4][:2]

        if not strong_tokens:
            return []

        with self._get_connection() as conn:
            cursor = conn.cursor()
            query_conds = []
            params: List[Any] = [current_store]
            for token in strong_tokens:
                query_conds.append("LOWER(title) LIKE ?")
                params.append(f"%{token}%")

            # Exclude prebuilt OEM systems from matching standalone components
            for junk in ["hazır sistem", "hazir sistem", "oem paket", "gaming pc", "masaüstü"]:
                query_conds.append("LOWER(title) NOT LIKE ?")
                params.append(f"%{junk}%")

            # If searching for core component, exclude accessories
            if not is_accessory:
                for ak in ["tutucu", "bracket", "destek", "holder", "kablo", "cable", "riser", "filament"]:
                    query_conds.append("LOWER(title) NOT LIKE ?")
                    params.append(f"%{ak}%")

            if category:
                query_conds.append("(category = '' OR category = ? OR LOWER(category) LIKE ?)")
                params.append(category)
                params.append(f"%{cat_lower}%")

            where_clause = " AND ".join(query_conds)
            sql = f"""
                SELECT store, current_price, title, url
                FROM products
                WHERE store != ?
                  AND is_in_stock = 1
                  AND current_price > 0
                  AND {where_clause}
                ORDER BY current_price ASC
                LIMIT ?
            """
            params.append(limit * 5)
            cursor.execute(sql, tuple(params))
            candidates = cursor.fetchall()

            results = []
            seen_stores = set()
            for row in candidates:
                cand_title = str(row["title"] or "")
                cand_title_lower = cand_title.lower()

                # Enforce accessory parity: an accessory must not match a core component, and vice versa
                cand_is_accessory = any(ak in cand_title_lower for ak in accessory_keywords)
                if is_accessory != cand_is_accessory:
                    continue

                # If model_key was extracted, candidate must match exact model_key
                if model_key:
                    cand_model = extract_model_token(cand_title)
                    if cand_model != model_key:
                        continue
                else:
                    # Enforce suffix parity: if source has ti/xt/super/gre/plus, candidate must have it
                    cand_words = set(re.findall(r"[A-Za-z0-9\-]+", cand_title_lower))
                    mismatch = False
                    for sfx in ["ti", "xt", "super", "gre", "plus"]:
                        in_source = sfx in words_in_title
                        in_cand = sfx in cand_words
                        if in_source != in_cand:
                            mismatch = True
                            break
                    if mismatch:
                        continue

                store_name = row["store"]
                if store_name in seen_stores:
                    continue
                seen_stores.add(store_name)

                results.append({
                    "store": store_name,
                    "price": float(row["current_price"]),
                    "title": cand_title,
                    "url": row["url"],
                })
                if len(results) >= limit:
                    break

            return results

    def get_all_stores(self) -> List[str]:
        """Returns distinct store names recorded in the database."""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT DISTINCT store FROM products WHERE store IS NOT NULL AND store != '' ORDER BY store ASC")
            return [row["store"] for row in cursor.fetchall()]

    def get_category_counts(self) -> Dict[str, int]:
        """Returns count of products per category."""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT category, COUNT(id) as cnt FROM products WHERE category IS NOT NULL AND category != '' GROUP BY category ORDER BY cnt DESC")
            return {row["category"]: row["cnt"] for row in cursor.fetchall()}

    def checkpoint_wal(self) -> None:
        """Executes a WAL checkpoint to truncate WAL and SHM journal buffers."""
        try:
            with self._get_connection() as conn:
                conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
        except Exception:
            pass

    def save_store_cooldown(self, domain: str, cooldown_until_ts: float, reason: str = "") -> None:
        """Persists or updates active domain cooldown in SQLite for crash/restart recovery."""
        try:
            with self._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute("""
                    INSERT INTO store_cooldowns (domain, cooldown_until_ts, reason, created_at)
                    VALUES (?, ?, ?, datetime('now'))
                    ON CONFLICT(domain) DO UPDATE SET
                        cooldown_until_ts = excluded.cooldown_until_ts,
                        reason = excluded.reason,
                        created_at = excluded.created_at;
                """, (domain, float(cooldown_until_ts), str(reason)[:200]))
                conn.commit()
        except Exception as e:
            logger.debug(f"[Database] Cooldown kaydedilemedi ({domain}): {e}")

    def get_active_store_cooldowns(self, now_ts: Optional[float] = None) -> Dict[str, Dict[str, Any]]:
        """
        Retrieves all non-expired store cooldown records.
        Automatically cleans up expired records from the table.
        """
        active: Dict[str, Dict[str, Any]] = {}
        now = float(now_ts if now_ts is not None else time.time())
        try:
            with self._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute("DELETE FROM store_cooldowns WHERE cooldown_until_ts <= ?", (now,))
                conn.commit()

                cursor.execute("SELECT domain, cooldown_until_ts, reason, created_at FROM store_cooldowns WHERE cooldown_until_ts > ?", (now,))
                for row in cursor.fetchall():
                    active[row["domain"]] = {
                        "domain": row["domain"],
                        "cooldown_until_ts": float(row["cooldown_until_ts"]),
                        "reason": row["reason"],
                        "created_at": row["created_at"],
                    }
        except Exception as e:
            logger.debug(f"[Database] Aktif cooldown kayıtları okunamadı: {e}")
        return active

    def clear_store_cooldown(self, domain: str) -> None:
        """Removes a domain cooldown entry from database when domain recovers to CLOSED."""
        try:
            with self._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute("DELETE FROM store_cooldowns WHERE domain = ?", (domain,))
                conn.commit()
        except Exception as e:
            logger.debug(f"[Database] Cooldown silinemedi ({domain}): {e}")



    def record_alerted_target(self, url: str, keyword: str, price: float) -> None:
        """Records an alerted target rule (url, keyword) to persist across bot restarts."""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                INSERT OR REPLACE INTO alerted_targets (url, keyword, price, alerted_at)
                VALUES (?, ?, ?, CURRENT_TIMESTAMP)
            """, (url, keyword.strip().lower(), price))
            conn.commit()

    def get_alerted_targets(self) -> set:
        """Returns set of (url, keyword) tuples that have already received target hit alerts."""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT url, keyword FROM alerted_targets")
            return {(row["url"], row["keyword"]) for row in cursor.fetchall()}


    def get_product_count(self) -> int:
        """Returns the total number of products in the database using fast SQL COUNT(*)."""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT COUNT(*) FROM products;")
            row = cursor.fetchone()
            return int(row[0]) if row else 0

    def get_market_benchmark(
        self,
        search_key: str,
        max_age_hours: float = 2.0
    ) -> Optional[Dict[str, Any]]:
        """
        Retrieves cached market benchmark if it exists and is within max_age_hours.
        Returns dict with canonical_model, lowest_price, seller_count, direct_url, source or None.
        """
        key_norm = search_key.strip().lower()
        query = """
            SELECT search_key, canonical_model, lowest_price, seller_count, direct_url, source, updated_at
            FROM market_benchmarks
            WHERE search_key = ?
        """
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(query, (key_norm,))
            row = cursor.fetchone()
            if not row:
                return None

            search_k, model, price, sellers, url, source, updated_at_str = (
                row["search_key"], row["canonical_model"], row["lowest_price"],
                row["seller_count"], row["direct_url"], row["source"], row["updated_at"]
            )
            # Check TTL
            if updated_at_str:
                try:
                    updated_dt = None
                    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S.%f"):
                        try:
                            updated_dt = datetime.strptime(str(updated_at_str).split("+")[0], fmt)
                            break
                        except ValueError:
                            pass
                    if updated_dt:
                        age_hours = (datetime.now() - updated_dt).total_seconds() / 3600.0
                        if age_hours > max_age_hours:
                            return None
                except Exception:
                    pass

            return {
                "search_key": search_k,
                "canonical_model": model,
                "lowest_price": float(price),
                "seller_count": int(sellers or 1),
                "direct_url": str(url or ""),
                "source": str(source or "akakce"),
                "updated_at": str(updated_at_str),
            }

    def save_market_benchmark(
        self,
        search_key: str,
        canonical_model: str,
        lowest_price: float,
        direct_url: str = "",
        seller_count: int = 1,
        source: str = "akakce"
    ) -> None:
        """
        Inserts or updates market benchmark cache entry.
        """
        key_norm = search_key.strip().lower()
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        query = """
            INSERT INTO market_benchmarks (search_key, canonical_model, lowest_price, seller_count, direct_url, source, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(search_key) DO UPDATE SET
                canonical_model = excluded.canonical_model,
                lowest_price = excluded.lowest_price,
                seller_count = excluded.seller_count,
                direct_url = excluded.direct_url,
                source = excluded.source,
                updated_at = excluded.updated_at
        """
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(query, (key_norm, canonical_model, float(lowest_price), int(seller_count), str(direct_url), str(source), now_str))
            conn.commit()

