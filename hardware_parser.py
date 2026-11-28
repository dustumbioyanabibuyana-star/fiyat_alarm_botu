"""
Donanım Ayrıştırıcı & Sapma Tespit Motoru (`hardware_parser.py`)

Hazır sistem ("Hazır Sistem", "OEM Paket", "Gaming PC") ve donanım ürün başlıklarından
anahtar bileşenleri (GPU, CPU, RAM, SSD) ayrıştırır, normalize eder ve konfigürasyon
değişikliklerini (drift) tespit eder.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple, Union


def _extract_gpu(text: str) -> Optional[str]:
    """Başlık/açıklamadan GPU modelini ayrıştırır ve normalize eder."""
    # 1. NVIDIA RTX
    rtx_match = re.search(
        r'\b(?:GeForce\s+)?RTX\s*(\d{4})(?:\s*(Ti\s*Super|Super\s*Ti|Ti|Super))?\b',
        text,
        re.IGNORECASE,
    )
    if rtx_match:
        model = rtx_match.group(1)
        suffix = (rtx_match.group(2) or "").strip().upper()
        if "TI" in suffix and "SUPER" in suffix:
            suffix_clean = "TI SUPER"
        elif "TI" in suffix:
            suffix_clean = "TI"
        elif "SUPER" in suffix:
            suffix_clean = "SUPER"
        else:
            suffix_clean = ""
        return f"RTX {model} {suffix_clean}".strip()

    # 2. NVIDIA GTX
    gtx_match = re.search(
        r'\b(?:GeForce\s+)?GTX\s*(\d{3,4})(?:\s*(Ti|Super))?\b',
        text,
        re.IGNORECASE,
    )
    if gtx_match:
        model = gtx_match.group(1)
        suffix = (gtx_match.group(2) or "").strip().upper()
        if "TI" in suffix:
            suffix_clean = "TI"
        elif "SUPER" in suffix:
            suffix_clean = "SUPER"
        else:
            suffix_clean = ""
        return f"GTX {model} {suffix_clean}".strip()

    # 3. AMD Radeon RX
    rx_match = re.search(
        r'\b(?:Radeon\s+)?RX\s*(\d{4})(?:\s*(XTX|XT|GRE))?\b',
        text,
        re.IGNORECASE,
    )
    if rx_match:
        model = rx_match.group(1)
        suffix = (rx_match.group(2) or "").strip().upper()
        return f"RX {model} {suffix}".strip()

    # 4. Intel Arc
    arc_match = re.search(
        r'\b(?:Intel\s+)?Arc\s*([AB]\d{3})\b',
        text,
        re.IGNORECASE,
    )
    if arc_match:
        model = arc_match.group(1).upper()
        return f"Arc {model}"

    return None


def _extract_cpu(text: str) -> Optional[str]:
    """Başlık/açıklamadan CPU modelini ayrıştırır ve normalize eder."""
    # 1. Intel Core Ultra
    ultra_match = re.search(
        r'\b(?:Intel\s+)?Core\s+Ultra\s+([3579])[\s-]+(\d{3}[A-Z]*)\b',
        text,
        re.IGNORECASE,
    )
    if ultra_match:
        tier = ultra_match.group(1)
        model = ultra_match.group(2).upper()
        return f"Core Ultra {tier} {model}"

    # 2. Intel Core Mobile (örn: i7-13620H, i5-13420H, i9-14900HX)
    mobile_match = re.search(
        r'\b(?:Intel\s+)?(?:Core\s+)?i([3579])[\s-]+(\d{4,5}[A-Z]*(?:HX|HK|H|U|HS)[A-Z]*)\b',
        text,
        re.IGNORECASE,
    )
    if mobile_match:
        tier = mobile_match.group(1)
        model = mobile_match.group(2).upper()
        return f"i{tier}-{model}"

    # 3. Intel Core Desktop (örn: Core i9 14900K, Core i7 14700K, Core i5 14400F, i5 14400F)
    desktop_intel = re.search(
        r'\b(?:Intel\s+)?(?:Core\s+)?i([3579])[\s-]+(\d{4,5}[A-Z]*)\b',
        text,
        re.IGNORECASE,
    )
    if desktop_intel:
        tier = desktop_intel.group(1)
        model = desktop_intel.group(2).upper()
        return f"Core i{tier} {model}"

    # 4. AMD Ryzen (örn: Ryzen 9 9950X, Ryzen 7 7800X3D, R7 7800X3D, Ryzen 7 8845HS, Ryzen AI 9 HX 370)
    ryzen_ai_match = re.search(
        r'\b(?:AMD\s+)?Ryzen\s+AI\s+([3579])\s+(?:Max\+?\s+|HX\s+|HS\s+)?(\d{3}(?:HX|HS)?)\b',
        text,
        re.IGNORECASE,
    )
    if ryzen_ai_match:
        tier = ryzen_ai_match.group(1)
        model = ryzen_ai_match.group(2).upper()
        return f"Ryzen AI {tier} {model}"

    ryzen_match = re.search(
        r'\b(?:AMD\s+)?(?:Ryzen\s*|R)([3579])[\s-]+(\d{4}(?:HX3D|X3D|XT|HX|HS|X|GT|G|H|U|F|AF)?)\b',
        text,
        re.IGNORECASE,
    )
    if ryzen_match:
        tier = ryzen_match.group(1)
        model = ryzen_match.group(2).upper()
        return f"Ryzen {tier} {model}"

    return None


def _extract_ram(text: str) -> Optional[str]:
    """Başlık/açıklamadan RAM kapasitesini ve tipini ayrıştırır ve normalize eder."""
    # Pattern A: Multi-channel explicit, örn: 2x16GB DDR5 veya 2x8GB DDR4 (tek başına belirtilen)
    multi_alone = re.search(
        r'\b(\d+)\s*x\s*(\d+)\s*GB(?:\s*\d{4,5}\s*MHz)?\s*(DDR[345])\b',
        text,
        re.IGNORECASE,
    )
    if multi_alone:
        count = int(multi_alone.group(1))
        stick_cap = int(multi_alone.group(2))
        total = count * stick_cap
        ddr = multi_alone.group(3).upper()
        return f"{total} GB {ddr}"

    # Pattern B: Standart veya detaylı RAM örn: "32GB (2x16GB) 6000MHz DDR5", "16GB 5600MHz DDR5", "16 GB DDR5"
    std_match = re.search(
        r'\b(\d+)\s*GB\b(?:\s*\([^)]*\))?(?:\s*\d{4,5}\s*MHz)?\s*(DDR[345])\b',
        text,
        re.IGNORECASE,
    )
    if std_match:
        capacity = int(std_match.group(1))
        ddr = std_match.group(2).upper()
        return f"{capacity} GB {ddr}"

    # Pattern C: DDR tipi olmayan genel RAM örn: "16GB RAM"
    ram_match = re.search(
        r'\b(\d+)\s*GB\s+RAM\b',
        text,
        re.IGNORECASE,
    )
    if ram_match:
        capacity = int(ram_match.group(1))
        return f"{capacity} GB"

    return None


def _extract_ssd(text: str) -> Optional[str]:
    """Başlık/açıklamadan SSD kapasitesini ayrıştırır ve normalize eder."""
    # Pattern A: Kapasite önde, örn: 1 TB SSD, 1TB NVMe M.2 SSD, 500GB SSD
    lead_match = re.search(
        r'\b(\d+)\s*(TB|GB)\b(?:\s*(?:NVMe|M\.2|PCIe|Gen\s*[345]|SATA|Plus|Pro|Evo))*'
        r'(?:\s*(?:NVMe|M\.2|PCIe|Gen\s*[345]|SATA|Plus|Pro|Evo))*\s*(?:SSD|NVMe|M\.2)\b',
        text,
        re.IGNORECASE,
    )
    if lead_match:
        raw_val = int(lead_match.group(1))
        unit = lead_match.group(2).upper()
        if unit == "GB":
            if raw_val in (1000, 1024):
                return "1 TB SSD"
            if raw_val in (2000, 2048):
                return "2 TB SSD"
            if raw_val in (4000, 4096):
                return "4 TB SSD"
            if raw_val >= 120:
                return f"{raw_val} GB SSD"
        elif unit == "TB":
            return f"{raw_val} TB SSD"

    # Pattern B: SSD etiketi önde, örn: SSD 1TB, NVMe 500GB
    trail_match = re.search(
        r'\b(?:SSD|NVMe|M\.2)\s+(\d+)\s*(TB|GB)\b',
        text,
        re.IGNORECASE,
    )
    if trail_match:
        raw_val = int(trail_match.group(1))
        unit = trail_match.group(2).upper()
        if unit == "GB":
            if raw_val in (1000, 1024):
                return "1 TB SSD"
            if raw_val in (2000, 2048):
                return "2 TB SSD"
            if raw_val in (4000, 4096):
                return "4 TB SSD"
            if raw_val >= 120:
                return f"{raw_val} GB SSD"
        elif unit == "TB":
            return f"{raw_val} TB SSD"

    return None


def extract_hardware_spec(title: str, description: str = "") -> Dict[str, Any]:
    """
    Ürün başlığı ve açıklamasından temel donanım bileşenlerini (GPU, CPU, RAM, SSD)
    ayrıştırır ve kanonik imza (`raw_signature`) üretir.

    Returns:
        {
            "gpu": Optional[str],
            "cpu": Optional[str],
            "ram": Optional[str],
            "ssd": Optional[str],
            "raw_signature": str
        }
    """
    text = f"{title or ''} {description or ''}".strip()
    if not text:
        return {
            "gpu": None,
            "cpu": None,
            "ram": None,
            "ssd": None,
            "raw_signature": "",
        }

    gpu = _extract_gpu(text)
    cpu = _extract_cpu(text)
    ram = _extract_ram(text)
    ssd = _extract_ssd(text)

    # Kanonik imza oluştur (yalnızca tespit edilen parçaları birleştir)
    signature_parts: List[str] = []
    if gpu:
        signature_parts.append(f"GPU:{gpu}")
    if cpu:
        signature_parts.append(f"CPU:{cpu}")
    if ram:
        signature_parts.append(f"RAM:{ram}")
    if ssd:
        signature_parts.append(f"SSD:{ssd}")

    raw_signature = "|".join(signature_parts)

    return {
        "gpu": gpu,
        "cpu": cpu,
        "ram": ram,
        "ssd": ssd,
        "raw_signature": raw_signature,
    }


def detect_hardware_drift(
    old_spec: Optional[Dict[str, Any]],
    new_spec: Dict[str, Any],
) -> Tuple[bool, List[str]]:
    """
    Eski ve yeni donanım spesifikasyonlarını karşılaştırarak konfigürasyon sapmasını (drift) tespit eder.

    Kural:
    - `old_spec` None, boş veya temel donanım (GPU/CPU) içermiyorsa drift False döner.
    - GPU veya CPU değişimi konfigürasyon değişikliğidir (drift=True).
    - RAM veya SSD değişimi konfigürasyon değişikliğidir (drift=True).

    Returns:
        (drift_detected: bool, changes: List[str])
    """
    if not old_spec or not isinstance(old_spec, dict):
        return False, []
    if not new_spec or not isinstance(new_spec, dict):
        return False, []

    old_gpu = (old_spec.get("gpu") or "").strip()
    old_cpu = (old_spec.get("cpu") or "").strip()

    # Eski kayıtta geçerli bir GPU veya CPU yoksa sapma karşılaştırması anlamsızdır
    if not old_gpu and not old_cpu:
        return False, []

    changes: List[str] = []

    # 1. GPU Değişimi
    new_gpu = (new_spec.get("gpu") or "").strip()
    if old_gpu and new_gpu and old_gpu.lower() != new_gpu.lower():
        changes.append(f"Ekran Kartı: {old_gpu} ➔ {new_gpu}")

    # 2. CPU Değişimi
    new_cpu = (new_spec.get("cpu") or "").strip()
    if old_cpu and new_cpu and old_cpu.lower() != new_cpu.lower():
        changes.append(f"İşlemci: {old_cpu} ➔ {new_cpu}")

    # 3. RAM Değişimi
    old_ram = (old_spec.get("ram") or "").strip()
    new_ram = (new_spec.get("ram") or "").strip()
    if old_ram and new_ram and old_ram.lower() != new_ram.lower():
        changes.append(f"RAM: {old_ram} ➔ {new_ram}")

    # 4. SSD Değişimi
    old_ssd = (old_spec.get("ssd") or "").strip()
    new_ssd = (new_spec.get("ssd") or "").strip()
    if old_ssd and new_ssd and old_ssd.lower() != new_ssd.lower():
        changes.append(f"SSD: {old_ssd} ➔ {new_ssd}")

    drift = len(changes) > 0
    return drift, changes


def is_laptop(title: str, category: str = "") -> bool:
    """
    Belirtilen ürünün bir dizüstü bilgisayar / laptop olup olmadığını tespit eder.
    Vatan Bilgisayar gibi mağazalar laptopları 'Oyun Bilgisayarı' altına koyup
    başlıkta 'laptop' kelimesi yerine '16inc', '15.6inc', '14inc', '240H' gibi
    ekran ve mobil işlemci kodları kullanır.
    """
    cat_lower = (category or "").lower().strip()
    title_lower = (title or "").lower().strip()

    # 1. Doğrudan kelime kontrolü
    if any(l in cat_lower or l in title_lower for l in ["laptop", "notebook", "dizüstü", "dizustu", "macbook"]):
        return True

    # 2. Ekran boyutu (inc / inç / ") göstergesi (Masaüstü kasalarda ekran boyutu yer almaz)
    has_screen_size = bool(re.search(r'\b(?:13|14|15|16|17|18)(?:[.,]\d+)?\s*(?:inc|inç|")', title, re.IGNORECASE))

    # 3. Mobil işlemci kodları (HX, HS, H, U veya Core Ultra H veya Ryzen AI)
    has_mobile_cpu = bool(re.search(r'\b\d{3,5}(?:HX|HS|H|U)\b', title, re.IGNORECASE) or re.search(r'\bRyzen\s+AI\b', title, re.IGNORECASE))

    # 4. Tanınmış laptop serileri
    laptop_families = [
        "nitro", "legion", "zephyrus", "strix scar", "tuf gaming f", "tuf gaming a",
        "katana", "crosshair", "victus", "omen", "predator", "loq", "cyborg",
        "vivobook", "zenbook", "ideapad", "thinkpad", "pavilion", "aspire", "swift"
    ]
    has_laptop_family = any(fam in title_lower for fam in laptop_families)

    if has_screen_size and (has_mobile_cpu or has_laptop_family):
        return True
    if has_mobile_cpu and has_laptop_family:
        return True

    return False


def is_prebuilt_system(
    title: str,
    category: str = "",
    hardware_spec: Optional[Union[Dict[str, Any], str]] = None,
) -> bool:
    """
    Belirtilen ürünün bir Hazır Sistem / OEM Paket / Masaüstü Bilgisayar (prebuilt PC)
    olup olmadığını tespit eder.

    Hazır sistemler mağazaya özel toplama bilgisayarlardır (İtopya OEM Paket, İncehesap
    Hazır Sistem vb.). Standart tekil donanım bileşeni olmadıkları için Akakçe veya
    harici pazaryerlerinde doğrudan ürün modeli olarak listelenmezler ve tekil bir
    parçanın (örn: RTX 5070 ekran kartı) fiyatıyla kıyaslanamazlar.
    """
    cat_lower = (category or "").lower().strip()
    title_lower = (title or "").lower().strip()

    # 1. Dizüstü / Laptop ise hazır masaüstü sistem değildir
    if is_laptop(title, category):
        return False

    # 2. Kategori kontrolleri
    prebuilt_cats = [
        "hazır sistem", "hazir sistem", "oem paket", "oem sistem",
        "oyun bilgisayarı", "oyuncu bilgisayarı", "masaüstü", "masaustu",
        "gaming pc", "toplama bilgisayar",
    ]
    if any(k in cat_lower for k in prebuilt_cats):
        return True

    # 3. Başlık anahtar kelime kontrolleri
    prebuilt_keywords = [
        "oem paket", "oem sistem", "hazır sistem", "hazir sistem",
        "gaming pc", "oyuncu pc", "masaüstü pc", "oyuncu bilgisayarı",
        "masaüstü bilgisayar", "toplama bilgisayar", "oyun bilgisayarı",
        "gaming kasa /", "oyuncu kasası /",
    ]
    if any(k in title_lower for k in prebuilt_keywords):
        return True

    # 4. Mağazaların özel hazır sistem adlandırma desenleri (DH-ANT, DRAGON, PLANET, BLADE, TECHNOPAT vb.)
    if re.search(
        r'\b(?:DH-[A-Z0-9]+|DRAGON-[A-Z0-9]+|TECHNOPAT-[A-Z0-9]+|PLANET-[A-Z0-9]+|BLADE-[A-Z0-9]+|VOK-[A-Z0-9]+|ELRAENN-[A-Z0-9]+|MODART-[A-Z0-9]+|FREKANS-[A-Z0-9]+|GOAT-[A-Z0-9]+)\b\s*/',
        title,
        re.IGNORECASE,
    ):
        return True

    # 5. Çoklu donanım bileşeni tespiti (Hem bağımsız GPU hem CPU içeriyorsa bu bir sistemdir)
    spec_dict: Dict[str, Any] = {}
    if isinstance(hardware_spec, dict):
        spec_dict = hardware_spec
    elif isinstance(hardware_spec, str) and hardware_spec.strip():
        try:
            import json
            parsed = json.loads(hardware_spec)
            if isinstance(parsed, dict):
                spec_dict = parsed
        except Exception:
            spec_dict = {}

    if not spec_dict and title:
        spec_dict = extract_hardware_spec(title, category)

    if spec_dict.get("gpu") and spec_dict.get("cpu"):
        return True

    return False


def format_spec_summary(spec: Optional[Dict[str, Any]]) -> str:
    """
    Donanım sözlüğünü okunabilir temiz bir özet dizeye dönüştürür.
    Örnek: "RTX 5070 | Ryzen 5 7500F | 16 GB DDR5 | 1 TB SSD"
    Eksik bileşenler varsa yalnızca bulunanlar listelenir.
    """
    if not spec or not isinstance(spec, dict):
        return ""

    items: List[str] = []
    for key in ("gpu", "cpu", "ram", "ssd"):
        val = spec.get(key)
        if val and isinstance(val, str) and val.strip():
            items.append(val.strip())

    return " | ".join(items)


def extract_brand(text: str) -> Optional[str]:
    """
    Metinden teknoloji / donanım markasını tespit eder ve normalize eder.
    Alt markaları (ROG -> Asus, Legion -> Lenovo, Victus -> HP vb.) ana markaya bağlar.
    """
    if not text:
        return None
    t = text.lower()

    # 1. Öncelikli Alt Markalar (Doğrudan ana markaya eşlenir)
    sub_brands = [
        (r'\b(?:rog|tuf\s*gaming|tuf|proart)\b', "Asus"),
        (r'\b(?:legion|loq|ideapad|thinkpad)\b', "Lenovo"),
        (r'\b(?:nitro|predator|aspire|swift)\b', "Acer"),
        (r'\b(?:victus|omen|pavilion)\b', "HP"),
        (r'\b(?:excalibur|nirvana)\b', "Casper"),
        (r'\b(?:tulpar|abra|huma|semruk)\b', "Monster"),
        (r'\b(?:aorus|aero)\b', "Gigabyte"),
        (r'\b(?:odyssey)\b', "Samsung"),
        (r'\b(?:ultragear)\b', "LG"),
        (r'\b(?:evnia)\b', "Philips"),
        (r'\b(?:zowie)\b', "BenQ"),
        (r'\b(?:macbook)\b', "Apple"),
        (r'\b(?:alienware)\b', "Dell"),
    ]
    for pattern, brand in sub_brands:
        if re.search(pattern, t):
            return brand

    # 2. Ana Markalar
    primary_brands = [
        "Apple", "Asus", "Lenovo", "Acer", "MSI", "Dell", "HP", "Casper", "Monster",
        "Gigabyte", "Samsung", "LG", "Philips", "TCL", "BenQ", "ViewSonic", "AOC",
        "Sony", "Toshiba", "Hisense", "Vestel", "Grundig", "Onvo", "Next", "Xiaomi",
        "Huawei", "Honor", "Palit", "Gainward", "Galax", "Inno3D", "Zotac", "Sapphire",
        "PowerColor", "XFX", "ASRock", "Colorful", "PNY", "Leadtek", "Afox",
        "Corsair", "Kingston", "G.Skill", "Crucial", "TeamGroup", "Team", "Patriot",
        "TwinMOS", "Hiksemi", "Hikvision", "Kioxia", "Western Digital", "WD",
        "Seagate", "Lexar", "Silicon Power", "Goodram", "Adata", "XPG", "Netac",
        "Logitech", "Razer", "SteelSeries", "HyperX", "Glorious", "Wooting", "Pulsar",
        "Spardox", "Twisted Minds", "GameBooster", "Rampage", "Gamepower", "Aryond",
        "Npc", "Dragos", "Turbox", "Koorui", "Titan Army", "Zeus", "Dahua", "Iiyama",
        "NZXT", "Thermaltake", "Cougar", "Lian Li", "DeepCool", "Antec", "FSP",
        "Seasonic", "Zalman", "Cooler Master", "Arctic", "Thermalright", "Noctua"
    ]
    for b in primary_brands:
        pattern = r'\b' + re.escape(b.lower()) + r'\b'
        if re.search(pattern, t):
            return b

    # 2.5 Yapışık Marka Tespiti (örn: SpardoxSG-49165 -> Spardox, MSICYBORG -> MSI, AsusTUF -> Asus)
    raw_first = text.strip().split()[0] if text else ""
    for b in primary_brands:
        if len(b) >= 3:
            pattern = r'^' + re.escape(b) + r'(?=[A-Z0-9_\-\."])'
            if re.match(pattern, raw_first, re.IGNORECASE):
                return b

    # 3. Yapışık Marka / Model Ayrıştırma (örn: SpardoxSG-49165 -> Spardox)
    first_tok = re.split(r'[\s/_-]+', text.strip())[0] if text else ""
    m_glued = re.match(r'^([A-Za-z]{3,15})([A-Z]{2,}-?\w+)', first_tok)
    if m_glued:
        cand_b = m_glued.group(1).capitalize()
        for b in primary_brands:
            if cand_b.lower() == b.lower():
                return b
        return cand_b

    # 4. Akıllı İlk Kelime Marka Çıkarımı (Türk e-ticaretinde ilk kelime %95 markadır)
    if (
        len(first_tok) >= 3
        and first_tok.isalpha()
        and first_tok.lower() not in {
            "oem", "gaming", "oyuncu", "bilgisayar", "hazir", "hazır", "kasa", "sistem",
            "ekran", "karti", "kartı", "islemci", "işlemci", "monitor", "monitör",
            "kablo", "adaptor", "adaptör", "donanim", "fiyat", "indirim", "firsat", "yeni"
        }
    ):
        return first_tok.capitalize()

    return None


def extract_laptop_model_or_mpn(title: str) -> Optional[str]:
    """
    Laptop başlığından üretici parça kodunu (MPN/MTM) veya sadeleştirilmiş model serisini çıkarır.
    Akakçe aramalarında tam isabetli sonuç almayı sağlar.
    """
    if not title:
        return None

    brand = extract_brand(title) or ""

    # 1. Apple Parça Kodu (örn: MDHE4TU/A, MJ2G4TU/A)
    m_apple = re.search(r'\b([A-Z0-9]{5,7}/[A-Z])\b', title, re.IGNORECASE)
    if m_apple:
        return m_apple.group(1).upper()

    # 2. Lenovo MTM Kodu (örn: 83JE00WGTR, 83F3008BTR, 82XV00NJTX)
    m_lenovo = re.search(r'\b(8[0-9][A-Z0-9]{6,8}(?:TR|TX)?)\b', title, re.IGNORECASE)
    if m_lenovo and (brand == "Lenovo" or not brand):
        return f"Lenovo {m_lenovo.group(1).upper()}"

    # 3. Asus Model/Parça Kodu (örn: FA506NCG-HN265, G614PH-RV056, FX608JHI-TU231)
    m_asus = re.search(r'\b([A-Za-z0-9]{5,8}-[A-Za-z0-9]{4,7})\b', title)
    if m_asus:
        part1 = m_asus.group(1).split('-')[0]
        if any(ch.isdigit() for ch in part1) and any(ch.isalpha() for ch in part1):
            if brand == "Asus" or not brand:
                return f"Asus {m_asus.group(1).upper()}"

    # 4. Acer Part Kodu (örn: NH.QZ8EY.003, NX.KSJEY.001)
    m_acer = re.search(r'\b([A-Z]{2}\.[A-Z0-9]{5,7}\.\d{3})\b', title, re.IGNORECASE)
    if m_acer:
        return f"Acer {m_acer.group(1).upper()}"

    # 5. Casper Model Kodu (örn: G870.240H-BV60X-C -> G870, G880, S100)
    m_casper = re.search(r'\b([GS]\d{3,4})\.[A-Za-z0-9\-]+\b', title, re.IGNORECASE)
    if m_casper:
        return f"Casper {m_casper.group(1).upper()}"

    # 6. MSI Model Kodu (örn: A2XWIG-090XTR, B2WJ-022TR, B13VGK-1036TR)
    m_msi = re.search(r'\b([A-Z0-9]{4,8}-\d{3,5}(?:TR|XTR)?)\b', title, re.IGNORECASE)
    if m_msi and (brand == "MSI" or not brand):
        return f"MSI {m_msi.group(1).upper()}"

    # 7. HP Parça Kodu (örn: 80D31EA, 16-AP0032NT)
    m_hp_ea = re.search(r'\b([0-9][A-Z0-9]{5}EA)\b', title, re.IGNORECASE)
    if m_hp_ea:
        return f"HP {m_hp_ea.group(1).upper()}"
    m_hp_omen = re.search(r'\b(\d{2}-[A-Za-z0-9]{6,8})\b', title, re.IGNORECASE)
    if m_hp_omen and (brand == "HP" or not brand):
        return f"HP {m_hp_omen.group(1).upper()}"

    return None


def extract_screen_inch(title: str) -> Optional[float]:
    """
    Monitör veya TV başlığından ekran boyutunu inç (inch) cinsinden çıkarır.
    Örnek: '49"', '49 inç', '27 inch', '31.5"' -> 49.0, 27.0, 31.5
    """
    if not title:
        return None
    m = re.search(r'(\d{2}(?:\.\d)?)\s*(?:["\'\u201d]|(?:\b(?:inc|inç|ekran)\b))', title, re.IGNORECASE)
    if m:
        try:
            return float(m.group(1))
        except ValueError:
            return None
    return None


def extract_monitor_model(title: str) -> Optional[str]:
    """
    Monitör başlığından üretici model kodunu çıkarır (örn: SG-49165CRQA, MD2729-K3, VG27AQ, 271QRX, G50SF).
    Genel teknik özellikleri (1500R, 165Hz, 1ms, 2xhoparlör vb.) model kodu olarak algılamaz.
    """
    if not title:
        return None

    # Genel donanım / teknik özellikleri temizle
    generic_spec_pattern = re.compile(
        r'\b('
        r'\d{3,4}R|'  # Kavis: 1000R, 1500R, 1800R
        r'\d{2,3}\s*Hz|'  # Yenileme: 144Hz, 165Hz, 240Hz, 280Hz
        r'\d+(?:\.\d+)?\s*ms|'  # Tepki süresi: 1ms, 0.5ms
        r'\d+x\s*(?:hoparl\w*|\d+w)|'  # Hoparlör: 2xhoparlör, 2x2w
        r'Full\s*HD|FHD|QHD|WQHD|DQHD|UHD|4K|2K|Dual\s*QHD|'  # Çözünürlük
        r'IPS|VA|TN|OLED|QD-OLED|WLED|Mini\s*LED|'  # Panel
        r'Curved|Kavisli|Pivot|FreeSync|G-Sync|HDR\d*|Type-C|HDMI|DP|Speaker|'  # Özellikler
        r'Gaming|Oyuncu|Monit[oö]r[uü]?'  # Kategori terimleri
        r')\b',
        re.IGNORECASE
    )

    cleaned = generic_spec_pattern.sub(' ', title)
    cleaned = re.sub(r'\b\d{2}(?:\.\d)?\s*(?:["\'\u201d]|inc|inç|ekran)\b', ' ', cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r'[,/\\()+]', ' ', cleaned)
    tokens = [t.strip() for t in cleaned.split() if t.strip()]

    skip_brands = {
        "SPARDOX", "ASUS", "MSI", "SAMSUNG", "LG", "AOC", "ACER", "GIGABYTE", "DELL",
        "HP", "BENQ", "VIEWSONIC", "PHILIPS", "NPC", "TUF", "ROG", "MAG", "ODYSSEY",
        "EVNIA", "ZOWIE", "ULTRAGEAR", "ALIENWARE", "PREDATOR", "NITRO", "LEGION",
        "TWISTED", "MINDS", "GAMEBOOSTER", "RAMPAGE", "GAMEPOWER", "DRAGOS", "TURBOX",
        "KOORUI", "TITAN", "ARMY", "DAHUA", "IIYAMA"
    }

    brand = extract_brand(title)
    for tok in tokens:
        t_clean = tok.strip('-').upper()
        if t_clean in skip_brands:
            continue
        # Eğer marka ile yapışık ise markayı baştan ayır (örn: SpardoxSG-49165CRQA -> SG-49165CRQA)
        if brand and tok.lower().startswith(brand.lower()) and len(tok) > len(brand):
            tok = tok[len(brand):].lstrip('-_ ')
            t_clean = tok.strip('-').upper()
        # Model kodları en az 4 karakter ve harf + rakam içermelidir (örn: SG-49165CRQA, MD2729-K3, VG27AQ)
        if len(t_clean) >= 4 and any(c.isdigit() for c in t_clean) and any(c.isalpha() for c in t_clean):
            return tok

    return None
