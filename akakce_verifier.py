"""
Akakçe Canlı Doğrulama ve Sahte İndirim Kalkanı (`akakce_verifier.py`)

Bir mağazada indirim / fiyat düşüşü tespit edildiğinde (Telegram alarmı öncesinde):
1. Akakçe arama sayfasını `curl_cffi` (Chrome taklidi) ile anlık sorgular.
2. Donanım model kalkanı (Hardware Model Guard) ile 7800X3D / RTX 5070 gibi alakasız
   popüler/sponsorlu sonuçları eler, yalnızca hedef modelin fiyatlarını inceler.
3. Piyasadaki en ucuz satıcı fiyatını ve doğrudan ürün URL'sini çıkarır.
4. Çekilen veriyi SQLite `market_benchmarks` tablosuna 2 saatlik TTL ile kaydeder.
5. İndirimin gerçek mi (tüm piyasadan ucuz mu) yoksa sahte mi (piyasa üstünde mi)
   olduğunu analiz eder.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any, Dict, List, Optional, Tuple, Union
from urllib.parse import quote_plus

try:
    from curl_cffi import requests
    HAS_CURL_CFFI = True
except ImportError:
    import requests  # type: ignore
    HAS_CURL_CFFI = False

from bs4 import BeautifulSoup

from comparison_links import clean_search_query
from hardware_parser import (
    extract_hardware_spec,
    is_prebuilt_system,
    is_laptop,
    extract_brand,
    extract_laptop_model_or_mpn,
    extract_screen_inch,
    extract_monitor_model,
)

logger = logging.getLogger("akakce_verifier")

# Aksesuar anahtar kelimeleri (Münferit ürün ararken aksesuarla eşleşmeyi önler)
_ACCESSORY_PATTERNS = [
    # TV & Monitör Aksesuarları
    "kumanda", "kumandası", "uzaktan kumanda", "remote control", "remote",
    "ekran koruyucu", "ekran koruyucu cam", "koruyucu cam", "koruma filmi", "koruma bandı",
    "askı aparatı", "aski aparati", "duvar aparatı", "duvar askı", "duvar montaj",
    "monitör kolu", "monitor kolu", "monitör ayağı", "monitor ayagi", "monitör standı", "monitor standi",
    "stand", "standı", "standi", "kolu", "ayaklık", "ayakligi", "masa aparatı",
    "gizlilik filtresi", "privacy filter", "temizleme seti", "temizleme spreyi",
    # Kılıf, Çanta, Tutucu
    "kılıf", "kilif", "kılıfı", "çanta", "canta", "çantası", "sleeve", "hard case",
    "tutucu", "holder", "bracket", "braket", "destek aparatı", "ekran kartı destek",
    "riser", "dikey montaj", "vertical mount",
    # Kablo & Şarj & Adaptör
    "kablo", "kablosu", "adaptör", "adaptor", "şarj aleti", "sarj aleti", "şarj cihazı",
    "dönüştürücü", "donusturucu", "converter", "hub", "docking station",
    # Soğutma & Termal
    "termal macun", "thermal paste", "termal pad", "thermal pad",
    "laptop soğutucu", "notebook soğutucu", "soğutucu stand", "fan çoklayıcı", "splitter",
    "su bloğu", "water block", "backplate", "arka plaka", "contact frame",
    # Çevre Birimi Aksesuarları
    "mouse pad", "mousepad", "mouse skate", "skates", "kulaklık standı", "kulaklık pedi",
    "earpad", "bilek desteği", "wrist rest", "keycap", "tuş takımı", "switch seti",
    # Uyumlu / Yan Sanayi Göstergeleri
    "ile uyumlu", "için uyumlu", "icin uyumlu", "model uyumlu", "birebir uyumlu",
]


def extract_model_identifiers(query: str) -> List[str]:
    """
    Sorgudan model kodlarını çıkarır (örn: '55P8K', 'MS27UC', '271QRX', 'XG27WCS', '9800X3D', '83JE00WGTR').
    Sadece harf-rakam kombinasyonlarını seçer; ölçü birimlerini, çözünürlükleri ve GPU/CPU
    donanım isimlerini (RTX 5060, i7-13700HX vb.) model kodu olarak algılamaz.
    """
    tokens = re.findall(r'\b[A-Za-z0-9\-_]{3,25}\b', query)
    codes = []
    unit_pattern = re.compile(
        r'^\d+(?:hz|mhz|ms|mprt|gb|tb|inç|inc|cm|w|k|nit|cd|mm|r|ekran)$'
        r'|^\d+x\d+$'
        r'|^\d+x(?:hoparl\w*|\d+w)$'
        r'|^cl\d+$'
        r'|^(?:CURVED|KAVISLI|PIVOT|DUAL|DQHD|HDR\d*|SPEAKER)$',
        re.IGNORECASE,
    )
    component_pattern = re.compile(
        r'^(?:RTX|GTX|RX|ARC)\s*\d{3,4}(?:TI|SUPER|XTX|XT|GRE)?$'
        r'|^(?:I[3579]|R[3579])[\s-]*\d{4,5}[A-Z]*$'
        r'|^\d{4,5}(?:HX|HK|H|HS|U|X3D|X|F|K|KF|T)$'
        r'|^(?:DDR[345]|GDDR[567]|PCIE\d*|HDMI\d*|DP\d*|TYPEC|USB\d*)$'
        r'|^(?:W11[PH]?|W10[PH]?|WIN11|WIN10|FREEDOS|FDOS)$'
        r'|^(?:FHD|QHD|UWQHD|UHD|2K|4K|8K|WQXGA|WUXGA|OLED|IPS|VA)$',
        re.IGNORECASE,
    )
    for t in tokens:
        clean_t = t.replace('-', '').replace('_', '')
        if re.search(r'\d', t) and re.search(r'[A-Za-z]', t):
            if not unit_pattern.match(t) and not component_pattern.match(t) and not component_pattern.match(clean_t):
                codes.append(t.upper())
    return codes


def _safe_float_price(price_str: str) -> Optional[float]:
    """
    Akakçe fiyat metinlerini ('22.795,78 TL+123 FİYAT', '22.999TL', '480,22 TL')
    temizleyip float değere dönüştürür.
    """
    if not price_str:
        return None
    # 22.795,78 veya 22.999 veya 480,22 formatını yakala
    match = re.search(r'(\d+(?:\.\d{3})*(?:,\d+)?|\d+(?:,\d+)?)\s*(?:TL|tl)', price_str)
    if not match:
        match = re.search(r'(\d+(?:\.\d{3})*(?:,\d+)?)', price_str)
    if not match:
        return None

    raw_num = match.group(1).replace(".", "").replace(",", ".")
    try:
        val = float(raw_num)
        return val if val > 0 else None
    except ValueError:
        return None


def _extract_seller_count(text: str) -> int:
    """
    Metindeki satıcı sayısını ('+123 FİYAT', '124 satıcı', '1 satıcı') çıkarır.
    """
    if not text:
        return 1
    match = re.search(r'\+?(\d+)\s*(?:F[İI]YAT|sat[ıi]c[ıi])', text, re.IGNORECASE)
    if match:
        try:
            return int(match.group(1))
        except ValueError:
            return 1
    return 1


def _matches_model_guard(item_title: str, target_model: str) -> bool:
    """
    Hedef modelin adını (ör: '9800X3D', 'RTX 5080', '271QRX', 'Lenovo 83JE00WGTR')
    arama sonucundaki ürün başlığı ile katı biçimde eşler.
    Model ayrımını (örn: 9800X3D ile 7800X3D, 5080 ile 5070/5090) garanti eder.
    """
    if not target_model:
        return True

    title_norm = item_title.lower()
    target_norm = target_model.lower().strip()
    compact_title = re.sub(r'[\s\-_]', '', title_norm)

    # 1. Hedef modelin her bir parçasının başlıkta bulunması gerekir (örn: 'Lenovo' ve '83JE00WGTR')
    target_tokens = [re.sub(r'[\s\-_]', '', tok) for tok in target_norm.split() if tok.strip()]
    if not all(tok in compact_title for tok in target_tokens):
        return False

    # 2. Sayısal model çelişki koruması (7800X3D'nin 9800X3D sanılmasını önle)
    target_digits = re.findall(r'\d{3,5}', target_norm)
    if target_digits:
        main_num = target_digits[0]
        title_digits = re.findall(r'\d{3,5}', title_norm)
        if main_num not in title_digits:
            return False

    return True


def parse_akakce_search_html(
    html: str,
    target_model: str = "",
    query: str = "",
    source_brand: str = "",
    source_price: float = 0.0,
) -> Optional[Dict[str, Any]]:
    """
    Akakçe arama sayfası HTML'ini ayrıştırır, donanım modeli kalkanından,
    marka uyumluluk kontrolünden ve aksesuar filtresinden geçen en uygun
    ürünü, fiyatını, satıcı sayısını ve doğrudan linkini döndürür.
    """
    if not html:
        return None

    soup = BeautifulSoup(html, "html.parser")
    candidates: List[Dict[str, Any]] = []

    # Orijinal sorgunun kendisi aksesuar aramıyorsa, arama sonuçlarındaki aksesuarları filtrele
    q_lower = (query or "").lower()
    is_query_accessory = any(ak in q_lower for ak in ["kılıf", "kilif", "ekran koruyucu", "koruyucu", "stand", "braket", "bracket", "kablo", "adaptör", "adaptor", "kumanda"])

    model_codes = extract_model_identifiers(query) if (query and not target_model) else []

    for li in soup.select("li"):
        price_tag = li.select_one(".pt_v9, .pt_v8, .pb_v8, .price, .pr_v8, .pr_v9, span[class*='pt_'], span[class*='pr_'], span.pt")
        link_tag = li.select_one("a[href*='fiyati,'], a[href*='.html'], a")
        if not price_tag or not link_tag:
            continue

        raw_price = price_tag.get_text(strip=True)
        price_val = _safe_float_price(raw_price)
        if price_val is None or price_val <= 0:
            continue

        # 1. Fiyat Mantık Kalkanı (50 bin TL'lik TV/Laptop'un 800 TL'lik aksesuarla eşleşmesini önler)
        if source_price > 1000.0 and price_val < (source_price * 0.20):
            continue

        item_title = (link_tag.get("title") or link_tag.get_text(strip=True) or "").strip()
        if not item_title:
            continue

        item_title_lower = item_title.lower()

        # 2. Aksesuar Kalkanı (Ana ürün yerine kılıf / ekran koruyucu / kumanda / braket eşleşmesini önle)
        if not is_query_accessory and any(ap in item_title_lower for ap in _ACCESSORY_PATTERNS):
            continue

        # 2b. Ekran Boyutu (İnç) Kalkanı (49 inç monitörün 27 inç monitörle eşleşmesini engeller)
        source_inch = extract_screen_inch(query) or extract_screen_inch(target_model)
        if source_inch:
            cand_inch = extract_screen_inch(item_title)
            if cand_inch and abs(source_inch - cand_inch) > 1.5:
                continue

        # 3. Marka Uyuşmazlığı Kalkanı (Spardox ürünün NPC ile, Lenovo'nun Acer ile eşleşmesini engeller)
        if source_brand:
            cand_brand = extract_brand(item_title)
            if cand_brand and cand_brand.lower() != source_brand.lower():
                continue
            cand_first = re.split(r'[\s/_-]+', item_title.strip())[0].lower() if item_title else ""
            apple_aliases = {"macbook", "imac", "ipad", "iphone", "airpods", "mac", "apple"}
            is_apple_alias = source_brand.lower() == "apple" and cand_first in apple_aliases
            if cand_first and cand_first != source_brand.lower() and len(cand_first) >= 3 and not is_apple_alias:
                if source_brand.lower() not in item_title_lower:
                    continue

        href = link_tag.get("href", "")
        if not href or href.startswith("javascript:") or href == "#":
            continue

        # 4. Model eşleşme kontrolü
        if target_model:
            if not _matches_model_guard(item_title, target_model):
                continue
        elif model_codes:
            # Model kodu tespit edildiyse (örn: '55P8K', 'MS27UC', '271QRX'), Akakçe başlığında en az biri bulunmalıdır
            code_matched = any(
                re.search(r'\b' + re.escape(c) + r'\b', item_title, re.IGNORECASE) or
                c.lower().replace("-", "") in item_title_lower.replace("-", "")
                for c in model_codes
            )
            if not code_matched:
                continue

        seller_count = _extract_seller_count(raw_price)
        if not re.search(r'\+?\d+\s*(?:F[İI]YAT|sat[ıi]c[ıi])', raw_price or "", re.IGNORECASE):
            seller_count = _extract_seller_count(li.get_text())

        if href.startswith("/"):
            direct_url = f"https://www.akakce.com{href}"
        elif href.startswith("http"):
            direct_url = href
        else:
            direct_url = f"https://www.akakce.com/{href}"

        candidates.append({
            "canonical_model": item_title,
            "lowest_price": price_val,
            "seller_count": seller_count,
            "direct_url": direct_url,
        })

    if not candidates:
        return None

    candidates.sort(key=lambda x: x["lowest_price"])
    return candidates[0]


def normalize_search_key(text: str) -> str:
    """Normalizes search string into canonical cache key."""
    t = text.lower().strip()
    t = re.sub(r'\b(islemci|işlemci|ekran karti|ekran kartı|oyuncu monitörü|monitör|monitor)\b', ' ', t)
    t = re.sub(r'\s+', ' ', t).strip()
    return t


def build_akakce_search_query(
    title: str,
    category: str = "",
    hardware_spec: Optional[Union[Dict[str, Any], str]] = None
) -> Tuple[str, str, str]:
    """
    Ürün başlığı, kategori ve donanım özelliklerinden Akakçe arama sorgusu,
    hedef model (target_model) ve önbellek anahtarını (search_key) üretir.
    Hazır sistemler ve OEM paketler için boş değerler döner (Akakçe'de tekil model olarak yer almazlar).
    Döndürür: (search_query, target_model, search_key)
    """
    # 1. Hazır Sistem / OEM Paket kontrolü
    if is_prebuilt_system(title, category, hardware_spec):
        return "", "", ""

    cat_lower = (category or "").lower()
    title_lower = (title or "").lower()
    is_laptop_product = is_laptop(title, category)

    spec_dict: Dict[str, Any] = {}
    if isinstance(hardware_spec, dict):
        spec_dict = hardware_spec
    elif isinstance(hardware_spec, str) and hardware_spec.strip():
        try:
            parsed = json.loads(hardware_spec)
            if isinstance(parsed, dict):
                spec_dict = parsed
        except Exception:
            spec_dict = {}

    if not spec_dict:
        spec_dict = extract_hardware_spec(title, category)

    target_model = ""
    if is_laptop_product:
        # Laptoptan üretici parça kodu (MPN/MTM) veya sade model çıkar
        laptop_mpn = extract_laptop_model_or_mpn(title)
        if laptop_mpn:
            target_model = laptop_mpn
    else:
        # Sadece münferit donanım veya monitör ise model/gpu/cpu kullan
        if spec_dict.get("model"):
            target_model = str(spec_dict["model"]).strip()
        elif spec_dict.get("gpu"):
            target_model = str(spec_dict["gpu"]).strip()
        elif spec_dict.get("cpu"):
            target_model = str(spec_dict["cpu"]).strip()
        elif "monit" in cat_lower or "ekran" in cat_lower:
            mon_model = extract_monitor_model(title)
            if mon_model:
                target_model = mon_model

    clean_q = clean_search_query(title, category=category)
    clean_q = re.sub(r'\b(islemci|işlemci|ekran karti|ekran kartı)\b', ' ', clean_q, flags=re.IGNORECASE)
    clean_q = re.sub(r'\s+', ' ', clean_q).strip()

    if target_model:
        search_query = target_model
        search_key = normalize_search_key(target_model)
    else:
        search_query = clean_q
        search_key = normalize_search_key(clean_q)

    return search_query, target_model, search_key


def verify_product_price(
    title: str,
    category: str = "",
    current_price: float = 0.0,
    hardware_spec: Optional[Union[Dict[str, Any], str]] = None,
    db: Optional[Any] = None,
    timeout: float = 6.0
) -> Optional[Dict[str, Any]]:
    """
    Ürünün Akakçe piyasa taban fiyatını sorgular.
    Hazır sistemler ve OEM paketler doğrudan elenir (Akakçe'de listelenemezler).
    Önce SQLite önbelleğine bakar (2 saat TTL). Önbellek yoksa canlı sorgu yapar.
    Hata anında (timeout, HTTP ban) `None` döner ve botu asla aksatmaz (Fail-Safe).
    """
    try:
        # Hazır Sistem / OEM Paket kontrolü - Akakçe'de yer almazlar, sorgulanamaz
        if is_prebuilt_system(title, category, hardware_spec):
            logger.debug(f"[AkakceVerifier] Hazir Sistem / OEM Paket tespit edildi, Akakce sorgusu pas gecildi: {title}")
            return None

        search_query, target_model, search_key = build_akakce_search_query(title, category, hardware_spec)
        if not search_key:
            return None

        # 1. Önce SQLite önbellek kontrolü (2 saat geçerlilik)
        if db is not None and hasattr(db, "get_market_benchmark"):
            cached = db.get_market_benchmark(search_key, max_age_hours=2.0)
            if not cached and search_query != search_key:
                cached = db.get_market_benchmark(search_query.lower(), max_age_hours=2.0)

            if cached:
                lowest_p = float(cached["lowest_price"])
                diff = current_price - lowest_p
                pct = ((current_price - lowest_p) / lowest_p) * 100.0 if lowest_p > 0 else 0.0
                return {
                    "search_key": search_key,
                    "canonical_model": cached["canonical_model"],
                    "lowest_price": lowest_p,
                    "seller_count": int(cached.get("seller_count", 1)),
                    "direct_url": cached["direct_url"],
                    "source": cached.get("source", "akakce"),
                    "cached": True,
                    "is_cheaper_than_store": current_price > (lowest_p * 1.03),
                    "is_store_lowest": current_price <= (lowest_p * 1.005),
                    "diff_tl": diff,
                    "diff_pct": pct,
                }

        # 2. Canlı sorgu (curl_cffi ile Chrome 124 taklidi)
        search_url = f"https://www.akakce.com/arama/?q={quote_plus(search_query)}"
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
            "Accept-Language": "tr-TR,tr;q=0.9,en-US;q=0.8,en;q=0.7",
        }

        req_kwargs: Dict[str, Any] = {"headers": headers, "timeout": timeout}
        if HAS_CURL_CFFI:
            req_kwargs["impersonate"] = "chrome124"
        resp = requests.get(search_url, **req_kwargs)

        if resp.status_code != 200 or not resp.text:
            logger.debug(f"[AkakceVerifier] Arama basarisiz (HTTP {resp.status_code}): {search_query}")
            return None

        source_brand = extract_brand(title) or ""

        # 3. HTML ayrıştırma ve model koruması
        parsed = parse_akakce_search_html(
            resp.text,
            target_model=target_model,
            query=search_query,
            source_brand=source_brand,
            source_price=current_price,
        )
        if not parsed:
            logger.debug(f"[AkakceVerifier] Eslesen Akakce urunu bulunamadi: {search_query} (Hedef: {target_model})")
            return None

        lowest_p = float(parsed["lowest_price"])
        diff = current_price - lowest_p
        pct = ((current_price - lowest_p) / lowest_p) * 100.0 if lowest_p > 0 else 0.0

        # 4. Veritabanına kaydet (2 saat TTL)
        if db is not None and hasattr(db, "save_market_benchmark"):
            db.save_market_benchmark(
                search_key=search_key,
                canonical_model=parsed["canonical_model"],
                lowest_price=lowest_p,
                direct_url=parsed["direct_url"],
                seller_count=parsed["seller_count"],
                source="akakce"
            )

        return {
            "search_key": search_key,
            "canonical_model": parsed["canonical_model"],
            "lowest_price": lowest_p,
            "seller_count": parsed["seller_count"],
            "direct_url": parsed["direct_url"],
            "source": "akakce",
            "cached": False,
            "is_cheaper_than_store": current_price > (lowest_p * 1.03),
            "is_store_lowest": current_price <= (lowest_p * 1.005),
            "diff_tl": diff,
            "diff_pct": pct,
        }

    except Exception as e:
        logger.debug(f"[AkakceVerifier] Hata olustu ({title}): {e}")
        return None
