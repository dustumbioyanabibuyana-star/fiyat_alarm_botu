import asyncio
import threading
import logging
import concurrent.futures
from functools import partial

try:
    from curl_cffi import requests as cffi_requests
    HAS_CURL_CFFI = True
except ImportError:
    HAS_CURL_CFFI = False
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

    t_lower = title.replace("İ", "i").replace("I", "ı").lower()
    cat_lower = category.replace("İ", "i").replace("I", "ı").lower() if category else ""

    # Universal non-hardware / automotive / lifestyle / irrelevant exclusions
    # These must NEVER pollute any hardware category (Hazır Sistem, GPU, CPU, RAM, Monitör)
    universal_junk_keywords = [
        # Furniture, lifestyle & apparel
        "koltuk", "chair", "oyuncu koltuğu", "gaming chair", "çalışma koltuğu",
        "oyuncu masası", "gaming desk", "sehpa", "tişört", "t-shirt", "sweatshirt",
        "bardak", "termos", "kupa", "anahtarlık", "figür", "peluş", "bileklik",
        "sırt çantası", "laptop çantası", "mousepad", "mouse pad",
        "kulaklık standı", "kablo tutucu", "bilek desteği", "temizlik kiti",
        "kitap", "book", "guide", "rehber", "kılavuz", "kilavuz", "el kitabı",
        "paperback", "hardcover", "kindle", "cilt", "dergi", "magazine", "manual",
        "yayınları", "yayinlari", "paperback edition", "kindle edition", "hardcover edition", "author", "yazar", "sayfa", "isbn",
        "broşür", "brosur", "poster", "sticker", "çıkartma", "cikartma",
        # Automotive & vehicle parts (Otomotiv & Yedek Parça)
        "amortisör", "amortisor", "maysan", "helezon", "rotil", "rot başı", "rot basi", "salıncak", "salincak",
        "fren balatası", "fren balatasi", "balata", "fren diski", "debriyaj", "şanzıman", "sanziman",
        "tampon", "silecek", "buji", "enjektör", "enjektor", "egzoz", "egzozt", "susturucu", "katalizör", "katalizor",
        "oto teyp", "oto aksesuar", "far lambası", "far lambasi", "stop lambası", "stop lambasi", "sinyal lambası", "sinyal lambasi",
        "dörtlü flaşör", "dortlu flasor", "flaşör düğmesi", "flasor dugmesi", "flaşör", "flasor",
        "bmw 3 serisi", "bmw e46", "bmw e36", "bmw e39", "bmw e90", "w202", "w203", "w211", "w212",
        "rav 4", "toyota rav", "avensis", "transporter", "vw polo", "alfa romeo mito", "starex",
        # Industrial drives, inverters & electric motors
        "yılmaz sürücü", "yilmaz surucu", "ac sürücüsü", "ac surucusu", "ac sürücü", "ac surucu",
        "motor sürücüsü", "motor surucusu", "inverter drive", "monofaze", "trifaze",
        # School / stationery / math stamps
        "işlem rulosu", "islem rulosu", "matematik işlem", "matematik islem", "mürekkepli set", "murekkepli set",
        # Workwear & signage
        "çizme", "cizme", "iş ayakkabısı", "is ayakkabisi", "uyarı levhası", "uyari levhasi", "ikaz levhası", "ikaz levhasi",
        # Home safety, detectors & unrelated gadgets
        "yangın ihbar", "yangin ihbar", "yangın butonu", "yangin butonu",
        "karbonmonoksit", "karbon monoksit", "co alarmı", "co alarmi", "co dedektör", "co dedektoru", "co detektörü", "co detektoru",
        "duman dedektörü", "duman dedektoru", "gaz dedektörü", "gaz dedektoru",
        "çeviri cihazı", "ceviri cihazi", "tercüme cihazı", "tercume cihazi", "çeviri makinesi", "ceviri makinesi",
        "dart oku", "dart tahtası", "dart tahtasi",
        # 3D Printing, Filaments, Resins & Consumables
        "filament", "pla matte", "pla plus", "pla+", "petg", "abs filament", "tpu filament",
        "reçine", "recine", "3d reçine", "3d recine", "3d yazıcı", "3d yazici", "3d printer",
        "nozzle", "hotend", "heatbed", "yapı tablası", "yapi tablasi", "reçine tankı", "recine tanki",
        "bambu lab", "creality", "anycubic", "elegoo", "esun", "porima"
    ]
    t_norm_check = normalize_tr(title)
    for kw in universal_junk_keywords:
        if re.search(r"(?:^|[^\w])" + re.escape(kw) + r"(?:[^\w]|$)", t_lower) or \
           re.search(r"(?:^|[^\w])" + re.escape(normalize_tr(kw)) + r"(?:[^\w]|$)", t_norm_check):
            return True

    # Prebuilt systems / OEM bundles: filter out peripherals, stands, chassis feet, and accessories
    if any(s in cat_lower for s in ["hazır sistem", "sistem", "oem"]):
        system_accessory_keywords = [
            "kasa ayağı", "kasa ayagi", "ayak modifikasyon", "modifikasyon ahtapotu", "bilgisayar aksesuar",
            "monitör standı", "monitor standi", "monitör kolu", "monitor kolu", "amortisörlü tekli",
            "klavye", "keyboard", "mouse", "fare", "kulaklık", "headset", "mousepad", "mouse pad",
            "bilek desteği", "kablo", "cable", "adaptör", "adapter", "termal macun", "thermal paste",
            "toz filtresi", "kablo düzenleyici", "ekran kartı tutucu", "gpu support", "fan çoklayıcı"
        ]
        is_genuine_system = any(kw in t_lower for kw in [
            "hazır sistem", "hazir sistem", "oyun bilgisayarı", "oyun bilgisayari", "gaming pc",
            "masaüstü bilgisayar", "masaustu bilgisayar", "oem paket", "masaüstü pc", "masaustu pc",
            "oyuncu bilgisayarı", "oyuncu bilgisayari", "oem sistem"
        ])
        if not is_genuine_system:
            for kw in system_accessory_keywords:
                if re.search(r"(?:^|[^\w])" + re.escape(kw) + r"(?:[^\w]|$)", t_lower):
                    return True
        return False

    if "ekran kart" in cat_lower or "gpu" in cat_lower:
        gpu_accessory_keywords = [
            "kablo", "cable", "12vhpwr", "uzatma kablosu", "modüler kablo", "adaptör", "adapter",
            "bracket", "braket", "braketi", "braketler", "tutucu", "tutucusu", "dikey ekran kartı", "riser",
            "destek", "destek çıtası", "destek aparatı", "destek braketi", "ekran kartı destek", "gpu destek", "gpu desteği",
            "stand", "holder", "brace", "anti-sag", "anti sag", "termal macun", "thermal paste",
            "thermal pad", "su bloğu", "water block", "backplate", "arka plaka", "fan hub",
            "gamepad", "joystick", "oyun kolu", "kılıf", "çanta", "güç kaynağı", "power supply",
            "psu", "vida seti", "dönüştürücü",
            "monitör standı", "monitor standi", "monitör kolu", "monitor kolu", "amortisörlü", "amortisorlu",
            "laptop", "dizüstü", "notebook", "taşınabilir bilgisayar", "oyun bilgisayarı",
            "hazır sistem", "masaüstü bilgisayar", "gaming pc", "oyuncu bilgisayarı",
            "semruk", "tulpar", "abra", "nitro 16", "legion", "excalibur", "omen", "victus",
            # Miscategorized non-GPU peripherals & consumables
            "klavye", "keyboard", "mouse", "fare", "kulaklık", "headset", "soundbar", "hoparlör",
            "monitör", "monitor", "filament", "reçine", "3d yazıcı", "3d printer"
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
        # Bundles that combine Motherboard + CPU:
        if "bundle" in t_lower or "anakart+işlemci" in t_lower or "anakart+islemci" in t_lower or ("+" in t_lower and "anakart" in t_lower):
            return True

        # Dedicated coolers, paste, brackets, accessories
        cpu_accessory_keywords = [
            "termal macun", "thermal paste", "termal ped", "thermal pad", "braket",
            "bracket", "kablo", "bükülme önleyici", "kontak çerçevesi", "contact frame",
            "güçlendirme kiti", "backplate",
            "cpu fan", "kasa fanı", "soğutma sistemi", "sogutma sistemi",
            "sıvı soğutucu", "sivi sogutucu", "sıvı soğutma", "sivi sogutma",
            "hava soğutma", "hava sogutma", "hava soğutucu", "hava sogutucu",
            "cpu cooler", "liquid cooler", "water cooler", "aio cooler",
            "işlemci soğutucu", "islemci sogutucu", "işlemci fanı", "islemci fani",
            "su bloğu", "water block", "kule tipi",
            "thermalright", "deepcool", "noctua", "arctic", "id-cooling", "scythe", "snowman", "dark freezer"
        ]
        for kw in cpu_accessory_keywords:
            if re.search(r"(?:^|[^\w])" + re.escape(kw) + r"(?:[^\w]|$)", t_lower):
                return True

        # Standalone fan check: distinguish "kasa fanı", standalone fans from box CPU descriptors like "fan yok", "fan dahil", "fansız", "fanlı", "fan var"
        if re.search(r"\bfan\b", t_lower):
            allowed_fan_phrases = ["fan dahil", "fanlı", "fansız", "fanli", "fansiz", "fan yok", "fan var", "fansiz", "kutusuz fan"]
            if not any(f in t_lower for f in allowed_fan_phrases):
                return True

        # Miscategorized motherboards under CPU
        if any(mb in t_lower for mb in ["anakart", "motherboard", "a520m", "b650", "b760", "z790", "x670", "x870", "z890"]) and not any(cpu in t_lower for cpu in ["ryzen", "core i", "core ultra", "intel core", "amd"]):
            return True

        # Strict positive validation for CPU:
        # A valid processor product must contain an authentic CPU family or socket indicator
        cpu_indicators = [
            "ryzen", "intel", "amd", "core i", "core ultra", "ultra 5", "ultra 7", "ultra 9",
            "ci3", "ci5", "ci7", "ci9", "threadripper", "epyc", "xeon", "pentium", "celeron", "athlon",
            "işlemci", "islemci", "cpu", "am4", "am5", "lga1700", "lga1851", "lga1200", "1700p", "1851p", "soket"
        ]
        t_norm = normalize_tr(title)
        if not any(ci in t_norm for ci in cpu_indicators):
            return True

    if any(s in cat_lower for s in ["laptop", "dizüstü", "notebook"]):
        # Genuine laptops that mention included power adapter in specs
        is_genuine_laptop = any(lp in t_lower for lp in ["macbook", "laptop", "notebook", "dizüstü"]) and any(spec in t_lower for spec in ["ssd", "ram", "gb", "tb", "freedos", "windows", "çekirdek", "cpu"])
        laptop_accessory_keywords = [
            "çanta", "kılıf", "soğutucu stand", "notebook soğutucu", "laptop soğutucu",
            "klavye koruyucu", "ekran koruyucu", "gizlilik filtresi", "masaüstü", "desktop", "hazır sistem"
        ]
        if not is_genuine_laptop:
            laptop_accessory_keywords.extend(["adaptör", "adapter", "şarj aleti", "batarya", "yedek pil"])
        for kw in laptop_accessory_keywords:
            if re.search(r"(?:^|[^\w])" + re.escape(kw) + r"(?:[^\w]|$)", t_lower):
                return True

    if "monitör" in cat_lower or "monitor" in cat_lower:
        monitor_accessory_keywords = [
            # 1. Non-monitor gadgets, translation devices, audio, lighting erroneously listed under monitors
            "çeviri", "ceviri", "tercüme", "tercume", "çevirmen", "cevirmen",
            "ses kayıt", "ses kayit", "dikte", "telsiz",
            "kamp lambası", "kamp lambasi", "kamp feneri", "kamp fenerli", "el feneri", "el fenerli", "fener",
            "ışıldak", "isildak", "çadır lambası", "cadir lambasi", "solar fener",
            "güneş enerjili", "gunes enerjili", "solar aydınlatma", "solar aydinlatma", "kamp aydınlatma", "kamp aydinlatma",
            "led lamba", "masa lambası", "masa lambasi", "dekoratif lamba", "sensörlü lamba", "sensorlu lamba",
            "ampul",
            "akıllı saat", "akilli saat", "akıllı bileklik", "akilli bileklik",
            "kulaklık", "kulaklik", "kulak içi", "kulak ici", "bluetooth kulaklık",
            "oto teyp", "navigasyon", "barkod okuyucu", "projeksiyon", "masaj", "tıraş makinesi", "tras makinesi",
            "marsilyan",
            # 2. Monitor mounting, arms, stands, and physical brackets
            "monitör kolu", "monitor kolu", "monitör standı", "monitor standi",
            "masa bağlantı kolu", "masa baglanti kolu", "askı aparatı", "aski aparati",
            "duvar askı", "duvar aski", "duvar montaj", "vesa kolu", "vesa adaptör", "vesa adaptor", "vesa bracket",
            "amortisörlü kol", "amortisorlu kol", "gazlı amortisörlü", "gazli amortisorlu",
            "çiftli monitör kolu", "tekli monitör kolu", "dual monitör kolu",
            "north bayou", "nb f80", "nb f160", "nb g40", "nb h100", "nb g50", "ergoflex",
            # 3. Screen care, cleaning, and protective overlays
            "temizleme kiti", "temizleme spreyi", "temizlik spreyi", "mikrofiber bez",
            "ekran temizleyici", "ekran temizleme", "monitör örtüsü", "monitor ortusu", "toz örtüsü", "toz ortusu",
            "gizlilik filtresi", "privacy filter", "ekran koruyucu", "ekran filtresi", "mavi ışık filtresi", "anti-glare filtre",
            # 4. Desk lights / screen light bars
            "monitör ışığı", "monitor isigi", "screenbar", "ekran lambası", "ekran lambasi", "monitör lambası", "monitor lambasi", "light bar", "bar light",
            # 5. Display & power cables, video signal accessories, adapters, converters
            "kablo toplayıcı", "kablo toplayici", "kablo toparlayıcı", "kablo toparlayici", "kablo toplama omurgası", "kablo düzenleyici", "kablo duzenleyici",
            "ethernet kablosu", "eternet kablosu", "yazıcı kablosu", "printer kablosu",
            "yükseltici stand", "yukseltici stand", "monitör yükseltici", "monitor yukseltici",
            "vga kablosu", "vga kablo", "hdmi kablosu", "hdmi kablo", "displayport kablosu", "displayport kablo", "dp kablosu", "dp kablo", "dvi kablosu",
            "güç kablosu", "power kablosu", "besleme kablosu", "uzatma kablosu", "bağlantı kablosu", "baglanti kablosu",
            "aux kablo", "usb kablosu", "type-c kablo", "type c kablo", "şarj kablosu", "sarj kablosu",
            "dönüştürücü", "donusturucu", "çevirici", "cevirici", "adaptör", "adapter", "splitter", "çoklayıcı", "coklayici",
            "switch", "hub"
        ]
        t_norm = normalize_tr(title)
        for kw in monitor_accessory_keywords:
            if re.search(r"(?:^|[^\w])" + re.escape(kw) + r"(?:[^\w]|$)", t_lower) or \
               re.search(r"(?:^|[^\w])" + re.escape(normalize_tr(kw)) + r"(?:[^\w]|$)", t_norm):
                return True

        # Reject generic cables unless title explicitly describes a monitor with panel specs
        if ("kablo" in t_lower or "cable" in t_lower) and not (
            ("monitör" in t_lower or "monitor" in t_lower) and any(spec in t_lower for spec in ["hz", "ips", "oled", "va", "qhd", "fhd", "uhd", "inç", "inch", "''", '"'])
        ):
            return True

        # Reject TVs erroneously listed under gaming monitors unless title explicitly contains monitor
        tv_indicators = ["smart tv", "led tv", "qled tv", "oled tv", "uydu alıcılı", "uydu alicili", "google tv", "android tv", "televizyon"]
        if any(tv in t_lower for tv in tv_indicators) and "monitör" not in t_lower and "monitor" not in t_lower:
            return True

    return False


def is_valid_category_product(title: str, category: str) -> bool:
    """
    Performs positive validation to verify that a product genuinely belongs
    to the target hardware category. Prevents miscategorized marketplace junk
    (e.g., auto shock absorbers or work boots listed under CPU) from entering the database.
    """
    if not title or not category:
        return True

    t_norm = normalize_tr(title)
    cat_norm = normalize_tr(category)

    # 1. İşlemci (CPU) validation:
    # Must contain authentic CPU brand, family, or core technical identifier
    if "islemci" in cat_norm or "cpu" in cat_norm:
        cpu_hallmarks = [
            "ryzen", "core i", "core ultra", "intel core", "amd core", "xeon", "pentium",
            "celeron", "threadripper", "epyc", "athlon", "i3-", "i5-", "i7-", "i9-",
            "i3 ", "i5 ", "i7 ", "i9 ", "ultra 5", "ultra 7", "ultra 9",
            "7500f", "7600", "7700", "7800", "7900", "7950", "9600", "9700", "9800", "9900", "9950",
            "5600", "5700", "5800", "5900", "5950", "3600", "12100", "12400", "12600", "12700",
            "12900", "13100", "13400", "13600", "13700", "13900", "14100", "14400", "14600", "14700", "14900",
            "225", "245", "265", "285", "lga1700", "lga1851", "lga1200", "1700p", "1851p",
            "am4", "am5", "soket am", "socket am"
        ]
        return any(h in t_norm for h in cpu_hallmarks)

    # 2. Ekran Kartı (GPU) validation: Reject miscategorized peripherals and consumables
    if "ekran kart" in cat_norm or "gpu" in cat_norm:
        non_gpu_pat = re.compile(r'\b(?:monitor|klavye|keyboard|mouse|fare|kulaklik|headset|soundbar|hoparlor|filament|yazici|recine)')
        if non_gpu_pat.search(t_norm):
            return False
        return True

    # 3. Monitör (Monitor) validation: Reject cables, mounts, arms, and non-display accessories
    if "monitor" in cat_norm:
        if any(kw in t_norm for kw in ["vga kablo", "hdmi kablo", "dp kablo", "displayport kablo", "monitor kolu", "aski aparati", "temizleme kiti", "ekran temizleme", "screenbar", "monitor isigi", "lamba"]):
            return False
        if ("kablo" in t_norm or "cable" in t_norm) and not ("monitor" in t_norm and any(s in t_norm for s in ["hz", "ips", "oled", "va", "fhd", "qhd", "uhd", "inc", "inch", "''", '"'])):
            return False
        return True

    return True


def normalize_tr(text: str) -> str:
    """Normalizes Turkish characters and lowercases text for robust matching."""
    if not text:
        return ""
    tr_map = str.maketrans({
        "ç": "c", "Ç": "c",
        "ğ": "g", "Ğ": "g",
        "ı": "i", "I": "i", "İ": "i",
        "ö": "o", "Ö": "o",
        "ş": "s", "Ş": "s",
        "ü": "u", "Ü": "u",
    })
    return text.translate(tr_map).lower()


def is_pure_cpu(title: str, target_keyword: str = "", category: str = "") -> bool:
    """
    Validates whether a product is strictly a standalone processor (CPU),
    and NOT a prebuilt PC (hazır sistem), bundle, liquid cooler, case, fan, or accessory.
    Specifically guards high-demand CPUs like 7800X3D and 9800X3D.
    """
    if not title:
        return False
    t_norm = normalize_tr(title)
    cat_norm = normalize_tr(category)

    # 1. Category check: If category explicitly indicates a system, computer, case, or cooler, it's NOT a pure CPU
    system_categories = [
        "hazir sistem", "oyun bilgisayari", "oyuncu bilgisayari", "masaustu",
        "oem paket", "oem sistem", "bilgisayar", "pc", "kasa", "sogutma", "sogutucu"
    ]
    if any(sc in cat_norm for sc in system_categories):
        return False

    if target_keyword:
        kw_norm = normalize_tr(target_keyword)
        if kw_norm not in t_norm:
            return False

    # 2. Prebuilt PC & cooling phrases (substring matching is safe for multi-word phrases)
    multi_word_junk = [
        "hazir sistem", "hazir-sistem", "oyun bilgisayari", "oyuncu bilgisayari", "oyuncu b",
        "gaming pc", "masaustu pc", "masaustu bilgisayar", "desktop", "oem paket", "oem sistem",
        "toplama pc", "sivi sogutma", "sivi sogutmali", "sivi sogutucu", "hava sogutma",
        "islemci sogutucu", "cpu cooler", "liquid cooler", "cooler master", "thermalright",
        "deepcool", "nzxt", "arctic", "termal macun", "thermal paste", "montaj kiti",
        "kitap", "rehber", "kilavuz", "el kitabi", "paperback", "hardcover", "kindle",
        "dergi", "magazine", "manual", "yayinlari", "poster", "sticker", "beyond the specs"
    ]
    if any(junk in t_norm for junk in multi_word_junk):
        return False

    # 3. Single-word accessories and prebuilt brands (word-boundary matching to prevent 'fansiz' matching 'fan')
    single_word_patterns = [
        r"\b(kasa|case|anakart|motherboard|bundle|braket|bracket)\b",
        r"\b(xaser|dragos|zeiron|izoly|turbox|technopc)\b",
        r"\bfan\b(?!\s*siz|\s*sız)",  # matches 'fan' but NOT 'fansiz' / 'fansız'
    ]
    for pat in single_word_patterns:
        if re.search(pat, t_norm):
            return False

    # 4. Multi-component signatures (A standalone CPU never includes dedicated GPU, RAM, or SSD)
    has_gpu = bool(re.search(r"\b(rtx\s*\d{4}|gtx\s*\d{4}|rx\s*\d{4}|geforce|radeon)\b", t_norm))
    has_ram = bool(re.search(r"\b(\d+gb\s*ram|\d+gb\s*ddr\d|ddr5\s*ram|ddr4\s*ram)\b", t_norm))
    has_ssd = bool(re.search(r"\b(\d+tb\s*ssd|\d+gb\s*ssd|m\.2\s*nvme|nvme\s*ssd)\b", t_norm))

    if has_gpu or (has_ram and has_ssd):
        return False

    return True




def is_generic_category_title(title: str) -> bool:
    """
    Detects if a title is a generic category name, search heading, or catalog fallback
    (e.g. 'RAM Bellek', 'Bilgisayar RAM', 'Ekran Kartı', 'Oyuncu Monitörü',
    'RAM Bellek Fiyatları ve Modelleri', 'Aradığınız ürün bulunamadı')
    rather than an actual individual product.
    Prevents soft 404s and delisted redirect category pages from triggering phantom glitch alarms.
    """
    if not title:
        return True

    t_norm = normalize_tr(title).strip()

    # 1. Error / Not found phrases
    if any(m in t_norm for m in ["urun bulunamadi", "sayfa bulunamadi", "aradiginiz urun"]):
        return True

    # 2. Category list / catalogue suffixes or indicators
    if "fiyatlari ve modelleri" in t_norm or "fiyatlari & modelleri" in t_norm:
        return True

    if any(t_norm.endswith(s) for s in [
        "fiyatlari ve modelleri",
        "fiyatlari & modelleri",
        "fiyatlari",
        "modelleri",
        "cesitleri",
    ]):
        if any(k in t_norm for k in ["fiyat", "model", "cesit"]):
            return True

    # 3. Exact generic category titles (normalized)
    generic_exact = {
        "ram bellek", "bilgisayar ram", "ram", "bellek",
        "ekran karti", "ekran kartlari",
        "islemci", "islemciler", "cpu",
        "monitor", "monitorler",
        "oyuncu monitoru", "oyuncu monitorleri",
        "anakart", "anakartlar",
        "ssd", "kati hal surucusu", "solid state drive",
        "oyuncu bilgisayari", "oyun bilgisayari",
        "hazir sistem", "hazir sistemler",
        "masaustu bilgisayar", "dizustu bilgisayar", "laptop", "notebook",
        "apple notebook", "macbook",
        "kulaklik", "oyuncu kulakligi",
        "klavye", "oyuncu klavyesi", "mekanik klavye",
        "mouse", "oyuncu mouse", "fare",
        "sivi sogutma", "hava sogutma", "kasa fani",
        "guc kaynagi", "psu",
        "kasa", "bilgisayar kasasi", "oyuncu kasasi",
        "bilgisayar bilesenleri", "bilgisayar parcalari",
    }

    t_clean = re.sub(r"^[\s\W_]+|[\s\W_]+$", "", t_norm)
    if t_clean in generic_exact:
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
        self._local = threading.local()
        self._custom_session = session

    @property
    def cffi_session(self):
        """Thread-local curl_cffi session with Chrome impersonation."""
        if not HAS_CURL_CFFI or self._custom_session is not None or is_scraper_mocked(self):
            return None
        sess = getattr(self._local, "cffi_session", None)
        if sess is None:
            try:
                sess = cffi_requests.Session(impersonate="chrome120")
                self._local.cffi_session = sess
            except Exception:
                sess = None
        return sess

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
        cffi = self.cffi_session
        if cffi is not None:
            try:
                resp = cffi.get(url, headers=stealth_headers, timeout=15)
                resp.raise_for_status()
                return resp.text
            except Exception as e:
                logger = logging.getLogger("fiyat_alarm_botu.scraper")
                logger.debug(f"[cffi_session fallback to requests] {url}: {e}")

        resp = self.session.get(url, headers=stealth_headers, timeout=12)
        resp.raise_for_status()
        return resp.text

    _io_executor: Optional[concurrent.futures.ThreadPoolExecutor] = None

    @classmethod
    def get_io_executor(cls) -> concurrent.futures.ThreadPoolExecutor:
        """Returns dedicated thread pool for non-blocking network fetches."""
        if cls._io_executor is None or getattr(cls._io_executor, "_shutdown", False):
            cls._io_executor = concurrent.futures.ThreadPoolExecutor(
                max_workers=64,
                thread_name_prefix="ScraperIO",
            )
        return cls._io_executor

    async def fetch_html_async(self, url: str, session: Optional[Any] = None, headers: Optional[dict] = None) -> str:
        """
        Asynchronously fetches raw HTML string from a URL.
        Uses a dedicated ScraperIO thread pool to isolate network fetching from application worker threads,
        completely preventing thread pool starvation deadlocks when downstream workers wait on locks.
        """
        loop = asyncio.get_running_loop()
        executor = self.get_io_executor()
        fn = partial(self.fetch_html, url, headers=headers)
        return await loop.run_in_executor(executor, fn)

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

from collections import deque
from datetime import datetime
import email.utils
import math
import random
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Tuple, Union
import urllib.parse


class DomainCircuitBreaker:
    """
    Thread-safe 3-state (CLOSED, OPEN, HALF_OPEN) circuit breaker & observability engine.
    Prevents retailer bans, stops cascade timeouts, and tracks per-store latency telemetries.
    """
    _instance = None
    _lock = threading.Lock()

    STATE_CLOSED = "CLOSED"
    STATE_OPEN = "OPEN"
    STATE_HALF_OPEN = "HALF_OPEN"

    # Harmonized backoff and threshold invariants
    DEFAULT_COOLDOWN_SECONDS = 180
    BACKOFF_LEVELS = [180, 360, 720]
    NETWORK_FAILURE_THRESHOLD = 3
    SECURITY_FAILURE_THRESHOLD = 2
    RATE_LIMIT_THRESHOLD = 1

    # Thundering Herd rate-limit wave window derived from HTTP client timeout (12s + 3s margin)
    DEFAULT_HTTP_TIMEOUT_SEC: float = 12.0
    THUNDERING_HERD_SAFETY_MARGIN_SEC: float = 3.0
    THUNDERING_HERD_WINDOW_SEC: float = DEFAULT_HTTP_TIMEOUT_SEC + THUNDERING_HERD_SAFETY_MARGIN_SEC

    def __new__(cls, *args, **kwargs):
        with cls._lock:
            if cls._instance is None:
                cls._instance = super(DomainCircuitBreaker, cls).__new__(cls)
                cls._instance._init_state()
        return cls._instance

    def _init_state(self) -> None:
        """Initializes internal state dictionaries."""
        self._domain_failures: Dict[str, int] = {}
        self._domain_cooldowns: Dict[str, float] = {}
        self._domain_backoff_level: Dict[str, int] = {}
        self._domain_probing: Dict[str, bool] = {}
        self._domain_consecutive_429: Dict[str, int] = {}
        self._domain_last_429_time: Dict[str, float] = {}
        self._domain_active_retry_after: Dict[str, int] = {}
        self._latencies: Dict[str, deque] = {}
        self._stats: Dict[str, Dict[str, Any]] = {}
        self._persistence_on_save: Optional[Callable[[str, float, str], None]] = None
        self._persistence_on_clear: Optional[Callable[[str], None]] = None
        self._time_fn: Callable[[], float] = time.time

    def set_time_fn(self, fn: Callable[[], float]) -> None:
        """Sets injectable time provider for deterministic testing without sleeping."""
        with self._lock:
            self._time_fn = fn

    def _get_time(self) -> float:
        """Returns current timestamp from configured time provider."""
        return float(self._time_fn())

    def reset_all(self) -> None:
        """Thread-safe reset of all domain states and metrics for tests."""
        with self._lock:
            self._init_state()

    def set_persistence_handlers(
        self,
        on_save: Optional[Callable[[str, float, str], None]] = None,
        on_clear: Optional[Callable[[str], None]] = None,
    ) -> None:
        """Registers callbacks for persisting active cooldowns to SQLite."""
        with self._lock:
            self._persistence_on_save = on_save
            self._persistence_on_clear = on_clear

    def restore_cooldown(self, domain: str, remaining_seconds: float, reason: str = "") -> None:
        """Restores an active non-expired cooldown from persistent storage (SQLite) on startup."""
        with self._lock:
            c_domain = self.canonical_domain(domain)
            now = self._get_time()
            if remaining_seconds > 0:
                self._domain_cooldowns[c_domain] = now + float(remaining_seconds)
                self._domain_failures[c_domain] = max(1, self._domain_failures.get(c_domain, 1))
                self._domain_probing[c_domain] = False
                stats = self._stats.setdefault(c_domain, self._create_empty_stats())
                stats["circuit_open_reason"] = reason or f"Geri yuklenen cooldown ({int(remaining_seconds)}s)"

    def reset_consecutive_429(self, domain: str) -> None:
        """
        Resets consecutive 429 counter for a domain.
        Called strictly when a domain completes a full scan cycle with zero errors/429s.
        """
        with self._lock:
            c_domain = self.canonical_domain(domain)
            self._domain_consecutive_429[c_domain] = 0
            self._domain_last_429_time.pop(c_domain, None)
            self._domain_active_retry_after.pop(c_domain, None)
            stats = self._stats.get(c_domain)
            if stats:
                stats["consecutive_429"] = 0

    def get_consecutive_429(self, domain: str) -> int:
        """Returns the current consecutive 429 wave count for a domain."""
        with self._lock:
            c_domain = self.canonical_domain(domain)
            return self._domain_consecutive_429.get(c_domain, 0)

    @staticmethod
    def canonical_domain(target: str) -> str:
        """Normalizes URLs and hostnames into a canonical store domain key."""
        if not target:
            return "other"
        t = str(target).strip().lower()
        if "://" in t:
            try:
                t = urllib.parse.urlparse(t).netloc.lower()
            except Exception:
                pass
        elif "/" in t:
            t = t.split("/")[0]
        if t.startswith("www."):
            t = t[4:]
        return t or "other"

    def _create_empty_stats(self) -> Dict[str, Any]:
        return {
            "total_requests": 0,
            "successful_requests": 0,
            "failed_requests": 0,
            "skipped_requests_open": 0,
            "timeout_count": 0,
            "http_403_count": 0,
            "http_404_count": 0,
            "http_429_count": 0,
            "http_503_count": 0,
            "http_5xx_count": 0,
            "parser_error_count": 0,
            "consecutive_failures": 0,
            "circuit_open_reason": None,
            "last_success_at": None,
            "last_error_at": None,
            "last_error_reason": None,
            "last_status_code": None,
            "last_latency_ms": 0.0,
        }

    @staticmethod
    def parse_retry_after(retry_after_val: Optional[Union[int, float, str]], now: float) -> Optional[int]:
        """Parses standard HTTP Retry-After header (either seconds or HTTP-date)."""
        if retry_after_val is None:
            return None
        # 1. Direct numeric seconds (e.g. 120 or "120")
        try:
            val_sec = int(float(str(retry_after_val).strip()))
            return max(1, val_sec)
        except (ValueError, TypeError):
            pass

        # 2. HTTP-date format (e.g. "Wed, 21 Oct 2026 07:28:00 GMT")
        try:
            target_dt = email.utils.parsedate_to_datetime(str(retry_after_val).strip())
            target_ts = target_dt.timestamp()
            diff = int(math.ceil(target_ts - now))
            return max(1, diff)
        except Exception:
            return None

    def _get_domain_state(self, domain: str, now: float) -> str:
        """Calculates state for a canonical domain based on current timestamp."""
        cooldown_until = self._domain_cooldowns.get(domain)
        if cooldown_until is None:
            return self.STATE_CLOSED
        if now < cooldown_until:
            return self.STATE_OPEN
        return self.STATE_HALF_OPEN

    def get_domain_state(self, domain: str) -> str:
        """Returns the current circuit state ('CLOSED', 'OPEN', 'HALF_OPEN') for a domain without altering probing permits."""
        with self._lock:
            c_domain = self.canonical_domain(domain)
            now = self._get_time()
            return self._get_domain_state(c_domain, now)

    def can_request(self, domain: str) -> Tuple[bool, str, bool]:
        """
        Determines if an outbound request is permitted for the given domain.
        Returns: (is_allowed: bool, state_or_reason: str, is_probe: bool).

        Enforces atomic single-probe lock when in HALF_OPEN:
        Only the first thread is assigned is_probe=True; concurrent callers are rejected
        immediately without blocking, preventing burst hammering on recovering hosts.
        """
        with self._lock:
            c_domain = self.canonical_domain(domain)
            now = self._get_time()
            state = self._get_domain_state(c_domain, now)

            if state == self.STATE_CLOSED:
                return True, self.STATE_CLOSED, False

            if state == self.STATE_OPEN:
                rem = max(0, int(math.ceil(self._domain_cooldowns[c_domain] - now)))
                stats = self._stats.setdefault(c_domain, self._create_empty_stats())
                stats["skipped_requests_open"] = stats.get("skipped_requests_open", 0) + 1
                return False, f"OPEN ({rem}s)", False

            # STATE_HALF_OPEN
            if not self._domain_probing.get(c_domain, False):
                # Atomically grant the single probe to this caller
                self._domain_probing[c_domain] = True
                return True, self.STATE_HALF_OPEN, True
            else:
                # Another task is currently probing this recovering domain; reject concurrent requests
                return False, "HALF_OPEN (Probe in flight)", False

    def is_available(self, domain: str) -> Tuple[bool, int]:
        """
        Legacy contract preserving full backward compatibility with existing tests.
        Returns (is_available, remaining_cooldown_seconds).
        """
        with self._lock:
            c_domain = self.canonical_domain(domain)
            now = self._get_time()
            cooldown_until = self._domain_cooldowns.get(c_domain, 0.0)
            if now < cooldown_until:
                remaining = int(math.ceil(cooldown_until - now))
                return False, max(1, remaining)

            if c_domain in self._domain_cooldowns:
                self._domain_cooldowns.pop(c_domain, None)
                self._domain_failures[c_domain] = 0
                self._domain_probing[c_domain] = False
            return True, 0

    def release_probe(self, domain: str) -> None:
        """
        Safely and idempotently releases a HALF_OPEN probe reservation without recording success or failure.
        Leaves the domain in HALF_OPEN so a subsequent real request can probe the recovering host.
        """
        with self._lock:
            c_domain = self.canonical_domain(domain)
            self._domain_probing[c_domain] = False

    def abort_probe(self, domain: str) -> None:
        """Alias for release_probe."""
        self.release_probe(domain)

    def record_success(self, domain: str, latency_ms: Optional[float] = None) -> None:
        """
        Records a successful HTTP response.
        Resets consecutive failures, clears cooldown and backoff levels,
        releases probe lock if in HALF_OPEN, and updates latency telemetry.
        """
        with self._lock:
            c_domain = self.canonical_domain(domain)
            now_dt = datetime.now().isoformat()

            self._domain_failures[c_domain] = 0
            self._domain_cooldowns.pop(c_domain, None)
            self._domain_backoff_level[c_domain] = 0
            self._domain_probing[c_domain] = False
            if self._persistence_on_clear:
                try:
                    self._persistence_on_clear(c_domain)
                except Exception:
                    pass

            stats = self._stats.setdefault(c_domain, self._create_empty_stats())
            stats["total_requests"] += 1
            stats["successful_requests"] += 1
            stats["consecutive_failures"] = 0
            stats["circuit_open_reason"] = None
            stats["last_success_at"] = now_dt

            if latency_ms is not None and latency_ms >= 0:
                dq = self._latencies.setdefault(c_domain, deque(maxlen=50))
                dq.append(float(latency_ms))
                stats["last_latency_ms"] = round(float(latency_ms), 1)

    def record_parser_error(self, domain: str, latency_ms: Optional[float] = None) -> None:
        """Records an HTML parsing or DOM selector extraction failure without tripping network breaker."""
        with self._lock:
            c_domain = self.canonical_domain(domain)
            stats = self._stats.setdefault(c_domain, self._create_empty_stats())
            stats["parser_error_count"] = stats.get("parser_error_count", 0) + 1
            if latency_ms is not None and latency_ms >= 0:
                dq = self._latencies.setdefault(c_domain, deque(maxlen=50))
                dq.append(float(latency_ms))
                stats["last_latency_ms"] = round(float(latency_ms), 1)

    def record_failure(
        self,
        domain: str,
        error_msg_or_status: Any = "",
        cooldown_seconds: Optional[int] = None,
        status_code: Optional[int] = None,
        retry_after: Optional[Union[int, float, str]] = None,
        latency_ms: Optional[float] = None,
        is_parser_error: bool = False,
    ) -> bool:
        """
        Records an error and evaluates circuit tripping rules.
        Returns True if circuit is now OPEN.

        Error Classification:
        - Parser / 404 / Selector errors: recorded for observability but NEVER trip network breaker.
        - HTTP 429: trips on 1st occurrence; prioritizes Retry-After header.
        - HTTP 403 / Cloudflare Challenge: trips on 2nd consecutive failure (security guard).
        - Timeout / ConnectionReset / 502 / 503 / 504: trips on 3rd consecutive failure.
        - HALF_OPEN probe failure: trips immediately back to OPEN with progressive backoff.
        """
        with self._lock:
            c_domain = self.canonical_domain(domain)
            now = self._get_time()
            now_dt = datetime.now().isoformat()
            err_str = str(error_msg_or_status or "").lower()

            stats = self._stats.setdefault(c_domain, self._create_empty_stats())
            stats["total_requests"] += 1
            stats["failed_requests"] += 1
            stats["last_error_at"] = now_dt
            stats["last_error_reason"] = str(error_msg_or_status)[:180]

            if latency_ms is not None and latency_ms >= 0:
                dq = self._latencies.setdefault(c_domain, deque(maxlen=50))
                dq.append(float(latency_ms))
                stats["last_latency_ms"] = round(float(latency_ms), 1)

            # Extract status code if provided or parsed from string
            code = status_code
            if code is None:
                for candidate in [403, 404, 429, 500, 502, 503, 504]:
                    if f" {candidate}" in err_str or f"({candidate}" in err_str or f"{candidate} " in err_str:
                        code = candidate
                        break

            stats["last_status_code"] = code

            # 1. Non-tripping errors: 404, selector missing, empty body, or explicit parser errors
            is_404 = code == 404 or any(k in err_str for k in ["404", "not found"])
            is_parse = is_parser_error or any(k in err_str for k in ["selector", "parse"])

            if is_404:
                stats["http_404_count"] = stats.get("http_404_count", 0) + 1
            if is_parse:
                stats["parser_error_count"] = stats.get("parser_error_count", 0) + 1

            if is_404 or is_parse:
                return self._get_domain_state(c_domain, now) == self.STATE_OPEN

            # Genuine network/access failure counter classifications
            if code == 403 or "403" in err_str or "forbidden" in err_str or "challenge" in err_str:
                stats["http_403_count"] += 1
                err_category = "security"
            elif code == 429 or "429" in err_str or "rate limit" in err_str or "captcha" in err_str or "bot koruması" in err_str:
                stats["http_429_count"] += 1
                err_category = "ratelimit"
            elif code in (500, 502, 503, 504) or any(k in err_str for k in ["500", "502", "503", "504"]):
                if code == 503 or "503" in err_str:
                    stats["http_503_count"] += 1
                    if "amazon" in c_domain:
                        err_category = "ratelimit"
                    else:
                        err_category = "network"
                else:
                    err_category = "network"
                stats["http_5xx_count"] = stats.get("http_5xx_count", 0) + 1
            else:
                stats["timeout_count"] += 1
                err_category = "network"

            current_state = self._get_domain_state(c_domain, now)

            # Scenario A: HALF_OPEN probe failed
            if current_state == self.STATE_HALF_OPEN:
                self._domain_probing[c_domain] = False
                parsed_ra = self.parse_retry_after(retry_after, now)

                if err_category == "ratelimit":
                    c_429 = self._domain_consecutive_429.get(c_domain, 0) + 1
                    self._domain_consecutive_429[c_domain] = c_429
                    stats["consecutive_429"] = c_429
                    stats["last_429_at"] = now_dt

                    if parsed_ra is not None:
                        duration = parsed_ra
                        self._domain_active_retry_after[c_domain] = duration
                        reason_desc = f"HTTP 429 Hiz Siniri (Probe Retry-After: {duration}s)"
                    else:
                        base_backoff = min(600, 60 * (2 ** max(0, c_429 - 1)))
                        jitter = random.randint(5, 15)
                        duration = min(600, base_backoff + jitter)
                        self._domain_active_retry_after[c_domain] = duration
                        reason_desc = f"HTTP 429 Hiz Siniri (Probe Backoff #{c_429}: {duration}s)"

                    self._domain_cooldowns[c_domain] = now + duration
                    stats["circuit_open_reason"] = reason_desc
                    if self._persistence_on_save:
                        try:
                            self._persistence_on_save(c_domain, time.time() + duration, reason_desc)
                        except Exception:
                            pass
                    return True

                cur_lvl = self._domain_backoff_level.get(c_domain, 0)
                new_lvl = min(len(self.BACKOFF_LEVELS) - 1, cur_lvl + 1)
                self._domain_backoff_level[c_domain] = new_lvl

                duration = cooldown_seconds if cooldown_seconds is not None else self.BACKOFF_LEVELS[new_lvl]
                self._domain_cooldowns[c_domain] = now + duration
                stats["consecutive_failures"] = self._domain_failures.get(c_domain, 1) + 1
                self._domain_failures[c_domain] = stats["consecutive_failures"]
                stats["circuit_open_reason"] = f"Probe Basarisiz: {str(error_msg_or_status)[:120]}"
                return True

            # Scenario B: CLOSED -> Trip check
            count = self._domain_failures.get(c_domain, 0) + 1
            self._domain_failures[c_domain] = count
            stats["consecutive_failures"] = count

            threshold = self.NETWORK_FAILURE_THRESHOLD
            if err_category == "ratelimit":
                threshold = self.RATE_LIMIT_THRESHOLD
            elif err_category == "security":
                threshold = self.SECURITY_FAILURE_THRESHOLD

            # Cooldown seconds override (legacy tests compatibility)
            if cooldown_seconds is not None and count >= 2:
                threshold = min(threshold, 2)

            if count >= threshold:
                parsed_ra = self.parse_retry_after(retry_after, now)

                if err_category == "ratelimit":
                    last_429_t = self._domain_last_429_time.get(c_domain, 0.0)
                    is_active_cooldown = (c_domain in self._domain_cooldowns and now < self._domain_cooldowns[c_domain])

                    # Thundering Herd 429 Collapse:
                    # If this domain is already in active 429 cooldown and second 429 arrives within window (or < 10s),
                    # treat as part of the exact SAME rate-limit wave! Do not increment consecutive_429 or advance backoff.
                    if is_active_cooldown and (now - last_429_t) < self.THUNDERING_HERD_WINDOW_SEC:
                        # Only update if a strictly larger Retry-After arrives
                        cur_active_ra = self._domain_active_retry_after.get(c_domain, 0)
                        if parsed_ra is not None and parsed_ra > cur_active_ra:
                            self._domain_active_retry_after[c_domain] = parsed_ra
                            self._domain_cooldowns[c_domain] = now + parsed_ra
                            if self._persistence_on_save:
                                try:
                                    self._persistence_on_save(c_domain, time.time() + parsed_ra, f"HTTP 429 Hiz Siniri (Retry-After: {parsed_ra}s)")
                                except Exception:
                                    pass
                        return True

                    # Fresh 429 wave:
                    self._domain_last_429_time[c_domain] = now
                    c_429 = self._domain_consecutive_429.get(c_domain, 0) + 1
                    self._domain_consecutive_429[c_domain] = c_429
                    stats["consecutive_429"] = c_429
                    stats["last_429_at"] = now_dt

                    if parsed_ra is not None:
                        # Retry-After header is absolute authority: NEVER truncated to 600s!
                        duration = parsed_ra
                        self._domain_active_retry_after[c_domain] = duration
                        reason_desc = f"HTTP 429 Hiz Siniri (Retry-After: {duration}s)"
                    elif cooldown_seconds is not None:
                        duration = cooldown_seconds
                        self._domain_active_retry_after[c_domain] = duration
                        reason_desc = f"Ozel Bekleme ({duration}s): {str(error_msg_or_status)[:60]}"
                    else:
                        # Controlled exponential backoff without Retry-After: 60s -> 120s -> 240s -> 480s (max 600s) + jitter
                        base_backoff = min(600, 60 * (2 ** max(0, c_429 - 1)))
                        jitter = random.randint(5, 15)
                        duration = min(600, base_backoff + jitter)
                        self._domain_active_retry_after[c_domain] = duration
                        reason_desc = f"HTTP 429 Hiz Siniri (Backoff #{c_429}: {duration}s)"

                    self._domain_cooldowns[c_domain] = now + duration
                    self._domain_backoff_level[c_domain] = 0
                    stats["circuit_open_reason"] = reason_desc
                    if self._persistence_on_save:
                        try:
                            self._persistence_on_save(c_domain, time.time() + duration, reason_desc)
                        except Exception:
                            pass
                    return True

                if parsed_ra is not None:
                    duration = parsed_ra
                    reason_desc = f"HTTP 429 Hiz Siniri (Retry-After: {duration}s)"
                elif cooldown_seconds is not None:
                    duration = cooldown_seconds
                    reason_desc = f"Ozel Bekleme ({duration}s): {str(error_msg_or_status)[:60]}"
                elif err_category == "security":
                    duration = self.BACKOFF_LEVELS[0]
                    reason_desc = f"HTTP 403 / Bot Guvenlik Engeli ({count} ardisik hata)"
                else:
                    duration = self.BACKOFF_LEVELS[0]  # 180s
                    reason_desc = f"{count}x Ardisik Ag Hatasi ({str(error_msg_or_status)[:60]})"

                self._domain_cooldowns[c_domain] = now + duration
                self._domain_backoff_level[c_domain] = 0
                stats["circuit_open_reason"] = reason_desc
                if self._persistence_on_save:
                    try:
                        self._persistence_on_save(c_domain, time.time() + duration, reason_desc)
                    except Exception:
                        pass
                return True

            return False

    def _get_metrics_locked(self, c_domain: str, now: float) -> Dict[str, Any]:
        """Internal helper returning metrics dictionary for a canonical domain under lock."""
        state = self._get_domain_state(c_domain, now)
        cooldown_until = self._domain_cooldowns.get(c_domain, 0.0)
        rem = max(0, int(math.ceil(cooldown_until - now))) if now < cooldown_until else 0

        stats = dict(self._stats.get(c_domain, self._create_empty_stats()))
        latencies = list(self._latencies.get(c_domain, []))
        sample_count = len(latencies)

        p50 = 0.0
        p95 = 0.0
        if sample_count > 0:
            s_lats = sorted(latencies)
            p50_idx = int(sample_count * 0.50)
            p95_idx = min(sample_count - 1, int(sample_count * 0.95))
            p50 = round(s_lats[p50_idx], 1)
            p95 = round(s_lats[p95_idx], 1)

        total = stats.get("total_requests", 0)
        success = stats.get("successful_requests", 0)
        # HTTP success rate: only computed if real HTTP requests were executed
        success_rate = round((success / total * 100.0), 1) if total > 0 else 0.0

        last_lat = float(stats.get("last_latency_ms", 0.0))
        if last_lat == 0.0 and sample_count > 0:
            last_lat = round(float(latencies[-1]), 1)

        return {
            "domain": c_domain,
            "circuit_state": state,
            "circuit_open_reason": stats.get("circuit_open_reason"),
            "cooldown_remaining_sec": rem,
            "consecutive_failures": self._domain_failures.get(c_domain, 0),
            "is_probing": self._domain_probing.get(c_domain, False),
            "total_requests": total,
            "successful_requests": success,
            "failed_requests": stats.get("failed_requests", 0),
            "skipped_requests_open": stats.get("skipped_requests_open", 0),
            "success_rate_pct": success_rate,
            "timeout_count": stats.get("timeout_count", 0),
            "http_403_count": stats.get("http_403_count", 0),
            "http_404_count": stats.get("http_404_count", 0),
            "http_429_count": stats.get("http_429_count", 0),
            "http_503_count": stats.get("http_503_count", 0),
            "http_5xx_count": stats.get("http_5xx_count", 0),
            "parser_error_count": stats.get("parser_error_count", 0),
            "consecutive_429": self._domain_consecutive_429.get(c_domain, 0),
            "last_429_at": stats.get("last_429_at"),
            "active_retry_after_sec": self._domain_active_retry_after.get(c_domain, 0),
            "last_success_at": stats.get("last_success_at"),
            "last_error_at": stats.get("last_error_at"),
            "last_error_reason": stats.get("last_error_reason"),
            "last_status_code": stats.get("last_status_code"),
            "last_latency_ms": last_lat,
            "latency_sample_count": sample_count,
            "p50_latency_ms": p50,
            "p95_latency_ms": p95,
        }

    def get_metrics(self, domain: str) -> Dict[str, Any]:
        """Calculates domain metrics including sample count, P50, and P95 latency."""
        with self._lock:
            c_domain = self.canonical_domain(domain)
            now = self._get_time()
            return self._get_metrics_locked(c_domain, now)

    def get_all_metrics(self, known_domains: Optional[List[str]] = None) -> Dict[str, Any]:
        """
        Returns a thread-safe, consistent snapshot of all tracked and known store domains.
        Guarantees that metrics are copied and API reads never mutate underlying counters.
        """
        with self._lock:
            domain_set = set(self._stats.keys()) | set(self._domain_cooldowns.keys())
            if known_domains:
                for kd in known_domains:
                    c = self.canonical_domain(kd)
                    if c and c != "other":
                        domain_set.add(c)

            store_metrics = []
            now = self._get_time()
            total_reqs = 0
            total_skipped = 0
            open_count = 0
            half_open_count = 0
            healthy_count = 0

            for d in domain_set:
                m = self._get_metrics_locked(d, now)
                store_metrics.append(m)
                total_reqs += m["total_requests"]
                total_skipped += m["skipped_requests_open"]
                if m["circuit_state"] == self.STATE_OPEN:
                    open_count += 1
                elif m["circuit_state"] == self.STATE_HALF_OPEN:
                    half_open_count += 1
                else:
                    healthy_count += 1

            state_priority = {self.STATE_OPEN: 0, self.STATE_HALF_OPEN: 1, self.STATE_CLOSED: 2}
            store_metrics.sort(key=lambda s: (state_priority.get(s["circuit_state"], 3), s["domain"]))

            summary = {
                "total_monitored_stores": len(store_metrics),
                "healthy_stores": healthy_count,
                "open_stores": open_count,
                "half_open_stores": half_open_count,
                "total_http_requests": total_reqs,
                "total_skipped_requests": total_skipped,
            }

            return {
                "summary": summary,
                "stores": store_metrics,
            }


@dataclass
class ProductCacheEntry:
    url: str
    canonical_key: str
    store: str
    parsed_product: Any
    cached_at: float
    ttl_seconds: float
    effective_price: float
    is_in_stock: bool
    last_accessed: float

    def is_expired(self, now: float) -> bool:
        return (now - self.cached_at) > self.ttl_seconds


class ProductDetailCache:
    """
    Thread-safe in-memory product detail cache with TTL, URL normalization,
    LRU/TTL eviction, and telemetry metrics.
    Prevents redundant HTTP fetches across category crawl, direct product crawl,
    Anti-Phantom Gate, and VIP Fastlane.
    """

    TRACKING_QUERY_PARAMS = {
        "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content",
        "ref", "tag", "gclid", "fbclid", "spm", "ref_", "refsrc", "_gl",
        "yandex", "source", "aff_id", "campaign", "adgroup", "gad_source",
        "adjust_t", "adjust_tracker", "session_id", "sid"
    }

    def __init__(
        self,
        default_ttl_seconds: float = 90.0,
        max_size: int = 5000,
        time_fn: Optional[Callable[[], float]] = None,
    ):
        self._lock = threading.Lock()
        self._entries: Dict[str, ProductCacheEntry] = {}
        self._default_ttl = float(default_ttl_seconds)
        self._max_size = int(max_size)
        self._time_fn = time_fn or time.time

        self._hits = 0
        self._misses = 0
        self._expired = 0
        self._bypasses = 0
        self._evictions = 0
        self._skipped_redundant_fetches = 0
        self._anti_phantom_bypasses = 0
        self._vip_bypasses = 0

    def set_time_fn(self, fn: Callable[[], float]) -> None:
        """Injectable clock function for deterministic, instantaneous testing."""
        with self._lock:
            self._time_fn = fn

    def _now(self) -> float:
        return self._time_fn()

    @classmethod
    def normalize_url(cls, url: str) -> str:
        """
        Normalizes a product URL into a store-isolated canonical key:
        - Domain prefix based on canonical domain (prevents cross-store collisions)
        - Lowercased path
        - Stripped tracking parameters (utm_*, ref, tag, gclid, etc.)
        - Deterministically sorted remaining query parameters
        """
        if not url:
            return ""
        try:
            parsed = urllib.parse.urlsplit(str(url).strip())
            netloc = parsed.netloc.lower()
            if not netloc:
                c_domain = "other"
                path = parsed.path.lower()
            else:
                host = netloc.split(":")[0]
                if host.startswith("www."):
                    host = host[4:]
                c_domain = DomainCircuitBreaker.canonical_domain(host)
                if c_domain == "other":
                    c_domain = host
                path = parsed.path.lower()

            if path and path != "/" and path.endswith("/"):
                path = path.rstrip("/")

            raw_query = parsed.query
            if raw_query:
                pairs = urllib.parse.parse_qsl(raw_query, keep_blank_values=False)
                clean_pairs = []
                for k, v in pairs:
                    k_lower = k.lower()
                    if k_lower in cls.TRACKING_QUERY_PARAMS or k_lower.startswith("utm_"):
                        continue
                    clean_pairs.append((k_lower, v))
                if clean_pairs:
                    clean_pairs.sort(key=lambda item: (item[0], item[1]))
                    query_str = urllib.parse.urlencode(clean_pairs)
                    return f"{c_domain}:{path}?{query_str}"

            return f"{c_domain}:{path}"
        except Exception:
            return f"other:{str(url).lower()}"

    def get(self, url: str) -> Optional[ProductCacheEntry]:
        """
        Retrieves a cached entry if present and not expired.
        Updates last_accessed and increments hit/miss/expired counters.
        """
        with self._lock:
            key = self.normalize_url(url)
            if not key:
                self._misses += 1
                return None
            now = self._now()
            entry = self._entries.get(key)
            if entry is None:
                self._misses += 1
                return None
            if entry.is_expired(now):
                self._expired += 1
                self._entries.pop(key, None)
                return None
            self._hits += 1
            entry.last_accessed = now
            return entry

    def peek(self, url: str) -> Optional[ProductCacheEntry]:
        """
        Inspects an entry without updating hits, misses, or last_accessed.
        Returns entry if present and not expired; else None.
        """
        with self._lock:
            key = self.normalize_url(url)
            if not key:
                return None
            now = self._now()
            entry = self._entries.get(key)
            if entry is None or entry.is_expired(now):
                return None
            return entry

    def put(
        self,
        url: str,
        parsed_product: Any,
        store: Optional[str] = None,
        ttl_seconds: Optional[float] = None,
    ) -> bool:
        """
        Stores a verified, successful parsed product in the cache.
        Rejects None, zero-price, negative-price, or invalid products.
        Enforces maximum capacity via TTL/LRU eviction.
        """
        if parsed_product is None:
            return False

        price = getattr(parsed_product, "effective_price", None)
        if price is None:
            price = getattr(parsed_product, "normal_price", 0.0)
        try:
            price_val = float(price)
        except (ValueError, TypeError):
            return False

        if price_val <= 0:
            return False

        key = self.normalize_url(url)
        if not key:
            return False

        with self._lock:
            now = self._now()
            effective_ttl = float(ttl_seconds if ttl_seconds is not None else self._default_ttl)
            effective_store = store or DomainCircuitBreaker.canonical_domain(url)

            # Eviction check if adding new key at capacity
            if key not in self._entries and len(self._entries) >= self._max_size:
                # 1. Evict expired entries first
                expired_keys = [k for k, v in self._entries.items() if v.is_expired(now)]
                for k in expired_keys:
                    del self._entries[k]
                    self._evictions += 1

                # 2. If still at/over capacity, evict LRU (least recently accessed)
                while len(self._entries) >= self._max_size:
                    oldest_key = min(self._entries.keys(), key=lambda k: self._entries[k].last_accessed)
                    del self._entries[oldest_key]
                    self._evictions += 1

            entry = ProductCacheEntry(
                url=url,
                canonical_key=key,
                store=effective_store,
                parsed_product=parsed_product,
                cached_at=now,
                ttl_seconds=effective_ttl,
                effective_price=price_val,
                is_in_stock=bool(getattr(parsed_product, "is_in_stock", True)),
                last_accessed=now,
            )
            self._entries[key] = entry
            return True

    def record_anti_phantom_bypass(self) -> None:
        """Records an intentional cache bypass enforced by Anti-Phantom Gate."""
        with self._lock:
            self._anti_phantom_bypasses += 1
            self._bypasses += 1

    def record_vip_bypass(self) -> None:
        """Records an intentional cache bypass enforced by VIP Fastlane sniper."""
        with self._lock:
            self._vip_bypasses += 1
            self._bypasses += 1

    def record_skipped_fetch(self) -> None:
        """Records an HTTP fetch saved due to a cache hit."""
        with self._lock:
            self._skipped_redundant_fetches += 1

    def clear(self) -> None:
        """Empties the cache."""
        with self._lock:
            self._entries.clear()

    def __len__(self) -> int:
        with self._lock:
            return len(self._entries)

    def get_metrics(self) -> Dict[str, Any]:
        """Returns a consistent snapshot of cache metrics and hit ratio."""
        with self._lock:
            total_lookups = self._hits + self._misses + self._expired
            hit_ratio = round((self._hits / total_lookups * 100.0), 1) if total_lookups > 0 else 0.0
            return {
                "cache_hits": self._hits,
                "cache_misses": self._misses,
                "cache_expired": self._expired,
                "cache_bypasses": self._bypasses,
                "cache_evictions": self._evictions,
                "skipped_redundant_fetches": self._skipped_redundant_fetches,
                "anti_phantom_cache_bypasses": self._anti_phantom_bypasses,
                "vip_cache_bypasses": self._vip_bypasses,
                "cache_size": len(self._entries),
                "max_size": self._max_size,
                "default_ttl_seconds": self._default_ttl,
                "hit_ratio_pct": hit_ratio,
            }


class AdaptiveScanScheduler:
    """
    Adaptive scan frequency and rate-limit scheduler for multi-store price monitoring.
    - Evaluates EWMA latency, success rates, and store reliability.
    - Applies hysteresis to prevent oscillation between FAST, NORMAL, CONSERVATIVE, DEGRADED modes.
    - Manages multi-cycle warm-up after 429 recovery.
    - Subordinate to DomainCircuitBreaker: never schedules scans when circuit is OPEN.
    """
    MODE_FAST = "FAST"
    MODE_NORMAL = "NORMAL"
    MODE_CONSERVATIVE = "CONSERVATIVE"
    MODE_DEGRADED = "DEGRADED"

    def __init__(self, base_interval: float = 180.0, alpha: float = 0.20):
        self._lock = threading.RLock()
        self.base_interval = float(base_interval)
        self.alpha = float(alpha)
        self._domain_state: Dict[str, Dict[str, Any]] = {}
        self._time_fn: Callable[[], float] = time.monotonic

    def set_time_fn(self, fn: Callable[[], float]) -> None:
        """Injectable monotonic time provider for deterministic testing."""
        with self._lock:
            self._time_fn = fn

    def _get_time(self) -> float:
        return float(self._time_fn())

    def reset_all(self) -> None:
        """Resets all internal scheduler metrics and domain buckets."""
        with self._lock:
            self._domain_state.clear()

    def _get_bucket(self, domain: str) -> Dict[str, Any]:
        c_dom = DomainCircuitBreaker.canonical_domain(domain)
        if c_dom not in self._domain_state:
            self._domain_state[c_dom] = {
                "domain": c_dom,
                "schedule_mode": self.MODE_NORMAL,
                "base_interval_sec": int(self.base_interval),
                "current_interval_sec": int(self.base_interval),
                "ewma_latency_ms": 0.0,
                "latency_samples": 0,
                "total_requests": 0,
                "successful_requests": 0,
                "failed_requests": 0,
                "recent_results": deque(maxlen=20),
                "consecutive_errors": 0,
                "rate_limit_count": 0,
                "consecutive_clean_cycles": 0,
                "warmup_clean_cycles": 0,
                "warmup_required_cycles": 3,
                "last_scanned_mono": 0.0,
                "last_scanned_at": None,
                "last_successful_scan_at": None,
                "last_429_at": None,
                "mode_change_reason": "Baslangic varsayilan modu (NORMAL: 180s)",
            }
        return self._domain_state[c_dom]

    def get_domain_interval(self, domain: str) -> int:
        """Returns the current adaptive interval in seconds for the domain."""
        with self._lock:
            b = self._get_bucket(domain)
            return int(b["current_interval_sec"])

    def is_domain_due(self, domain: str) -> Tuple[bool, str, float]:
        """
        Determines whether the store domain is due for scanning.
        Checks Circuit Breaker status first (subordinate to CB).
        Returns: (is_due: bool, reason: str, remaining_sec: float).
        """
        with self._lock:
            c_dom = DomainCircuitBreaker.canonical_domain(domain)
            b = self._get_bucket(c_dom)
            now = self._get_time()

            # 1. Circuit Breaker Check (Subordinate to DomainCircuitBreaker)
            # Read-only state check: NEVER call can_request() here so we don't consume the single probe lock!
            cb = DomainCircuitBreaker()
            cb_now = cb._get_time() if hasattr(cb, "_get_time") else now
            state = cb._get_domain_state(c_dom, cb_now)
            if state == cb.STATE_OPEN:
                cooldown_until = cb._domain_cooldowns.get(c_dom, 0.0)
                rem = max(0.0, cooldown_until - cb_now)
                return False, f"Devre kesici aktif: OPEN ({int(rem)}s)", rem

            # 2. Adaptive Schedule Timing
            interval = float(b["current_interval_sec"])
            last_t = float(b["last_scanned_mono"])
            if last_t <= 0.0:
                # First scan
                return True, "Ilk tarama baslangici", 0.0

            elapsed = now - last_t
            if elapsed >= interval:
                return True, f"Zaman doldu ({int(elapsed)}s >= {int(interval)}s)", 0.0

            remaining = max(0.0, interval - elapsed)
            return False, f"Adaptif bekleme ({int(remaining)}s kaldi)", remaining

    def mark_domain_scan_started(self, domain: str) -> None:
        """Marks that a scan has begun for this domain."""
        with self._lock:
            b = self._get_bucket(domain)
            b["last_scanned_mono"] = self._get_time()
            b["last_scanned_at"] = datetime.now().isoformat()

    def record_result(
        self,
        domain: str,
        latency_ms: float,
        is_success: bool,
        is_429: bool = False,
        retry_after: Optional[int] = None,
    ) -> None:
        """
        Records HTTP outcome and adjusts EWMA latency, error rates, and mode hysteresis.
        """
        with self._lock:
            b = self._get_bucket(domain)
            b["total_requests"] += 1
            now_dt = datetime.now().isoformat()

            if is_429:
                b["rate_limit_count"] += 1
                b["failed_requests"] += 1
                b["last_429_at"] = now_dt
                b["consecutive_clean_cycles"] = 0
                b["warmup_clean_cycles"] = 0
                b["schedule_mode"] = self.MODE_DEGRADED
                b["current_interval_sec"] = max(450, min(600, int(self.base_interval * 2.5)))
                ra_note = f" (Retry-After: {retry_after}s)" if retry_after else ""
                b["mode_change_reason"] = f"HTTP 429 alindi, DEGRADED moduna alindi{ra_note}"
                return

            if is_success:
                b["successful_requests"] += 1
                b["last_successful_scan_at"] = now_dt
                if latency_ms >= 0:
                    if b["latency_samples"] == 0:
                        b["ewma_latency_ms"] = float(latency_ms)
                    else:
                        b["ewma_latency_ms"] = round(self.alpha * float(latency_ms) + (1.0 - self.alpha) * b["ewma_latency_ms"], 1)
                    b["latency_samples"] += 1
            else:
                b["failed_requests"] += 1
                b["consecutive_clean_cycles"] = 0
                b["warmup_clean_cycles"] = 0

            # Update recent results sliding window (last 20 requests)
            recent = b.setdefault("recent_results", deque(maxlen=20))
            recent.append(1 if is_success else 0)
            recent_err_rate = round(((len(recent) - sum(recent)) / len(recent) * 100.0), 1) if recent else 0.0

            if not is_success:
                b["consecutive_errors"] = b.get("consecutive_errors", 0) + 1
            else:
                b["consecutive_errors"] = 0

            # Evaluate Hysteresis and Interval Transitions
            ewma = b["ewma_latency_ms"]
            cur_mode = b["schedule_mode"]

            # Degradation conditions: fast reaction to 2 consecutive errors, high recent error rate, or elevated latency
            if cur_mode != self.MODE_DEGRADED:
                if ewma >= 2500.0 or recent_err_rate >= 20.0 or b.get("consecutive_errors", 0) >= 2:
                    b["schedule_mode"] = self.MODE_DEGRADED
                    b["current_interval_sec"] = 450
                    b["mode_change_reason"] = f"Yuksek gecikme/hata (EWMA: {ewma}ms, Hata: %{recent_err_rate})"
                    b["warmup_clean_cycles"] = 0
                elif cur_mode in (self.MODE_NORMAL, self.MODE_FAST) and (ewma >= 1200.0 or recent_err_rate >= 5.0):
                    b["schedule_mode"] = self.MODE_CONSERVATIVE
                    b["current_interval_sec"] = 270
                    b["mode_change_reason"] = f"Gecikme artis gosterdi (EWMA: {ewma}ms, Hata: %{recent_err_rate})"
                    b["warmup_clean_cycles"] = 0

    def mark_domain_cycle_completed(
        self,
        domain: str,
        cycle_had_errors: bool,
        cycle_had_429: bool,
        targets_executed: int,
    ) -> None:
        """
        Evaluates post-cycle recovery (warm-up progression) and resets backoff counters.
        Only advances if targets were genuinely executed in this cycle.
        """
        if targets_executed <= 0:
            return

        with self._lock:
            b = self._get_bucket(domain)
            cur_mode = b["schedule_mode"]

            if cycle_had_429 or cycle_had_errors:
                b["consecutive_clean_cycles"] = 0
                b["warmup_clean_cycles"] = 0
                return

            # Clean cycle with zero errors and zero 429s
            b["consecutive_clean_cycles"] += 1
            b["warmup_clean_cycles"] += 1

            # Warm-up progression: DEGRADED -> CONSERVATIVE -> NORMAL
            if cur_mode == self.MODE_DEGRADED:
                if b["warmup_clean_cycles"] >= 3:
                    b["schedule_mode"] = self.MODE_CONSERVATIVE
                    b["current_interval_sec"] = 270
                    b["warmup_clean_cycles"] = 0
                    b["mode_change_reason"] = "Warm-up Asamasi 1: 3 temiz dongu sonrasi CONSERVATIVE moduna yukseltildi"
            elif cur_mode == self.MODE_CONSERVATIVE:
                if b["warmup_clean_cycles"] >= 5 and b["ewma_latency_ms"] < 1200.0:
                    b["schedule_mode"] = self.MODE_NORMAL
                    b["current_interval_sec"] = int(self.base_interval)  # 180s
                    b["warmup_clean_cycles"] = 0
                    b["mode_change_reason"] = "Warm-up Asamasi 2: 5 temiz dongu sonrasi NORMAL moduna yukseltildi"
            elif cur_mode == self.MODE_NORMAL:
                # FAST mode: per strict user instruction, kept at 180s base interval
                if b["consecutive_clean_cycles"] >= 10 and b["ewma_latency_ms"] < 300.0:
                    b["schedule_mode"] = self.MODE_FAST
                    b["current_interval_sec"] = int(self.base_interval)  # 180s
                    b["mode_change_reason"] = "Mukemmel performans (EWMA < 300ms, 10 temiz dongu, 180s kararli FAST)"

    def _get_metrics_locked(self, domain: str) -> Dict[str, Any]:
        """Internal helper returning metrics for a domain assuming self._lock is already held."""
        b = self._get_bucket(domain)
        total = b["total_requests"]
        err_rate = round((b["failed_requests"] / total * 100.0), 1) if total > 0 else 0.0

        now = self._get_time()
        elapsed = now - b["last_scanned_mono"] if b["last_scanned_mono"] > 0 else 0.0
        next_scan_in = max(0, int(math.ceil(b["current_interval_sec"] - elapsed))) if b["last_scanned_mono"] > 0 else 0

        return {
            "domain": b["domain"],
            "schedule_mode": b["schedule_mode"],
            "base_interval_sec": b["base_interval_sec"],
            "current_interval_sec": b["current_interval_sec"],
            "next_eligible_scan_in_sec": next_scan_in,
            "mode_change_reason": b["mode_change_reason"],
            "warmup_clean_cycles": b["warmup_clean_cycles"],
            "warmup_required_cycles": 3 if b["schedule_mode"] == self.MODE_DEGRADED else (5 if b["schedule_mode"] == self.MODE_CONSERVATIVE else 0),
            "ewma_latency_ms": round(float(b["ewma_latency_ms"]), 1),
            "http_error_rate_pct": err_rate,
            "total_requests": b["total_requests"],
            "successful_requests": b["successful_requests"],
            "failed_requests": b["failed_requests"],
            "last_scanned_at": b["last_scanned_at"],
            "last_successful_scan_at": b["last_successful_scan_at"],
            "last_429_at": b["last_429_at"],
        }

    def get_metrics(self, domain: str) -> Dict[str, Any]:
        """Returns adaptive scheduling metrics for a single domain."""
        with self._lock:
            return self._get_metrics_locked(domain)

    def get_all_metrics(self) -> Dict[str, Any]:
        """Returns all domains metrics."""
        with self._lock:
            return {d: self._get_metrics_locked(d) for d in list(self._domain_state.keys())}


class ConcurrencyTracker:
    """
    Thread-safe concurrency and queue telemetry tracker:
    - Tracks per-domain active HTTP requests, queued tasks, semaphore wait time, and HTTP latencies.
    - Tracks global cycle durations for category tasks, product tasks, and processing latency.
    """
    def __init__(self):
        self._lock = threading.Lock()
        self._domain_stats: Dict[str, Dict[str, Any]] = {}
        self._global_stats = {
            "active_requests": 0,
            "max_active_requests": 0,
            "total_queued": 0,
            "total_completed": 0,
            "category_tasks_completed": 0,
            "product_tasks_completed": 0,
            "category_duration_sec": 0.0,
            "product_duration_sec": 0.0,
            "last_cycle_duration_sec": 0.0,
            "total_sem_wait_ms": 0.0,
            "sem_wait_samples": 0,
            "total_processing_wait_ms": 0.0,
            "processing_samples": 0,
        }

    def _get_domain_bucket(self, domain: str) -> Dict[str, Any]:
        c_dom = DomainCircuitBreaker.canonical_domain(domain)
        if c_dom not in self._domain_stats:
            self._domain_stats[c_dom] = {
                "active_requests": 0,
                "queued_tasks": 0,
                "total_completed": 0,
                "last_sem_wait_ms": 0.0,
                "total_sem_wait_ms": 0.0,
                "sem_wait_samples": 0,
                "last_http_latency_ms": 0.0,
                "total_http_latency_ms": 0.0,
                "http_latency_samples": 0,
                "errors": 0,
                "timeouts": 0,
            }
        return self._domain_stats[c_dom]

    def task_enqueued(self, domain: str) -> None:
        """Records a task waiting in queue to acquire semaphore."""
        with self._lock:
            bucket = self._get_domain_bucket(domain)
            bucket["queued_tasks"] += 1
            self._global_stats["total_queued"] += 1

    def task_aborted(self, domain: str) -> None:
        """Balances queued_tasks when a queued task exits early before request_started (e.g. STATE_OPEN)."""
        with self._lock:
            bucket = self._get_domain_bucket(domain)
            bucket["queued_tasks"] = max(0, bucket["queued_tasks"] - 1)

    def request_started(self, domain: str, sem_wait_ms: float) -> None:
        """Records semaphore acquisition and transition to active HTTP request."""
        with self._lock:
            bucket = self._get_domain_bucket(domain)
            bucket["queued_tasks"] = max(0, bucket["queued_tasks"] - 1)
            bucket["active_requests"] += 1
            bucket["last_sem_wait_ms"] = round(sem_wait_ms, 2)
            bucket["total_sem_wait_ms"] += sem_wait_ms
            bucket["sem_wait_samples"] += 1

            self._global_stats["active_requests"] += 1
            if self._global_stats["active_requests"] > self._global_stats["max_active_requests"]:
                self._global_stats["max_active_requests"] = self._global_stats["active_requests"]
            self._global_stats["total_sem_wait_ms"] += sem_wait_ms
            self._global_stats["sem_wait_samples"] += 1

    def request_finished(self, domain: str, http_latency_ms: float) -> None:
        """Records HTTP request completion and release of active concurrency slot."""
        with self._lock:
            bucket = self._get_domain_bucket(domain)
            bucket["active_requests"] = max(0, bucket["active_requests"] - 1)
            bucket["total_completed"] += 1
            bucket["last_http_latency_ms"] = round(http_latency_ms, 2)
            bucket["total_http_latency_ms"] += http_latency_ms
            bucket["http_latency_samples"] += 1

            self._global_stats["active_requests"] = max(0, self._global_stats["active_requests"] - 1)
            self._global_stats["total_completed"] += 1

    def request_failed(self, domain: str, http_latency_ms: float, is_timeout: bool = False) -> None:
        """Records HTTP request failure / timeout."""
        with self._lock:
            bucket = self._get_domain_bucket(domain)
            bucket["active_requests"] = max(0, bucket["active_requests"] - 1)
            bucket["errors"] += 1
            if is_timeout:
                bucket["timeouts"] += 1
            bucket["last_http_latency_ms"] = round(http_latency_ms, 2)
            bucket["total_http_latency_ms"] += http_latency_ms
            bucket["http_latency_samples"] += 1

            self._global_stats["active_requests"] = max(0, self._global_stats["active_requests"] - 1)

    def record_processing_latency(self, latency_ms: float) -> None:
        """Records the latency taken to process completed task results."""
        with self._lock:
            self._global_stats["total_processing_wait_ms"] += latency_ms
            self._global_stats["processing_samples"] += 1

    def record_cycle_timings(
        self,
        cycle_duration_sec: float,
        category_duration_sec: float = 0.0,
        product_duration_sec: float = 0.0,
    ) -> None:
        """Records cycle and sub-phase completion durations."""
        with self._lock:
            self._global_stats["last_cycle_duration_sec"] = round(cycle_duration_sec, 3)
            self._global_stats["category_duration_sec"] = round(category_duration_sec, 3)
            self._global_stats["product_duration_sec"] = round(product_duration_sec, 3)

    def get_metrics(self) -> Dict[str, Any]:
        """Returns a consistent thread-safe snapshot of concurrency telemetry."""
        with self._lock:
            domain_output = {}
            for dom, b in self._domain_stats.items():
                avg_sem = round(b["total_sem_wait_ms"] / b["sem_wait_samples"], 1) if b["sem_wait_samples"] > 0 else 0.0
                avg_http = round(b["total_http_latency_ms"] / b["http_latency_samples"], 1) if b["http_latency_samples"] > 0 else 0.0
                domain_output[dom] = {
                    "active_requests": b["active_requests"],
                    "queued_tasks": b["queued_tasks"],
                    "total_completed": b["total_completed"],
                    "last_sem_wait_ms": b["last_sem_wait_ms"],
                    "avg_sem_wait_ms": avg_sem,
                    "last_http_latency_ms": b["last_http_latency_ms"],
                    "avg_http_latency_ms": avg_http,
                    "errors": b["errors"],
                    "timeouts": b["timeouts"],
                }

            g = self._global_stats
            avg_g_sem = round(g["total_sem_wait_ms"] / g["sem_wait_samples"], 1) if g["sem_wait_samples"] > 0 else 0.0
            avg_proc = round(g["total_processing_wait_ms"] / g["processing_samples"], 2) if g["processing_samples"] > 0 else 0.0

            return {
                "global": {
                    "active_requests": g["active_requests"],
                    "max_active_requests": g["max_active_requests"],
                    "total_queued": g["total_queued"],
                    "total_completed": g["total_completed"],
                    "category_duration_sec": g["category_duration_sec"],
                    "product_duration_sec": g["product_duration_sec"],
                    "last_cycle_duration_sec": g["last_cycle_duration_sec"],
                    "avg_sem_wait_ms": avg_g_sem,
                    "avg_processing_latency_ms": avg_proc,
                },
                "stores": domain_output,
            }

    def reset_cycle(self) -> None:
        """Cleans in-flight counters between cycles if needed."""
        with self._lock:
            self._global_stats["active_requests"] = 0
            for b in self._domain_stats.values():
                b["active_requests"] = 0
                b["queued_tasks"] = 0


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



class ConcurrencyPermit:
    """Thread-safe and double-release proof permit token for UnifiedConcurrencyLimiter."""
    def __init__(self, limiter: 'UnifiedConcurrencyLimiter'):
        self._limiter = limiter
        self._released = False
        self._lock = threading.Lock()

    def release(self) -> None:
        """Releases the permit idempotently back to the limiter."""
        with self._lock:
            if self._released:
                return
            self._released = True
        self._limiter._release_one()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.release()

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        self.release()


class _AsyncContextManager:
    """Helper for `async with limiter.acquire_context(...):`."""
    def __init__(self, limiter: 'UnifiedConcurrencyLimiter', priority: int = 1, timeout: Optional[float] = None):
        self.limiter = limiter
        self.priority = priority
        self.timeout = timeout
        self.permit: Optional[ConcurrencyPermit] = None

    async def __aenter__(self) -> ConcurrencyPermit:
        self.permit = await self.limiter.acquire_async(priority=self.priority, timeout=self.timeout)
        return self.permit

    async def __aexit__(self, exc_type, exc, tb):
        if self.permit is not None:
            self.permit.release()
            self.permit = None


class _SyncContextManager:
    """Helper for `with limiter.acquire_sync_context(...):`."""
    def __init__(self, limiter: 'UnifiedConcurrencyLimiter', priority: int = 1, timeout: Optional[float] = None):
        self.limiter = limiter
        self.priority = priority
        self.timeout = timeout
        self.permit: Optional[ConcurrencyPermit] = None

    def __enter__(self) -> ConcurrencyPermit:
        self.permit = self.limiter.acquire_sync(priority=self.priority, timeout=self.timeout)
        return self.permit

    def __exit__(self, exc_type, exc, tb):
        if self.permit is not None:
            self.permit.release()
            self.permit = None


class UnifiedConcurrencyLimiter:
    """
    Hybrid thread-safe and non-blocking concurrency limiter for AsyncIO tasks and OS threads.
    Guarantees strict concurrency limits across both async workers (main scraper, VIP Fastlane)
    and OS worker threads (coupon detector, anti-phantom verification).
    Supports priority queues (VIP priority vs normal) and prevents starvation and permit leaks.
    """
    def __init__(self, name: str, capacity: int):
        self.name = str(name)
        self.capacity = max(1, int(capacity))
        self._lock = threading.Lock()
        self._active_count = 0
        self._max_seen_active = 0
        self._closed = False
        self._consecutive_async_grants = 0
        self._max_consecutive_async_grants = 3

        # Thread waiters condition
        self._thread_condition = threading.Condition(self._lock)
        self._thread_waiters = 0
        self._thread_granted = 0

        # Async waiters: list of (future, loop, priority)
        # Priority: 0 = VIP/High, 1 = Normal
        self._async_waiters: deque = deque()

    @property
    def active_count(self) -> int:
        with self._lock:
            return self._active_count

    @property
    def max_seen_active(self) -> int:
        with self._lock:
            return self._max_seen_active

    @property
    def _value(self) -> int:
        """asyncio.Semaphore compatible remaining available capacity."""
        with self._lock:
            return max(0, self.capacity - self._active_count)

    def acquire_context(self, priority: int = 1, timeout: Optional[float] = None) -> _AsyncContextManager:
        """Returns an async context manager acquiring a permit with the specified priority."""
        return _AsyncContextManager(self, priority=priority, timeout=timeout)

    def acquire_sync_context(self, priority: int = 1, timeout: Optional[float] = None) -> _SyncContextManager:
        """Returns a synchronous context manager acquiring a permit with the specified priority."""
        return _SyncContextManager(self, priority=priority, timeout=timeout)

    async def acquire_async(self, priority: int = 1, timeout: Optional[float] = None) -> ConcurrencyPermit:
        """
        Asynchronously acquires a permit without blocking the event loop.
        Priority 0 (VIP) waiters jump ahead of normal priority waiters.
        """
        loop = asyncio.get_running_loop()
        with self._lock:
            if self._closed:
                raise RuntimeError(f"Limiter [{self.name}] is closed")
            has_p0 = any(p == 0 for _, _, p in self._async_waiters)
            if self._active_count < self.capacity and (priority == 0 or not has_p0):
                self._active_count += 1
                if self._active_count > self._max_seen_active:
                    self._max_seen_active = self._active_count
                return ConcurrencyPermit(self)

            fut = loop.create_future()
            if priority == 0:
                idx = 0
                for _, _, p in self._async_waiters:
                    if p == 0:
                        idx += 1
                    else:
                        break
                self._async_waiters.insert(idx, (fut, loop, priority))
            else:
                self._async_waiters.append((fut, loop, priority))

        try:
            if timeout is not None and timeout > 0:
                await asyncio.wait_for(fut, timeout=timeout)
            else:
                await fut
            return ConcurrencyPermit(self)
        except (asyncio.CancelledError, asyncio.TimeoutError):
            if fut.done() and not fut.cancelled() and not fut.exception():
                self._release_one()
            else:
                with self._lock:
                    self._async_waiters = deque(
                        (f, l, p) for (f, l, p) in self._async_waiters if f is not fut
                    )
            raise

    def acquire_sync(self, priority: int = 1, timeout: Optional[float] = None) -> ConcurrencyPermit:
        """
        Synchronously acquires a permit for OS worker threads.
        Blocks only the calling thread (not event loop) until capacity is available.
        """
        effective_timeout = timeout if timeout is not None else 25.0
        deadline = time.monotonic() + effective_timeout

        with self._lock:
            if self._closed:
                raise RuntimeError(f"Limiter [{self.name}] is closed")
            if self._active_count < self.capacity and not self._async_waiters and self._thread_waiters == 0:
                self._active_count += 1
                self._consecutive_async_grants = 0
                if self._active_count > self._max_seen_active:
                    self._max_seen_active = self._active_count
                return ConcurrencyPermit(self)

            self._thread_waiters += 1
            try:
                while True:
                    if self._closed:
                        raise RuntimeError(f"Limiter [{self.name}] is closed")

                    if self._thread_granted > 0:
                        self._thread_granted -= 1
                        self._consecutive_async_grants = 0
                        return ConcurrencyPermit(self)

                    if self._active_count < self.capacity and (not self._async_waiters or self._consecutive_async_grants >= self._max_consecutive_async_grants):
                        self._active_count += 1
                        self._consecutive_async_grants = 0
                        if self._active_count > self._max_seen_active:
                            self._max_seen_active = self._active_count
                        return ConcurrencyPermit(self)

                    remaining = None
                    if deadline is not None:
                        remaining = deadline - time.monotonic()
                        if remaining <= 0:
                            raise TimeoutError(f"Limiter [{self.name}] acquire timed out after {timeout}s")

                    self._thread_condition.wait(timeout=remaining)
            finally:
                self._thread_waiters -= 1
                if self._thread_granted > 0:
                    self._thread_granted -= 1
                    self._release_one_unlocked()

    def _release_one(self) -> None:
        """Thread-safe permit release."""
        with self._lock:
            self._release_one_unlocked()

    def _release_one_unlocked(self) -> None:
        """Transfers permit to next async waiter, waking thread, or decrements active_count."""
        if self._closed:
            self._active_count = max(0, self._active_count - 1)
            return

        # Fairness Check: If thread waiters exist, no VIP task is waiting,
        # and we have granted MAX_CONSECUTIVE_ASYNC_GRANTS to async in a row,
        # yield this permit to a waiting thread to prevent thread starvation.
        has_vip = any(p == 0 for _, _, p in self._async_waiters)
        if (
            self._thread_waiters > 0
            and not has_vip
            and self._consecutive_async_grants >= self._max_consecutive_async_grants
        ):
            self._consecutive_async_grants = 0
            self._thread_granted += 1
            self._thread_condition.notify(1)
            return

        while self._async_waiters:
            fut, loop, prio = self._async_waiters.popleft()
            if not fut.cancelled() and not fut.done():
                if prio != 0:
                    self._consecutive_async_grants += 1
                else:
                    self._consecutive_async_grants = 0

                def _safe_set_result(f=fut):
                    if not f.cancelled() and not f.done():
                        try:
                            f.set_result(None)
                        except (asyncio.InvalidStateError, RuntimeError):
                            self._release_one()
                    else:
                        self._release_one()

                try:
                    loop.call_soon_threadsafe(_safe_set_result)
                    return
                except RuntimeError:
                    pass

        if self._thread_waiters > 0:
            self._consecutive_async_grants = 0
            self._thread_granted += 1
            self._thread_condition.notify(1)
            return

        self._consecutive_async_grants = 0
        self._active_count = max(0, self._active_count - 1)

    def close(self) -> None:
        """Shuts down the limiter, cancelling pending async waiters and unblocking thread waiters."""
        with self._lock:
            self._closed = True
            while self._async_waiters:
                fut, loop, _ = self._async_waiters.popleft()
                if not fut.done() and not fut.cancelled():
                    def _cancel(f=fut):
                        if not f.done() and not f.cancelled():
                            f.cancel()
                    try:
                        loop.call_soon_threadsafe(_cancel)
                    except RuntimeError:
                        pass
            self._thread_condition.notify_all()

    async def acquire(self, priority: int = 1, timeout: Optional[float] = None) -> bool:
        """asyncio.Semaphore compatible interface."""
        await self.acquire_async(priority=priority, timeout=timeout)
        return True

    def release(self) -> None:
        """asyncio.Semaphore / threading.Semaphore compatible interface."""
        self._release_one()

    def locked(self) -> bool:
        """Returns True if the limiter is at full capacity."""
        with self._lock:
            return self._active_count >= self.capacity

    @property
    def is_closed(self) -> bool:
        """Returns True if the limiter has been closed."""
        with self._lock:
            return self._closed

    async def __aenter__(self):
        await self.acquire_async()
        return self

    async def __aexit__(self, exc_type, exc, tb):
        self._release_one()

    def __enter__(self):
        self.acquire_sync()
        return self

    def __exit__(self, exc_type, exc, tb):
        self._release_one()
