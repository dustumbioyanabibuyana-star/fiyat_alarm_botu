"""
Main Engine and Scheduler for Fiyat Alarm Botu.
Coordinates scraping cycles, baseline seeding, price drop detection,
restock alerts, Telegram notifications, and continuous polling loops.
"""

import argparse
import logging
import os
from pathlib import Path
import random
import sys
import time
from typing import Any, Dict, List, Optional, Union

# Ensure repository root is in sys.path so scripts can be run from any directory
_REPO_ROOT = str(Path(__file__).resolve().parent.parent)
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

import yaml

try:
    from .database import Database
    from .notifier import TelegramNotifier
    from .scrapers.base import ParsedProduct
    from .scrapers.vatan import VatanScraper
    from .scrapers.teknosa import TeknosaScraper
    from .scrapers.mediamarkt import MediaMarktScraper
    from .scrapers.amazon import AmazonScraper
except (ImportError, ValueError):
    from database import Database
    from notifier import TelegramNotifier
    from scrapers.base import ParsedProduct
    from scrapers.vatan import VatanScraper
    from scrapers.teknosa import TeknosaScraper
    from scrapers.mediamarkt import MediaMarktScraper
    from scrapers.amazon import AmazonScraper

logger = logging.getLogger("fiyat_alarm_botu.main")


class ColoredConsoleFormatter(logging.Formatter):
    """
    High-visibility, terminal-friendly colored log formatter.
    Highlights price drops in bold bright green, store badges in brand colors,
    warnings in yellow, errors in red, and formats cycle statistics cleanly
    to eliminate console clutter.
    """
    RESET = "\033[0m"
    BOLD = "\033[1m"
    DIM = "\033[2m"
    GRAY = "\033[90m"
    GREEN = "\033[92m"
    CYAN = "\033[96m"
    YELLOW = "\033[93m"
    RED = "\033[91m"
    MAGENTA = "\033[95m"
    WHITE = "\033[97m"
    BLUE = "\033[94m"

    STORE_COLORS = {
        "[Vatan]": CYAN,
        "[Amazon]": YELLOW,
        "[MediaMarkt]": RED,
        "[Teknosa]": MAGENTA,
    }

    def __init__(self, use_color: bool = True) -> None:
        super().__init__()
        self.use_color = use_color and not os.environ.get("NO_COLOR")

    def format(self, record: logging.LogRecord) -> str:
        record_time = self.formatTime(record, "%H:%M:%S")
        raw_msg = record.getMessage()

        if not self.use_color:
            lvl_tag = f"[{record.levelname}]"
            return f"[{record_time}] {lvl_tag} {raw_msg}"

        # Banners and dividers
        if raw_msg.startswith("===") or raw_msg.startswith("---"):
            return f"{self.BLUE}{raw_msg}{self.RESET}"
        if "Tarama Döngüsü #" in raw_msg or "Tarama Dongusu #" in raw_msg:
            return f"{self.BOLD}{self.WHITE}{raw_msg}{self.RESET}"
        if ("Döngü #" in raw_msg or "Dongu #" in raw_msg) and ("tamamlandı" in raw_msg or "tamamlandi" in raw_msg):
            return f"{self.BOLD}{self.GREEN}{raw_msg}{self.RESET}"

        msg = raw_msg
        # Store badge coloring
        for tag, col in self.STORE_COLORS.items():
            if tag in msg:
                msg = msg.replace(tag, f"{self.BOLD}{col}{tag}{self.RESET}")

        # Price drop alert highlight (Bold Bright Green)
        is_discount = any(
            k in msg
            for k in [
                "[Fiyat Düştü]",
                "[FIYAT DUSTU]",
                "[FİYAT DÜŞTÜ]",
                "[İndirim]",
                "[INDIRIM]",
            ]
        )
        is_restock = any(
            k in msg
            for k in ["[Stok Geldi]", "[STOK GELDI]", "[STOK GELDİ]"]
        )

        if is_discount:
            msg = f"{self.BOLD}{self.GREEN}>>> {msg}{self.RESET}"
        elif is_restock:
            msg = f"{self.BOLD}{self.GREEN}+++ {msg}{self.RESET}"

        # Level indicator
        if record.levelno >= logging.ERROR:
            lvl_tag = f"{self.BOLD}{self.RED}[HATA]{self.RESET}"
            msg = f"{self.RED}{msg}{self.RESET}"
        elif record.levelno >= logging.WARNING:
            lvl_tag = f"{self.BOLD}{self.YELLOW}[UYARI]{self.RESET}"
        else:
            lvl_tag = f"{self.GRAY}[BİLGİ]{self.RESET}"

        return f"{self.GRAY}[{record_time}]{self.RESET} {lvl_tag} {msg}"


