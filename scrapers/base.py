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
        "kulaklık standı", "kablo tutucu", "bilek desteği", "temizlik kiti"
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

    @property
    def effective_price(self) -> float:
        """Returns campaign_price if present and > 0, otherwise normal_price."""
        if self.campaign_price is not None and self.campaign_price > 0:
            return self.campaign_price
        return self.normal_price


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
        """Fetches raw HTML string from a URL using configured headers."""
        req_headers = {**self.DEFAULT_HEADERS, **(headers or {})}
        resp = self.session.get(url, headers=req_headers, timeout=15)
        resp.raise_for_status()
        return resp.text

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
