from .base import BaseScraper, ParsedProduct, is_accessory_for_category, is_valid_category_product, is_pure_cpu
from .vatan import VatanScraper
from .teknosa import TeknosaScraper
from .mediamarkt import MediaMarktScraper
from .amazon import AmazonScraper
from .incehesap import IncehesapScraper
from .itopya import ItopyaScraper
from .gaming_gen import GamingGenScraper
from .tebilon import TebilonScraper
from .sinerji import SinerjiScraper
from .hepsiburada import HepsiburadaScraper
from .trendyol import TrendyolScraper
from .n11 import N11Scraper
from .idefix import IdefixScraper

__all__ = [
    "BaseScraper",
    "ParsedProduct",
    "VatanScraper",
    "TeknosaScraper",
    "MediaMarktScraper",
    "AmazonScraper",
    "IncehesapScraper",
    "ItopyaScraper",
    "GamingGenScraper",
    "TebilonScraper",
    "SinerjiScraper",
    "HepsiburadaScraper",
    "TrendyolScraper",
    "N11Scraper",
    "IdefixScraper",
]