class ConsoleDashboard:
    """
    Manages single-line in-place progress and high-visibility event logging.
    Keeps repetitive scanning progress on a single dynamic line instead of
    scrolling dozens of identical lines, while printing prominent highlighted
    cards when discounts or restocks are found.
    """
    RESET = "\033[0m"
    BOLD = "\033[1m"
    GRAY = "\033[90m"
    GREEN = "\033[92m"
    CYAN = "\033[96m"
    YELLOW = "\033[93m"
    RED = "\033[91m"
    MAGENTA = "\033[95m"
    WHITE = "\033[97m"
    BLUE = "\033[94m"

    STORE_COLORS = {
        "Vatan": CYAN,
        "Amazon": YELLOW,
        "MediaMarkt": RED,
        "Teknosa": MAGENTA,
    }

    def __init__(self, is_interactive: Optional[bool] = None) -> None:
        self.is_interactive = sys.stdout.isatty() if is_interactive is None else is_interactive
        self._last_line_len = 0

    def update_progress(self, store: str, target_name: str, current: int, total: int, product_count: int) -> None:
        if not self.is_interactive:
            return
        pct = int((current / total) * 100) if total > 0 else 0
        col = self.STORE_COLORS.get(store, self.WHITE)
        bar_len = 14
        filled = int(bar_len * current / total) if total > 0 else 0
        bar = "=" * filled + "-" * (bar_len - filled)
        line = f"[*] {self.BOLD}{col}[{store}]{self.RESET} [{bar}] %{pct:2d} ({current}/{total}) {target_name[:25]} | DB: {product_count} ürün"
        padding = " " * max(0, self._last_line_len - len(line))
        sys.stdout.write(f"\r{line}{padding}")
        sys.stdout.flush()
        self._last_line_len = len(line)

    def clear_progress(self) -> None:
        if self.is_interactive and self._last_line_len > 0:
            sys.stdout.write("\r" + " " * (self._last_line_len + 5) + "\r")
            sys.stdout.flush()
            self._last_line_len = 0

    def log_banner(self, text: str) -> None:
        self.clear_progress()
        border = "=" * 72
        logger.info(border)
        logger.info(text)
        logger.info(border)

    def log_price_drop(
        self,
        title: str,
        store: str,
        old_price: float,
        new_price: float,
        saving: float,
        pct: float,
        url: str,
    ) -> None:
        self.clear_progress()
        border = "=" * 72
        if self.is_interactive:
            print(f"\n{self.BOLD}{self.GREEN}{border}")
            print(f">>> [FİYAT DÜŞTÜ] {title}")
            print(f"    Mağaza : {store}")
            print(f"    Fiyat  : {old_price:,.2f} TL -> {new_price:,.2f} TL (-{saving:,.2f} TL | %{pct:.1f} İndirim!)")
            print(f"    Link   : {url}")
            print(f"{border}{self.RESET}\n")
        logger.info(
            f"[FİYAT DÜŞTÜ] {title}: {old_price:.2f} TL -> {new_price:.2f} TL "
            f"(-{saving:.2f} TL, %{pct:.1f})"
        )

    def log_restock(self, title: str, store: str, price: float, url: str) -> None:
        self.clear_progress()
        border = "-" * 72
        if self.is_interactive:
            print(f"\n{self.BOLD}{self.GREEN}{border}")
            print(f"+++ [STOK GELDİ] {title} ({price:,.2f} TL) - {store}")
            print(f"    Link: {url}")
            print(f"{border}{self.RESET}\n")
        logger.info(f"[STOK GELDİ] {title} ({price:.2f} TL) - {store}")

    def log_warning(self, text: str) -> None:
        self.clear_progress()
        logger.warning(text)

    def log_error(self, text: str) -> None:
        self.clear_progress()
        logger.error(text)

    def log_cycle_summary(
        self,
        cycle_num: int,
        elapsed: float,
        products: int,
        drops: int,
        errors: int,
    ) -> None:
        self.clear_progress()
        border = "-" * 72
        drop_str = f"İndirimler: {drops}"
        err_str = f"Hatalar: {errors}"
        logger.info(border)
        logger.info(
            f"Döngü #{cycle_num} tamamlandı ({elapsed:.1f}s) | "
            f"Ürünler: {products} | {drop_str} | {err_str}"
        )
        logger.info(border)

    def countdown(self, seconds: int) -> None:
        if not self.is_interactive:
            time.sleep(seconds)
            return

        for remaining in range(seconds, 0, -1):
            line = f"{self.GRAY}[Bekleniyor] Sonraki taramaya {remaining} saniye... (Durdurmak için Ctrl+C){self.RESET}"
            padding = " " * max(0, self._last_line_len - len(line))
            sys.stdout.write(f"\r{line}{padding}")
            sys.stdout.flush()
            self._last_line_len = len(line)
            time.sleep(1)
        self.clear_progress()


