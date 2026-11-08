"""
Sıfır Riskli Harici Karşılaştırma Bağlantı Üreteci (`comparison_links.py`)

Kullanıcının istemci tarafında tek tıkla açabileceği Akakçe, Cimri, Google Alışveriş
ve hazır sistemler içerisindeki GPU/CPU münferit parça arama bağlantılarını üretir.

Sıfır Ağ I/O İlkesi (Zero Network I/O Invariant):
Sunucudan hiçbir harici siteye istek atılmaz (sıfır bot tespiti / sıfır ban riski).
Asla `requests`, `urllib.request`, `httpx` veya harici ağ kütüphanesi ithal edilmez.
Tüm linkler `urllib.parse.quote_plus` ile deterministik URL dizesi olarak üretilir.
"""

from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional, Union
from urllib.parse import quote_plus


# Mağaza ve pazarlama gürültü kalıpları (regex)
_CLUTTER_PATTERNS: List[re.Pattern] = [
    # 1. Hazır Sistem & OEM gürültüsü
    re.compile(r'\bOEM\s*Paket(?:i)?\b', re.IGNORECASE),
    re.compile(r'\bOEM\s*Sistem(?:i|ler)?\b', re.IGNORECASE),
    re.compile(r'\bOEM\s*Bilgisayar(?:ı|i)?\b', re.IGNORECASE),
    re.compile(r'\bOEM\b', re.IGNORECASE),
    re.compile(r'\bhaz[ıi]r\s*sistem(?:i|ler)?\b', re.IGNORECASE),
    re.compile(r'\bgaming\s*bilgisayar(?:ı|i)?\b', re.IGNORECASE),
    re.compile(r'\boyuncu\s*bilgisayar(?:ı|i)?\b', re.IGNORECASE),
    re.compile(r'\bmasa[üu]st[üu]\s*oyun\s*bilgisayar(?:ı|i)?\b', re.IGNORECASE),
    re.compile(r'\bmasa[üu]st[üu]\s*bilgisayar(?:ı|i)?\b', re.IGNORECASE),
    re.compile(r'\btoplama\s*bilgisayar(?:ı|i)?\b', re.IGNORECASE),
    re.compile(r'\bgaming\s*pc\b', re.IGNORECASE),
    re.compile(r'\boyuncu\s*pc\b', re.IGNORECASE),
    re.compile(r'\bmasa[üu]st[üu]\s*pc\b', re.IGNORECASE),
    re.compile(r'\b(?:gaming|oyuncu)\s*kasa(?:s[ıi])?\b', re.IGNORECASE),
    re.compile(
        r'(?<!s[ıi]v[ıi]\s)(?<!so[ğg]utma\s)(?<!ses\s)(?<!i[şs]letim\s)\bsistem(?:i|ler)?\b',
        re.IGNORECASE,
    ),

    # 2. Paketleme, Soğutucu ve Tray etiketleri
    re.compile(r'\bkutusuz\b', re.IGNORECASE),
    re.compile(r'\bfans[ıi]z\b', re.IGNORECASE),
    re.compile(r'\btray\b', re.IGNORECASE),
    re.compile(r'\bmpk\b', re.IGNORECASE),
    re.compile(r'\bkutulu\b', re.IGNORECASE),

    # 3. İşletim sistemi etiketleri
    re.compile(r'\bfreedos\b', re.IGNORECASE),
    re.compile(r'\bfdos\b', re.IGNORECASE),
    re.compile(r'\b(?:windows|win|w)\s*11(?:\s*(?:pro|home|single\s*language))?\b', re.IGNORECASE),
    re.compile(r'\b(?:windows|win|w)\s*10(?:\s*(?:pro|home|single\s*language))?\b', re.IGNORECASE),

    # 4. Satıcı / Mağaza filigranları
    re.compile(r'\bvatan\s*bilgisayar\b', re.IGNORECASE),
    re.compile(r'\b[iİıI]topya(?:\s*bilgisayar)?\b', re.IGNORECASE),
    re.compile(r'\b[iİıI]ncehesap(?:\s*bilgisayar)?\b', re.IGNORECASE),
    re.compile(r'\bsinerji(?:\s*bilgisayar)?\b', re.IGNORECASE),
    re.compile(r'\bgaming\.gen\.tr\b', re.IGNORECASE),
    re.compile(r'\btebilon\b', re.IGNORECASE),
    re.compile(r'\bhepsiburada\b', re.IGNORECASE),
    re.compile(r'\btrendyol\b', re.IGNORECASE),
    re.compile(r'\bn11(?:\.com)?\b', re.IGNORECASE),
    re.compile(r'\bamazon(?:\.com(?:\.tr)?)?\b', re.IGNORECASE),
    re.compile(r'\bmediamarkt\b', re.IGNORECASE),
    re.compile(r'\bteknosa\b', re.IGNORECASE),
    re.compile(r'\bidefix\b', re.IGNORECASE),

    # 5. Promosyonel gürültü
    re.compile(r'\bf[ıi]rsat\s*[üu]r[üu]n[üu]\b', re.IGNORECASE),
    re.compile(r'\bg[üu]n[üu]n\s*f[ıi]rsat[ıi]\b', re.IGNORECASE),
    re.compile(r'\bs[üu]per\s*fiyat\b', re.IGNORECASE),
    re.compile(r'\bh[ıi]zl[ıi]\s*kargo\b', re.IGNORECASE),
    re.compile(r'\bayn[ıi]\s*g[üu]n\s*kargo\b', re.IGNORECASE),

    # 6. Garanti & Distribütör etiketleri
    re.compile(r'\b\d+\s*y[ıi]l\s*garanti(?:li)?\b', re.IGNORECASE),
    re.compile(r'\b(?:ithalatç[ıi]|resmi\s*distribütör|türkiye)\s*garantili\b', re.IGNORECASE),
    re.compile(r'\bhepsiburada\s*garantili\b', re.IGNORECASE),

    # 7. Hediye & Satıcı Paket ekleri
    re.compile(r'\+\s*(?:çanta|mouse|hediyeli|hediye|klavye|kulaklık|elektropasaj[^\s]*)\b', re.IGNORECASE),
]


