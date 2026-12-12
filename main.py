import collections
"""
Main Engine and Scheduler for Fiyat Alarm Botu.
Coordinates scraping cycles, baseline seeding, price drop detection,
restock alerts, Telegram notifications, and continuous polling loops.
"""

import argparse
import asyncio
from contextlib import contextmanager
from datetime import datetime
import inspect
import threading
import logging
from logging.handlers import RotatingFileHandler
import json
import os
from pathlib import Path
import random
import re
import subprocess
import sys
import time
from typing import Any, Callable, Dict, List, Optional, Union
from urllib.parse import urlparse
import warnings

# Ensure repository root is in sys.path so scripts can be run from any directory
_REPO_ROOT = str(Path(__file__).resolve().parent.parent)
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

import yaml

if __package__:
    from .database import Database
    from .notifier import TelegramNotifier
    from .telegram_bot import TelegramBotService
    from .discord_notifier import DiscordNotifier
    from .hardware_parser import extract_hardware_spec, detect_hardware_drift
    from .scrapers.base import ParsedProduct, is_accessory_for_category, is_valid_category_product, is_pure_cpu, DomainCircuitBreaker, ProductDetailCache, ProductCacheEntry, ConcurrencyTracker, UnifiedConcurrencyLimiter, ConcurrencyPermit, is_generic_category_title
    from .scrapers.vatan import VatanScraper
    from .scrapers.teknosa import TeknosaScraper
    from .scrapers.mediamarkt import MediaMarktScraper
    from .scrapers.amazon import AmazonScraper
    from .scrapers.incehesap import IncehesapScraper
    from .scrapers.itopya import ItopyaScraper
    from .scrapers.gaming_gen import GamingGenScraper
    from .scrapers.tebilon import TebilonScraper
    from .scrapers.sinerji import SinerjiScraper
    from .scrapers.hepsiburada import HepsiburadaScraper
    from .scrapers.trendyol import TrendyolScraper
    from .scrapers.n11 import N11Scraper
    from .scrapers.idefix import IdefixScraper
else:
    from database import Database
    from notifier import TelegramNotifier
    from telegram_bot import TelegramBotService
    from discord_notifier import DiscordNotifier
    from hardware_parser import extract_hardware_spec, detect_hardware_drift
    from scrapers.base import ParsedProduct, is_accessory_for_category, is_valid_category_product, is_pure_cpu, DomainCircuitBreaker, ProductDetailCache, ProductCacheEntry, ConcurrencyTracker, UnifiedConcurrencyLimiter, ConcurrencyPermit, is_generic_category_title
    from scrapers.vatan import VatanScraper
    from scrapers.teknosa import TeknosaScraper
    from scrapers.mediamarkt import MediaMarktScraper
    from scrapers.amazon import AmazonScraper
    from scrapers.incehesap import IncehesapScraper
    from scrapers.itopya import ItopyaScraper
    from scrapers.gaming_gen import GamingGenScraper
    from scrapers.tebilon import TebilonScraper
    from scrapers.sinerji import SinerjiScraper
    from scrapers.hepsiburada import HepsiburadaScraper
    from scrapers.trendyol import TrendyolScraper
    from scrapers.n11 import N11Scraper
    from scrapers.idefix import IdefixScraper

logger = logging.getLogger("fiyat_alarm_botu.main")


def _resolve_file_path(candidate: Optional[str], default_filename: str) -> str:
    """
    Robust path resolver.
    If candidate is explicitly specified (not None and not a default placeholder), respects candidate.
    Otherwise searches cwd, script directory, subfolder, and parent.
    """
    if candidate:
        if os.path.exists(candidate):
            return str(Path(candidate).resolve())
        # If candidate is a custom path (e.g. from tests or CLI), respect it
        if candidate not in (f"fiyat_alarm_botu/{default_filename}", default_filename):
            return candidate

    # Try default_filename in current working directory
    if os.path.exists(default_filename):
        return str(Path(default_filename).resolve())

    # Try in script directory
    script_dir = Path(__file__).resolve().parent
    script_path = script_dir / default_filename
    if script_path.exists():
        return str(script_path.resolve())

    # Try in subfolder 'fiyat_alarm_botu'
    sub_path = script_dir / "fiyat_alarm_botu" / default_filename
    if sub_path.exists():
        return str(sub_path.resolve())

    # Try in parent directory
    parent_path = script_dir.parent / default_filename
    if parent_path.exists():
        return str(parent_path.resolve())

    return candidate or default_filename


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
        "[İncehesap]": BLUE,
        "[İtopya]": GREEN,
        "[Hepsiburada]": YELLOW,
        "[Gaming.gen.tr]": MAGENTA,
        "[Tebilon]": CYAN,
        "[Sinerji]": BLUE,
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
        if ("Döngü #" in raw_msg or "Dongu #" in raw_msg or "DÖNGÜ #" in raw_msg) and ("tamamlandı" in raw_msg or "tamamlandi" in raw_msg or "TAMAMLANDI" in raw_msg):
            return f"{self.BOLD}{self.GREEN}{raw_msg}{self.RESET}"
        if "Tarama Süresi" in raw_msg or "Tarama Suresi" in raw_msg:
            return f"{self.BOLD}{self.CYAN}{raw_msg}{self.RESET}"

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
        "İncehesap": BLUE,
        "İtopya": GREEN,
        "Hepsiburada": YELLOW,
        "Gaming.gen.tr": MAGENTA,
        "Tebilon": CYAN,
        "Sinerji": BLUE,
    }

    def __init__(self, is_interactive: Optional[bool] = None) -> None:
        self.is_interactive = sys.stdout.isatty() if is_interactive is None else is_interactive
        self._last_line_len = 0
        self.last_duration: float = 0.0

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
        total_db_products: Optional[int] = None,
    ) -> None:
        self.last_duration = elapsed
        self.clear_progress()
        border = "=" * 72
        logger.info(border)
        logger.info(f"✔ DÖNGÜ #{cycle_num} TAMAMLANDI")
        logger.info(f"⏱️  Tarama Süresi : {elapsed:.1f} saniye")
        if total_db_products is not None and total_db_products > 0:
            logger.info(f"📦  Taranan Ürün  : {products} adet (Kayıtlı DB: {total_db_products} adet)")
        else:
            logger.info(f"📦  Taranan Ürün  : {products} adet")
        logger.info(f"💥  Fiyat Düşüşü  : {drops} adet")
        logger.info(f"⚠️  Hata Sayısı   : {errors} adet")
        logger.info(border)

    def countdown_tick(self, remaining: int) -> None:
        """Renders an in-place single tick of the countdown timer."""
        if not self.is_interactive:
            return
        last_dur_str = f"[Son Tarama: {self.last_duration:.1f} sn] " if self.last_duration > 0 else ""
        line = f"{self.GRAY}{last_dur_str}[Bekleniyor] Sonraki taramaya {remaining} saniye... (Durdurmak için Ctrl+C){self.RESET}"
        padding = " " * max(0, self._last_line_len - len(line))
        sys.stdout.write(f"\r{line}{padding}")
        sys.stdout.flush()
        self._last_line_len = len(line)

    def print_inline(self, text: str) -> None:
        """Prints text in-place on the current terminal line."""
        if not self.is_interactive:
            return
        padding = " " * max(0, self._last_line_len - len(text))
        sys.stdout.write(f"\r{text}{padding}")
        sys.stdout.flush()
        self._last_line_len = len(text)

    def countdown(
        self,
        seconds: int,
        check_reload_fn: Optional[Callable[[], Optional[str]]] = None,
    ) -> None:
        if not self.is_interactive:
            if check_reload_fn:
                changed = check_reload_fn()
                if changed:
                    sys.exit(42)
            time.sleep(seconds)
            return

        for remaining in range(seconds, 0, -1):
            if check_reload_fn:
                changed = check_reload_fn()
                if changed:
                    self.clear_progress()
                    self.log_banner(
                        f"🔄 [HOT-RELOAD] '{changed}' güncellendi! Bot otomatik yeniden başlatılıyor..."
                    )
                    sys.exit(42)
            self.countdown_tick(remaining)
            time.sleep(1)
        self.clear_progress()