class PriceTrackerEngine:
    """Core tracking engine that runs periodic scraping cycles and triggers Telegram notifications."""

    def __init__(
        self,
        config_path: str = "fiyat_alarm_botu/config.yaml",
        db_path: Optional[str] = None,
        db: Optional[Database] = None,
        scraper: Optional[Any] = None,
        notifier: Optional[TelegramNotifier] = None,
        ui: Optional[ConsoleDashboard] = None,
    ) -> None:
        self.config_path = config_path
        self._load_config(config_path)
        self.ui = ui if ui is not None else ConsoleDashboard()

        # Database initialization
        if db is not None:
            self.db = db
            self.db.init_db()
        else:
            final_db_path = db_path
            if not final_db_path:
                if os.path.exists("fiyat_alarm_botu") or not os.path.exists("config.yaml"):
                    final_db_path = "fiyat_alarm_botu/price_tracker.db"
                else:
                    final_db_path = "price_tracker.db"
            self.db = Database(final_db_path)
            self.db.init_db()

        # Scraper initialization
        self.custom_scraper = scraper
        self.scraper = scraper or VatanScraper()
        self.vatan_scraper = self.scraper
        self.teknosa_scraper = TeknosaScraper()
        self.mediamarkt_scraper = MediaMarktScraper()
        self.amazon_scraper = AmazonScraper()

        # Notifier initialization
        if notifier is not None:
            self.notifier = notifier
        else:
            self.notifier = TelegramNotifier(
                bot_token=self.telegram_bot_token,
                chat_id=self.telegram_chat_id,
            )

        # Determine baseline status: if DB has 0 products, first run is a baseline seeding run
        existing_products = self.db.get_all_products()
        self.is_baseline_run = len(existing_products) == 0

        if self.is_baseline_run:
            logger.info(
                "Veritabanı boş: İlk tarama taban fiyat (baseline seeding) olarak işaretlendi. "
                "Telegram yeni ürün bildirimleri spam önleme amacıyla sessize alındı."
            )
        else:
            logger.info(
                f"Veritabanında kayıtlı {len(existing_products)} ürün bulundu. Normal izleme modu aktif."
            )

    def _get_product_count(self) -> int:
        """Returns total count of products in the database."""
        try:
            return len(self.db.get_all_products())
        except Exception:
            return 0

    def get_scraper_for_url(self, url: str) -> Any:
        """Routes a URL to its specialized store scraper."""
        if self.custom_scraper:
            return self.custom_scraper
        url_lower = url.lower()
        if "teknosa.com" in url_lower:
            return self.teknosa_scraper
        if "mediamarkt.com" in url_lower:
            return self.mediamarkt_scraper
        if "amazon.com" in url_lower:
            return self.amazon_scraper
        return self.vatan_scraper

    def _load_config(self, config_path: str) -> None:
        """Loads configuration from YAML file or falls back to safe defaults."""
        config_data: Dict[str, Any] = {}
        target_path = Path(config_path)

        # Only attempt directory-relative fallback if the default config path was used
        if not target_path.exists() and config_path in ("fiyat_alarm_botu/config.yaml", "config.yaml"):
            if Path("config.yaml").exists():
                target_path = Path("config.yaml")
            elif (Path(__file__).parent / "config.yaml").exists():
                target_path = Path(__file__).parent / "config.yaml"

        if target_path.exists():
            try:
                with open(target_path, "r", encoding="utf-8") as f:
                    loaded = yaml.safe_load(f)
                    if isinstance(loaded, dict):
                        config_data = loaded
            except Exception as e:
                logger.error(f"Yapılandırma dosyası okunurken hata oluştu ({target_path}): {e}")
        else:
            logger.warning(f"Yapılandırma dosyası bulunamadı ({config_path}). Varsayılan ayarlar kullanılacak.")

        # Telegram settings
        tg_cfg = config_data.get("telegram") or {}
        self.telegram_bot_token = str(tg_cfg.get("bot_token") or "")
        self.telegram_chat_id = str(tg_cfg.get("chat_id") or "")

        # General engine settings
        settings = config_data.get("settings") or {}
        self.interval_seconds = int(settings.get("interval_seconds", 300))
        self.min_discount_tl = float(settings.get("min_discount_tl", 100.0))
        self.min_discount_percent = float(settings.get("min_discount_percent", 1.0))
        self.request_timeout = int(settings.get("request_timeout_seconds", 15))
        self.jitter_min = float(settings.get("jitter_min_seconds", 1.2))
        self.jitter_max = float(settings.get("jitter_max_seconds", 2.2))
        self.notify_on_new_product = bool(settings.get("notify_on_new_product", False))
        self.notify_on_restock_categories = bool(settings.get("notify_on_restock_categories", False))

        # Target Alerts (Sniping / Avcı Kuralları)
        self.target_alerts = config_data.get("target_alerts") or []
        self._alerted_targets = set()
        self._cycle_seen_prices: Dict[str, float] = {}

        # Tracked targets
        self.categories = config_data.get("categories") or []
        self.products = config_data.get("products") or []

    def _apply_jitter(self) -> None:
        """Applies a small randomized jitter pause between HTTP requests to prevent rate-limiting."""
        if self.jitter_max > 0:
            delay = random.uniform(self.jitter_min, self.jitter_max)
            time.sleep(delay)

    def _process_product(
        self,
        parsed: ParsedProduct,
        category: str,
        stats: Dict[str, int],
        notify_restock: bool = False,
    ) -> None:
        """
        Evaluates a single parsed product against database history,
        detects price drops, new product additions, and restocks,
        and triggers notifications according to threshold rules.
        """
        # Fetch previous record before upsert
        old_prod = self.db.get_product_by_url(parsed.url)
        old_price = float(old_prod["current_price"]) if old_prod else None
        old_lowest = float(old_prod["lowest_price"]) if old_prod else None
        old_stock = bool(old_prod["is_in_stock"]) if old_prod else None

        prod_category = category or (old_prod.get("category", "") if old_prod else "")
        url_lower = parsed.url.lower()

        # Prevent flip-flopping across overlapping categories or carousel cards within the same cycle
        if parsed.url in self._cycle_seen_prices:
            prev_eff = self._cycle_seen_prices[parsed.url]
            if parsed.effective_price >= prev_eff:
                return

        self._cycle_seen_prices[parsed.url] = parsed.effective_price

        if "teknosa.com" in url_lower:
            store_name = "Teknosa"
        elif "mediamarkt.com" in url_lower:
            store_name = "MediaMarkt"
        elif "amazon.com" in url_lower:
            store_name = "Amazon"
        else:
            store_name = "Vatan Bilgisayar"

        updated_row, is_new, is_price_drop = self.db.upsert_product(
            url=parsed.url,
            title=parsed.title,
            store=store_name,
            normal_price=parsed.normal_price,
            campaign_price=parsed.campaign_price,
            campaign_name=parsed.campaign_name,
            is_in_stock=parsed.is_in_stock,
            category=prod_category,
        )
        stats["scanned_products"] += 1

        # 0. Check User-Defined Target / Sniping Alerts
        if self.target_alerts and parsed.effective_price > 0 and parsed.is_in_stock:
            title_lower = parsed.title.lower()
            for rule in self.target_alerts:
                kw = str(rule.get("keyword", "")).strip().lower()
                max_price = float(rule.get("max_price", 0.0))
                if kw and kw in title_lower and parsed.effective_price <= max_price:
                    target_key = (parsed.url, kw)
                    if target_key not in self._alerted_targets:
                        self._alerted_targets.add(target_key)
                        self.notifier.send_target_hit(updated_row, rule)

        if is_new:
            stats["new_products"] += 1
            if self.is_baseline_run:
                logger.debug(f"[Taban Fiyat] {parsed.title} ({parsed.effective_price} TL)")
            else:
                # Check for Peer Price Glitch (Emsal Fiyat Hatası)
                # If a newly listed item is >= 35% cheaper than the cheapest peer in DB
                peer = self.db.find_peer_benchmark(parsed.title, exclude_url=parsed.url)
                if peer and peer["min_price"] > 0 and parsed.effective_price <= 0.65 * peer["min_price"]:
                    old_peer_price = peer["min_price"]
                    saving_tl = old_peer_price - parsed.effective_price
                    discount_pct = (saving_tl / old_peer_price * 100.0)
                    logger.info(
                        f"[EMSAL FİYAT HATASI] {parsed.title}: Emsal {old_peer_price:,.2f} TL -> Yeni {parsed.effective_price:,.2f} TL "
                        f"(-{saving_tl:,.2f} TL | %{discount_pct:.1f})"
                    )
                    self.ui.log_price_drop(
                        title=f"[FİYAT HATASI / YENİ] {parsed.title}",
                        store=store_name,
                        old_price=old_peer_price,
                        new_price=parsed.effective_price,
                        saving=saving_tl,
                        pct=discount_pct,
                        url=parsed.url,
                    )
                    self.notifier.send_price_drop(
                        updated_row,
                        old_price=old_peer_price,
                        new_price=parsed.effective_price,
                        is_lowest=True,
                    )
                    stats["price_drops"] += 1
                else:
                    logger.info(f"[Yeni Ürün Taban Kaydı] {parsed.title} ({parsed.effective_price} TL)")
                    if self.notify_on_new_product:
                        self.notifier.send_new_product(updated_row)
        else:
            # 1. Restock alert (went from out-of-stock to in-stock)
            new_stock = bool(updated_row["is_in_stock"])
            if (old_stock is False) and new_stock:
                self.ui.log_restock(
                    title=parsed.title,
                    store=updated_row.get("store", "Bilinmiyor"),
                    price=parsed.effective_price,
                    url=parsed.url,
                )
                if notify_restock:
                    self.notifier.send_restock(updated_row)
                    stats["restocks"] += 1
                else:
                    logger.debug(f"[Stok Bildirimi Atlandı] {parsed.title} için notify_restock kapalı.")

            # 2. Price drop alert (price decreased)
            if is_price_drop and old_price is not None:
                new_price = float(updated_row["current_price"])
                saving_tl = old_price - new_price
                discount_pct = (saving_tl / old_price * 100.0) if old_price > 0 else 0.0

                # Check minimum threshold criteria (either minimum TL or minimum percent)
                if saving_tl >= self.min_discount_tl or discount_pct >= self.min_discount_percent:
                    is_lowest = (old_lowest is None) or (new_price <= old_lowest)
                    self.ui.log_price_drop(
                        title=parsed.title,
                        store=updated_row.get("store", "Bilinmiyor"),
                        old_price=old_price,
                        new_price=new_price,
                        saving=saving_tl,
                        pct=discount_pct,
                        url=parsed.url,
                    )
                    self.notifier.send_price_drop(
                        updated_row,
                        old_price=old_price,
                        new_price=new_price,
                        is_lowest=is_lowest,
                    )
                    stats["price_drops"] += 1
                else:
                    logger.debug(
                        f"[Eşik Altı] {parsed.title}: -{saving_tl:.2f} TL (%{discount_pct:.1f}) "
                        f"< Eşik ({self.min_discount_tl} TL / %{self.min_discount_percent})"
                    )

    @staticmethod
    def interleave_targets(targets: List[Any]) -> List[Any]:
        """
        Groups targets by domain and round-robin interleaves them.
        Prevents hitting the same store domain repeatedly in rapid bursts.
        """
        from collections import defaultdict, deque
        from urllib.parse import urlparse

        grouped = defaultdict(deque)
        for t in targets:
            url = t.get("url", "") if isinstance(t, dict) else str(t)
            domain = urlparse(url).netloc.lower() or "other"
            grouped[domain].append(t)

        interleaved = []
        while grouped:
            for domain in list(grouped.keys()):
                interleaved.append(grouped[domain].popleft())
                if not grouped[domain]:
                    del grouped[domain]
        return interleaved

    def run_cycle(self) -> Dict[str, int]:
        """
        Executes a single end-to-end scanning cycle:
        - Scrapes configured category pages (interleaved by retailer to prevent rate-limiting).
        - Scrapes configured direct product pages (interleaved).
        - Upserts products and emits Telegram notifications.
        - Returns execution statistics dictionary.
        """
        stats: Dict[str, int] = {
            "scanned_categories": 0,
            "scanned_products": 0,
            "price_drops": 0,
            "new_products": 0,
            "restocks": 0,
            "errors": 0,
        }

        was_baseline = self.is_baseline_run
        self._cycle_seen_prices.clear()

        # 1. Category Listing Pages (Interleaved across Vatan, MediaMarkt, Teknosa, Amazon)
        interleaved_categories = self.interleave_targets(self.categories)
        interleaved_products = self.interleave_targets(self.products)
        total_targets = len(interleaved_categories) + len(interleaved_products)
        current_target_idx = 0

        for cat_item in interleaved_categories:
            url = cat_item.get("url") if isinstance(cat_item, dict) else str(cat_item)
            category_name = cat_item.get("category", "") if isinstance(cat_item, dict) else ""
            if not url:
                continue

            current_target_idx += 1
            store_label = (
                "MediaMarkt" if "mediamarkt" in url.lower()
                else ("Amazon" if "amazon" in url.lower()
                else ("Teknosa" if "teknosa" in url.lower()
                else "Vatan"))
            )

            self.ui.update_progress(
                store=store_label,
                target_name=category_name or "Genel Kategori",
                current=current_target_idx,
                total=total_targets,
                product_count=self._get_product_count(),
            )

            try:
                active_scraper = self.get_scraper_for_url(url)
                html = active_scraper.fetch_html(url)
                products = active_scraper.parse_category_page(html)
                stats["scanned_categories"] += 1
                for prod in products:
                    self._process_product(
                        prod,
                        category=category_name,
                        stats=stats,
                        notify_restock=self.notify_on_restock_categories,
                    )
            except Exception as e:
                if "bakım" in str(e).lower() or "403" in str(e).lower():
                    self.ui.log_warning(f"[{store_label}] Site bakımda olduğu için atlandı: {category_name or url}")
                else:
                    self.ui.log_error(f"[{store_label}] Kategori taranırken hata oluştu ({url}): {e}")
                stats["errors"] += 1
            finally:
                self._apply_jitter()

        # 2. Direct Product Detail Pages (Interleaved across stores)
        for prod_item in interleaved_products:
            url = prod_item.get("url") if isinstance(prod_item, dict) else str(prod_item)
            category_name = prod_item.get("category", "") if isinstance(prod_item, dict) else ""
            notify_restock = bool(prod_item.get("notify_restock", False)) if isinstance(prod_item, dict) else False
            if not url:
                continue

            current_target_idx += 1
            store_label = (
                "MediaMarkt" if "mediamarkt" in url.lower()
                else ("Amazon" if "amazon" in url.lower()
                else ("Teknosa" if "teknosa" in url.lower()
                else "Vatan"))
            )

            self.ui.update_progress(
                store=store_label,
                target_name=f"Özel: {category_name or 'Ürün'}",
                current=current_target_idx,
                total=total_targets,
                product_count=self._get_product_count(),
            )

            try:
                active_scraper = self.get_scraper_for_url(url)
                html = active_scraper.fetch_html(url)
                prod = active_scraper.parse_product_page(html, url=url)
                if prod:
                    self._process_product(
                        prod,
                        category=category_name,
                        stats=stats,
                        notify_restock=notify_restock,
                    )
            except Exception as e:
                if "bakım" in str(e).lower() or "403" in str(e).lower():
                    self.ui.log_warning(f"[{store_label}] Ürün sayfası bakımda olduğu için atlandı: {category_name or url}")
                else:
                    self.ui.log_error(f"[{store_label}] Ürün sayfası taranırken hata oluştu ({url}): {e}")
                stats["errors"] += 1
            finally:
                self._apply_jitter()

        self.ui.clear_progress()

        # If this was a baseline seeding run, finalize and switch off baseline flag
        if was_baseline:
            logger.info(
                f"{stats['new_products']} ürün taban fiyat olarak kaydedildi. "
                "Sonraki döngülerde yeni ürün ve indirim bildirimleri aktif olacak."
            )
            self.is_baseline_run = False

        # Write status file for non-CMD / background inspection
        try:
            with open("durum.txt", "w", encoding="utf-8") as f:
                f.write(
                    f"Son Tarama: {time.strftime('%Y-%m-%d %H:%M:%S')}\n"
                    f"Durum: AKTİF (Çalışıyor)\n"
                    f"Kayıtlı Ürün: {self._get_product_count()}\n"
                    f"Son İndirim Sayısı: {stats['price_drops']}\n"
                    f"Son Hata Sayısı: {stats['errors']}\n"
                )
        except Exception:
            pass

        return stats

    def run_forever(self, max_cycles: Optional[int] = None) -> None:
        """
        Runs continuous polling loop with interval_seconds sleep between cycles.
        Gracefully handles exceptions and KeyboardInterrupt.
        """
        self.ui.log_banner(
            f"Fiyat Alarm Botu döngüsü başlatıldı. Tarama aralığı: {self.interval_seconds} saniye."
        )

        if self.notifier.is_configured():
            try:
                self.notifier.send_startup_alert(
                    product_count=self._get_product_count(),
                    interval_seconds=self.interval_seconds,
                )
            except Exception as e:
                logger.debug(f"Startup bildirimi gönderilemedi: {e}")

        cycle_count = 0

        try:
            while max_cycles is None or cycle_count < max_cycles:
                cycle_count += 1
                start_time = time.time()
                self.ui.log_banner(
                    f"Tarama Döngüsü #{cycle_count} Başlatıldı "
                    f"({len(self.categories)} Kategori / {len(self.products)} Özel Ürün)"
                )

                try:
                    stats = self.run_cycle()
                    elapsed = time.time() - start_time
                    self.ui.log_cycle_summary(
                        cycle_num=cycle_count,
                        elapsed=elapsed,
                        products=stats['scanned_products'],
                        drops=stats['price_drops'],
                        errors=stats['errors'],
                    )
                except Exception as e:
                    logger.error(f"Döngü #{cycle_count} sırasında hata oluştu: {e}", exc_info=True)

                if max_cycles is not None and cycle_count >= max_cycles:
                    break

                self.ui.countdown(self.interval_seconds)

        except KeyboardInterrupt:
            self.ui.clear_progress()
            logger.info("Kullanıcı tarafından durduruldu (Ctrl+C). Fiyat Alarm Botu kapatılıyor.")