def clean_search_query(title: str, category: str = "") -> str:
    """
    Ürün başlığındaki mağaza gürültüsünü, OEM paket ve işletim sistemi etiketlerini
    temizler; arama motorlarında ve fiyat kıyaslama sitelerinde en yüksek isabet
    oranını sağlayan saf çekirdek anahtar kelimeleri korur.

    Örnekler:
        "LG 27GX700A-B FreeDOS" -> "LG 27GX700A-B"
        "AMD Ryzen 7 7800X3D (Tray, Kutusuz, Fansız)" -> "AMD Ryzen 7 7800X3D"
        "Hazır Sistem AMD Ryzen 5 7500F RTX 5070 OEM Paket" -> "AMD Ryzen 5 7500F RTX 5070"
    """
    if not title:
        return ""

    cleaned = str(title)

    # 1. Tanımlı tüm gürültü şablonlarını temizle
    for pattern in _CLUTTER_PATTERNS:
        cleaned = pattern.sub(" ", cleaned)

    # 1b. İşlemci nesil etiketleri (2.Nesil, 13.Nesil vb.)
    cleaned = re.sub(r'\b\d+\.nesil\b', ' ', cleaned, flags=re.IGNORECASE)

    # 1c. Kategoriye özel gürültü ve ayraç temizliği
    if category:
        cat_lower = category.lower().strip()
        if "monit" in cat_lower or "ekran" in cat_lower:
            cleaned = re.sub(r'\b(?:oyuncu|gaming)\s*monit[öo]r(?:[üu])?\b', ' ', cleaned, flags=re.IGNORECASE)
            cleaned = re.sub(r'\bmonit[öo]r(?:[üu])?\b', ' ', cleaned, flags=re.IGNORECASE)
            cleaned = re.sub(r'\b\d+(?:\.\d+)?\s*(?:ms|mprt)\b', ' ', cleaned, flags=re.IGNORECASE)
            cleaned = re.sub(r'\b\d+\s*hz\b', ' ', cleaned, flags=re.IGNORECASE)
            cleaned = re.sub(r'\b(?:wqhd|uwqhd|qhd|uhd|fhd|2k|4k)\b', ' ', cleaned, flags=re.IGNORECASE)
            cleaned = re.sub(r'\b(?:ips|va|qd-oled|oled|curved|kavisli|pivot|fast\s*va|rapid\s*ips|ultrafast|pulsar)\b', ' ', cleaned, flags=re.IGNORECASE)
            cleaned = re.sub(r'\b\d{3,4}r\b', ' ', cleaned, flags=re.IGNORECASE)
            cleaned = re.sub(r'\b\d+x\s*hoparl[öo]r\b', ' ', cleaned, flags=re.IGNORECASE)
            cleaned = re.sub(r'\bdual\b', ' ', cleaned, flags=re.IGNORECASE)
            cleaned = re.sub(r'\b\d+(?:[.,]\d+)?\s*(?:"|\'\'|inç|inc|″)\b', ' ', cleaned, flags=re.IGNORECASE)
            cleaned = re.sub(r'\b(?:beyaz|siyah)\b', ' ', cleaned, flags=re.IGNORECASE)
            cleaned = re.sub(r'\b\d+\s*cd(?:\/m2)?\b', ' ', cleaned, flags=re.IGNORECASE)
            cleaned = re.sub(r'\b\d{3,4}\s*x\s*\d{3,4}\b', ' ', cleaned, flags=re.IGNORECASE)
            cleaned = re.sub(r'\b(?:dp\s*hdmi(?:\s*usb)?|hdmi(?:\s*\d*(?:\.\d+)?)?|displayport(?:\s*\d*(?:\.\d+)?)?|kvm|dahili\s*hoparl[öo]r|hoparl[öo]rl[üu]|anti-reflection|displayhdr(?:\s*true\s*black)?\s*\d*|clearmr\s*\d*|adaptive\s*sync|freesync|g-sync)\b', ' ', cleaned, flags=re.IGNORECASE)

        if "tv" in cat_lower or "televizyon" in cat_lower:
            cleaned = re.sub(r'\b\d+\s*cm\b', ' ', cleaned, flags=re.IGNORECASE)
            cleaned = re.sub(r'\b(?:uydu\s*al[ıi]c[ıi]l[ıi]|google\s*smart|smart\s*tv|google\s*tv|vidaa|titanos|webos\d*)\b', ' ', cleaned, flags=re.IGNORECASE)
            cleaned = re.sub(r'\b(?:sqd|miniled|mini-led|qled|hi-qled|frameless|dolby\s*vision|dolby\s*atmos|ambilight(?:\s*tv)?|ai\s*sihirli\s*kumanda|hdr\d*)\b', ' ', cleaned, flags=re.IGNORECASE)
            cleaned = re.sub(r'\b\d+(?:[.,]\d+)?\s*(?:"|\'\'|inç|inc|″)\b', ' ', cleaned, flags=re.IGNORECASE)
            cleaned = re.sub(r'\b(?:4k\s*uhd|uhd|oled\s*evo)\b', ' ', cleaned, flags=re.IGNORECASE)

        if any(l in cat_lower for l in ["laptop", "notebook", "dizüstü", "dizustu"]):
            cleaned = re.sub(r'\b(?:ta[şs][ıi]nabilir\s*bilgisayar|gaming\s*laptop|oyuncu\s*bilgisayar[ıi])\b', ' ', cleaned, flags=re.IGNORECASE)
            cleaned = re.sub(r'\b\d+\s*w\b', ' ', cleaned, flags=re.IGNORECASE)
            cleaned = re.sub(r'\b(?:wqxga|wuxga|fhd|qhd|uhd)\b', ' ', cleaned, flags=re.IGNORECASE)

        # Kategori aktifken tırnak ve eğik çizgileri temizle
        cleaned = cleaned.replace('"', ' ').replace("'", ' ').replace('″', ' ').replace('/', ' ').replace('\\', ' ')

    # 2. Boş veya sadece ayraç/boşluk içeren parantezleri temizle (ör: `()`, `( , , )`, `[]`)
    for _ in range(2):
        cleaned = re.sub(r'\([ ,;/|\-]*\)', ' ', cleaned)
        cleaned = re.sub(r'\[[ ,;/|\-]*\]', ' ', cleaned)
        cleaned = re.sub(r'\{[ ,;/|\-]*\}', ' ', cleaned)

    # 3. Parantez içi kenar ayraçlarını temizle: `( - foo )` -> `(foo)`
    cleaned = re.sub(r'\(\s*[,;/|\-]+\s*', '(', cleaned)
    cleaned = re.sub(r'\s*[,;/|\-]+\s*\)', ')', cleaned)
    cleaned = re.sub(r'\[\s*[,;/|\-]+\s*', '[', cleaned)
    cleaned = re.sub(r'\s*[,;/|\-]+\s*\]', ']', cleaned)

    # 4. Ardışık veya tekrarlanan ayraçları normalize et: ` -  / ` -> ` - `
    cleaned = re.sub(r'\s*([,/|\-])(?:\s*[,/|\-])+', r' \1 ', cleaned)

    # 5. Baş ve sondaki ayraçları / boşlukları temizle
    cleaned = re.sub(r'^[\s,;/|\-]+', '', cleaned)
    cleaned = re.sub(r'[\s,;/|\-]+$', '', cleaned)

    # 6. Çoklu boşlukları tek boşluğa indirge ve kırp
    cleaned = re.sub(r'\s+', ' ', cleaned).strip()

    return cleaned


