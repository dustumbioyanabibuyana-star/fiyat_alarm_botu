import json
import logging
import re
from typing import List, Optional
from urllib.parse import urlparse
from bs4 import BeautifulSoup

try:
    from .base import BaseScraper, ParsedProduct, is_scraper_mocked
except (ImportError, ValueError):
    from scrapers.base import BaseScraper, ParsedProduct, is_scraper_mocked

logger = logging.getLogger("fiyat_alarm_botu.trendyol")


class TrendyolScraper(BaseScraper):
    """
    Scraper for Trendyol (trendyol.com).
    Extracts product title, price, stock status, and seller information.
    """


    def clean_price(self, price_str: str) -> float:
        if not price_str or not isinstance(price_str, str):
            raise ValueError(f"Invalid price string: {price_str!r}")
        cleaned = price_str.strip().replace("\xa0", " ")
        for token in ["TL", "tl", "Tl", "₺", "TRY"]:
            cleaned = cleaned.replace(token, "")
        cleaned = cleaned.strip()
        cleaned = re.sub(r"[^\d,\.]", "", cleaned)
        if not cleaned:
            raise ValueError(f"No numeric content in price: {price_str!r}")
        if "," in cleaned and "." in cleaned:
            if cleaned.rfind(",") > cleaned.rfind("."):
                cleaned = cleaned.replace(".", "").replace(",", ".")
            else:
                cleaned = cleaned.replace(",", "")
        elif "," in cleaned:
            parts = cleaned.split(",")
            if len(parts) == 2 and len(parts[1]) in [1, 2]:
                cleaned = parts[0].replace(".", "") + "." + parts[1]
            else:
                cleaned = cleaned.replace(",", "")
        elif "." in cleaned:
            parts = cleaned.split(".")
            if len(parts) == 2 and len(parts[1]) == 3:
                cleaned = cleaned.replace(".", "")
        val = float(cleaned)
        if val <= 0:
            raise ValueError(f"Price must be positive: {val}")
        return val

    STORE_NAME = "Trendyol"
    store_name = "Trendyol"

    def parse_category_page(self, html: str) -> List[ParsedProduct]:
        """Parses product listing cards on Trendyol category or search pages."""
        if not html:
            return []
        soup = BeautifulSoup(html, "html.parser")
        products: List[ParsedProduct] = []

        for card in soup.select(".p-card-wrppr, .product-card, .p-card-chldrn-cntnr"):
            link_el = card.select_one("a[href*='-p-']")
            if not link_el:
                continue
            href = link_el.get("href", "")
            if not href.startswith("http"):
                href = f"https://www.trendyol.com{href}"
            url = href.split("?")[0]

            title_el = card.select_one(".prdct-desc-cntnr-name, .prdct-desc-cntnr-ttl, .product-title")
            title = title_el.get_text(strip=True) if title_el else ""
            brand_el = card.select_one(".prdct-desc-cntnr-ttl")
            if brand_el and brand_el.get_text(strip=True) not in title:
                title = f"{brand_el.get_text(strip=True)} {title}".strip()

            price_el = card.select_one(".prc-box-dscntd, .prc-dsc, .product-price")
            if not price_el:
                continue
            try:
                price = self.clean_price(price_el.get_text())
                if price <= 0:
                    continue
            except Exception:
                continue

            products.append(
                ParsedProduct(
                    url=url,
                    title=title or "Trendyol Ürünü",
                    normal_price=price,
                    campaign_price=None,
                    is_in_stock=True,
                )
            )

        return products

    def parse_product_page(self, html: str, url: str) -> Optional[ParsedProduct]:
        """Parses a single Trendyol product detail page."""
        if not html or not url:
            return None

        soup = BeautifulSoup(html, "html.parser")

        # 1. Product Title
        title_elem = soup.select_one("h1.pr-new-br, h1[data-drroot='title'], h1")
        title = title_elem.get_text(strip=True) if title_elem else ""
        if not title:
            # Fallback to meta title or og:title
            meta_title = soup.select_one("meta[property='og:title'], meta[name='twitter:title']")
            if meta_title and meta_title.get("content"):
                title = meta_title["content"].strip()
            elif soup.title:
                title = soup.title.get_text(strip=True).split("|")[0].strip()

        if not title:
            return None

        # 2. Price Extraction
        normal_price = 0.0
        campaign_price = None

        # Check embedded JSON initial state or scripts
        price_match = (
            re.search(r'"discountedPrice":\{"value":([0-9.]+)', html)
            or re.search(r'"salePrice":\{"value":([0-9.]+)', html)
            or re.search(r'"price":([0-9.]+)', html)
        )
        if price_match:
            try:
                normal_price = float(price_match.group(1))
            except Exception:
                pass

        if normal_price <= 0:
            price_elem = soup.select_one(".prc-dsc, .prc-slg, .product-price-container, .featured-prices .sale-price")
            if price_elem:
                try:
                    normal_price = self.clean_price(price_elem.get_text())
                except Exception:
                    pass

        if normal_price <= 0:
            return None

        # 3. Stock Check
        is_in_stock = True
        out_elem = soup.select_one(".sold-out, .out-of-stock, .notify-me-btn, [data-drroot='sold-out']")
        if out_elem or "tükendi" in html.lower()[:3000]:
            add_btn = soup.select_one(".add-to-basket, button.pr-in-btn")
            if not add_btn or "disabled" in add_btn.get("class", []):
                is_in_stock = False

        # 4. Seller
        seller = None
        seller_el = soup.select_one(".seller-container a, .merchant-box-wrapper a")
        if seller_el:
            seller = seller_el.get_text(strip=True)

        return ParsedProduct(
            url=url.split("?")[0],
            title=title,
            normal_price=normal_price,
            campaign_price=campaign_price,
            is_in_stock=is_in_stock,
            seller=seller,
        )