class TerminalProgressHandler(logging.StreamHandler):
    """
    Stream handler that automatically wipes in-place carriage-return progress text
    before emitting log records, preventing progress bar and log text from colliding.
    """
    def emit(self, record: logging.LogRecord) -> None:
        try:
            if hasattr(self.stream, "isatty") and self.stream.isatty():
                self.stream.write("\r" + " " * 95 + "\r")
                self.stream.flush()
        except Exception:
            pass
        super().emit(record)


def setup_colored_logging(level: int = logging.INFO) -> None:
    """Configures high-visibility colored console logging with UTF-8 support."""
    # Ensure UTF-8 console output for Windows cmd
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    if hasattr(sys.stderr, "reconfigure"):
        try:
            sys.stderr.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

    try:
        import colorama
        colorama.init(autoreset=True)
    except Exception:
        if os.name == "nt":
            os.system("")

    handler = TerminalProgressHandler(sys.stdout)
    handler.setFormatter(ColoredConsoleFormatter())

    root_logger = logging.getLogger()
    root_logger.setLevel(level)
    root_logger.handlers.clear()
    root_logger.addHandler(handler)

    try:
        file_handler = logging.FileHandler("bot.log", encoding="utf-8")
        file_handler.setFormatter(
            logging.Formatter("%(asctime)s [%(levelname)s] %(message)s", datefmt="%Y-%m-%d %H:%M:%S")
        )
        root_logger.addHandler(file_handler)
    except Exception:
        pass