def generate_comparison_links(
    title: str,
    category: str = "",
    hardware_spec: Optional[Union[Dict[str, Any], str]] = None,
) -> Dict[str, str]:
    """
    Kullanıcının istemci tarafında tek tıkla arama yapabileceği harici fiyat karşılaştırma
    bağlantılarını üretir.

    Sıfır Ağ I/O: Sunucudan harici ağ isteği yapılmaz.

    Döndürülen Sözlük Anahtarları:
        - `akakce`: Akakçe ürün arama bağlantısı
        - `cimri`: Cimri ürün arama bağlantısı
        - `google_shopping`: Google Alışveriş ürün arama bağlantısı
        - (Opsiyonel) `akakce_gpu`: Hazır sistemdeki GPU modelinin Akakçe arama bağlantısı
        - (Opsiyonel) `akakce_cpu`: Hazır sistemdeki CPU modelinin Akakçe arama bağlantısı
    """
    clean_q = clean_search_query(title, category=category)
    quoted_clean = quote_plus(clean_q)

    links: Dict[str, str] = {
        "akakce": f"https://www.akakce.com/arama/?q={quoted_clean}",
        "cimri": f"https://www.cimri.com/arama?q={quoted_clean}",
        "google_shopping": f"https://www.google.com/search?tbm=shop&q={quoted_clean}",
    }

    # hardware_spec JSON string ise sözlüğe dönüştür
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

    # Hazır sistem özel donanım parçaları (GPU / CPU)
    gpu = spec_dict.get("gpu")
    if gpu and str(gpu).strip():
        links["akakce_gpu"] = f"https://www.akakce.com/arama/?q={quote_plus(str(gpu).strip())}"

    cpu = spec_dict.get("cpu")
    if cpu and str(cpu).strip():
        links["akakce_cpu"] = f"https://www.akakce.com/arama/?q={quote_plus(str(cpu).strip())}"

    return links