class PriceTrackerEngine:
    """Core tracking engine that runs periodic scraping cycles and triggers Telegram notifications."""

    def __init__(
        self,
        config_path: str = "config.yaml",
        db_path: Optional[str] = None,
        db: Optional[Database] = None,
        scraper: Optional[Any] = None,
        notifier: Optional[TelegramNotifier] = None,
        ui: Optional[ConsoleDashboard] = None,
        dashboard_enabled: Optional[bool] = None,
    ) -> None:
        self.config_path = _resolve_file_path(config_path, "config.yaml")
        self._state_lock = threading.RLock()
        self._runtime_target_alerts: List[Dict[str, Any]] = []
        self._bg_tasks: set = set()
        self._load_config(self.config_path)
        if dashboard_enabled is not None:
            self.dashboard_enabled = dashboard_enabled
        elif "pytest" in sys.modules or os.environ.get("PYTEST_CURRENT_TEST"):
            self.dashboard_enabled = False
        self.ui = ui if ui is not None else ConsoleDashboard()
        self.last_cycle_duration: float = 0.0
        self.current_cycle: int = 0
        self.gaming_mode_until: float = 0.0
        self.global_concurrency_limit: int = 50
        self.concurrency_tracker = ConcurrencyTracker()
        self._global_limiter = UnifiedConcurrencyLimiter("global", capacity=self.global_concurrency_limit)
        self._domain_limiters: Dict[str, UnifiedConcurrencyLimiter] = {}
        self._domain_semaphores_loop = None
        self._in_flight_urls = set()
        self._in_flight_lock = threading.Lock()
        self._vip_lock = threading.Lock()
        self._vip_fastlane_task: Optional[asyncio.Task] = None
        self._vip_metrics: Dict[str, Any] = {
            "is_running": False,
            "target_interval_sec": 20.0,
            "last_interval_sec": 0.0,
            "last_cycle_start_at": None,
            "last_cycle_end_at": None,
            "last_duration_sec": 0.0,
            "last_success_at": None,
            "total_cycles": 0,
            "scanned_products": 0,
            "successful_checks": 0,
            "failed_checks": 0,
            "circuit_breaker_skipped": 0,
            "url_lock_skipped": 0,
            "last_drops_found": 0,
        }
        from concurrent.futures import ThreadPoolExecutor
        self.executor = ThreadPoolExecutor(max_workers=128, thread_name_prefix="ScraperWorker")

        # Circuit Breaker initialization
        self.circuit_breaker = DomainCircuitBreaker()
        self.detail_cache = ProductDetailCache(default_ttl_seconds=90.0, max_size=5000)
        from scrapers.base import AdaptiveScanScheduler
        self.adaptive_scheduler = AdaptiveScanScheduler(base_interval=self.interval_seconds)

        # Database initialization
        if db is not None:
            self.db = db
            self.db.init_db()
        else:
            final_db_path = _resolve_file_path(db_path, "price_tracker.db")
            self.db = Database(final_db_path)
            self.db.init_db()

        # Connect Circuit Breaker cooldown persistence to SQLite database & restore active cooldowns
        if self.db and hasattr(self.db, "save_store_cooldown") and hasattr(self.db, "clear_store_cooldown"):
            self.circuit_breaker.set_persistence_handlers(
                on_save=self.db.save_store_cooldown,
                on_clear=self.db.clear_store_cooldown,
            )
            self.restore_active_cooldowns_from_db()

        # Load persistent alerted targets
        if self.db and hasattr(self.db, "get_alerted_targets"):
            try:
                self._alerted_targets = self.db.get_alerted_targets()
            except Exception as e:
                logger.debug(f"Hedef bildirim ge?mi?i y?klenirken hata: {e}")

        # Scraper initialization
        self.custom_scraper = scraper
        self.scraper = scraper or VatanScraper()
        self.vatan_scraper = self.scraper
        self.teknosa_scraper = TeknosaScraper()
        self.mediamarkt_scraper = MediaMarktScraper()
        self.amazon_scraper = AmazonScraper()
        self.incehesap_scraper = IncehesapScraper()
        self.itopya_scraper = ItopyaScraper()
        self.gaming_gen_scraper = GamingGenScraper()
        self.tebilon_scraper = TebilonScraper()
        self.sinerji_scraper = SinerjiScraper()
        self.hepsiburada_scraper = HepsiburadaScraper()
        self.trendyol_scraper = TrendyolScraper()
        self.n11_scraper = N11Scraper()
        self.idefix_scraper = IdefixScraper()

        # Notifier initialization
        if notifier is not None:
            self.notifier = notifier
        else:
            self.notifier = TelegramNotifier(
                bot_token=self.telegram_bot_token,
                chat_id=self.telegram_chat_id,
            )

        # Discord Webhook Notifier
        self.discord_notifier = DiscordNotifier(
            webhook_url=getattr(self, "discord_webhook_url", ""),
            enabled=getattr(self, "discord_enabled", False),
        )

        # Web Dashboard Background Service
        self.dashboard_thread = None
        self.dashboard_server = None
        if getattr(self, "dashboard_enabled", False):
            try:
                if __package__:
                    from .web_dashboard import start_dashboard_background
                else:
                    from web_dashboard import start_dashboard_background
                self.dashboard_thread = start_dashboard_background(
                    db=self.db,
                    engine=self,
                    host=self.dashboard_host,
                    port=self.dashboard_port,
                )
            except Exception as e:
                logger.debug(f"Web paneli başlatılamadı: {e}")

        # Telegram interactive service (Phase 2 Two-Way Bot)
        self.telegram_bot = TelegramBotService(
            notifier=self.notifier,
            db=self.db,
            engine=self,
        )

        # Merge dynamically added targets from database and runtime alarms
        self._merge_dynamic_targets()

        # Determine baseline status: if DB has 0 products, first run is a baseline seeding run
        total_products = self._get_product_count()
        self.is_baseline_run = total_products == 0

        if self.is_baseline_run:
            logger.info(
                "Veritabanı boş: İlk tarama taban fiyat (baseline seeding) olarak işaretlendi. "
                "Telegram yeni ürün bildirimleri spam önleme amacıyla sessize alındı."
            )
        else:
            logger.info(
                f"Veritabanında kayıtlı {total_products} ürün bulundu. Normal izleme modu aktif."
            )

        # Initialize file watcher for hot-reloading
        self._init_file_watcher()

    def _init_file_watcher(self) -> None:
        """Initializes file modification timestamps for hot-reloading."""
        self._watched_files: Dict[str, float] = {}
        try:
            base_dir = Path(__file__).resolve().parent
            candidates = [
                base_dir / "config.yaml",
                base_dir / "requirements.txt",
            ]
            candidates.extend(base_dir.glob("*.py"))
            scrapers_dir = base_dir / "scrapers"
            if scrapers_dir.exists():
                candidates.extend(scrapers_dir.glob("*.py"))

            if hasattr(self, "config_path") and self.config_path:
                candidates.append(Path(self.config_path).resolve())

            for p in candidates:
                if p.is_file() and not p.name.startswith(("_test_", "tmp", ".")):
                    try:
                        self._watched_files[str(p.resolve())] = p.stat().st_mtime
                    except Exception:
                        pass
        except Exception as e:
            logger.debug(f"File watcher initialization error: {e}")

    def stop_dashboard(self) -> None:
        """Gracefully shuts down the background web dashboard server if active."""
        if hasattr(self, "dashboard_server") and self.dashboard_server:
            self.dashboard_server.should_exit = True
        if hasattr(self, "dashboard_thread") and self.dashboard_thread and self.dashboard_thread.is_alive():
            self.dashboard_thread.join(timeout=1.5)

    def close_limiters(self) -> None:
        """
        Gracefully and idempotently shuts down global and domain concurrency limiters.
        Wakes up waiting sync threads with RuntimeError and cancels pending async waiters.
        Does not disrupt active permits being released in in-flight tasks.
        """
        if not hasattr(self, "_limiter_shutdown_lock"):
            self._limiter_shutdown_lock = threading.Lock()

        with self._limiter_shutdown_lock:
            self._limiters_closed = True

            limiters_to_close = set()
            if hasattr(self, "_global_limiter") and self._global_limiter is not None:
                limiters_to_close.add(self._global_limiter)
            if hasattr(self, "_domain_limiters") and isinstance(self._domain_limiters, dict):
                for lim in list(self._domain_limiters.values()):
                    if lim is not None and hasattr(lim, "close"):
                        limiters_to_close.add(lim)

            for lim in limiters_to_close:
                try:
                    lim.close()
                except Exception as e:
                    logger.debug(f"Error closing limiter [{getattr(lim, 'name', '?')}]: {e}")

    def close(self) -> None:
        """
        Gracefully and idempotently shuts down all engine resources,
        including VIP Fastlane, dashboard, concurrency limiters, and thread pool.
        """
        try:
            self.stop_vip_fastlane()
        except Exception as e:
            logger.debug(f"Error stopping VIP Fastlane during engine close: {e}")

        try:
            self.stop_dashboard()
        except Exception as e:
            logger.debug(f"Error stopping dashboard during engine close: {e}")

        try:
            self.close_limiters()
        except Exception as e:
            logger.debug(f"Error closing limiters during engine close: {e}")

        if hasattr(self, "executor") and self.executor:
            try:
                self.executor.shutdown(wait=False, cancel_futures=True)
            except TypeError:
                self.executor.shutdown(wait=False)
            except Exception as e:
                logger.debug(f"Error shutting down executor during engine close: {e}")

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        self.close()

    def check_for_code_changes(self) -> Optional[str]:
        """
        Checks if any watched source file or config has been modified.
        Returns the filename if modified, otherwise None.
        """
        if not hasattr(self, "_watched_files") or not self._watched_files:
            return None

        for path_str, last_mtime in list(self._watched_files.items()):
            p = Path(path_str)
            if not p.exists():
                continue
            try:
                curr_mtime = p.stat().st_mtime
                if curr_mtime - last_mtime > 0.1:
                    return p.name
            except Exception:
                pass
        return None

    def _get_product_count(self) -> int:
        """Returns total count of products in the database using high-speed SQL count."""
        try:
            if hasattr(self.db, "get_product_count"):
                return self.db.get_product_count()
            return len(self.db.get_all_products())
        except Exception:
            return 0

    def _get_configured_and_active_stores(self) -> List[str]:
        """
        Discovers all active and configured stores dynamically from:
        1. Configured category URLs (config.yaml)
        2. Configured direct product URLs (config.yaml)
        3. Custom targets added via Telegram /ekle (Database)
        4. Products currently stored in Database
        """
        stores = set()
        for cat in getattr(self, "categories", []):
            url = cat.get("url") if isinstance(cat, dict) else str(cat)
            if url:
                stores.add(self.get_store_label(url))

        for prod in getattr(self, "products", []):
            url = prod.get("url") if isinstance(prod, dict) else str(prod)
            if url:
                stores.add(self.get_store_label(url))

        try:
            custom_targets = self.db.get_custom_targets()
            for ct in custom_targets:
                if ct.get("url"):
                    stores.add(self.get_store_label(ct["url"]))
        except Exception:
            pass

        try:
            if hasattr(self.db, "get_all_stores"):
                for s in self.db.get_all_stores():
                    stores.add(s)
            else:
                for p in self.db.get_all_products():
                    s = p.get("store")
                    if s:
                        stores.add(s)
        except Exception:
            pass

        clean_stores = set()
        for s in stores:
            if not s:
                continue
            if s == "Vatan Bilgisayar":
                clean_stores.add("Vatan")
            else:
                clean_stores.add(s)

        if not clean_stores:
            clean_stores = {"Vatan", "MediaMarkt", "Amazon", "Teknosa", "İncehesap", "İtopya", "Hepsiburada"}

        return sorted(list(clean_stores))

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
        if "incehesap.com" in url_lower:
            return self.incehesap_scraper
        if "itopya.com" in url_lower:
            return self.itopya_scraper
        if "gaming.gen.tr" in url_lower:
            return self.gaming_gen_scraper
        if "tebilon.com" in url_lower:
            return self.tebilon_scraper
        if "sinerji.gen.tr" in url_lower:
            return self.sinerji_scraper
        if "hepsiburada.com" in url_lower:
            return self.hepsiburada_scraper
        if "trendyol.com" in url_lower:
            return self.trendyol_scraper
        if "n11.com" in url_lower:
            return self.n11_scraper
        if "idefix.com" in url_lower:
            return self.idefix_scraper
        if "laptop.com.tr" in url_lower:
            return self.gaming_gen_scraper
        return self.vatan_scraper

    def _load_dotenv_near(self, base_ref: Path) -> None:
        """Loads key=value pairs from .env into os.environ without overwriting existing env vars."""
        if os.environ.get("PYTEST_CURRENT_TEST"):
            return
        candidates = []
        base_dir = base_ref if base_ref.is_dir() else base_ref.parent
        candidates.append(base_dir / ".env")
        proj_dir = Path(__file__).resolve().parent
        if proj_dir / ".env" not in candidates:
            candidates.append(proj_dir / ".env")
        for env_path in candidates:
            if not env_path.is_file():
                continue
            try:
                for raw_line in env_path.read_text(encoding="utf-8").splitlines():
                    line = raw_line.strip()
                    if not line or line.startswith("#") or "=" not in line:
                        continue
                    key, val = line.split("=", 1)
                    key = key.strip()
                    val = val.strip().strip('"').strip("'")
                    if key and key not in os.environ:
                        os.environ[key] = val
                break
            except Exception as e:
                logger.debug(f".env dosyası okunamadı ({env_path}): {e}")

    def _load_config(self, config_path: str) -> None:
        """Loads configuration from YAML file or falls back to safe defaults."""
        config_data: Dict[str, Any] = {}
        resolved_path = _resolve_file_path(config_path, "config.yaml")
        target_path = Path(resolved_path)

        if not target_path.exists():
            # If config.yaml is not found, check if config.example.yaml exists only for default paths
            if config_path in ("fiyat_alarm_botu/config.yaml", "config.yaml"):
                example_path = _resolve_file_path(None, "config.example.yaml")
                if os.path.exists(example_path):
                    target_path = Path(example_path)
                    logger.warning(
                        f"Yapılandırma dosyası ({config_path}) bulunamadı. "
                        f"Örnek şablon yüklendi: {example_path}"
                    )

        if target_path.exists():
            try:
                with open(target_path, "r", encoding="utf-8") as f:
                    loaded = yaml.safe_load(f)
                    if isinstance(loaded, dict):
                        config_data = loaded
                self.config_path = str(target_path)
            except Exception as e:
                logger.error(f"Yapılandırma dosyası okunurken hata oluştu ({target_path}): {e}")
        else:
            logger.warning(f"Yapılandırma dosyası bulunamadı ({config_path}). Varsayılan ayarlar kullanılacak.")

        # Telegram settings (.env / environment variables take precedence over YAML)
        self._load_dotenv_near(target_path if target_path.exists() else Path(__file__).resolve())
        tg_cfg = config_data.get("telegram") or {}
        yaml_token = str(tg_cfg.get("bot_token") or "").strip()
        if "YOUR_" in yaml_token.upper() or "BURAYA" in yaml_token.upper():
            yaml_token = ""
        yaml_chat = str(tg_cfg.get("chat_id") or "").strip()
        if "YOUR_" in yaml_chat.upper() or "BURAYA" in yaml_chat.upper():
            yaml_chat = ""
        self.telegram_bot_token = (os.environ.get("TELEGRAM_BOT_TOKEN") or yaml_token).strip()
        self.telegram_chat_id = (os.environ.get("TELEGRAM_CHAT_ID") or yaml_chat).strip()

        # Discord settings
        discord_cfg = config_data.get("discord") or {}
        self.discord_webhook_url = (os.environ.get("DISCORD_WEBHOOK_URL") or str(discord_cfg.get("webhook_url") or "")).strip()
        env_disc = os.environ.get("DISCORD_ENABLED", "").strip().lower()
        self.discord_enabled = (env_disc in ("1", "true", "yes")) if env_disc else bool(discord_cfg.get("enabled", False))

        # Web dashboard settings
        dash_cfg = config_data.get("web_dashboard") or {}
        self.dashboard_enabled = bool(dash_cfg.get("enabled", False))
        self.dashboard_host = (os.environ.get("WEB_DASHBOARD_HOST") or str(dash_cfg.get("host") or "127.0.0.1")).strip()
        env_port = os.environ.get("WEB_DASHBOARD_PORT", "").strip()
        self.dashboard_port = int(env_port) if env_port.isdigit() else int(dash_cfg.get("port") or 8080)

        # General engine settings
        settings = config_data.get("settings") or {}
        self.interval_seconds = int(settings.get("interval_seconds", 300))
        self.interval_jitter_range = int(settings.get("interval_jitter_range", 0))
        self.min_discount_tl = float(settings.get("min_discount_tl", 100.0))
        self.min_discount_percent = float(settings.get("min_discount_percent", 1.0))
        self.request_timeout = int(settings.get("request_timeout_seconds", 15))
        self.jitter_min = float(settings.get("jitter_min_seconds", 1.2))
        self.jitter_max = float(settings.get("jitter_max_seconds", 2.2))
        self.notify_on_new_product = bool(settings.get("notify_on_new_product", False))
        self.notify_on_catalog_update = bool(settings.get("notify_on_catalog_update", False))
        self.notify_on_restock_categories = bool(settings.get("notify_on_restock_categories", False))
        self.discovery_cycle_interval = int(settings.get("discovery_cycle_interval", 4))

        # Target Alerts (Sniping / Avcı Kuralları) — mutate in-place so TelegramBotService reference stays live
        loaded_alerts = list(config_data.get("target_alerts") or [])
        if not hasattr(self, "target_alerts") or not isinstance(self.target_alerts, list):
            self.target_alerts = loaded_alerts
        else:
            self.target_alerts[:] = loaded_alerts
        if not hasattr(self, "_alerted_targets"):
            self._alerted_targets = set()
        self._cycle_seen_prices: Dict[str, float] = {}
        if not hasattr(self, "_stale_card_cache"):
            self._stale_card_cache: Dict[str, float] = {}

        # VIP Priority Keywords (Ryzen 7800X3D, 9800X3D, etc. - instant alert on any price drop)
        raw_priority = config_data.get("priority_keywords")
        if raw_priority and isinstance(raw_priority, list):
            self.priority_keywords = [str(k).strip().lower() for k in raw_priority if str(k).strip()]
        else:
            self.priority_keywords = []

        # Tracked targets
        self.categories = list(config_data.get("categories") or [])
        self.products = list(config_data.get("products") or [])
        if hasattr(self, "db") and self.db:
            self._merge_dynamic_targets()

        # Category-level custom discount thresholds (store-scoped to avoid cross-store category collisions like Amazon TV 70% vs Vatan TV)
        self.category_min_discounts: Dict[str, float] = {}
        self.category_min_discounts_by_store: Dict[tuple, float] = {}
        cats_with_override: Dict[str, float] = {}
        cats_without_override: set = set()
        for cat_item in self.categories:
            if not isinstance(cat_item, dict):
                continue
            c_name = str(cat_item.get("category", "")).strip().lower()
            c_url = str(cat_item.get("url", "")).strip()
            if not c_name:
                continue
            if "min_discount_percent" in cat_item:
                pct_val = float(cat_item["min_discount_percent"])
                if c_url:
                    store_l = self.get_store_label(c_url).lower()
                    self.category_min_discounts_by_store[(store_l, c_name)] = pct_val
                cats_with_override[c_name] = pct_val
            else:
                cats_without_override.add(c_name)

        for c_name, pct_val in cats_with_override.items():
            if c_name not in cats_without_override:
                self.category_min_discounts[c_name] = pct_val

    def _merge_dynamic_targets(self) -> None:
        """Merges persistent DB custom_targets and runtime /alarm rules back into engine lists after config reload."""
        lock = getattr(self, "_state_lock", None)
        ctx = lock if lock is not None else contextmanager(lambda: (yield))()
        with ctx:
            try:
                if hasattr(self, "db") and self.db:
                    custom_targets = self.db.get_custom_targets()
                    existing_urls = {p.get("url") if isinstance(p, dict) else str(p) for p in self.products}
                    for ct in custom_targets:
                        u = ct.get("url")
                        if u and u not in existing_urls:
                            self.products.append({
                                "url": u,
                                "category": ct.get("category") or "Özel Takip",
                                "notify_restock": True,
                            })
                            existing_urls.add(u)
                        if u and ct.get("target_price"):
                            rule = {
                                "keyword": u.split("/")[-1].replace(".html", "").replace("-", " "),
                                "max_price": float(ct["target_price"]),
                                "label": "Kullanıcı Hedefi",
                            }
                            if rule not in self.target_alerts:
                                self.target_alerts.append(rule)
            except Exception as e:
                logger.debug(f"Özel takip hedefleri yüklenirken hata: {e}")

            for rt_rule in getattr(self, "_runtime_target_alerts", []):
                if rt_rule not in self.target_alerts:
                    self.target_alerts.append(rt_rule)

    def is_priority_product(self, title: str, url: str, category: str = "") -> bool:
        """
        Determines whether a product is a VIP priority target.
        Matches configured priority keywords (e.g. 7800x3d, 9800x3d)
        or products explicitly configured with priority: true or vip: true.
        """
        text = f"{title} {url} {category}".lower()
        for kw in self.priority_keywords:
            if kw and kw in text:
                # If keyword is CPU (7800x3d, 9800x3d), enforce pure CPU guard so prebuilts/coolers are excluded
                if any(c in kw for c in ["7800x3d", "9800x3d"]):
                    if not is_pure_cpu(title, kw, category=category):
                        continue
                return True

        # Check if explicitly configured as priority/vip in products config
        url_clean = url.split("?")[0].rstrip("/")
        for p in self.products:
            if isinstance(p, dict) and (p.get("priority") or p.get("vip")):
                p_url = str(p.get("url", "")).split("?")[0].rstrip("/")
                if p_url and p_url in url_clean:
                    return True
        return False

    def is_qualified_discount(
        self,
        title: str,
        url: str,
        old_price: float,
        new_price: float,
        category: str = "",
    ) -> Tuple[bool, bool]:
        """
        Evaluates whether a detected price drop is qualified for notification.
        Returns a tuple: (is_qualified: bool, is_vip: bool).

        Rules:
        1. VIP Fast-Track (Ryzen 7800X3D, 9800X3D, explicit products):
           - Any real drop (saving >= 50 TL and drop >= 0.5%) triggers an instant VIP alert.
        2. Glitch / Deep Drop:
           - Drop >= 25% and saving >= 100 TL triggers immediately (abnormal deal or price error).
        3. High-Ticket Products (old_price >= 30,000 TL, e.g. Prebuilt PCs, RTX 5080/5090):
           - Eliminates low-percentage noise: requires discount_pct >= max(5.0, self.min_discount_percent)
             AND saving >= max(1500.0, self.min_discount_tl).
        4. Standard Catalog Products (old_price < 30,000 TL):
           - Requires BOTH minimum percentage (>= self.min_discount_percent)
             AND minimum nominal savings (>= min(self.min_discount_tl, 250.0)).
        """
        if old_price <= 0 or new_price <= 0 or new_price >= old_price:
            return (False, False)

        # Defense-in-depth: Never qualify accessories or misclassified junk for discounts
        if category and (not is_valid_category_product(title, category) or is_accessory_for_category(title, category)):
            return (False, False)

        # Anti-Phantom Defense: Never qualify generic category titles or fallback names as discounts
        if is_generic_category_title(title):
            logger.warning(f"[Anti-Phantom] Generic kategori başlığı tespit edildi, bildirim engellendi: '{title}' -> {url}")
            return (False, False)

        saving_tl = old_price - new_price
        discount_pct = (saving_tl / old_price * 100.0)

        # 0. Explicit min_drop_tl override from products config (e.g. 1 TL bile indirim uyarısı)
        url_clean = url.split("?")[0].rstrip("/")
        for p in self.products:
            if isinstance(p, dict) and "min_drop_tl" in p:
                p_url = str(p.get("url", "")).split("?")[0].rstrip("/")
                if p_url and p_url in url_clean:
                    if saving_tl >= float(p["min_drop_tl"]):
                        return (True, True)
                    return (False, True)

        is_vip = self.is_priority_product(title, url, category=category)

        # 1. VIP Fast-Track
        if is_vip:
            is_cpu_target = any(c in title.lower() for c in ["7800x3d", "9800x3d"])
            if is_cpu_target:
                if is_pure_cpu(title, category=category):
                    if saving_tl >= 1.0:
                        return (True, True)
                    return (False, True)
                else:
                    # Prebuilt PC / accessory containing 7800x3d in title must NOT receive VIP treatment
                    is_vip = False
            elif any(c in title.lower() for c in ["wooting", "tenz"]):
                if saving_tl >= 1.0:
                    return (True, True)
                return (False, True)
            else:
                if saving_tl >= 50.0 and discount_pct >= 0.5:
                    return (True, True)
                return (False, True)

        # Custom category-level minimum discount override (store-scoped first, then universal fallback)
        cat_lower = (category or "").strip().lower()
        store_lower = self.get_store_label(url).lower() if url else ""
        custom_min_pct = None
        if store_lower and cat_lower:
            custom_min_pct = getattr(self, "category_min_discounts_by_store", {}).get((store_lower, cat_lower))
        if custom_min_pct is None and cat_lower:
            custom_min_pct = getattr(self, "category_min_discounts", {}).get(cat_lower)
        if custom_min_pct is None and url:
            url_clean = url.split("?")[0].rstrip("/")
            for c_item in getattr(self, "categories", []):
                if isinstance(c_item, dict) and "min_discount_percent" in c_item:
                    c_url = str(c_item.get("url", "")).split("?")[0].rstrip("/")
                    if c_url and c_url in url_clean:
                        custom_min_pct = float(c_item["min_discount_percent"])
                        break

        if custom_min_pct is not None:
            if discount_pct < custom_min_pct:
                return (False, False)
            if saving_tl >= 100.0:
                return (True, False)
            return (False, False)

        # 2. Glitch / Deep Discount (synchronized with notifier Tier 3)
        if (discount_pct >= 35.0 and saving_tl >= 1000.0) or (saving_tl >= 25000.0 and discount_pct >= 30.0):
            return (True, False)

        # 3. High-Ticket Items (>= 30,000 TL)
        if old_price >= 30000.0:
            required_pct = max(5.0, self.min_discount_percent)
            required_tl = max(1500.0, self.min_discount_tl)
            if discount_pct >= required_pct and saving_tl >= required_tl:
                return (True, False)
            return (False, False)

        # 4. Standard Catalog Items (< 30,000 TL)
        required_pct = self.min_discount_percent
        required_tl = min(self.min_discount_tl, 250.0)
        if discount_pct >= required_pct and saving_tl >= required_tl:
            return (True, False)

        return (False, False)

    def _apply_jitter(self) -> None:
        """Applies a small randomized jitter pause between HTTP requests to prevent rate-limiting."""
        if self.jitter_max > 0:
            delay = random.uniform(self.jitter_min, self.jitter_max)
            time.sleep(delay)

    async def _apply_jitter_async(self) -> None:
        """Applies a non-blocking randomized micro-jitter pause between HTTP requests."""
        if self.jitter_max > 0:
            # Ultra-light micro-jitter (0.05s - 0.12s) prevents request bunching while maximizing throughput
            delay = random.uniform(min(0.05, self.jitter_min), min(0.12, self.jitter_max))
            await asyncio.sleep(delay)

    def get_next_interval(self) -> int:
        """Calculates randomized delay for the next cycle to mimic natural human behavior."""
        jitter_range = getattr(self, "interval_jitter_range", 0)
        if jitter_range > 0:
            low = max(30, self.interval_seconds - jitter_range)
            high = self.interval_seconds + jitter_range
            return random.randint(low, high)
        return self.interval_seconds

    @contextmanager
    def url_flight_guard(self, url: str, is_category: bool = False):
        """
        Guarantees that a target URL is only fetched by one task at a time.
        If another task (e.g. main crawler vs VIP fastlane) is actively fetching
        the exact same URL, the second task is alerted so it can safely skip.

        For category/search URLs, query parameters (e.g. ?filtreler=..., ?page=2, ?k=...)
        distinguish separate category pages and must be preserved so they are not skipped.
        For direct product detail pages, query parameters (e.g. tracking/affiliate tokens)
        can be stripped so different referrals to the exact same product share the guard.
        """
        if not url:
            yield False
            return
        url_lower = url.strip().lower()
        is_cat = is_category or any(k in url_lower for k in [
            "?filtreler=", "?page=", "?sayfa=", "?k=", "?opf=", "/s?", "-c-",
            "/category/", "/kategori/", "-fiyatlari", "/oem-paketler", "?p=", "&page=", "&sayfa=",
            "?wc=", "&wc=", "?pi=", "&pi=", "attr="
        ])
        if is_cat:
            canonical = DomainCircuitBreaker.canonical_domain(url) + "/" + url_lower
        else:
            canonical = DomainCircuitBreaker.canonical_domain(url) + "/" + url_lower.split("?")[0].strip()

        acquired = False
        with self._in_flight_lock:
            if canonical not in self._in_flight_urls:
                self._in_flight_urls.add(canonical)
                acquired = True
        try:
            yield acquired
        finally:
            if acquired:
                with self._in_flight_lock:
                    self._in_flight_urls.discard(canonical)

    def _get_domain_limit(self, d: str) -> int:
        d_lower = str(d).lower()
        if "hepsiburada" in d_lower:
            return 8
        if "amazon" in d_lower:
            return 1
        if "incehesap" in d_lower:
            return 6
        if "vatan" in d_lower:
            return 10
        if "mediamarkt" in d_lower:
            return 3
        if "itopya" in d_lower:
            return 4
        if "gaming.gen.tr" in d_lower:
            return 4
        if "tebilon" in d_lower:
            return 4
        if "sinerji" in d_lower:
            return 4
        if "teknosa" in d_lower:
            return 2
        return max(4, getattr(self, "max_concurrency_per_domain", 4))

    @property
    def global_limiter(self) -> UnifiedConcurrencyLimiter:
        if not hasattr(self, "_global_limiter") or self._global_limiter is None:
            cap = getattr(self, "global_concurrency_limit", 50)
            self._global_limiter = UnifiedConcurrencyLimiter("global", capacity=cap)
            if getattr(self, "_limiters_closed", False):
                self._global_limiter.close()
        return self._global_limiter

    @global_limiter.setter
    def global_limiter(self, val: UnifiedConcurrencyLimiter) -> None:
        self._global_limiter = val

    @property
    def _domain_semaphores(self) -> Dict[str, UnifiedConcurrencyLimiter]:
        if not hasattr(self, "_domain_limiters") or self._domain_limiters is None:
            self._domain_limiters = {}
        return self._domain_limiters

    @_domain_semaphores.setter
    def _domain_semaphores(self, val: Any) -> None:
        self._domain_limiters = val

    def get_domain_limiter(self, domain: str) -> UnifiedConcurrencyLimiter:
        """Returns or creates the unified per-domain concurrency limiter enforcing limits across all tasks and threads."""
        c_dom = DomainCircuitBreaker.canonical_domain(domain)
        if not hasattr(self, "_domain_limiters") or self._domain_limiters is None:
            self._domain_limiters = {}
        if c_dom not in self._domain_limiters:
            limit = self._get_domain_limit(c_dom)
            lim = UnifiedConcurrencyLimiter(c_dom, capacity=limit)
            if getattr(self, "_limiters_closed", False):
                lim.close()
            self._domain_limiters[c_dom] = lim
        return self._domain_limiters[c_dom]

    def get_domain_semaphore(self, domain: str) -> UnifiedConcurrencyLimiter:
        """Returns or creates the shared per-domain limiter enforcing concurrency limits across all tasks."""
        return self.get_domain_limiter(domain)

    def get_vip_metrics(self) -> Dict[str, Any]:
        """Returns a consistent thread-safe snapshot of VIP Fastlane loop metrics."""
        with self._vip_lock:
            return dict(self._vip_metrics)

    def get_cache_metrics(self) -> Dict[str, Any]:
        """Returns a consistent thread-safe snapshot of product detail cache metrics."""
        if hasattr(self, "detail_cache"):
            return self.detail_cache.get_metrics()
        return {}

    def get_concurrency_metrics(self) -> Dict[str, Any]:
        """Returns a consistent thread-safe snapshot of concurrency telemetry."""
        if hasattr(self, "concurrency_tracker"):
            return self.concurrency_tracker.get_metrics()
        return {"global": {}, "stores": {}}

    def get_adaptive_metrics(self) -> Dict[str, Any]:
        """Returns snapshot of current adaptive scheduler telemetry across all domains."""
        if hasattr(self, "adaptive_scheduler"):
            return self.adaptive_scheduler.get_all_metrics()
        return {}

    def restore_active_cooldowns_from_db(self) -> int:
        """Restores non-expired store cooldowns from SQLite database on application start."""
        if not self.db or not hasattr(self.db, "get_active_store_cooldowns"):
            return 0
        count = 0
        try:
            active = self.db.get_active_store_cooldowns()
            now_ts = time.time()
            for domain, info in active.items():
                rem = float(info.get("cooldown_until_ts", 0)) - now_ts
                if rem > 0:
                    self.circuit_breaker.restore_cooldown(
                        domain=domain,
                        remaining_seconds=rem,
                        reason=info.get("reason", "Veritabanindan geri yuklenen cooldown"),
                    )
                    count += 1
                    logger.info(f"[{domain}] Aktif cooldown veritabanindan geri yuklendi ({int(rem)}s kaldi).")
        except Exception as e:
            logger.debug(f"Cooldown geri yukleme hatasi: {e}")
        return count

    def _process_product(
        self,
        parsed: ParsedProduct,
        category: str,
        stats: Dict[str, int],
        notify_restock: bool = False,
        is_detail_page: bool = False,
    ) -> None:
        """
        Evaluates a single parsed product against database history,
        detects price drops, new product additions, and restocks,
        and triggers notifications according to threshold rules.
        """
        # Fetch previous record before upsert
        state_lock = getattr(self, "_state_lock", None)
        if state_lock is None:
            state_lock = threading.RLock()
            self._state_lock = state_lock

        old_prod = None
        with state_lock:
            if hasattr(self, "_product_cache") and self._product_cache:
                old_prod = self._product_cache.get(parsed.url)
        if old_prod is None:
            old_prod = self.db.get_product_by_url(parsed.url)
        old_price = float(old_prod["current_price"]) if old_prod else None
        old_lowest = float(old_prod["lowest_price"]) if old_prod else None
        old_stock = bool(old_prod["is_in_stock"]) if old_prod else None

        prod_category = category or (old_prod.get("category", "") if old_prod else "")
        url_lower = parsed.url.lower()
        store_name = self.get_store_label(parsed.url)

        # Prevent flip-flopping across overlapping categories or carousel cards within the same cycle
        # Prevent false-positive accessories and universal non-hardware junk from polluting database
        if not is_valid_category_product(parsed.title, prod_category or "") or is_accessory_for_category(parsed.title, prod_category or ""):
            logger.debug(f"[Aksesuar Filtrelendi] '{parsed.title}' ({prod_category or 'Genel'}) kategorisine uymadığı için atlandı.")
            return

        # Anti-Phantom Title Mutation Shield:
        # Detect and reject generic category names (e.g. 'RAM Bellek') from soft 404s/redirects
        if is_generic_category_title(parsed.title):
            logger.warning(
                f"[Anti-Phantom Kalkanı] Generic kategori başlığı tespit edildi ('{parsed.title}'), "
                f"sayfa yönlendirilmiş veya ürün yayından kaldırılmış: {parsed.url}"
            )
            if old_prod is not None:
                self.db.upsert_product(
                    url=parsed.url,
                    title=old_prod.get("title") or parsed.title,
                    store=store_name,
                    normal_price=float(old_prod.get("normal_price") or parsed.normal_price),
                    campaign_price=old_prod.get("campaign_price"),
                    campaign_name=old_prod.get("campaign_name"),
                    is_in_stock=False,
                    category=prod_category,
                    seller=old_prod.get("seller"),
                )
            self.db.update_last_checked(parsed.url)
            with state_lock:
                stats["scanned_products"] += 1
            return

        # Strict single-flight cycle deduplication
        with state_lock:
            if parsed.url in self._cycle_seen_prices:
                return

        # Double-Layer Defense: Sanity cap on coupon discounts
        if parsed.coupon_discount is not None and parsed.coupon_discount > 0:
            max_coupon = min(5000.0, parsed.normal_price * 0.30) if parsed.normal_price > 0 else 5000.0
            if parsed.coupon_discount > max_coupon:
                logger.warning(
                    f"[ANOMALİ KUPON SIFIRLANDI] {parsed.title}: {parsed.coupon_discount:,.2f} TL kupon, "
                    f"ürün fiyatına ({parsed.normal_price:,.2f} TL) göre gerçekçi değil (>5000 TL veya >%30). Kupon iptal edildi."
                )
                parsed.coupon_discount = 0.0
                parsed.coupon_description = ""

        with state_lock:
            self._cycle_seen_prices[parsed.url] = parsed.effective_price

        # Extract hardware specification
        spec = extract_hardware_spec(parsed.title)
        setattr(parsed, "hardware_spec", spec)

        # Check for candidate new product peer price glitch
        is_new_candidate_glitch = False
        if (
            old_prod is None
            and not self.is_baseline_run
            and not is_detail_page
            and parsed.effective_price > 0
            and parsed.is_in_stock
        ):
            peer = self.db.find_peer_benchmark(parsed.title, category=prod_category, exclude_url=parsed.url)
            if (
                peer
                and peer.get("min_price", 0) > 0
                and parsed.effective_price <= 0.65 * peer["min_price"]
                and (peer["min_price"] - parsed.effective_price) >= 1000.0
            ):
                is_new_candidate_glitch = True

        # Live Product Detail Verification Gate (Anti-Phantom / Anti-Stale Gate)
        # If an existing product is encountered on a category card with a candidate price drop,
        # or a newly discovered product triggers a candidate peer price glitch,
        # DO NOT mutate the database or record price_history until we verify against the live detail page!
        if (
            not self.is_baseline_run
            and not is_detail_page
            and (
                (
                    old_prod is not None
                    and old_price is not None
                    and old_price > 0
                    and parsed.effective_price > 0
                    and parsed.effective_price < old_price
                )
                or is_new_candidate_glitch
            )
        ):
            # Anti-Phantom Gate IRON LAW: ALWAYS bypass cache!
            if hasattr(self, "detail_cache"):
                self.detail_cache.record_anti_phantom_bypass()

            # 1. Skip if this exact card price was already checked and confirmed stale/phantom
            if hasattr(self, "_stale_card_cache") and self._stale_card_cache.get(parsed.url) == parsed.effective_price:
                self.db.update_last_checked(parsed.url)
                stats["scanned_products"] += 1
                return

            # 2. Verify with live product detail page
            allowed, reason, is_probe = self.circuit_breaker.can_request(parsed.url)
            if not allowed:
                logger.debug(
                    f"[DOGRULANAMADI / DEVRE ACIK] {parsed.title}: "
                    f"Magaza devresi acik ({reason}). Hatali alarmi onlemek icin dogrulama ve bildirim iptal edildi."
                )
                if hasattr(self, "_stale_card_cache"):
                    self._stale_card_cache[parsed.url] = parsed.effective_price
                self.db.update_last_checked(parsed.url)
                stats["scanned_products"] += 1
                return

            verified_prod = None
            probe_resolved = False
            http_latency_ms = 0.0
            sem_wait_ms = 0.0
            try:
                active_scraper = self.get_scraper_for_url(parsed.url)
                if hasattr(active_scraper, "parse_product_page"):
                    with self.url_flight_guard(parsed.url) as acquired:
                        if not acquired:
                            logger.debug(f"[Anti-Phantom] URL aktif olarak baska gorevce cekiliyor, atlandi: {parsed.url}")
                            if is_probe and not probe_resolved:
                                self.circuit_breaker.release_probe(parsed.url)
                                probe_resolved = True
                            stats["scanned_products"] += 1
                            return
                        c_dom = DomainCircuitBreaker.canonical_domain(parsed.url)
                        sem = self.get_domain_limiter(c_dom)
                        t_sem_start = time.perf_counter()
                        with self.global_limiter.acquire_sync_context(priority=1, timeout=15.0):
                            with sem.acquire_sync_context(priority=1, timeout=15.0):
                                sem_wait_ms = (time.perf_counter() - t_sem_start) * 1000.0
                                t_http_start = time.perf_counter()
                                try:
                                    detail_html = active_scraper.fetch_html(parsed.url)
                                    http_latency_ms = (time.perf_counter() - t_http_start) * 1000.0
                                except Exception:
                                    http_latency_ms = (time.perf_counter() - t_http_start) * 1000.0
                                    raise
                    if detail_html:
                        verified_prod = active_scraper.parse_product_page(detail_html, url=parsed.url)
                        if verified_prod:
                            self.circuit_breaker.record_success(parsed.url, latency_ms=http_latency_ms)
                            if hasattr(self, "detail_cache") and getattr(verified_prod, "effective_price", 0) > 0:
                                self.detail_cache.put(parsed.url, verified_prod, store=store_name)
                        else:
                            self.circuit_breaker.record_failure(parsed.url, "Anti-Phantom parse error", latency_ms=http_latency_ms, is_parser_error=True)
                        probe_resolved = True
                    else:
                        self.circuit_breaker.record_failure(parsed.url, "Anti-Phantom empty HTML", latency_ms=http_latency_ms)
                        probe_resolved = True
            except Exception as e:
                self._record_circuit_breaker_error(parsed.url, e, latency_ms=http_latency_ms)
                probe_resolved = True
                logger.debug(
                    f"[DOGRULANAMADI / BILDIRIM IPTAL EDILDI] {parsed.title}: "
                    f"Canli urun sayfasi dogrulanamadi ({e}). Hatali alarmi onlemek icin bildirim iptal edildi."
                )
                if hasattr(self, "_stale_card_cache"):
                    self._stale_card_cache[parsed.url] = parsed.effective_price
                self.db.update_last_checked(parsed.url)
                stats["scanned_products"] += 1
                return
            finally:
                if is_probe and not probe_resolved:
                    self.circuit_breaker.release_probe(parsed.url)
                    probe_resolved = True

            if not verified_prod or is_generic_category_title(verified_prod.title):
                logger.warning(
                    f"[DOGRULANAMADI / BILDIRIM IPTAL EDILDI] {parsed.title}: "
                    f"Canli urun detay sayfasi dogrulanamadi veya generic kategoriye donusmus ('{getattr(verified_prod, 'title', None)}'). "
                    f"Hatali alarmi onlemek icin bildirim iptal edildi."
                )
                if hasattr(self, "_stale_card_cache"):
                    self._stale_card_cache[parsed.url] = parsed.effective_price
                if old_prod is not None:
                    # Mark delisted / redirected product as out of stock in DB
                    self.db.upsert_product(
                        url=parsed.url,
                        title=old_prod.get("title") or parsed.title,
                        store=store_name,
                        normal_price=float(old_prod.get("normal_price") or parsed.normal_price),
                        campaign_price=old_prod.get("campaign_price"),
                        campaign_name=old_prod.get("campaign_name"),
                        is_in_stock=False,
                        category=prod_category,
                        seller=old_prod.get("seller"),
                        hardware_spec=spec,
                    )
                self.db.update_last_checked(parsed.url)
                stats["scanned_products"] += 1
                return

            # Check A: Live page is out of stock
            if not verified_prod.is_in_stock:
                if hasattr(self, "_stale_card_cache"):
                    self._stale_card_cache[parsed.url] = parsed.effective_price
                logger.debug(
                    f"[STOKTA YOK / İNDİRİM İPTAL EDİLDİ] {parsed.title}: "
                    f"Kategori kartı indirim dedi ancak canlı ürün sayfası stokta yok. Bildirim iptal edildi."
                )
                self.db.upsert_product(
                    url=parsed.url,
                    title=verified_prod.title or parsed.title,
                    store=store_name,
                    normal_price=verified_prod.normal_price,
                    campaign_price=verified_prod.campaign_price,
                    campaign_name=verified_prod.campaign_name,
                    is_in_stock=False,
                    category=prod_category,
                    seller=getattr(verified_prod, "seller", getattr(parsed, "seller", None)),
                    hardware_spec=spec,
                )
                stats["scanned_products"] += 1
                return

            # Check B: Live page price is higher than category card price (Phantom/Stale card price)
            if verified_prod.effective_price > parsed.effective_price:
                if hasattr(self, "_stale_card_cache"):
                    self._stale_card_cache[parsed.url] = parsed.effective_price
                logger.debug(
                    f"[SAHTE/GECİKMİŞ İNDİRİM İPTAL EDİLDİ] {parsed.title}: "
                    f"Kategori kartı {parsed.effective_price:,.2f} TL dedi ancak canlı ürün sayfası "
                    f"{verified_prod.effective_price:,.2f} TL. Bildirim iptal edildi."
                )
                self.db.upsert_product(
                    url=parsed.url,
                    title=verified_prod.title or parsed.title,
                    store=store_name,
                    normal_price=verified_prod.normal_price,
                    campaign_price=verified_prod.campaign_price,
                    campaign_name=verified_prod.campaign_name,
                    is_in_stock=verified_prod.is_in_stock,
                    category=prod_category,
                    seller=getattr(verified_prod, "seller", getattr(parsed, "seller", None)),
                    hardware_spec=spec,
                )
                stats["scanned_products"] += 1
                return

            # Check C: Verified price confirms the drop!
            if not verified_prod.campaign_name and parsed.campaign_name:
                verified_prod.campaign_name = parsed.campaign_name
                if not verified_prod.campaign_price and parsed.campaign_price:
                    verified_prod.campaign_price = parsed.campaign_price
            parsed = verified_prod
            spec = extract_hardware_spec(parsed.title)
            setattr(parsed, "hardware_spec", spec)

        # Hardware Drift Check & Baseline Reset (Prebuilt PC Component Swap Shield)
        if old_prod is not None and not self.is_baseline_run:
            old_spec = old_prod.get("hardware_spec")
            if isinstance(old_spec, str):
                try:
                    old_spec = json.loads(old_spec) if old_spec.strip() else None
                except Exception:
                    old_spec = None
            if not old_spec and old_prod.get("title"):
                old_spec = extract_hardware_spec(old_prod["title"])

            is_system_cat = any(
                k in (prod_category or "").lower()
                for k in ["hazır sistem", "hazir sistem", "oem", "sistem", "masaüstü", "masaustu", "gaming pc", "bilgisayar"]
            )
            has_both_gpus = bool(old_spec and old_spec.get("gpu") and spec and spec.get("gpu"))

            if is_system_cat or has_both_gpus:
                is_drift, changes = detect_hardware_drift(old_spec, spec)
                if is_drift:
                    logger.warning(
                        f"[DONANIM SAPMASI / SAHTE İNDİRİM ENGELLENDİ] {parsed.title}: {changes}"
                    )
                    self.db.update_hardware_spec(
                        parsed.url, spec, reset_lowest=True, new_price=parsed.effective_price, new_title=parsed.title
                    )
                    prod_to_send = dict(old_prod) if isinstance(old_prod, (dict, collections.abc.Mapping)) else old_prod
                    if isinstance(prod_to_send, dict):
                        prod_to_send["title"] = parsed.title
                        prod_to_send["store"] = store_name
                        prod_to_send["category"] = prod_category
                        prod_to_send["hardware_spec"] = spec
                    old_price_val = None
                    if isinstance(old_prod, (dict, collections.abc.Mapping)):
                        old_price_val = old_prod.get("current_price")
                    elif old_prod is not None:
                        old_price_val = getattr(old_prod, "current_price", None)
                    if old_price_val is None:
                        old_price_val = old_price
                    self.notifier.send_hardware_drift(
                        prod_to_send or parsed,
                        old_spec,
                        spec,
                        changes,
                        parsed.effective_price,
                        old_price=old_price_val,
                    )
                    if hasattr(self, "discord_notifier") and self.discord_notifier.is_configured():
                        try:
                            self.discord_notifier.send_hardware_drift(
                                prod_to_send or parsed,
                                old_spec,
                                spec,
                                changes,
                                parsed.effective_price,
                                old_price=old_price_val,
                            )
                        except Exception:
                            pass
                    with state_lock:
                        if hasattr(self, "_product_cache") and self._product_cache is not None:
                            self._product_cache[parsed.url] = self.db.get_product_by_url(parsed.url)
                        stats["scanned_products"] += 1
                    return

        # Fast path: If product is already known and completely unchanged, avoid expensive SQLite lock contention
        if (
            (not self.is_baseline_run or is_detail_page)
            and old_prod is not None
            and old_price is not None
            and abs(parsed.effective_price - old_price) < 0.01
            and bool(parsed.is_in_stock) == bool(old_stock)
            and abs((getattr(parsed, "coupon_discount", None) or 0.0) - (old_prod.get("coupon_discount") or 0.0)) < 0.01
            and (not old_prod.get("title") or parsed.title == old_prod.get("title"))
        ):
            with state_lock:
                if hasattr(self, "_unchanged_urls") and self._unchanged_urls is not None:
                    self._unchanged_urls.append(parsed.url)
                stats["scanned_products"] += 1
            return

        updated_row, is_new, is_price_drop = self.db.upsert_product(
            url=parsed.url,
            title=parsed.title,
            store=store_name,
            normal_price=parsed.normal_price,
            campaign_price=parsed.campaign_price,
            campaign_name=parsed.campaign_name,
            is_in_stock=parsed.is_in_stock,
            category=prod_category,
            seller=getattr(parsed, "seller", None),
            coupon_discount=getattr(parsed, "coupon_discount", None),
            coupon_description=getattr(parsed, "coupon_description", None),
            hardware_spec=spec,
        )
        with state_lock:
            if hasattr(self, "_product_cache") and self._product_cache is not None:
                self._product_cache[parsed.url] = updated_row
            stats["scanned_products"] += 1

        # 0. Check User-Defined Target / Sniping Alerts
        if self.target_alerts and parsed.effective_price > 0 and parsed.is_in_stock:
            title_lower = parsed.title.lower()
            for rule in self.target_alerts:
                kw = str(rule.get("keyword", "")).strip().lower()
                max_price = float(rule.get("max_price", 0.0))
                min_price = float(rule.get("min_price", 0.0))

                # Check price bounds
                if min_price > 0 and parsed.effective_price < min_price:
                    continue
                if max_price > 0 and parsed.effective_price > max_price:
                    continue

                # Guard GPU sniping alerts against cables, brackets, and accessories across all GPU series
                gpu_sniping_tokens = [
                    "5090", "5080", "5070", "5060",
                    "4090", "4080", "4070", "4060",
                    "3090", "3080", "3070", "3060",
                    "7900", "7800", "7700", "7600",
                    "9070", "rx 7900", "rx 7800", "rx 7700", "rtx"
                ]
                if any(g in kw for g in gpu_sniping_tokens) and is_accessory_for_category(parsed.title, "Ekran Kartı"):
                    continue

                # Guard CPU sniping alerts (7800x3d, 9800x3d) strictly against prebuilt PCs, liquid coolers, and cases
                # If 'bundle' is explicitly in kw (e.g. '7800x3d bundle'), allow motherboard+cpu bundles!
                if any(c in kw for c in ["7800x3d", "9800x3d"]) and "bundle" not in kw and not is_pure_cpu(parsed.title, kw):
                    continue

                # Hardware validation: If target alert is for a GPU or CPU, check actual parsed hardware spec
                gpu_keywords = [
                    "5090", "5080", "5070", "5060",
                    "4090", "4080", "4070", "4060",
                    "3090", "3080", "3070", "3060",
                    "9070", "7900", "7800", "7700", "7600"
                ]
                if spec and spec.get("gpu") and any(g in kw for g in gpu_keywords):
                    matched_gpu = [g for g in gpu_keywords if g in kw]
                    if not any(g in str(spec["gpu"]).lower() for g in matched_gpu):
                        continue

                cpu_keywords = ["7800x3d", "9800x3d", "9900x3d", "9950x3d", "14900k", "13900k", "285k", "265k"]
                if spec and spec.get("cpu") and any(c in kw for c in cpu_keywords):
                    matched_cpu = [c for c in cpu_keywords if c in kw]
                    if not any(c in str(spec["cpu"]).lower() for c in matched_cpu):
                        continue

                # Multi-word keyword matching: all terms in kw must be in title
                kw_terms = kw.split()
                if kw_terms and all(term in title_lower for term in kw_terms):
                    target_key = (parsed.url, kw)
                    if target_key not in self._alerted_targets:
                        self._alerted_targets.add(target_key)
                        if hasattr(self, "db") and self.db and hasattr(self.db, "record_alerted_target"):
                            try:
                                self.db.record_alerted_target(parsed.url, kw, parsed.effective_price)
                            except Exception as e:
                                logger.debug(f"Hedef bildirimi DB'ye kaydedilemedi: {e}")
                        self.notifier.send_target_hit(updated_row, rule)
                        if hasattr(self, "discord_notifier") and self.discord_notifier.is_configured():
                            try:
                                self.discord_notifier.send_target_alert(updated_row, target_price=float(rule.get("max_price", 0)))
                            except Exception:
                                pass

        if is_new:
            stats["new_products"] += 1
            if self.is_baseline_run:
                logger.debug(f"[Taban Fiyat] {parsed.title} ({parsed.effective_price} TL)")
            else:
                # Check for Peer Price Glitch (Emsal Fiyat Hatası)
                # If a newly listed item is >= 35% cheaper than the cheapest peer in DB with >= 1000 TL saving
                peer = self.db.find_peer_benchmark(parsed.title, category=prod_category, exclude_url=parsed.url)
                if (
                    peer
                    and peer["min_price"] > 0
                    and parsed.effective_price > 0
                    and parsed.is_in_stock
                    and parsed.effective_price <= 0.65 * peer["min_price"]
                    and (peer["min_price"] - parsed.effective_price) >= 1000.0
                ):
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
                        is_glitch=True,
                        hardware_spec=spec,
                    )
                    if hasattr(self, "discord_notifier") and self.discord_notifier.is_configured():
                        try:
                            self.discord_notifier.send_price_drop(
                                updated_row,
                                old_price=old_peer_price,
                                new_price=parsed.effective_price,
                                is_lowest=True,
                                is_glitch=True,
                            )
                        except Exception:
                            pass
                    if hasattr(self.db, "record_alert"):
                        self.db.record_alert(updated_row["id"], parsed.effective_price)
                    with state_lock:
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
                    if hasattr(self, "discord_notifier") and self.discord_notifier.is_configured():
                        try:
                            self.discord_notifier.send_restock(updated_row)
                        except Exception:
                            pass
                    stats["restocks"] += 1
                else:
                    logger.debug(f"[Stok Bildirimi Atlandı] {parsed.title} için notify_restock kapalı.")

            # 2. Price drop alert (price decreased to a valid positive price)
            if is_price_drop and old_price is not None and old_price > 0:
                if updated_row.get("is_muted"):
                    logger.debug(f"[Sessize Alındı / Muted] {parsed.title}: Bildirim atlandı.")
                    return
                new_price = float(updated_row["current_price"])
                if new_price > 0:
                    saving_tl = old_price - new_price
                    discount_pct = (saving_tl / old_price * 100.0) if old_price > 0 else 0.0

                    is_qualified, is_vip = self.is_qualified_discount(
                        title=parsed.title,
                        url=parsed.url,
                        old_price=old_price,
                        new_price=new_price,
                        category=prod_category,
                    )

                    if is_qualified:
                        # Anti-Spam / Cooldown Gate: Prevent duplicate alerts for the same or higher price within cooldown window
                        last_alert = self.db.get_last_alert(updated_row["id"]) if hasattr(self.db, "get_last_alert") else None
                        if last_alert and last_alert.get("price") is not None:
                            last_alert_p = float(last_alert["price"])
                            last_alert_t = last_alert.get("alerted_at")
                            if last_alert_t:
                                try:
                                    alert_dt = datetime.fromisoformat(str(last_alert_t))
                                    elapsed_h = (datetime.now() - alert_dt).total_seconds() / 3600.0
                                    # If the new price is not genuinely lower than the last alerted price (within 0.50 TL tolerance)
                                    # and cooldown (6.0 hours) has not expired:
                                    if new_price >= (last_alert_p - 0.50) and elapsed_h < 6.0:
                                        elapsed_m = elapsed_h * 60.0
                                        logger.info(
                                            f"[BİLDİRİM ENGELLENDİ / COOLDOWN] {parsed.title}: "
                                            f"{new_price:,.2f} TL için son {elapsed_m:.1f} dakika önce "
                                            f"zaten bildirim gönderilmişti. Tekrar bildirim engellendi."
                                        )
                                        return
                                except Exception as e:
                                    logger.debug(f"Cooldown parse hatası: {e}")

                        is_lowest = (old_lowest is None or old_lowest <= 0) or (new_price <= old_lowest)
                        self.ui.log_price_drop(
                            title=parsed.title,
                            store=updated_row.get("store", "Bilinmiyor"),
                            old_price=old_price,
                            new_price=new_price,
                            saving=saving_tl,
                            pct=discount_pct,
                            url=parsed.url,
                        )
                        try:
                            cross_store_matches = self.db.find_cross_store_prices(
                                title=parsed.title,
                                current_store=updated_row.get("store", ""),
                                category=updated_row.get("category", ""),
                                limit=3,
                            )
                        except Exception:
                            cross_store_matches = []

                        try:
                            if __package__:
                                from .akakce_verifier import verify_product_price
                            else:
                                from akakce_verifier import verify_product_price
                            akakce_benchmark = verify_product_price(
                                title=parsed.title,
                                category=updated_row.get("category", ""),
                                current_price=new_price,
                                hardware_spec=spec,
                                db=self.db,
                                timeout=6.0,
                            )
                        except Exception as e:
                            logger.debug(f"[AkakceVerification] Pas gecildi: {e}")
                            akakce_benchmark = None

                        try:
                            if __package__:
                                from .analytics import analyze_discount
                            else:
                                from analytics import analyze_discount
                            fake_analysis = analyze_discount(
                                db=self.db,
                                product_id=updated_row["id"],
                                new_price=new_price,
                                claimed_old_price=old_price,
                                cross_store_matches=cross_store_matches,
                                akakce_benchmark=akakce_benchmark,
                            )
                        except Exception:
                            fake_analysis = None

                        is_glitch = bool(
                            (discount_pct >= 35.0 and saving_tl >= 1000.0)
                            or (saving_tl >= 25000.0 and discount_pct >= 30.0)
                        )
                        is_all_time_low = bool(old_lowest is not None and old_lowest > 0 and new_price < (old_lowest - 1.0))

                        self.notifier.send_price_drop(
                            updated_row,
                            old_price=old_price,
                            new_price=new_price,
                            is_lowest=is_lowest,
                            fake_analysis=fake_analysis,
                            is_vip=is_vip,
                            is_glitch=is_glitch,
                            is_all_time_low=is_all_time_low,
                            cross_store_matches=cross_store_matches,
                            hardware_spec=spec,
                            akakce_benchmark=akakce_benchmark,
                        )
                        if hasattr(self.db, "record_alert"):
                            self.db.record_alert(updated_row["id"], new_price)
                        if hasattr(self, "discord_notifier") and self.discord_notifier.is_configured():
                            try:
                                self.discord_notifier.send_price_drop(
                                    updated_row,
                                    old_price=old_price,
                                    new_price=new_price,
                                    is_lowest=is_lowest,
                                    is_glitch=is_glitch,
                                    is_all_time_low=is_all_time_low,
                                    cross_store_matches=cross_store_matches,
                                    is_vip=is_vip,
                                )
                            except Exception as e:
                                logger.debug(f"Discord fiyat bildirimi hatası: {e}")
                        stats["price_drops"] += 1
                    else:
                        vip_tag = " [VIP]" if is_vip else ""
                        logger.debug(
                            f"[Filtrelendi / Eşik Altı]{vip_tag} {parsed.title}: -{saving_tl:.2f} TL (%{discount_pct:.1f})"
                        )

    def _record_circuit_breaker_error(
        self,
        url: str,
        exc: Exception,
        latency_ms: Optional[float] = None,
        is_parser_error: bool = False,
    ) -> bool:
        """
        Classifies an HTTP exception or scraping failure and records it on the domain's circuit breaker.
        Extracts HTTP status codes and Retry-After headers from response objects when available.
        """
        status_code = getattr(exc, "status_code", None)
        retry_after = None

        resp = getattr(exc, "response", None)
        if resp is not None:
            if status_code is None:
                status_code = getattr(resp, "status_code", None)
            headers = getattr(resp, "headers", {}) or {}
            retry_after = headers.get("Retry-After") or headers.get("retry-after")

        err_str = str(exc).lower()

        if isinstance(exc, RuntimeError) and "is closed" in err_str:
            self.circuit_breaker.abort_probe(url)
            return False

        # Fallback inspection from string if response object was absent
        if status_code is None:
            if getattr(exc, "status_code", None):
                status_code = getattr(exc, "status_code")
            elif any(k in err_str for k in ["403", "forbidden", "cloudflare", "challenge"]):
                status_code = 403
            elif any(k in err_str for k in ["429", "too many requests", "rate limit"]):
                status_code = 429
            elif any(k in err_str for k in ["captcha", "bot koruması", "bot korumasi", "validatecaptcha"]):
                status_code = 503
            elif any(k in err_str for k in ["404", "not found"]):
                status_code = 404
            elif any(k in err_str for k in ["503", "service unavailable"]):
                status_code = 503
            elif any(k in err_str for k in ["502", "bad gateway"]):
                status_code = 502
            elif any(k in err_str for k in ["504", "gateway timeout"]):
                status_code = 504

        return self.circuit_breaker.record_failure(
            domain=url,
            error_msg_or_status=str(exc),
            status_code=status_code,
            retry_after=retry_after,
            latency_ms=latency_ms,
            is_parser_error=is_parser_error,
        )

    @staticmethod
    def interleave_targets(targets: List[Any]) -> List[Any]:
        """
        Groups targets by domain and round-robin interleaves them.
        Prevents hitting the same store domain repeatedly in rapid bursts.
        """
        from collections import defaultdict, deque

        grouped = defaultdict(deque)
        for t in targets:
            url = t.get("url", "") if isinstance(t, dict) else str(t)
            domain = DomainCircuitBreaker.canonical_domain(url)
            grouped[domain].append(t)

        interleaved = []
        while grouped:
            for domain in list(grouped.keys()):
                interleaved.append(grouped[domain].popleft())
                if not grouped[domain]:
                    del grouped[domain]
        return interleaved

    @staticmethod
    def get_store_label(url: str) -> str:
        """Returns clean display name for a retailer store URL."""
        u = url.lower()
        if "mediamarkt" in u:
            return "MediaMarkt"
        if "amazon" in u:
            return "Amazon"
        if "teknosa" in u:
            return "Teknosa"
        if "incehesap" in u:
            return "İncehesap"
        if "itopya" in u:
            return "İtopya"
        if "gaming.gen.tr" in u:
            return "Gaming.gen.tr"
        if "tebilon" in u:
            return "Tebilon"
        if "sinerji" in u:
            return "Sinerji"
        if "hepsiburada" in u:
            return "Hepsiburada"
        if "trendyol" in u:
            return "Trendyol"
        if "n11.com" in u:
            return "N11"
        if "idefix" in u:
            return "idefix"
        if "laptop.com.tr" in u:
            return "Laptop.com.tr"
        return "Vatan"

    def is_target_due(self, item: Any) -> bool:
        """
        Checks whether a target is due to run in the current cycle.
        Evaluates both static tier/discovery rules and dynamic domain-level adaptive scheduling.
        """
        if not isinstance(item, dict):
            return True
        if getattr(self, "is_baseline_run", False):
            return True
        if item.get("discovery"):
            interval = int(item.get("cycle_interval") or self.discovery_cycle_interval or 4)
            if interval > 1:
                current = max(1, getattr(self, "current_cycle", 1))
                if ((current - 1) % interval) != 0:
                    return False

        # Tiered Polling Support: VIP runs every cycle; relaxed runs every 3; custom standard runs by interval
        tier = str(item.get("tier") or "").lower()
        if tier == "relaxed":
            interval = int(item.get("cycle_interval") or 3)
            current = max(1, getattr(self, "current_cycle", 1))
            return ((current - 1) % interval) == 0
        elif tier == "standard" and item.get("cycle_interval"):
            interval = int(item.get("cycle_interval") or 2)
            current = max(1, getattr(self, "current_cycle", 1))
            return ((current - 1) % interval) == 0
        elif tier == "vip":
            return True

        if item.get("discovery"):
            interval = int(item.get("cycle_interval") or self.discovery_cycle_interval or 4)
            if interval > 1:
                current = max(1, getattr(self, "current_cycle", 1))
                return ((current - 1) % interval) == 0

        # Dynamic Adaptive Scheduler Check (for untiered categories and products)
        url = item.get("url", "")
        if url and hasattr(self, "adaptive_scheduler"):
            domain = DomainCircuitBreaker.canonical_domain(url)
            due, reason, rem = self.adaptive_scheduler.is_domain_due(domain)
            if not due:
                # If store circuit breaker is explicitly OPEN, skip to prevent rate limit / 429
                if "open" in reason.lower() or "devre kesici" in reason.lower():
                    logger.debug(f"[{domain}] Hedef devre kesici acik oldugu icin atlandi: {reason}")
                    return False
                # Primary core retail categories must never be skipped by artificial interval timing
                primary_domains = {
                    "hepsiburada.com", "vatanbilgisayar.com", "mediamarkt.com.tr",
                    "amazon.com.tr", "itopya.com", "incehesap.com", "teknosa.com", "trendyol.com"
                }
                if domain in primary_domains:
                    return True
                logger.debug(f"[{domain}] Hedef adaptif zamanlama nedeniyle atlandi: {reason}")
                return False

        return True


    def inspect_priority_coupons(self, batch_size: int = 15) -> int:
        """
        Background Round-Robin Coupon Inspector.
        Inspects live product detail pages for prioritized categories:
        (İşlemci, Ekran Kartı, Oyuncu Monitörü, RAM Bellek, RAM)
        without blocking or stalling the main 75-second cycle.
        Safely discovers store coupons (e.g. 1.000 TL coupon on Hepsiburada/Amazon)
        and triggers price drop notifications if coupon reduces effective price.
        """
        with self.db._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                SELECT id, url, title, store, category, current_price, normal_price, campaign_price, is_in_stock, seller
                FROM products
                WHERE is_in_stock = 1
                  AND COALESCE(is_muted, 0) = 0
                  AND (
                    LOWER(category) IN ('işlemci', 'islemci', 'ekran kartı', 'ekran karti', 'oyuncu monitörü', 'oyuncu monitoru', 'ram bellek', 'ram')
                    OR LOWER(title) LIKE '%7800x3d%'
                    OR LOWER(title) LIKE '%9800x3d%'
                    OR LOWER(title) LIKE '%5090%'
                    OR LOWER(title) LIKE '%5080%'
                    OR LOWER(title) LIKE '%5070%'
                  )
                ORDER BY id ASC
            """)
            rows = cursor.fetchall()

        if not rows:
            return 0

        if not hasattr(self, "_coupon_cursor_idx"):
            self._coupon_cursor_idx = 0

        total = len(rows)
        if total <= 0:
            return 0
        batch = []
        for i in range(min(batch_size, total)):
            idx = (self._coupon_cursor_idx + i) % total
            batch.append(dict(rows[idx]))
        self._coupon_cursor_idx = (self._coupon_cursor_idx + len(batch)) % total

        updated_count = 0

        def _check_single_coupon_item(item: Dict[str, Any]) -> int:
            url = item["url"]
            # 1. URL in-flight guard to avoid race conditions with main crawler / VIP Fastlane
            with self.url_flight_guard(url) as acquired:
                if not acquired:
                    logger.debug(f"[Kupon Denetleyici] URL başka bir görevce çekiliyor, atlandı: {url}")
                    return 0

                # 2. Circuit Breaker Gate (Respects OPEN and HALF_OPEN probe in flight)
                allowed, reason, is_probe = self.circuit_breaker.can_request(url)
                if not allowed:
                    logger.debug(f"[Kupon Denetleyici] Devre kesici aktif ({reason}), kupon atlandı: {url}")
                    return 0

                probe_resolved = False
                http_latency_ms = 0.0
                sem_wait_ms = 0.0
                try:
                    scraper = self.get_scraper_for_url(url)
                    if not hasattr(scraper, "parse_product_page"):
                        if is_probe and not probe_resolved:
                            self.circuit_breaker.release_probe(url)
                            probe_resolved = True
                        return 0
                    c_dom = DomainCircuitBreaker.canonical_domain(url)
                    sem = self.get_domain_limiter(c_dom)
                    t_sem_start = time.perf_counter()
                    with self.global_limiter.acquire_sync_context(priority=1):
                        with sem.acquire_sync_context(priority=1):
                            sem_wait_ms = (time.perf_counter() - t_sem_start) * 1000.0
                            t_http_start = time.perf_counter()
                            try:
                                html = scraper.fetch_html(url)
                                http_latency_ms = (time.perf_counter() - t_http_start) * 1000.0
                            except Exception:
                                http_latency_ms = (time.perf_counter() - t_http_start) * 1000.0
                                raise
                    if not html:
                        self.circuit_breaker.record_failure(url, "Empty coupon HTML", latency_ms=http_latency_ms)
                        probe_resolved = True
                        return 0

                    self.circuit_breaker.record_success(url, latency_ms=http_latency_ms)
                    probe_resolved = True

                    parsed = scraper.parse_product_page(html, url=url)
                    if not parsed:
                        self.circuit_breaker.record_failure(url, "Coupon parse error", latency_ms=http_latency_ms, is_parser_error=True)
                        return 0

                    if any(kw in item["title"].lower() for kw in ["7800x3d", "9800x3d"]):
                        if not is_pure_cpu(parsed.title or item["title"]):
                            return 0

                    if parsed.coupon_discount and parsed.coupon_discount > 0:
                        updated_row, is_new, is_price_drop = self.db.upsert_product(
                            url=url,
                            title=parsed.title or item["title"],
                            store=item["store"],
                            normal_price=parsed.normal_price,
                            campaign_price=parsed.campaign_price,
                            campaign_name=parsed.campaign_name,
                            is_in_stock=parsed.is_in_stock,
                            category=item["category"],
                            seller=getattr(parsed, "seller", item.get("seller")),
                            coupon_discount=parsed.coupon_discount,
                            coupon_description=parsed.coupon_description,
                        )
                        if is_price_drop and not updated_row.get("is_muted"):
                            old_p = float(item["current_price"] or 0.0)
                            new_p = float(parsed.effective_price or 0.0)
                            is_qual, is_vip = self.is_qualified_discount(
                                title=updated_row.get("title") or item["title"],
                                url=url,
                                old_price=old_p,
                                new_price=new_p,
                                category=item.get("category", ""),
                            )
                            if not is_qual:
                                return 1

                            last_alert = self.db.get_last_alert(updated_row["id"]) if hasattr(self.db, "get_last_alert") else None
                            if last_alert and last_alert.get("price") is not None and last_alert.get("alerted_at"):
                                try:
                                    elapsed_h = (datetime.now() - datetime.fromisoformat(str(last_alert["alerted_at"]))).total_seconds() / 3600.0
                                    if new_p >= (float(last_alert["price"]) - 0.50) and elapsed_h < 6.0:
                                        return 1
                                except Exception:
                                    pass

                            fake_analysis = None
                            try:
                                if __package__:
                                    from .analytics import analyze_discount
                                else:
                                    from analytics import analyze_discount
                                fake_analysis = analyze_discount(
                                    db=self.db,
                                    product_id=updated_row["id"],
                                    new_price=new_p,
                                    claimed_old_price=old_p,
                                )
                            except Exception:
                                pass

                            logger.info(
                                f"🎟️ [KUPON YAKALANDI] {item['title']}: "
                                f"{parsed.coupon_discount:,.2f} TL kupon! Net Fiyat: {new_p:,.2f} TL"
                            )
                            self.notifier.send_price_drop(
                                updated_row,
                                old_price=old_p,
                                new_price=new_p,
                                fake_analysis=fake_analysis,
                                is_vip=is_vip,
                            )
                            if hasattr(self.db, "record_alert"):
                                self.db.record_alert(updated_row["id"], new_p)
                            if hasattr(self, "discord_notifier") and self.discord_notifier.is_configured():
                                try:
                                    self.discord_notifier.send_price_drop(
                                        updated_row,
                                        old_price=old_p,
                                        new_price=new_p,
                                        is_vip=is_vip,
                                    )
                                except Exception:
                                    pass
                        return 1
                except Exception as e:
                    self._record_circuit_breaker_error(url, e, latency_ms=http_latency_ms)
                    probe_resolved = True
                    logger.debug(f"Kupon arka plan kontrol hatası ({url}): {e}")
                    return 0
                finally:
                    if is_probe and not probe_resolved:
                        self.circuit_breaker.release_probe(url)
                        probe_resolved = True
            return 0

        import concurrent.futures
        with concurrent.futures.ThreadPoolExecutor(max_workers=5) as executor:
            results = list(executor.map(_check_single_coupon_item, batch))
            updated_count = sum(results)

        return updated_count

    def run_cycle(self) -> Dict[str, int]:
        """
        Executes a single end-to-end scanning cycle:
        - Scrapes configured category pages (interleaved by retailer to prevent rate-limiting).
        - Scrapes configured direct product pages (interleaved).
        - Upserts products and emits Telegram notifications.
        - Returns execution statistics dictionary.
        """
        cycle_start = time.time()
        stats: Dict[str, Any] = {
            "scanned_categories": 0,
            "scanned_products": 0,
            "price_drops": 0,
            "new_products": 0,
            "restocks": 0,
            "errors": 0,
            "duration_seconds": 0.0,
        }

        self.current_cycle += 1
        was_baseline = self.is_baseline_run
        self._cycle_seen_prices.clear()

        if self.is_gaming_mode_active():
            rem = (self.get_gaming_mode_remaining_seconds() + 59) // 60
            logger.info(
                f"[OYUN MODU AKTIF - {rem} dk kaldi] Ag trafigi PUBG/oyun icin korumada. "
                f"Tam kategori taramalari askiya alindi, yalnizca VIP hedefler kontrol ediliyor."
            )
            return stats
        self._unchanged_urls = []

        # 1. Category Listing Pages (Interleaved across retailers; respects periodic discovery intervals)
        active_categories = [c for c in self.categories if self.is_target_due(c)]
        active_products = [p for p in self.products if self.is_target_due(p)]
        interleaved_categories = self.interleave_targets(active_categories)
        interleaved_products = self.interleave_targets(active_products)
        domain_cycle_stats = collections.defaultdict(lambda: {"targets_executed": 0, "errors": 0, "had_429": False})
        total_targets = len(interleaved_categories) + len(interleaved_products)
        current_target_idx = 0

        for cat_item in interleaved_categories:
            url = cat_item.get("url") if isinstance(cat_item, dict) else str(cat_item)
            category_name = cat_item.get("category", "") if isinstance(cat_item, dict) else ""
            if not url:
                continue

            current_target_idx += 1
            store_label = self.get_store_label(url)

            self.ui.update_progress(
                store=store_label,
                target_name=category_name or "Genel Kategori",
                current=current_target_idx,
                total=total_targets,
                product_count=self._get_product_count(),
            )

            allowed, reason, is_probe = self.circuit_breaker.can_request(url)
            if not allowed:
                logger.debug(f"[{store_label}] Devre kesici aktif ({reason}), kategori atlandi: {category_name or url}")
                continue

            probe_resolved = False
            http_latency_ms = 0.0
            sem_wait_ms = 0.0
            try:
                active_scraper = self.get_scraper_for_url(url)
                c_dom = DomainCircuitBreaker.canonical_domain(url)
                sem = self.get_domain_limiter(c_dom)
                t_sem_start = time.perf_counter()
                with self.global_limiter.acquire_sync_context(priority=1):
                    with sem.acquire_sync_context(priority=1):
                        sem_wait_ms = (time.perf_counter() - t_sem_start) * 1000.0
                        t_http_start = time.perf_counter()
                        try:
                            html = active_scraper.fetch_html(url)
                            http_latency_ms = (time.perf_counter() - t_http_start) * 1000.0
                        except Exception:
                            http_latency_ms = (time.perf_counter() - t_http_start) * 1000.0
                            raise
                if not html:
                    self.circuit_breaker.record_failure(url, "Empty category HTML response", latency_ms=http_latency_ms)
                    probe_resolved = True
                    continue
                self.circuit_breaker.record_success(url, latency_ms=http_latency_ms)
                probe_resolved = True

                sig_cat = inspect.signature(active_scraper.parse_category_page)
                if "category" in sig_cat.parameters:
                    products = active_scraper.parse_category_page(html, category=category_name)
                else:
                    products = active_scraper.parse_category_page(html)
                stats["scanned_categories"] += 1
                cat_notify_restock = bool(cat_item.get("notify_restock", self.notify_on_restock_categories)) if isinstance(cat_item, dict) else self.notify_on_restock_categories
                for prod in products:
                    self._process_product(
                        prod,
                        category=category_name,
                        stats=stats,
                        notify_restock=cat_notify_restock,
                    )
            except Exception as e:
                err_str = str(e).lower()
                is_paginated_404 = ("404" in err_str and any(p in url.lower() for p in ["pi=", "page=", "sayfa=", "p="]))
                if is_paginated_404:
                    probe_resolved = True
                    logger.debug(f"[{store_label}] Kategori sayfa sonuna ulasildi (404 Not Found): {url}")
                else:
                    self._record_circuit_breaker_error(url, e, latency_ms=http_latency_ms)
                    probe_resolved = True
                    if any(k in err_str for k in ["bakim", "403", "503", "koruma", "cloudflare"]):
                        self.ui.log_warning(f"[{store_label}] Site gecici koruma/Cloudflare modunda oldugu icin atlandi: {category_name or url}")
                    else:
                        self.ui.log_error(f"[{store_label}] Kategori taranirken hata olustu ({url}): {e}")
                    stats["errors"] += 1
            finally:
                if is_probe and not probe_resolved:
                    self.circuit_breaker.release_probe(url)
                    probe_resolved = True
                self._apply_jitter()

        # 2. Direct Product Detail Pages (Interleaved across stores)
        for prod_item in interleaved_products:
            url = prod_item.get("url") if isinstance(prod_item, dict) else str(prod_item)
            category_name = prod_item.get("category", "") if isinstance(prod_item, dict) else ""
            notify_restock = bool(prod_item.get("notify_restock", False)) if isinstance(prod_item, dict) else False
            if not url:
                continue

            current_target_idx += 1
            store_label = self.get_store_label(url)

            self.ui.update_progress(
                store=store_label,
                target_name=f"Ozel: {category_name or 'Urun'}",
                current=current_target_idx,
                total=total_targets,
                product_count=self._get_product_count(),
            )

            allowed, reason, is_probe = self.circuit_breaker.can_request(url)
            if not allowed:
                logger.debug(f"[{store_label}] Devre kesici aktif ({reason}), ozel urun atlandi: {category_name or url}")
                continue

            probe_resolved = False
            http_latency_ms = 0.0
            sem_wait_ms = 0.0
            try:
                active_scraper = self.get_scraper_for_url(url)
                c_dom = DomainCircuitBreaker.canonical_domain(url)
                sem = self.get_domain_limiter(c_dom)
                t_sem_start = time.perf_counter()
                with self.global_limiter.acquire_sync_context(priority=1):
                    with sem.acquire_sync_context(priority=1):
                        sem_wait_ms = (time.perf_counter() - t_sem_start) * 1000.0
                        t_http_start = time.perf_counter()
                        try:
                            html = active_scraper.fetch_html(url)
                            http_latency_ms = (time.perf_counter() - t_http_start) * 1000.0
                        except Exception:
                            http_latency_ms = (time.perf_counter() - t_http_start) * 1000.0
                            raise
                if not html:
                    self.circuit_breaker.record_failure(url, "Empty product HTML", latency_ms=http_latency_ms)
                    probe_resolved = True
                    continue
                self.circuit_breaker.record_success(url, latency_ms=http_latency_ms)
                probe_resolved = True

                prod = active_scraper.parse_product_page(html, url=url)
                if prod:
                    if hasattr(self, "detail_cache") and getattr(prod, "effective_price", 0) > 0:
                        self.detail_cache.put(url, prod, store=store_label)
                    self._process_product(
                        prod,
                        category=category_name,
                        stats=stats,
                        notify_restock=notify_restock,
                        is_detail_page=True,
                    )
                else:
                    self.circuit_breaker.record_failure(url, "Product parse error", latency_ms=http_latency_ms, is_parser_error=True)
            except Exception as e:
                self._record_circuit_breaker_error(url, e, latency_ms=http_latency_ms)
                probe_resolved = True
                if any(k in str(e).lower() for k in ["bakim", "403", "503", "koruma", "cloudflare"]):
                    self.ui.log_warning(f"[{store_label}] Urun sayfasi gecici koruma/CAPTCHA modunda oldugu icin atlandi: {category_name or url}")
                else:
                    self.ui.log_error(f"[{store_label}] Urun sayfasi taranirken hata olustu ({url}): {e}")
                stats["errors"] += 1
            finally:
                if is_probe and not probe_resolved:
                    self.circuit_breaker.release_probe(url)
                    probe_resolved = True
                self._apply_jitter()

        self.ui.clear_progress()

        # If this was a baseline seeding run, finalize and switch off baseline flag
        if was_baseline:
            logger.info(
                f"{stats['new_products']} ürün taban fiyat olarak kaydedildi. "
                "Sonraki döngülerde yeni ürün ve indirim bildirimleri aktif olacak."
            )
            self.is_baseline_run = False

        if not was_baseline and getattr(self, "notify_on_catalog_update", False) and stats.get("new_products", 0) > 0 and self.notifier.is_configured():
            try:
                cat_counts = self.db.get_category_counts() if hasattr(self.db, "get_category_counts") else None
                self.notifier.send_catalog_update(
                    new_count=stats["new_products"],
                    total_count=self._get_product_count(),
                    stores=self._get_configured_and_active_stores(),
                    category_breakdown=cat_counts,
                )
            except Exception as e:
                logger.debug(f"Katalog güncelleme bildirimi gönderilemedi: {e}")

        if not was_baseline:
            try:
                self.inspect_priority_coupons(batch_size=15)
            except Exception as e:
                logger.debug(f"Kupon arka plan kontrol hatası: {e}")

        if hasattr(self, "_unchanged_urls") and self._unchanged_urls:
            try:
                self.db.batch_update_last_checked(list(self._unchanged_urls))
            except Exception as e:
                logger.debug(f"Toplu son kontrol güncelleme hatası: {e}")
            self._unchanged_urls.clear()

        elapsed = time.time() - cycle_start
        stats["duration_seconds"] = round(elapsed, 2)
        self.last_cycle_duration = elapsed
        self.ui.last_duration = elapsed

        # Write status file for non-CMD / background inspection
        try:
            with open("durum.txt", "w", encoding="utf-8") as f:
                f.write(
                    f"Son Tarama: {time.strftime('%Y-%m-%d %H:%M:%S')}\n"
                    f"Tarama Süresi: {elapsed:.1f} saniye\n"
                    f"Durum: AKTİF (Çalışıyor)\n"
                    f"Kayıtlı Ürün: {self._get_product_count()}\n"
                    f"Son İndirim Sayısı: {stats['price_drops']}\n"
                    f"Son Hata Sayısı: {stats['errors']}\n"
                )
        except Exception:
            pass

        return stats

    
    def is_gaming_mode_active(self) -> bool:
        """Checks whether gaming bandwidth protection mode is currently active."""
        return time.time() < self.gaming_mode_until

    def set_gaming_mode(self, duration_minutes: int = 60) -> float:
        """Enables gaming mode: suspends heavy catalog scans to reserve 100% bandwidth for low-ping gaming."""
        self.gaming_mode_until = time.time() + (duration_minutes * 60)
        logger.info(f"[OYUN MODU AKTIF] Bot {duration_minutes} dakika boyunca sessiz/VIP moduna alindi.")
        return self.gaming_mode_until

    def clear_gaming_mode(self) -> None:
        """Disables gaming mode and returns bot to full scanning mode."""
        self.gaming_mode_until = 0.0
        logger.info("[OYUN MODU KAPATILDI] Bot normal tam tarama moduna dondu.")

    def get_gaming_mode_remaining_seconds(self) -> int:
        """Returns remaining seconds for gaming mode, or 0 if inactive."""
        if not self.is_gaming_mode_active():
            return 0
        return max(0, int(self.gaming_mode_until - time.time()))

    async def run_cycle_async(self, max_concurrency_per_domain: int = 2) -> Dict[str, int]:
        """
        Executes a single end-to-end scanning cycle asynchronously (v2 Turbo Engine):
        - Scrapes configured category and direct product pages concurrently across stores.
        - Limits concurrency per retail domain using asyncio.Semaphore to avoid rate-limiting.
        - Safely serializes database updates using asyncio.Lock.
        - Isolates errors so a single retail failure does not abort other store scans.
        - Returns execution statistics dictionary.
        """
        cycle_start = time.time()
        stats: Dict[str, Any] = {
            "scanned_categories": 0,
            "scanned_products": 0,
            "price_drops": 0,
            "new_products": 0,
            "restocks": 0,
            "errors": 0,
            "duration_seconds": 0.0,
        }

        was_baseline = self.is_baseline_run
        self._cycle_seen_prices.clear()

        if self.is_gaming_mode_active():
            rem = (self.get_gaming_mode_remaining_seconds() + 59) // 60
            logger.info(
                f"[OYUN MODU AKTIF - {rem} dk kaldi] Ag trafigi PUBG/oyun icin korumada. "
                f"Agir kategori taramasi askiya alindi, yalnizca VIP hedefler kontrol ediliyor."
            )
            vip_stats = await self.run_vip_fastlane_async()
            stats["duration_seconds"] = time.time() - cycle_start
            stats["scanned_products"] = vip_stats.get("scanned", 0)
            stats["price_drops"] = vip_stats.get("drops", 0)
            stats["errors"] = vip_stats.get("errors", 0)
            return stats

        # High-performance in-memory product cache for O(1) lookups
        try:
            all_prods = self.db.get_all_products()
            self._product_cache = {p["url"]: dict(p) for p in all_prods}
        except Exception:
            self._product_cache = {}
        cached_product_count = len(self._product_cache)

        if not hasattr(self, "executor") or self.executor is None or getattr(self.executor, "_shutdown", False):
            from concurrent.futures import ThreadPoolExecutor
            self.executor = ThreadPoolExecutor(max_workers=128, thread_name_prefix="ScraperWorker")
        executor = self.executor
        loop = asyncio.get_running_loop()
        self._unchanged_urls = []

        try:
            from curl_cffi.requests import AsyncSession
            have_curl_async = True
        except ImportError:
            have_curl_async = False
            AsyncSession = None

        domain_sessions: Dict[str, Any] = {}

        def _get_session_for_domain(dom: str) -> Optional[Any]:
            # Always return None in catalog scanning cycles.
            # Delegating via asyncio.to_thread to each scraper's dedicated thread-local curl_cffi session
            # ensures independent TLS handshakes, separate browser fingerprints, and automatic profile rotation.
            # This completely avoids HTTP/2 single-socket multiplexing WAF triggers (Cloudflare 403 / Amazon 503).
            return None

        domain_semaphores: Dict[str, asyncio.Semaphore] = {}
        known_retailers = [
            "hepsiburada.com", "vatanbilgisayar.com", "incehesap.com",
            "itopya.com", "gaming.gen.tr", "tebilon.com", "sinerji.gen.tr",
            "amazon.com.tr", "mediamarkt.com.tr", "teknosa.com"
        ]
        total_cap = sum(self._get_domain_limit(d) for d in known_retailers)
        global_concurrency = getattr(self, "global_concurrency_limit", max(50, total_cap))
        if hasattr(self, "global_limiter") and self.global_limiter:
            global_semaphore = self.global_limiter
        else:
            global_semaphore = UnifiedConcurrencyLimiter("global", capacity=global_concurrency)
            self.global_limiter = global_semaphore

        def _get_domain(u: str) -> str:
            return DomainCircuitBreaker.canonical_domain(u)

        def _get_domain_limit(d: str) -> int:
            if "hepsiburada" in d:
                return 8
            if "amazon" in d:
                return 1
            if "incehesap" in d:
                return 6
            if "vatan" in d:
                return 10
            if "mediamarkt" in d:
                return 3
            if "itopya" in d:
                return 4
            if "gaming.gen.tr" in d:
                return 4
            if "tebilon" in d:
                return 4
            if "sinerji" in d:
                return 4
            if "teknosa" in d:
                return 2
            return max(4, max_concurrency_per_domain)

        self.current_cycle += 1
        active_categories = [c for c in self.categories if self.is_target_due(c)]
        active_products = [p for p in self.products if self.is_target_due(p)]
        interleaved_categories = self.interleave_targets(active_categories)
        interleaved_products = self.interleave_targets(active_products)
        domain_cycle_stats = collections.defaultdict(lambda: {"targets_executed": 0, "errors": 0, "had_429": False})
        total_targets = len(interleaved_categories) + len(interleaved_products)
        completed_targets = 0

        async def _scrape_category(cat_item: Any) -> None:
            nonlocal completed_targets, cached_product_count
            url = cat_item.get("url") if isinstance(cat_item, dict) else str(cat_item)
            category_name = cat_item.get("category", "") if isinstance(cat_item, dict) else ""
            if not url:
                return

            domain = _get_domain(url)
            sem = self.get_domain_semaphore(domain)
            store_label = self.get_store_label(url)

            allowed, reason, is_probe = self.circuit_breaker.can_request(url)
            if not allowed:
                logger.debug(f"[{store_label}] Devre kesici aktif ({reason}), kategori atlandi: {category_name or url}")
                completed_targets += 1
                self.ui.update_progress(
                    store=store_label,
                    target_name=category_name or "Genel Kategori",
                    current=completed_targets,
                    total=total_targets,
                    product_count=cached_product_count + stats.get("new_products", 0),
                )
                return

            probe_resolved = False
            http_latency_ms = 0.0
            sem_wait_ms = 0.0
            if hasattr(self, "concurrency_tracker"):
                self.concurrency_tracker.task_enqueued(domain)

            try:
                active_scraper = self.get_scraper_for_url(url)
                sess = _get_session_for_domain(domain)
                with self.url_flight_guard(url, is_category=True) as acquired:
                    if not acquired:
                        logger.debug(f"[_scrape_category] URL baska bir gorevce cekiliyor, atlandi: {url}")
                        if hasattr(self, "concurrency_tracker"):
                            self.concurrency_tracker.task_aborted(domain)
                        if is_probe and not probe_resolved:
                            self.circuit_breaker.release_probe(url)
                            probe_resolved = True
                        return
                    t_sem_start = time.perf_counter()
                    async with global_semaphore.acquire_context(priority=1):
                        async with sem.acquire_context(priority=1):
                            if not is_probe and self.circuit_breaker.get_domain_state(url) == DomainCircuitBreaker.STATE_OPEN:
                                logger.debug(f"[{store_label}] Devre kesici aktif (OPEN), kategori atlandi: {category_name or url}")
                                if hasattr(self, "concurrency_tracker"):
                                    self.concurrency_tracker.task_aborted(domain)
                                completed_targets += 1
                                self.ui.update_progress(
                                    store=store_label,
                                    target_name=category_name,
                                    current=completed_targets,
                                    total=total_targets,
                                    product_count=cached_product_count + stats.get("new_products", 0),
                                )
                                return
                            sem_wait_ms = (time.perf_counter() - t_sem_start) * 1000.0
                            if hasattr(self, "concurrency_tracker"):
                                self.concurrency_tracker.request_started(domain, sem_wait_ms)
                            t_http_start = time.perf_counter()
                            try:
                                html = await active_scraper.fetch_html_async(url, session=sess)
                                http_latency_ms = (time.perf_counter() - t_http_start) * 1000.0
                                if hasattr(self, "concurrency_tracker"):
                                    self.concurrency_tracker.request_finished(domain, http_latency_ms)
                            except Exception as http_err:
                                http_latency_ms = (time.perf_counter() - t_http_start) * 1000.0
                                is_to = isinstance(http_err, (asyncio.TimeoutError, TimeoutError)) or "timeout" in str(http_err).lower()
                                if hasattr(self, "concurrency_tracker"):
                                    self.concurrency_tracker.request_failed(domain, http_latency_ms, is_timeout=is_to)
                                raise

                if not html:
                    self.circuit_breaker.record_failure(url, "Empty category HTML response", latency_ms=http_latency_ms)
                    probe_resolved = True
                    domain_cycle_stats[domain]["targets_executed"] += 1
                    domain_cycle_stats[domain]["errors"] += 1
                    if hasattr(self, "adaptive_scheduler"):
                        self.adaptive_scheduler.record_result(domain, latency_ms=http_latency_ms, is_success=False)
                    return

                self.circuit_breaker.record_success(url, latency_ms=http_latency_ms)
                probe_resolved = True
                domain_cycle_stats[domain]["targets_executed"] += 1
                if hasattr(self, "adaptive_scheduler"):
                    self.adaptive_scheduler.record_result(domain, latency_ms=http_latency_ms, is_success=True)

                def _parse_cat():
                    sig_cat = inspect.signature(active_scraper.parse_category_page)
                    if "category" in sig_cat.parameters:
                        return active_scraper.parse_category_page(html, category=category_name)
                    return active_scraper.parse_category_page(html)

                products = await loop.run_in_executor(executor, _parse_cat)

                cat_notify_restock = bool(cat_item.get("notify_restock", self.notify_on_restock_categories)) if isinstance(cat_item, dict) else self.notify_on_restock_categories
                stats["scanned_categories"] += 1
                for prod in products:
                    await asyncio.to_thread(
                        self._process_product,
                        prod,
                        category=category_name,
                        stats=stats,
                        notify_restock=cat_notify_restock,
                    )
            except Exception as e:
                err_str = str(e).lower()
                is_paginated_404 = ("404" in err_str and any(p in url.lower() for p in ["pi=", "page=", "sayfa=", "p="]))
                if is_paginated_404:
                    probe_resolved = True
                    logger.debug(f"[{store_label}] Kategori sayfa sonuna ulasildi (404 Not Found): {url}")
                else:
                    self._record_circuit_breaker_error(url, e, latency_ms=http_latency_ms)
                    probe_resolved = True
                    stats["errors"] += 1
                    domain_cycle_stats[domain]["targets_executed"] += 1
                    domain_cycle_stats[domain]["errors"] += 1
                    is_429 = ("429" in err_str or "rate limit" in err_str or getattr(e, "status_code", None) == 429)
                    if is_429:
                        domain_cycle_stats[domain]["had_429"] = True
                    if hasattr(self, "adaptive_scheduler"):
                        self.adaptive_scheduler.record_result(domain, latency_ms=http_latency_ms, is_success=False, is_429=is_429)
                    if any(k in err_str for k in ["bakim", "403", "503", "koruma", "cloudflare"]):
                        self.ui.log_warning(f"[{store_label}] Site gecici koruma/Cloudflare modunda oldugu icin atlandi: {category_name or url}")
                    elif any(k in err_str for k in ["nameresolutionerror", "getaddrinfo", "11002", "failed to resolve", "could not resolve host"]):
                        self.ui.log_warning(f"[{store_label}] Gecici DNS/baglanti yogunlugu nedeniyle atlandi: {category_name or url}")
                    else:
                        self.ui.log_error(f"[{store_label}] Kategori taranirken hata olustu ({url}): {e}")
            finally:
                if is_probe and not probe_resolved:
                    self.circuit_breaker.release_probe(url)
                    probe_resolved = True
                completed_targets += 1
                self.ui.update_progress(
                    store=store_label,
                    target_name=category_name or "Genel Kategori",
                    current=completed_targets,
                    total=total_targets,
                    product_count=cached_product_count + stats.get("new_products", 0),
                )

        async def _scrape_product(prod_item: Any) -> None:
            nonlocal completed_targets, cached_product_count
            url = prod_item.get("url") if isinstance(prod_item, dict) else str(prod_item)
            category_name = prod_item.get("category", "") if isinstance(prod_item, dict) else ""
            notify_restock = bool(prod_item.get("notify_restock", False)) if isinstance(prod_item, dict) else False
            if not url:
                return

            url_lower = url.lower()
            if any(p in url_lower for p in ["/s?", "sayfa=", "?filtreler=", "-fiyatlari/"]) or url_lower.endswith("/s"):
                logger.warning(f"Kategori/Arama linki 'products' altinda tespit edildi ve atlandi: {url}")
                return

            domain = _get_domain(url)
            sem = self.get_domain_semaphore(domain)
            store_label = self.get_store_label(url)

            # Check ProductDetailCache for existing unexpired product detail
            if hasattr(self, "detail_cache"):
                cached_entry = self.detail_cache.get(url)
                if cached_entry is not None and cached_entry.parsed_product:
                    self.detail_cache.record_skipped_fetch()
                    await asyncio.to_thread(
                        self._process_product,
                        cached_entry.parsed_product,
                        category=category_name,
                        stats=stats,
                        notify_restock=notify_restock,
                        is_detail_page=True,
                    )
                    completed_targets += 1
                    self.ui.update_progress(
                        store=store_label,
                        target_name=f"Ozel: {category_name or 'Urun'} (Cache)",
                        current=completed_targets,
                        total=total_targets,
                        product_count=cached_product_count + stats.get("new_products", 0),
                    )
                    return

            allowed, reason, is_probe = self.circuit_breaker.can_request(url)
            if not allowed:
                logger.debug(f"[{store_label}] Devre kesici aktif ({reason}), ozel urun atlandi: {category_name or url}")
                completed_targets += 1
                self.ui.update_progress(
                    store=store_label,
                    target_name=f"Ozel: {category_name or 'Urun'}",
                    current=completed_targets,
                    total=total_targets,
                    product_count=cached_product_count + stats.get("new_products", 0),
                )
                return

            probe_resolved = False
            http_latency_ms = 0.0
            sem_wait_ms = 0.0
            if hasattr(self, "concurrency_tracker"):
                self.concurrency_tracker.task_enqueued(domain)

            try:
                active_scraper = self.get_scraper_for_url(url)
                sess = _get_session_for_domain(domain)
                t_sem_start = time.perf_counter()
                async with global_semaphore.acquire_context(priority=1):
                    async with sem.acquire_context(priority=1):
                        if not is_probe and self.circuit_breaker.get_domain_state(url) == DomainCircuitBreaker.STATE_OPEN:
                            logger.debug(f"[{store_label}] Devre kesici aktif (OPEN), ozel urun atlandi: {category_name or url}")
                            if hasattr(self, "concurrency_tracker"):
                                self.concurrency_tracker.task_aborted(domain)
                            completed_targets += 1
                            self.ui.update_progress(
                                store=store_label,
                                target_name=f"Ozel: {category_name or 'Urun'}",
                                current=completed_targets,
                                total=total_targets,
                                product_count=cached_product_count + stats.get("new_products", 0),
                            )
                            return
                        sem_wait_ms = (time.perf_counter() - t_sem_start) * 1000.0
                        if hasattr(self, "concurrency_tracker"):
                            self.concurrency_tracker.request_started(domain, sem_wait_ms)
                        t_http_start = time.perf_counter()
                        try:
                            html = await active_scraper.fetch_html_async(url, session=sess)
                            http_latency_ms = (time.perf_counter() - t_http_start) * 1000.0
                            if hasattr(self, "concurrency_tracker"):
                                self.concurrency_tracker.request_finished(domain, http_latency_ms)
                        except Exception as http_err:
                            http_latency_ms = (time.perf_counter() - t_http_start) * 1000.0
                            is_to = isinstance(http_err, (asyncio.TimeoutError, TimeoutError)) or "timeout" in str(http_err).lower()
                            if hasattr(self, "concurrency_tracker"):
                                self.concurrency_tracker.request_failed(domain, http_latency_ms, is_timeout=is_to)
                            raise

                if not html:
                    self.circuit_breaker.record_failure(url, "Empty product HTML", latency_ms=http_latency_ms)
                    probe_resolved = True
                    domain_cycle_stats[domain]["targets_executed"] += 1
                    domain_cycle_stats[domain]["errors"] += 1
                    if hasattr(self, "adaptive_scheduler"):
                        self.adaptive_scheduler.record_result(domain, latency_ms=http_latency_ms, is_success=False)
                    return

                self.circuit_breaker.record_success(url, latency_ms=http_latency_ms)
                probe_resolved = True
                domain_cycle_stats[domain]["targets_executed"] += 1
                if hasattr(self, "adaptive_scheduler"):
                    self.adaptive_scheduler.record_result(domain, latency_ms=http_latency_ms, is_success=True)

                def _parse_prod():
                    return active_scraper.parse_product_page(html, url=url) if html else None

                prod = await loop.run_in_executor(executor, _parse_prod)

                if prod:
                    if hasattr(self, "detail_cache") and getattr(prod, "effective_price", 0) > 0:
                        self.detail_cache.put(url, prod, store=store_label)
                    await asyncio.to_thread(
                        self._process_product,
                        prod,
                        category=category_name,
                        stats=stats,
                        notify_restock=notify_restock,
                        is_detail_page=True,
                    )
                else:
                    self.circuit_breaker.record_failure(url, "Product parse error (no product returned)", latency_ms=http_latency_ms, is_parser_error=True)
            except Exception as e:
                self._record_circuit_breaker_error(url, e, latency_ms=http_latency_ms)
                probe_resolved = True
                stats["errors"] += 1
                domain_cycle_stats[domain]["targets_executed"] += 1
                domain_cycle_stats[domain]["errors"] += 1
                err_str = str(e).lower()
                is_429 = ("429" in err_str or "rate limit" in err_str or getattr(e, "status_code", None) == 429)
                if is_429:
                    domain_cycle_stats[domain]["had_429"] = True
                if hasattr(self, "adaptive_scheduler"):
                    self.adaptive_scheduler.record_result(domain, latency_ms=http_latency_ms, is_success=False, is_429=is_429)
                if any(k in err_str for k in ["bakim", "403", "503", "koruma", "cloudflare"]):
                    self.ui.log_warning(f"[{store_label}] Urun sayfasi gecici koruma/503 modunda oldugu icin atlandi: {category_name or url}")
                elif any(k in err_str for k in ["nameresolutionerror", "getaddrinfo", "11002", "failed to resolve", "could not resolve host"]):
                    self.ui.log_warning(f"[{store_label}] Gecici DNS/baglanti yogunlugu nedeniyle atlandi: {category_name or url}")
                else:
                    self.ui.log_error(f"[{store_label}] Urun sayfasi taranirken hata olustu ({url}): {e}")
            finally:
                if is_probe and not probe_resolved:
                    self.circuit_breaker.release_probe(url)
                    probe_resolved = True
                completed_targets += 1
                self.ui.update_progress(
                    store=store_label,
                    target_name=f"Ozel: {category_name or 'Urun'}",
                    current=completed_targets,
                    total=total_targets,
                    product_count=cached_product_count + stats.get("new_products", 0),
                )

        t_tasks_start = time.perf_counter()
        t_cat_start = time.perf_counter()
        category_tasks = [asyncio.create_task(_scrape_category(c)) for c in interleaved_categories]
        t_prod_start = time.perf_counter()
        product_tasks = [asyncio.create_task(_scrape_product(p)) for p in interleaved_products]
        all_tasks = category_tasks + product_tasks

        try:
            if all_tasks:
                batch_flush_threshold = 20
                for fut in asyncio.as_completed(all_tasks):
                    t_proc_start = time.perf_counter()
                    try:
                        await fut
                    except Exception as e:
                        logger.debug(f"Görev istisnası: {e}")
                    proc_latency_ms = (time.perf_counter() - t_proc_start) * 1000.0
                    if hasattr(self, "concurrency_tracker"):
                        self.concurrency_tracker.record_processing_latency(proc_latency_ms)

                    # Progressive batch update of unchanged URLs
                    flush_batch = None
                    with getattr(self, "_state_lock", threading.RLock()):
                        if hasattr(self, "_unchanged_urls") and len(self._unchanged_urls) >= batch_flush_threshold:
                            flush_batch = list(self._unchanged_urls)
                            self._unchanged_urls.clear()
                    if flush_batch:
                        try:
                            await loop.run_in_executor(executor, self.db.batch_update_last_checked, flush_batch)
                        except Exception as e:
                            logger.debug(f"Aşamalı son kontrol güncelleme hatası: {e}")

            # Final flush of any remaining unchanged URLs
            flush_batch = None
            with getattr(self, "_state_lock", threading.RLock()):
                if hasattr(self, "_unchanged_urls") and self._unchanged_urls:
                    flush_batch = list(self._unchanged_urls)
                    self._unchanged_urls.clear()
            if flush_batch:
                try:
                    await loop.run_in_executor(executor, self.db.batch_update_last_checked, flush_batch)
                except Exception as e:
                    logger.debug(f"Son kontrol güncelleme hatası: {e}")
        finally:
            for d_sess in list(domain_sessions.values()):
                if d_sess is not None and hasattr(d_sess, "close"):
                    try:
                        await d_sess.close()
                    except Exception:
                        pass
            domain_sessions.clear()

        # Post-cycle adaptive scheduler and backoff evaluation
        if hasattr(self, "adaptive_scheduler"):
            for d, d_info in domain_cycle_stats.items():
                targets_ran = d_info["targets_executed"]
                had_err = d_info["errors"] > 0
                had_429 = d_info["had_429"]
                self.adaptive_scheduler.mark_domain_cycle_completed(
                    domain=d,
                    cycle_had_errors=had_err,
                    cycle_had_429=had_429,
                    targets_executed=targets_ran,
                )
                if targets_ran > 0 and not had_err and not had_429:
                    self.circuit_breaker.reset_consecutive_429(d)

        cycle_duration = time.time() - cycle_start
        if hasattr(self, "concurrency_tracker"):
            self.concurrency_tracker.record_cycle_timings(
                cycle_duration_sec=cycle_duration,
                category_duration_sec=(time.perf_counter() - t_cat_start) if category_tasks else 0.0,
                product_duration_sec=(time.perf_counter() - t_prod_start) if product_tasks else 0.0,
            )

        self.ui.clear_progress()

        if was_baseline:
            logger.info(
                f"{stats['new_products']} ürün taban fiyat olarak kaydedildi. "
                "Sonraki döngülerde yeni ürün ve indirim bildirimleri aktif olacak."
            )
            self.is_baseline_run = False

        if not was_baseline and getattr(self, "notify_on_catalog_update", False) and stats.get("new_products", 0) > 0 and self.notifier.is_configured():
            try:
                cat_counts = self.db.get_category_counts() if hasattr(self.db, "get_category_counts") else None
                self.notifier.send_catalog_update(
                    new_count=stats["new_products"],
                    total_count=self._get_product_count(),
                    stores=self._get_configured_and_active_stores(),
                    category_breakdown=cat_counts,
                )
            except Exception as e:
                logger.debug(f"Katalog güncelleme bildirimi gönderilemedi: {e}")

        if hasattr(self, "_unchanged_urls") and self._unchanged_urls:
            try:
                self.db.batch_update_last_checked(list(self._unchanged_urls))
            except Exception as e:
                logger.debug(f"Toplu son kontrol güncelleme hatası: {e}")
            self._unchanged_urls.clear()

        elapsed = time.time() - cycle_start
        stats["duration_seconds"] = round(elapsed, 2)
        self.last_cycle_duration = elapsed
        self.ui.last_duration = elapsed

        if not was_baseline:
            try:
                bg_task = asyncio.create_task(asyncio.to_thread(self.inspect_priority_coupons, 15))
                if not hasattr(self, "_bg_tasks"):
                    self._bg_tasks = set()
                self._bg_tasks.add(bg_task)
                bg_task.add_done_callback(self._bg_tasks.discard)
            except Exception as e:
                logger.debug(f"Kupon arka plan kontrol hatası: {e}")

        try:
            durum_dir = os.path.dirname(os.path.abspath(self.config_path)) if getattr(self, "config_path", None) else str(Path(__file__).resolve().parent)
            durum_path = os.path.join(durum_dir, "durum.txt")
            with open(durum_path, "w", encoding="utf-8") as f:
                f.write(
                    f"Son Tarama: {time.strftime('%Y-%m-%d %H:%M:%S')}\n"
                    f"Tarama Süresi: {elapsed:.1f} saniye\n"
                    f"Durum: AKTİF (Çalışıyor - v3 Async Turbo + VIP Hızlı Şerit)\n"
                    f"Kayıtlı Ürün: {self._get_product_count()}\n"
                    f"Son İndirim Sayısı: {stats['price_drops']}\n"
                    f"Son Hata Sayısı: {stats['errors']}\n"
                )
        except Exception:
            pass

        return stats

    def get_vip_targets(self) -> List[Dict[str, Any]]:
        """
        Returns VIP sniper targets that should be scanned during the fast-lane interval:
        - Products with 'vip': True or 'priority': True in config.
        - Specific high-priority hardware items (e.g. 9800x3d, 7800x3d, 5090, wooting, tenz).
        - Direct user-configured target sniping URLs.
        """
        vip_targets = []
        seen_urls = set()
        p_kws = [k.lower() for k in getattr(self, "priority_keywords", [])]
        t_kws = [t.get("keyword", "").lower() for t in getattr(self, "target_alerts", []) if t.get("keyword")]
        all_vip_kws = set(p_kws + t_kws + ["9800x3d", "7800x3d", "rtx-5090", "rtx5090", "5080", "wooting", "tenz", "bundle", "b0gtmzsxn1"])

        for p in self.products:
            p_dict = p if isinstance(p, dict) else {"url": str(p)}
            url = p_dict.get("url", "")
            if not url or url in seen_urls:
                continue
            is_vip = bool(p_dict.get("vip", False)) or bool(p_dict.get("priority", False))
            u_lower = url.lower()
            if is_vip or any(kw in u_lower for kw in all_vip_kws):
                vip_targets.append(p_dict)
                seen_urls.add(url)
        return vip_targets

    async def run_vip_fastlane_async(self) -> Dict[str, Any]:
        """
        VIP Priority Fast-Lane:
        Instantly scrapes VIP sniper targets concurrently using shared domain semaphores
        and URL-level flight guards without colliding with main category crawl tasks.
        """
        targets = self.get_vip_targets()
        if not targets:
            return {"scanned": 0, "drops": 0, "errors": 0, "cb_skipped": 0, "url_skipped": 0, "successful": 0}

        stats: Dict[str, Any] = {
            "scanned": 0,
            "drops": 0,
            "errors": 0,
            "cb_skipped": 0,
            "url_skipped": 0,
            "successful": 0,
        }

        t0 = time.time()
        try:
            from curl_cffi.requests import AsyncSession
            have_curl_async = True
        except ImportError:
            have_curl_async = False
            AsyncSession = None

        domain_sessions: Dict[str, Any] = {}

        def _get_session(u: str) -> Optional[Any]:
            if not have_curl_async or AsyncSession is None:
                return None
            try:
                d = DomainCircuitBreaker.canonical_domain(u)
            except Exception:
                d = "other"
            if d not in domain_sessions:
                try:
                    domain_sessions[d] = AsyncSession(impersonate="chrome131")
                except Exception:
                    try:
                        domain_sessions[d] = AsyncSession()
                    except Exception:
                        domain_sessions[d] = None
            return domain_sessions[d]

        async def _check_target(prod_item: Dict[str, Any]) -> None:
            url = prod_item.get("url", "")
            cat = prod_item.get("category", "VIP")
            if not url:
                return

            # 1. Circuit Breaker Check
            allowed, reason, is_probe = self.circuit_breaker.can_request(url)
            if not allowed:
                logger.debug(f"[VIP Hizli Serit] Devre kesici aktif ({reason}), VIP hedef atlandi: {url}")
                stats["cb_skipped"] += 1
                return

            probe_resolved = False
            http_latency_ms = 0.0
            sem_wait_ms = 0.0
            try:
                # Check for ultra-fresh cache (< 10s) vs intentional sniper bypass
                if hasattr(self, "detail_cache"):
                    cached_entry = self.detail_cache.peek(url)
                    if cached_entry is not None and (self.detail_cache._now() - cached_entry.cached_at) < 10.0 and cached_entry.parsed_product:
                        if is_probe and not probe_resolved:
                            self.circuit_breaker.release_probe(url)
                            probe_resolved = True
                        self.detail_cache.get(url)
                        self.detail_cache.record_skipped_fetch()
                        stats["scanned"] += 1
                        stats["successful"] += 1
                        cycle_stats = {"price_drops": 0, "new_products": 0, "restocks": 0, "scanned_products": 0}
                        self._cycle_seen_prices.pop(cached_entry.parsed_product.url, None)
                        await asyncio.to_thread(
                            self._process_product,
                            cached_entry.parsed_product,
                            category=cat,
                            stats=cycle_stats,
                            notify_restock=True,
                            is_detail_page=True,
                        )
                        stats["drops"] += cycle_stats["price_drops"]
                        return
                    else:
                        self.detail_cache.record_vip_bypass()

                # 2. In-flight URL guard (avoid simultaneous redundant fetches)
                with self.url_flight_guard(url) as acquired:
                    if not acquired:
                        logger.debug(f"[VIP Hizli Serit] URL aktif olarak baska gorevce cekiliyor, atlandi: {url}")
                        if is_probe and not probe_resolved:
                            self.circuit_breaker.release_probe(url)
                            probe_resolved = True
                        stats["url_skipped"] += 1
                        return

                    sess = _get_session(url)
                    active_scraper = self.get_scraper_for_url(url)
                    domain = DomainCircuitBreaker.canonical_domain(url)
                    sem = self.get_domain_semaphore(domain)
                    t_sem_start = time.perf_counter()
                    try:
                        async with self.global_limiter.acquire_context(priority=0):
                            async with sem.acquire_context(priority=0):
                                sem_wait_ms = (time.perf_counter() - t_sem_start) * 1000.0
                                t_http_start = time.perf_counter()
                                try:
                                    html = await active_scraper.fetch_html_async(url, session=sess)
                                    http_latency_ms = (time.perf_counter() - t_http_start) * 1000.0
                                except Exception:
                                    http_latency_ms = (time.perf_counter() - t_http_start) * 1000.0
                                    raise
                    except Exception as sem_err:
                        # Limiter acquire or async fetch failed
                        if is_probe and not probe_resolved:
                            self._record_circuit_breaker_error(url, sem_err, latency_ms=http_latency_ms)
                            probe_resolved = True
                        raise

                    if not html:
                        self.circuit_breaker.record_failure(url, "Empty VIP HTML", latency_ms=http_latency_ms)
                        probe_resolved = True
                        stats["errors"] += 1
                        return

                    self.circuit_breaker.record_success(url, latency_ms=http_latency_ms)
                    probe_resolved = True

                    prod = active_scraper.parse_product_page(html, url=url)
                    if prod:
                        if hasattr(self, "detail_cache") and getattr(prod, "effective_price", 0) > 0:
                            self.detail_cache.put(url, prod, store=domain)
                        stats["scanned"] += 1
                        stats["successful"] += 1
                        cycle_stats = {"price_drops": 0, "new_products": 0, "restocks": 0, "scanned_products": 0}
                        # Allow price re-evaluation for VIP targets during fastlane
                        self._cycle_seen_prices.pop(prod.url, None)
                        await asyncio.to_thread(
                            self._process_product,
                            prod,
                            category=cat,
                            stats=cycle_stats,
                            notify_restock=True,
                            is_detail_page=True,
                        )
                        stats["drops"] += cycle_stats["price_drops"]
                    else:
                        self.circuit_breaker.record_failure(url, "VIP parse error", latency_ms=http_latency_ms, is_parser_error=True)
            except Exception as e:
                if is_probe and not probe_resolved:
                    self._record_circuit_breaker_error(url, e, latency_ms=http_latency_ms)
                    probe_resolved = True
                stats["errors"] += 1
                logger.debug(f"[VIP Hizli Serit] Hata ({url}): {e}")
            finally:
                if is_probe and not probe_resolved:
                    self.circuit_breaker.release_probe(url)
                    probe_resolved = True

        try:
            tasks = [asyncio.create_task(_check_target(t)) for t in targets]
            if tasks:
                await asyncio.gather(*tasks, return_exceptions=True)
        finally:
            for s in list(domain_sessions.values()):
                if s is not None and hasattr(s, "close"):
                    try:
                        await s.close()
                    except Exception:
                        pass
            domain_sessions.clear()

        elapsed = time.time() - t0
        stats["duration_seconds"] = elapsed
        if stats["scanned"] > 0:
            logger.info(
                f"⚡ [VIP Hızlı Şerit] {stats['scanned']} kritik hedef kontrol edildi "
                f"({elapsed:.2f} sn, {stats['drops']} indirim)"
            )
        return stats

    async def run_vip_fastlane_loop(
        self,
        stop_event: asyncio.Event,
        target_interval: float = 20.0,
    ) -> None:
        """
        Independent, decoupled background loop for VIP sniper targets.
        Executes periodically (~20s target interval) regardless of main category crawl state.
        Ensures rapid detection (<20s) of price drops and restocks on high-priority hardware.
        """
        logger.info(f"⚡ [VIP Fastlane Loop] Bağımsız arka plan döngüsü başlatıldı (Hedef: {target_interval}s)")
        with self._vip_lock:
            self._vip_metrics["is_running"] = True
            self._vip_metrics["target_interval_sec"] = target_interval

        last_cycle_time = time.time()
        try:
            while not stop_event.is_set():
                cycle_start = time.time()
                realized_interval = round(cycle_start - last_cycle_time, 2)
                last_cycle_time = cycle_start

                try:
                    stats = await self.run_vip_fastlane_async()
                    now = time.time()
                    duration = round(now - cycle_start, 2)
                    with self._vip_lock:
                        self._vip_metrics["last_cycle_start_at"] = datetime.fromtimestamp(cycle_start).isoformat()
                        self._vip_metrics["last_cycle_end_at"] = datetime.fromtimestamp(now).isoformat()
                        self._vip_metrics["last_duration_sec"] = duration
                        self._vip_metrics["last_interval_sec"] = realized_interval
                        self._vip_metrics["total_cycles"] += 1
                        self._vip_metrics["scanned_products"] += stats.get("scanned", 0)
                        self._vip_metrics["successful_checks"] += stats.get("successful", stats.get("scanned", 0))
                        self._vip_metrics["failed_checks"] += stats.get("errors", 0)
                        self._vip_metrics["circuit_breaker_skipped"] += stats.get("cb_skipped", 0)
                        self._vip_metrics["url_lock_skipped"] += stats.get("url_skipped", 0)
                        self._vip_metrics["last_drops_found"] = stats.get("drops", 0)
                        if stats.get("errors", 0) == 0:
                            self._vip_metrics["last_success_at"] = datetime.fromtimestamp(now).isoformat()
                except asyncio.CancelledError:
                    break
                except Exception as e:
                    logger.error(f"[VIP Fastlane Loop] Beklenmeyen döngü hatası: {e}", exc_info=True)
                    with self._vip_lock:
                        self._vip_metrics["failed_checks"] += 1

                elapsed = time.time() - cycle_start
                sleep_time = max(0.01, target_interval - elapsed)

                try:
                    await asyncio.wait_for(stop_event.wait(), timeout=sleep_time)
                    break
                except asyncio.TimeoutError:
                    pass
                except asyncio.CancelledError:
                    break
        finally:
            with self._vip_lock:
                self._vip_metrics["is_running"] = False
            logger.info("⚡ [VIP Fastlane Loop] Arka plan döngüsü güvenle durduruldu.")

    def start_vip_fastlane(self, stop_event: asyncio.Event, target_interval: float = 20.0) -> Optional[asyncio.Task]:
        """Starts the VIP fastlane background loop if not already running. Guarded against duplicate creation."""
        with self._vip_lock:
            if self._vip_fastlane_task is not None and not self._vip_fastlane_task.done():
                logger.warning("VIP Fastlane görevi zaten çalışıyor, ikinci bir görev başlatılmadı.")
                return self._vip_fastlane_task
            self._vip_metrics["is_running"] = True
            self._vip_metrics["target_interval_sec"] = target_interval
            self._vip_fastlane_task = asyncio.create_task(self.run_vip_fastlane_loop(stop_event, target_interval=target_interval))
            return self._vip_fastlane_task

    def stop_vip_fastlane(self) -> None:
        """Cancels the VIP fastlane background loop."""
        with self._vip_lock:
            if self._vip_fastlane_task is not None and not self._vip_fastlane_task.done():
                self._vip_fastlane_task.cancel()
            self._vip_metrics["is_running"] = False

    async def _scrape_product_async(self, prod_item: Any, stats: Optional[Dict[str, Any]] = None) -> None:
        """
        Scrapes a single product URL asynchronously with ProductDetailCache,
        Circuit Breaker, domain concurrency, and Anti-Phantom processing.
        """
        if stats is None:
            stats = {"scanned_products": 0, "price_drops": 0, "new_products": 0, "restocks": 0, "errors": 0}
        url = prod_item.get("url") if isinstance(prod_item, dict) else str(prod_item)
        category_name = prod_item.get("category", "") if isinstance(prod_item, dict) else ""
        notify_restock = bool(prod_item.get("notify_restock", False)) if isinstance(prod_item, dict) else False
        if not url:
            return

        url_lower = url.lower()
        if any(p in url_lower for p in ["/s?", "sayfa=", "?filtreler=", "-fiyatlari/"]) or url_lower.endswith("/s"):
            return

        domain = DomainCircuitBreaker.canonical_domain(url)
        sem = self.get_domain_semaphore(domain)
        store_label = self.get_store_label(url)

        if hasattr(self, "detail_cache"):
            cached_entry = self.detail_cache.get(url)
            if cached_entry is not None and cached_entry.parsed_product:
                self.detail_cache.record_skipped_fetch()
                await asyncio.to_thread(
                    self._process_product,
                    cached_entry.parsed_product,
                    category=category_name,
                    stats=stats,
                    notify_restock=notify_restock,
                    is_detail_page=True,
                )
                return

        allowed, reason, is_probe = self.circuit_breaker.can_request(url)
        if not allowed:
            return

        probe_resolved = False
        http_latency_ms = 0.0
        sem_wait_ms = 0.0
        try:
            active_scraper = self.get_scraper_for_url(url)
            t_sem_start = time.perf_counter()
            async with self.global_limiter.acquire_context(priority=1):
                async with sem.acquire_context(priority=1):
                    sem_wait_ms = (time.perf_counter() - t_sem_start) * 1000.0
                    t_http_start = time.perf_counter()
                    try:
                        html = await active_scraper.fetch_html_async(url)
                        http_latency_ms = (time.perf_counter() - t_http_start) * 1000.0
                    except Exception:
                        http_latency_ms = (time.perf_counter() - t_http_start) * 1000.0
                        raise

            if not html:
                self.circuit_breaker.record_failure(url, "Empty product HTML", latency_ms=http_latency_ms)
                probe_resolved = True
                return

            self.circuit_breaker.record_success(url, latency_ms=http_latency_ms)
            probe_resolved = True

            prod = active_scraper.parse_product_page(html, url=url) if html else None
            if prod:
                if hasattr(self, "detail_cache") and getattr(prod, "effective_price", 0) > 0:
                    self.detail_cache.put(url, prod, store=store_label)
                await asyncio.to_thread(
                    self._process_product,
                    prod,
                    category=category_name,
                    stats=stats,
                    notify_restock=notify_restock,
                    is_detail_page=True,
                )
            else:
                self.circuit_breaker.record_failure(url, "Product parse error (no product returned)", latency_ms=http_latency_ms, is_parser_error=True)
        except Exception as e:
            self._record_circuit_breaker_error(url, e, latency_ms=http_latency_ms)
            probe_resolved = True
            stats["errors"] = stats.get("errors", 0) + 1
        finally:
            if is_probe and not probe_resolved:
                self.circuit_breaker.release_probe(url)
                probe_resolved = True

    async def _run_forever_async(self, max_cycles: Optional[int] = None) -> None:
        """Runs async polling loop alongside real-time Telegram listener."""
        stop_event = asyncio.Event()
        tg_task = None
        if self.notifier.is_configured():
            tg_task = asyncio.create_task(self.telegram_bot.run_listener_async(stop_event))

        # Start decoupled VIP Fastlane background task
        vip_task = self.start_vip_fastlane(stop_event)

        loop = asyncio.get_running_loop()
        try:
            loop.set_default_executor(self.executor)
        except Exception:
            pass

        cycle_count = 0
        try:
            while max_cycles is None or cycle_count < max_cycles:
                changed_file = self.check_for_code_changes()
                if changed_file:
                    self.ui.clear_progress()
                    self.ui.log_banner(
                        f"🔄 [HOT-RELOAD] '{changed_file}' güncellendi! Bot otomatik yeniden başlatılıyor..."
                    )
                    sys.exit(42)

                cycle_count += 1
                self.current_cycle = cycle_count
                try:
                    self._load_config(self.config_path)
                except Exception as e:
                    logger.warning(f"Yapılandırma dosyası yeniden yüklenirken hata: {e}")
                start_time = time.time()
                self.ui.log_banner(
                    f"Tarama Döngüsü #{cycle_count} Başlatıldı "
                    f"({len(self.categories)} Kategori / {len(self.products)} Özel Ürün)"
                )
                try:
                    stats = await self.run_cycle_async()
                    elapsed = time.time() - start_time
                    db_count = self.db.get_product_count() if hasattr(self, "db") else None
                    self.ui.log_cycle_summary(
                        cycle_num=cycle_count,
                        elapsed=elapsed,
                        products=stats['scanned_products'],
                        drops=stats['price_drops'],
                        errors=stats['errors'],
                        total_db_products=db_count,
                    )
                except Exception as e:
                    logger.error(f"Döngü #{cycle_count} sırasında hata oluştu: {e}", exc_info=True)

                if max_cycles is not None and cycle_count >= max_cycles:
                    break

                sleep_duration = self.get_next_interval()
                vip_checkpoints = set()
                if sleep_duration >= 45:
                    vip_checkpoints.add(int(sleep_duration * 0.66))
                    vip_checkpoints.add(int(sleep_duration * 0.33))
                elif sleep_duration >= 20:
                    vip_checkpoints.add(int(sleep_duration * 0.5))

                for remaining in range(sleep_duration, 0, -1):
                    if stop_event.is_set():
                        break
                    changed_file = self.check_for_code_changes()
                    if changed_file:
                        self.ui.clear_progress()
                        self.ui.log_banner(
                            f"🔄 [HOT-RELOAD] '{changed_file}' güncellendi! Bot otomatik yeniden başlatılıyor..."
                        )
                        sys.exit(42)

                    if remaining in vip_checkpoints:
                        try:
                            await self.run_vip_fastlane_async()
                        except Exception as e:
                            logger.debug(f"VIP Fast-Lane hata: {e}")

                    self.ui.countdown_tick(remaining)
                    await asyncio.sleep(1)
                self.ui.clear_progress()
        finally:
            stop_event.set()
            if hasattr(self, "_vip_fastlane_task") and self._vip_fastlane_task and not self._vip_fastlane_task.done():
                self._vip_fastlane_task.cancel()
                try:
                    await self._vip_fastlane_task
                except (asyncio.CancelledError, Exception):
                    pass
            if tg_task:
                tg_task.cancel()
                try:
                    await tg_task
                except (asyncio.CancelledError, Exception):
                    pass
            for bg_t in list(getattr(self, "_bg_tasks", set())):
                if not bg_t.done():
                    bg_t.cancel()
                    try:
                        await bg_t
                    except (asyncio.CancelledError, Exception):
                        pass
            try:
                self.stop_dashboard()
            except Exception:
                pass
            try:
                self.close_limiters()
            except Exception:
                pass
            if hasattr(self, "executor") and self.executor:
                try:
                    self.executor.shutdown(wait=False, cancel_futures=True)
                except TypeError:
                    self.executor.shutdown(wait=False)
                except Exception:
                    pass

    def run_forever(self, max_cycles: Optional[int] = None, use_async: bool = False) -> None:
        """
        Runs continuous polling loop with interval_seconds sleep between cycles.
        Defaults to high-speed async execution (v2 Async Turbo Engine).
        Gracefully handles exceptions and KeyboardInterrupt.
        """
        mode_label = "v2 AsyncIO Turbo" if use_async else "v1 Sıralı"
        self.ui.log_banner(
            f"Fiyat Alarm Botu döngüsü başlatıldı. Tarama aralığı: {self.interval_seconds} saniye. Motor: {mode_label}"
        )

        if self.notifier.is_configured():
            try:
                active_stores = self._get_configured_and_active_stores()
                self.notifier.send_startup_alert(
                    product_count=self._get_product_count(),
                    interval_seconds=self.interval_seconds,
                    stores=active_stores,
                )
            except Exception as e:
                logger.debug(f"Startup bildirimi gönderilemedi: {e}")

        if use_async:
            if sys.platform == "win32":
                try:
                    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
                except Exception:
                    pass
            try:
                asyncio.run(self._run_forever_async(max_cycles=max_cycles))
            except KeyboardInterrupt:
                self.ui.clear_progress()
                logger.info("Kullanıcı tarafından durduruldu (Ctrl+C). Fiyat Alarm Botu kapatılıyor.")
            finally:
                self.close()
            return

        cycle_count = 0

        try:
            while max_cycles is None or cycle_count < max_cycles:
                changed_file = self.check_for_code_changes()
                if changed_file:
                    self.ui.clear_progress()
                    self.ui.log_banner(
                        f"🔄 [HOT-RELOAD] '{changed_file}' güncellendi! Bot otomatik yeniden başlatılıyor..."
                    )
                    sys.exit(42)

                cycle_count += 1
                try:
                    self._load_config(self.config_path)
                except Exception as e:
                    logger.warning(f"Yapılandırma dosyası yeniden yüklenirken hata: {e}")
                start_time = time.time()
                self.ui.log_banner(
                    f"Tarama Döngüsü #{cycle_count} Başlatıldı "
                    f"({len(self.categories)} Kategori / {len(self.products)} Özel Ürün)"
                )

                try:
                    stats = self.run_cycle()
                    elapsed = time.time() - start_time
                    db_count = self.db.get_product_count() if hasattr(self, "db") else None
                    self.ui.log_cycle_summary(
                        cycle_num=cycle_count,
                        elapsed=elapsed,
                        products=stats['scanned_products'],
                        drops=stats['price_drops'],
                        errors=stats['errors'],
                        total_db_products=db_count,
                    )
                except Exception as e:
                    logger.error(f"Döngü #{cycle_count} sırasında hata oluştu: {e}", exc_info=True)

                if max_cycles is not None and cycle_count >= max_cycles:
                    break

                sleep_duration = self.get_next_interval()
                self.ui.countdown(sleep_duration, check_reload_fn=self.check_for_code_changes)

        except KeyboardInterrupt:
            self.ui.clear_progress()
            logger.info("Kullanıcı tarafından durduruldu (Ctrl+C). Fiyat Alarm Botu kapatılıyor.")
        finally:
            self.close()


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

    if "pytest" not in sys.modules and not os.environ.get("PYTEST_CURRENT_TEST"):
        try:
            log_path = str(Path(__file__).resolve().parent / "bot.log")
            file_handler = RotatingFileHandler(
                log_path, maxBytes=10 * 1024 * 1024, backupCount=3, encoding="utf-8"
            )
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
        help="SQLite veritabanı dosyası yolu (varsayılan: price_tracker.db).",
    )
    parser.add_argument(
        "--sync",
        action="store_true",
        help="v1 sıralı tarama modunu kullanır (varsayılan: v2 AsyncIO Turbo).",
    )
    return parser.parse_args(args)


def disable_windows_quick_edit() -> bool:
    """
    Disables QuickEdit Mode in Windows Console to prevent accidental mouse clicks
    or text selection from freezing the execution of the main AsyncIO event loop.

    Uses GetStdHandle(STD_INPUT_HANDLE) with automatic fallback to the direct
    physical console input buffer ('CONIN$') if stdin is redirected or wrapped.

    Returns:
        bool: True if QuickEdit was successfully disabled or was already disabled;
              False if the console is unavailable, an error occurred, or on non-Windows.
    """
    if sys.platform != "win32":
        return False

    try:
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.windll.kernel32

        # Explicitly configure function prototypes for 64-bit safety & preventing handle truncation
        kernel32.GetStdHandle.argtypes = [wintypes.DWORD]
        kernel32.GetStdHandle.restype = wintypes.HANDLE
        kernel32.GetConsoleMode.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        kernel32.GetConsoleMode.restype = wintypes.BOOL
        kernel32.SetConsoleMode.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel32.SetConsoleMode.restype = wintypes.BOOL
        kernel32.CreateFileW.argtypes = [
            wintypes.LPCWSTR,
            wintypes.DWORD,
            wintypes.DWORD,
            ctypes.c_void_p,
            wintypes.DWORD,
            wintypes.DWORD,
            wintypes.HANDLE,
        ]
        kernel32.CreateFileW.restype = wintypes.HANDLE
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL

        STD_INPUT_HANDLE = wintypes.DWORD(0xFFFFFFF6)  # -10
        INVALID_HANDLE = wintypes.HANDLE(-1).value
        ENABLE_QUICK_EDIT = 0x0040
        ENABLE_EXTENDED_FLAGS = 0x0080

        mode = wintypes.DWORD()
        handle_to_use = None
        needs_close = False

        # 1. Primary attempt: standard input handle
        h_stdin = kernel32.GetStdHandle(STD_INPUT_HANDLE)
        if h_stdin and h_stdin != INVALID_HANDLE and kernel32.GetConsoleMode(h_stdin, ctypes.byref(mode)):
            handle_to_use = h_stdin
            needs_close = False
        else:
            # 2. Fallback attempt: Open physical console input buffer directly ('CONIN$')
            GENERIC_READ = 0x80000000
            GENERIC_WRITE = 0x40000000
            FILE_SHARE_READ = 0x00000001
            FILE_SHARE_WRITE = 0x00000002
            OPEN_EXISTING = 3

            h_conin = kernel32.CreateFileW(
                "CONIN$",
                wintypes.DWORD(GENERIC_READ | GENERIC_WRITE),
                wintypes.DWORD(FILE_SHARE_READ | FILE_SHARE_WRITE),
                None,
                wintypes.DWORD(OPEN_EXISTING),
                wintypes.DWORD(0),
                None,
            )
            if h_conin and h_conin != INVALID_HANDLE:
                if kernel32.GetConsoleMode(h_conin, ctypes.byref(mode)):
                    handle_to_use = h_conin
                    needs_close = True
                else:
                    kernel32.CloseHandle(h_conin)

        if not handle_to_use:
            logger.debug("Windows Console girişi bulunamadı (stdin yönlendirilmiş veya konsol yok). QuickEdit değiştirilmedi.")
            return False

        try:
            # Check if QuickEdit is already disabled
            if not (mode.value & ENABLE_QUICK_EDIT):
                logger.info("Windows Console QuickEdit modu zaten devre dışı (mode: 0x%04X).", mode.value)
                return True

            new_mode = (mode.value & ~ENABLE_QUICK_EDIT) | ENABLE_EXTENDED_FLAGS
            if not kernel32.SetConsoleMode(handle_to_use, wintypes.DWORD(new_mode)):
                err = ctypes.GetLastError()
                logger.warning("Windows Console SetConsoleMode başarısız oldu (hata kodu: %d).", err)
                return False

            # Verify with a follow-up GetConsoleMode
            mode_verify = wintypes.DWORD()
            if kernel32.GetConsoleMode(handle_to_use, ctypes.byref(mode_verify)):
                if mode_verify.value & ENABLE_QUICK_EDIT:
                    logger.warning(
                        "Windows Console QuickEdit devre dışı bırakılamadı (doğrulama başarısız, mode: 0x%04X).",
                        mode_verify.value,
                    )
                    return False
                logger.info(
                    "Windows Console QuickEdit modu başarıyla devre dışı bırakıldı (0x%04X -> 0x%04X).",
                    mode.value,
                    mode_verify.value,
                )
                return True

            logger.info("Windows Console QuickEdit modu devre dışı bırakıldı (SetConsoleMode başarılı).")
            return True
        finally:
            if needs_close and handle_to_use and handle_to_use != INVALID_HANDLE:
                kernel32.CloseHandle(handle_to_use)

    except Exception as e:
        logger.debug(f"QuickEdit modu yapılandırılırken beklenmeyen hata: {e}")
        return False


def main() -> None:
    """CLI entrypoint for running the Fiyat Alarm Botu."""
    setup_colored_logging(level=logging.INFO)
    disable_windows_quick_edit()

    args = parse_args(sys.argv[1:])

    # Supervisor mode check: If executed directly without batch supervisor,
    # wrap in a Python supervisor process so hot-reload works in plain terminal too.
    is_pytest = "pytest" in sys.modules or os.environ.get("PYTEST_CURRENT_TEST") is not None
    is_supervised = os.environ.get("BOT_SUPERVISED") == "1"
    if not is_supervised and not args.single_run and not is_pytest:
        env = os.environ.copy()
        env["BOT_SUPERVISED"] = "1"
        while True:
            try:
                ret = subprocess.call([sys.executable] + sys.argv, env=env)
                if ret == 42:
                    continue
                sys.exit(ret)
            except KeyboardInterrupt:
                sys.exit(0)

    engine = PriceTrackerEngine(config_path=args.config, db_path=args.db)

    if not engine.notifier.is_configured():
        logger.warning(
            "UYARI: Telegram bot yapılandırılmamış (bot_token veya chat_id boş). "
            "Bildirimler gönderilmeyecektir. Yapılandırma için 'python -m fiyat_alarm_botu.setup_telegram' çalıştırın."
        )

    if args.single_run:
        logger.info(f"Tek seferlik tarama modu (--single-run) devrede ({'Sıralı' if args.sync else 'AsyncIO Turbo'}).")
        t0 = time.time()
        try:
            if args.sync:
                stats = engine.run_cycle()
            else:
                if sys.platform == "win32":
                    try:
                        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
                    except Exception:
                        pass
                stats = asyncio.run(engine.run_cycle_async())
            elapsed = stats.get("duration_seconds", time.time() - t0)
            engine.ui.log_cycle_summary(
                cycle_num=1,
                elapsed=elapsed,
                products=stats['scanned_products'],
                drops=stats['price_drops'],
                errors=stats['errors'],
            )
            logger.info(f"Tek seferlik tarama başarıyla tamamlandı (Süre: {elapsed:.1f} sn): {stats}")
        finally:
            engine.close()
    else:
        try:
            engine.run_forever(use_async=not args.sync)
        finally:
            engine.close()


if __name__ == "__main__":
    main()
