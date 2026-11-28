import json
import logging
import re
from typing import List, Optional
from bs4 import BeautifulSoup

try:
    from .base import BaseScraper, ParsedProduct, is_scraper_mocked, is_generic_category_title
except (ImportError, ValueError):
    try:
        from scrapers.base import BaseScraper, ParsedProduct, is_scraper_mocked, is_generic_category_title
    except (ImportError, ValueError):
        from fiyat_alarm_botu.scrapers.base import BaseScraper, ParsedProduct, is_scraper_mocked, is_generic_category_title

logger = logging.getLogger("fiyat_alarm_botu.idefix")


class IdefixScraper(BaseScraper):
    """
    Scraper for idefix (idefix.com).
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

    STORE_NAME = "idefix"
    store_name = "idefix"

    def parse_category_page(self, html: str) -> List[ParsedProduct]:
        """Parses product listing cards on idefix category or search pages."""
        if not html:
            return []
        soup = BeautifulSoup(html, "html.parser")
        products: List[ParsedProduct] = []

        for card in soup.select(".product-card, .product-item, .item"):
            link_el = card.select_one("a[href*='-p-']")
            if not link_el:
                continue
            href = link_el.get("href", "")
            if not href.startswith("http"):
                href = f"https://www.idefix.com{href}"
            url = href.split("?")[0]

            title_el = card.select_one(".product-title, .title, h3")
            title = title_el.get_text(strip=True) if title_el else ""
            if not title or is_generic_category_title(title):
                continue

            card_text_lower = card.get_text(" ", strip=True).lower()
            is_in_stock = not (
                bool(card.select_one(".out-of-stock, .tükendi, [data-stock='0']"))
                or any(t in card_text_lower for t in ["tükendi", "stokta yok", "gelince haber ver"])
            )

            price_el = card.select_one(".current-price, .price, .product-price")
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
                    title=title,
                    normal_price=price,
                    campaign_price=None,
                    is_in_stock=is_in_stock,
                )
            )

        return products

    def parse_product_page(self, html: str, url: str) -> Optional[ParsedProduct]:
        """Parses a single idefix product detail page."""
        if not html or not url:
            return None

        soup = BeautifulSoup(html, "html.parser")

        # 1. Product Title
        title_elem = soup.select_one("h1.product-title, h1[data-test='product-title'], h1")
        title = title_elem.get_text(strip=True) if title_elem else ""
        if not title:
            meta_title = soup.select_one("meta[property='og:title']")
            if meta_title and meta_title.get("content"):
                title = meta_title["content"].strip()
            elif soup.title:
                title = soup.title.get_text(strip=True).split("-")[0].strip()

        if not title or is_generic_category_title(title):
            return None

        # 2. Price Extraction
        normal_price = 0.0
        campaign_price = None

        price_elem = soup.select_one(".current-price, .price, .product-price, .product-detail-price")
        if price_elem:
            try:
                normal_price = self.clean_price(price_elem.get_text())
            except Exception:
                pass

        if normal_price <= 0:
            price_match = (
                re.search(r'"currentPrice"\s*:\s*"?([0-9.,]+)"?', html)
                or re.search(r'data-price="([0-9.,]+)"', html)
                or re.search(r'"price"\s*:\s*"?([0-9.,]+)"?', html)
            )
            if price_match:
                try:
                    normal_price = self.clean_price(price_match.group(1))
                except Exception:
                    pass

        if normal_price <= 0:
            return None

        # 3. Stock Check
        is_in_stock = True
        out_elem = soup.select_one(".out-of-stock, .tükendi, [data-stock='0']")
        cart_btn = soup.select_one(".add-to-cart, button[data-test='add-to-cart']")
        if out_elem or (cart_btn and (cart_btn.has_attr("disabled") or "disabled" in cart_btn.get("class", []))):
            is_in_stock = False

        # 4. Seller
        seller = None
        seller_el = soup.select_one(".seller-name, .merchant-name")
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
