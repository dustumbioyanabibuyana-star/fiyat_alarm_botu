"""
Database module for Fiyat Alarm Botu (SQLite Persistence & Price History).
Handles storage of products, price history, lowest price tracking, and price drop detection.
"""

import os
import sqlite3
from datetime import datetime
from typing import Dict, List, Optional, Tuple, Any


class Database:
    """Manages SQLite operations for products and their price history."""

    def __init__(self, db_path: str = "fiyat_alarm_botu/price_tracker.db") -> None:
        self.db_path = db_path
        if self.db_path != ":memory:":
            abs_dir = os.path.dirname(os.path.abspath(self.db_path))
            if abs_dir:
                os.makedirs(abs_dir, exist_ok=True)

    def _get_connection(self) -> sqlite3.Connection:
        """Helper to get a SQLite connection with Row factory enabled."""
        conn = sqlite3.connect(self.db_path, timeout=30.0)
        conn.row_factory = sqlite3.Row
        return conn

    def init_db(self) -> None:
        """Initializes database tables and indexes if they do not exist."""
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
                    last_checked_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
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

            cursor.execute("CREATE INDEX IF NOT EXISTS idx_products_url ON products(url);")
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_history_product_id ON price_history(product_id);")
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
        """Returns product record by url if exists, else None."""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM products WHERE url = ?", (url,))
            row = cursor.fetchone()
            return dict(row) if row else None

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
        campaign_price: Optional[float],
        campaign_name: Optional[str],
        is_in_stock: bool,
        category: str = ""
    ) -> Tuple[Dict[str, Any], bool, bool]:
        """
        Inserts or updates product data.
        Calculates effective price, lowest price, price drop flag, and maintains history.

        Returns:
            Tuple[product_dict, is_new_product, is_price_drop]
        """
        effective_price = (
            campaign_price
            if (campaign_price is not None and campaign_price > 0)
            else normal_price
        )
        now_str = datetime.now().isoformat()
        stock_int = 1 if is_in_stock else 0

        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM products WHERE url = ?", (url,))
            existing = cursor.fetchone()

            if existing is None:
                is_new_product = True
                is_price_drop = False
                lowest_price = effective_price
                current_price = effective_price

                cursor.execute("""
                    INSERT INTO products (
                        url, store, title, category,
                        current_price, normal_price, campaign_price, campaign_name,
                        lowest_price, is_in_stock, first_seen_at, last_checked_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    url, store, title, category,
                    current_price, normal_price, campaign_price, campaign_name,
                    lowest_price, stock_int, now_str, now_str
                ))
                product_id = cursor.lastrowid

                # Initial history record
                cursor.execute("""
                    INSERT INTO price_history (product_id, price, campaign_name, recorded_at)
                    VALUES (?, ?, ?, ?)
                """, (product_id, effective_price, campaign_name, now_str))

            else:
                is_new_product = False
                old_current_price = existing["current_price"]
                old_lowest_price = existing["lowest_price"]
                product_id = existing["id"]

                is_price_drop = bool(effective_price < old_current_price)
                new_lowest_price = min(old_lowest_price, effective_price)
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
                        last_checked_at = ?
                    WHERE id = ?
                """, (
                    title, store, prod_category,
                    effective_price, normal_price, campaign_price, campaign_name,
                    new_lowest_price, stock_int, now_str, product_id
                ))

                # Record history if price changed
                if effective_price != old_current_price:
                    cursor.execute("""
                        INSERT INTO price_history (product_id, price, campaign_name, recorded_at)
                        VALUES (?, ?, ?, ?)
                    """, (product_id, effective_price, campaign_name, now_str))

            conn.commit()

            cursor.execute("SELECT * FROM products WHERE id = ?", (product_id,))
            updated_row = dict(cursor.fetchone())

        return (updated_row, is_new_product, is_price_drop)