def parse_args(args: Optional[List[str]] = None) -> argparse.Namespace:
    """Parses command-line arguments for the bot engine."""
    parser = argparse.ArgumentParser(
        description="Fiyat Alarm Botu - Vatan Bilgisayar Fiyat & Stok Takip Motoru"
    )
    parser.add_argument(
        "--single-run",
        action="store_true",
        help="Tek bir tarama döngüsü çalıştırır ve çıkar (cron job veya test için).",
    )
    parser.add_argument(
        "--config",
        type=str,
        default="fiyat_alarm_botu/config.yaml",
        help="Yapılandırma dosyası yolu (varsayılan: fiyat_alarm_botu/config.yaml).",
    )
    parser.add_argument(
        "--db",
        type=str,
        default=None,
        help="SQLite veritabanı dosyası yolu (varsayılan: fiyat_alarm_botu/price_tracker.db).",
    )
    return parser.parse_args(args)


def main() -> None:
    """CLI entrypoint for running the Fiyat Alarm Botu."""
    setup_colored_logging(level=logging.INFO)

    args = parse_args(sys.argv[1:])
    engine = PriceTrackerEngine(config_path=args.config, db_path=args.db)

    if not engine.notifier.is_configured():
        logger.warning(
            "UYARI: Telegram bot yapılandırılmamış (bot_token veya chat_id boş). "
            "Bildirimler gönderilmeyecektir. Yapılandırma için 'python -m fiyat_alarm_botu.setup_telegram' çalıştırın."
        )

    if args.single_run:
        logger.info("Tek seferlik tarama modu (--single-run) devrede.")
        stats = engine.run_cycle()
        logger.info(f"Tek seferlik tarama başarıyla tamamlandı: {stats}")
    else:
        engine.run_forever()


if __name__ == "__main__":
    main()
