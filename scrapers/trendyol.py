import json
import logging
import re
from typing import List, Optional
from urllib.parse import urlparse
from bs4 import BeautifulSoup

try:
    from .base import BaseScraper, ParsedProduct, is_generic_category_title, is_scraper_mocked, is_accessory_for_category, is_valid_category_product
except (ImportError, ValueError):
    try:
        from scrapers.base import BaseScraper, ParsedProduct, is_generic_category_title, is_scraper_mocked, is_accessory_for_category, is_valid_category_product
    except (ImportError, ValueError):
        from fiyat_alarm_botu.scrapers.base import BaseScraper, ParsedProduct, is_generic_category_title, is_scraper_mocked, is_accessory_for_category, is_valid_category_product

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

    def parse_category_page(self, html: str, url: str = "") -> List[ParsedProduct]:
        """Parses product listing cards on Trendyol category or search pages."""
        if not html:
            return []

        products: List[ParsedProduct] = []
        inferred_cat = ""
        u_lower = (url or "").lower()
        if "103668" in u_lower or "monitor" in u_lower:
            inferred_cat = "Oyuncu Monitörü"
        elif "108443" in u_lower or "ekran-karti" in u_lower:
            inferred_cat = "Ekran Kartı"
        elif "108543" in u_lower or "islemci" in u_lower:
            inferred_cat = "İşlemci"
        elif "108545" in u_lower or "ram" in u_lower or "bellek" in u_lower:
            inferred_cat = "RAM Bellek"
        elif "106090" in u_lower or "hazir-sistem" in u_lower or "masaustu" in u_lower:
            inferred_cat = "Hazır Sistem" 

        # 1. Primary: Extract from embedded window["__single-search-result__PROPS"] JSON state
        try:
            prefix = 'window["__single-search-result__PROPS"]='
            start_idx = html.find(prefix)
            if start_idx != -1:
                json_start = start_idx + len(prefix)
                end_idx = html.find('</script>', json_start)
                if end_idx != -1:
                    raw_json = html[json_start:end_idx].strip().rstrip(';')
                    data = json.loads(raw_json)
                    raw_products = data.get('data', {}).get('products', [])
                    seen_urls = set()
                    for p in raw_products:
                        name = p.get('name', '').strip()
                        brand = p.get('brand')
                        if isinstance(brand, dict):
                            brand_name = brand.get('name', '').strip()
                        elif isinstance(brand, str):
                            brand_name = brand.strip()
                        else:
                            brand_name = ''

                        if brand_name and brand_name.lower() not in name.lower():
                            full_title = f"{brand_name} {name}".strip()
                        else:
                            full_title = name or "Trendyol Ürünü"

                        if is_accessory_for_category(full_title, inferred_cat) or not is_valid_category_product(full_title, inferred_cat):
                            continue

                        price_dict = p.get('price', {})
                        price_val = 0.0
                        if isinstance(price_dict, dict):
                            price_val = float(price_dict.get('discountedPrice') or price_dict.get('current') or price_dict.get('originalPrice') or 0.0)
                        elif isinstance(price_dict, (int, float)):
                            price_val = float(price_dict)

                        if price_val <= 0:
                            continue

                        rel_url = p.get('url', '')
                        if not rel_url:
                            continue
                        if not rel_url.startswith('http'):
                            full_url = f"https://www.trendyol.com{rel_url}"
                        else:
                            full_url = rel_url
                        clean_url = full_url.split('?')[0]

                        if clean_url in seen_urls:
                            continue
                        seen_urls.add(clean_url)

                        in_stock = bool(p.get('inStock', p.get('hasStock', True)))
                        merchant = p.get('merchant')
                        if isinstance(merchant, dict) and merchant.get('name'):
                            seller_name = merchant['name'].strip()
                        elif p.get('hasOfficialSellerBadge') is True or p.get('isOfficialStore') is True:
                            seller_name = 'Trendyol'
                        else:
                            seller_name = None

                        products.append(
                            ParsedProduct(
                                url=clean_url,
                                title=full_title,
                                normal_price=price_val,
                                campaign_price=None,
                                is_in_stock=in_stock,
                                seller=seller_name,
                            )
                        )
                    if products:
                        return products
        except Exception as e:
            logger.debug(f"Trendyol JSON parsing failed, falling back to HTML: {e}")

        # 2. Secondary fallback: HTML BeautifulSoup parsing
        soup = BeautifulSoup(html, "html.parser")
        seen_urls = set()
        for card in soup.select(".p-card-wrppr, .product-card, .p-card-chldrn-cntnr, [class*='p-card-wrppr']"):
            link_el = card.select_one("a[href*='-p-']")
            if not link_el:
                continue
            href = link_el.get("href", "")
            if not href.startswith("http"):
                href = f"https://www.trendyol.com{href}"
            url = href.split("?")[0]

            if url in seen_urls:
                continue
            seen_urls.add(url)

            title_el = card.select_one(".prdct-desc-cntnr-name, .prdct-desc-cntnr-ttl, .product-title")
            title = title_el.get_text(separator=" ", strip=True) if title_el else ""
            brand_el = card.select_one(".prdct-desc-cntnr-ttl")
            brand_text = brand_el.get_text(strip=True) if brand_el else ""
            if brand_text and brand_text.lower() not in title.lower():
                title = f"{brand_text} {title}".strip()
            elif brand_text and title.startswith(brand_text) and len(title) > len(brand_text) and title[len(brand_text)] != " ":
                title = brand_text + " " + title[len(brand_text):]
            title = re.sub(r'\s+', ' ', title).strip()

            if is_accessory_for_category(title, inferred_cat) or not is_valid_category_product(title, inferred_cat):
                continue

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
        title_elem = soup.select_one("h1.pr-new-br, h1[data-drroot='title'], .product-detail h1")
        title = title_elem.get_text(strip=True) if title_elem else ""
        if not title:
            # Fallback to meta title or og:title
            meta_title = soup.select_one("meta[property='og:title'], meta[name='twitter:title']")
            if meta_title and meta_title.get("content"):
                title = meta_title["content"].strip()
            elif soup.title:
                title = soup.title.get_text(strip=True).split("|")[0].strip()

        if not title or is_generic_category_title(title):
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
        # 4a. Check embedded JSON state first (most reliable on modern Trendyol)
        merchant_match = (
            re.search(r'"product_merchant":\s*"([^"]+)"', html)
            or re.search(r'"merchant":\s*\{[^{}]*"name":\s*"([^"]+)"', html)
            or re.search(r'"merchantListing":\s*\{[^{}]*"name":\s*"([^"]+)"', html)
        )
        if merchant_match:
            raw_s = merchant_match.group(1).strip()
            try:
                seller = json.loads(f'"{raw_s}"')
            except Exception:
                seller = raw_s

        # 4b. HTML element fallback
        if not seller:
            seller_el = soup.select_one(".seller-container a, .merchant-box-wrapper a, [class*='seller-container'] a, a[href*='/magaza/'], a[href*='/satici/']")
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
