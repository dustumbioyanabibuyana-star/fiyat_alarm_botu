import asyncio
"""
Base scraper definitions and shared data models for Fiyat Alarm Botu.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import List, Optional
import re
import urllib3
import warnings
import requests

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
warnings.filterwarnings("ignore", category=urllib3.exceptions.InsecureRequestWarning)


def is_accessory_for_category(title: str, category: str) -> bool:
    """
    Checks if a product is an accessory, whole system, laptop, furniture, or unrelated item
    rather than the primary component or intended system of that category.
    Prevents power cables, brackets, thermal paste, risers, chairs, apparel, and misclassified
    items from polluting database and triggering false-positive alerts.
    """
    if not title:
        return False

    t_lower = title.lower()
    cat_lower = category.lower() if category else ""

    # Universal non-hardware / furniture / lifestyle exclusions
    # These must NEVER pollute any hardware category (Hazır Sistem, GPU, CPU, RAM, Monitör)
    universal_junk_keywords = [
        "koltuk", "chair", "oyuncu koltuğu", "gaming chair", "çalışma koltuğu",
        "oyuncu masası", "gaming desk", "sehpa", "tişört", "t-shirt", "sweatshirt",
        "bardak", "termos", "kupa", "anahtarlık", "figür", "peluş", "bileklik",
        "sırt çantası", "laptop çantası", "mousepad", "mouse pad",
        "kulaklık standı", "kablo tutucu", "bilek desteği", "temizlik kiti",
        "kitap", "book", "guide", "rehber", "kılavuz", "kilavuz", "el kitabı",
        "paperback", "hardcover", "kindle", "cilt", "dergi", "magazine", "manual",
        "yayınları", "yayinlari", "paperback edition", "kindle edition", "hardcover edition", "author", "yazar", "sayfa", "isbn",
        "broşür", "brosur", "poster", "sticker", "çıkartma", "cikartma"
    ]
    for kw in universal_junk_keywords:
        if re.search(r"(?:^|[^\w])" + re.escape(kw) + r"(?:[^\w]|$)", t_lower):
            return True

    # Prebuilt systems / OEM bundles are genuine systems when the category itself is a system category
    if any(s in cat_lower for s in ["hazır sistem", "sistem", "oem"]):
        return False

    if "ekran kart" in cat_lower or "gpu" in cat_lower:
        gpu_accessory_keywords = [
            "kablo", "cable", "12vhpwr", "uzatma kablosu", "modüler kablo", "adaptör", "adapter",
            "bracket", "braket", "tutucu", "dikey ekran kartı", "riser", "destek çıtası",
            "destek aparatı", "stand", "holder", "brace", "termal macun", "thermal paste",
            "thermal pad", "su bloğu", "water block", "backplate", "arka plaka", "fan hub",
            "gamepad", "joystick", "oyun kolu", "kılıf", "çanta", "güç kaynağı", "power supply",
            "psu", "vida seti", "dönüştürücü",
            "laptop", "dizüstü", "notebook", "taşınabilir bilgisayar", "oyun bilgisayarı",
            "hazır sistem", "masaüstü bilgisayar", "gaming pc", "oyuncu bilgisayarı",
            "semruk", "tulpar", "abra", "nitro 16", "legion", "excalibur", "omen", "victus"
        ]
        for kw in gpu_accessory_keywords:
            if re.search(r"(?:^|[^\w])" + re.escape(kw) + r"(?:[^\w]|$)", t_lower):
                return True

    if "ram" in cat_lower or "bellek" in cat_lower:
        is_genuine_ram_kit = bool(re.search(r"\b\d+\s*gb\b", t_lower) and ("ddr" in t_lower or "mhz" in t_lower or "cl" in t_lower))
        ram_exclude = [
            "laptop", "notebook", "dizüstü", "sodimm", "so-dimm", "anakart", "motherboard",
            "kasa", "kablo", "işlemci soğutucu", "sıvı soğutucu", "cpu cooler", "mini pc", "adaptör",
            "gamepad", "oyun kolu"
        ]
        if not is_genuine_ram_kit:
            ram_exclude.extend(["soğutucu", "cooler", "heatsink", "ram soğutucu"])

        for kw in ram_exclude:
            if re.search(r"(?:^|[^\w])" + re.escape(kw) + r"(?:[^\w]|$)", t_lower):
                return True

    if "işlemci" in cat_lower or "cpu" in cat_lower:
        cpu_exclude = [
            "soğutucu", "cooler", "termal", "thermal", "fan", "braket",
            "bracket", "kablo", "anakart", "motherboard", "kasa"
        ]
        for kw in cpu_exclude:
            if re.search(r"(?:^|[^\w])" + re.escape(kw) + r"(?:[^\w]|$)", t_lower):
                return True

    return False


def is_pure_cpu(title: str, target_keyword: str = "") -> bool:
    """
    Validates whether a title is strictly a standalone processor (CPU),
    and NOT a prebuilt PC, bundle, liquid cooler, case, fan, or accessory.
    Specifically guards high-demand CPUs like 7800X3D and 9800X3D.
    """
    if not title:
        return False
    t_lower = title.lower()

    if target_keyword:
        kw = target_keyword.lower().strip()
        if kw not in t_lower:
            return False

    # Negative terms that disqualify the listing from being a pure CPU
    cpu_junk_keywords = [
        "hazır sistem", "hazir sistem", "oem paket", "oem sistem", "oyun bilgisayarı",
        "oyuncu bilgisayarı", "gaming pc", "masaüstü pc", "masaüstü bilgisayar",
        "sıvı soğutma", "sivi sogutma", "sıvı soğutucu", "sivi sogutucu",
        "hava soğutma", "işlemci soğutucu", "cpu cooler", "liquid cooler",
        "cooler master", "thermalright", "corsair", "deepcool", "nzxt", "arctic",
        "fan", "kasa", "case", "anakart", "motherboard", "bundle", "set",
        "termal macun", "thermal paste", "braket", "bracket", "montaj",
        "kitap", "book", "guide", "rehber", "kılavuz", "kilavuz", "el kitabı",
        "paperback", "hardcover", "kindle", "cilt", "dergi", "magazine", "manual",
        "yayınları", "yayinlari", "poster", "sticker", "beyond the specs"
    ]
    for junk in cpu_junk_keywords:
        if re.search(r"(?:^|[^\w])" + re.escape(junk) + r"(?:[^\w]|$)", t_lower):
            return False

    return True


@dataclass
class ParsedProduct:
    """Represents a product parsed from a retail website."""
    url: str
    title: str
    normal_price: float
    campaign_price: Optional[float] = None
    campaign_name: Optional[str] = None
    is_in_stock: bool = True
    seller: Optional[str] = None
    coupon_discount: Optional[float] = None
    coupon_description: Optional[str] = None

    @property
    def effective_price(self) -> float:
        """Returns campaign_price (or normal_price) minus any coupon_discount."""
        base = self.campaign_price if (self.campaign_price is not None and self.campaign_price > 0) else self.normal_price
        discount = self.coupon_discount if (self.coupon_discount is not None and self.coupon_discount > 0) else 0.0
        return max(0.0, base - discount)


def is_scraper_mocked(scraper: Any) -> bool:
    """Helper to detect if a scraper or its session/fetch_html has been patched by unittest.mock."""
    try:
        from unittest.mock import Mock
        for attr in ["fetch_html", "fetch_html_async"]:
            val = getattr(scraper, attr, None)
            if isinstance(val, Mock) or hasattr(val, "mock") or hasattr(val, "return_value") or hasattr(val, "side_effect"):
                return True
        sess = getattr(scraper, "session", None)
        if sess is not None:
            get_fn = getattr(sess, "get", None)
            if isinstance(get_fn, Mock) or hasattr(get_fn, "mock") or hasattr(get_fn, "return_value") or hasattr(get_fn, "side_effect"):
                return True
    except Exception:
        pass
    return False


class BaseScraper(ABC):
    """Abstract base class for all store-specific scrapers."""

    DEFAULT_HEADERS = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/124.0.0.0 Safari/537.36"
        ),
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
        "Accept-Language": "tr-TR,tr;q=0.9,en-US;q=0.8,en;q=0.7",
        "DNT": "1",
        "Upgrade-Insecure-Requests": "1",
    }

    def __init__(self, session: Optional[requests.Session] = None) -> None:
        self.session = session or requests.Session()

    def fetch_html(self, url: str, headers: Optional[dict] = None) -> str:
        """Fetches raw HTML string from a URL with dynamic stealth referer and client hints."""
        dynamic_ref = get_dynamic_referer(url)
        stealth_headers = {
            **self.DEFAULT_HEADERS,
            "Referer": dynamic_ref,
            "Sec-Ch-Ua": '"Chromium";v="131", "Google Chrome";v="131", "Not_A Brand";v="24"',
            "Sec-Ch-Ua-Mobile": "?0",
            "Sec-Ch-Ua-Platform": '"Windows"',
            "Sec-Fetch-Dest": "document",
            "Sec-Fetch-Mode": "navigate",
            "Sec-Fetch-Site": "same-origin",
            "Sec-Fetch-User": "?1",
            **(headers or {}),
        }
        resp = self.session.get(url, headers=stealth_headers, timeout=12)
        resp.raise_for_status()
        return resp.text

    async def fetch_html_async(self, url: str, session: Optional[Any] = None, headers: Optional[dict] = None) -> str:
        """
        Asynchronously fetches raw HTML string from a URL.
        Falls back to synchronous fetch_html in a worker thread so that retailer-specific anti-bot,
        thread-local session handling, and profile rotation remain 100% active and uncorrupted.
        """
        return await asyncio.to_thread(self.fetch_html, url, headers=headers)

    @abstractmethod
    def parse_category_page(self, html: str) -> List[ParsedProduct]:
        """Parses a category or listing page HTML and returns all product cards."""
        raise NotImplementedError

    @abstractmethod
    def parse_product_page(self, html: str, url: str) -> Optional[ParsedProduct]:
        """Parses a single product detail page HTML and returns a ParsedProduct, or None if invalid."""
        raise NotImplementedError

    @abstractmethod
    def clean_price(self, price_str: str) -> float:
        """Cleans and parses a Turkish retail price string into float."""
        raise NotImplementedError

import time
import random
import urllib.parse
from typing import Dict, Tuple, Optional
import threading

class DomainCircuitBreaker:
    """
    Thread-safe circuit breaker preventing bot bans by enforcing soft backoff cooldowns
    when anti-bot challenges (403, 429, CAPTCHA) are detected on a retail domain.
    """
    _instance = None
    _lock = threading.Lock()

    def __new__(cls):
        with cls._lock:
            if cls._instance is None:
                cls._instance = super(DomainCircuitBreaker, cls).__new__(cls)
                cls._instance._domain_failures = {}
                cls._instance._domain_cooldowns = {}
        return cls._instance

    def record_success(self, domain: str) -> None:
        """Resets failure counter on successful page retrieval."""
        with self._lock:
            self._domain_failures[domain] = 0
            self._domain_cooldowns.pop(domain, None)

    def record_failure(self, domain: str, error_msg_or_status: str, cooldown_seconds: int = 45) -> bool:
        """
        Records a challenge or rate-limit. If threshold (2 failures) is met,
        opens circuit and trips cooldown.
        Returns True if circuit tripped.
        """
        with self._lock:
            count = self._domain_failures.get(domain, 0) + 1
            self._domain_failures[domain] = count
            if count >= 2:
                until = time.time() + cooldown_seconds
                self._domain_cooldowns[domain] = until
                return True
            return False

    def is_available(self, domain: str) -> Tuple[bool, int]:
        """
        Checks if domain is healthy or in cooldown.
        Returns (is_available, remaining_cooldown_seconds).
        """
        with self._lock:
            cooldown_until = self._domain_cooldowns.get(domain, 0.0)
            now = time.time()
            if now < cooldown_until:
                remaining = int(cooldown_until - now) + 1
                return False, remaining
            if domain in self._domain_cooldowns:
                self._domain_cooldowns.pop(domain, None)
                self._domain_failures[domain] = 0
            return True, 0


def get_dynamic_referer(target_url: str) -> str:
    """
    Generates realistic, organic HTTP Referer headers mimicking natural human navigation
    (e.g., coming from Google search or the retailer's homepage).
    """
    try:
        parsed = urllib.parse.urlparse(target_url)
        domain = parsed.netloc.lower()
        if not domain:
            return "https://www.google.com.tr/"

        # Extract search keywords if available
        qs = urllib.parse.parse_qs(parsed.query)
        kw = qs.get("k", [""])[0] or qs.get("q", [""])[0] or ""

        # 40% probability: Google Search referer
        if random.random() < 0.40 and kw:
            clean_kw = urllib.parse.quote_plus(kw)
            return f"https://www.google.com.tr/search?q={clean_kw}"

        # 40% probability: Retailer root homepage
        if random.random() < 0.70:
            return f"{parsed.scheme}://{domain}/"

        # 20% probability: Category or search listing
        return f"{parsed.scheme}://{domain}/"
    except Exception:
        return "https://www.google.com.tr/"

