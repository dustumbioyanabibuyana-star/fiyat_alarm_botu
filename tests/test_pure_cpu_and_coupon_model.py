import pytest
from scrapers.base import ParsedProduct, is_pure_cpu, is_accessory_for_category, is_valid_category_product


def test_parsed_product_effective_price_without_coupon():
    p = ParsedProduct(
        url="https://example.com/p1",
        title="Test Product",
        normal_price=10000.0,
    )
    assert p.effective_price == 10000.0


def test_parsed_product_effective_price_with_campaign():
    p = ParsedProduct(
        url="https://example.com/p1",
        title="Test Product",
        normal_price=10000.0,
        campaign_price=9000.0,
    )
    assert p.effective_price == 9000.0


def test_parsed_product_effective_price_with_coupon():
    p = ParsedProduct(
        url="https://example.com/p1",
        title="Test Product",
        normal_price=10000.0,
        coupon_discount=1000.0,
        coupon_description="1.000 TL Sepette İndirim",
    )
    assert p.effective_price == 9000.0


def test_parsed_product_effective_price_with_both_campaign_and_coupon():
    p = ParsedProduct(
        url="https://example.com/p1",
        title="Test Product",
        normal_price=10000.0,
        campaign_price=9500.0,
        coupon_discount=1500.0,
        coupon_description="1.500 TL Kupon",
    )
    # 9500 - 1500 = 8000
    assert p.effective_price == 8000.0


def test_is_pure_cpu_genuine_standalone():
    assert is_pure_cpu("AMD Ryzen 7 7800X3D 4.2GHz 96MB Kutusuz Tray İşlemci", "7800x3d") is True
    assert is_pure_cpu("AMD Ryzen 7 9800X3D Soket AM5 4.7GHz 96MB 120W İşlemci", "9800x3d") is True
    assert is_pure_cpu("AMD Ryzen 7 7800X3D Sekiz Çekirdek 4.2 GHz Kutusuz Fansız İşlemci", "7800x3d") is True


def test_is_pure_cpu_rejects_prebuilt_systems():
    assert is_pure_cpu("Vatan Bilgisayar 7800X3D - RTX 5070 Hazır Sistem Oyun Bilgisayarı", "7800x3d") is False
    assert is_pure_cpu("İtopya ModArt-X19 V1 / AMD Ryzen 7 7800X3D / RTX 5080 OEM PAKET", "7800x3d") is False
    assert is_pure_cpu("Sinerji 9800X3D Gaming PC Masaüstü Bilgisayar", "9800x3d") is False


def test_is_pure_cpu_rejects_coolers_and_accessories():
    assert is_pure_cpu("Thermalright Peerless Assassin 7800X3D Uyumlu Sıvı Soğutucu", "7800x3d") is False
    assert is_pure_cpu("DeepCool 7800X3D CPU Cooler Kule Tipi İşlemci Soğutucu", "7800x3d") is False
    assert is_pure_cpu("AM5 7800X3D Thermal Paste Termal Macun", "7800x3d") is False


def test_is_pure_cpu_rejects_books_and_reading_materials():
    book_title = "BEYOND THE SPECS: The Ultimate Guide to Choosing the Right CPU AMD Ryzen 7 7800X3D and the Intel Core i5-14600K"
    assert is_pure_cpu(book_title, "7800x3d") is False
    assert is_pure_cpu("Ryzen 7 7800X3D Donanım Rehberi ve El Kitabı Paperback Edition", "7800x3d") is False
    assert is_pure_cpu("Kindle E-Book: Optimizing 9800X3D Curve Optimizer Manual", "9800x3d") is False


def test_is_accessory_rejects_books_in_hardware_categories():
    book_title = "BEYOND THE SPECS: The Ultimate Guide to Choosing the Right CPU AMD Ryzen 7 7800X3D and the Intel Core i5-14600K"
    assert is_accessory_for_category(book_title, "İşlemci") is True
    assert is_accessory_for_category(book_title, "Ekran Kartı") is True
    assert is_accessory_for_category(book_title, "") is True


def test_is_accessory_rejects_automotive_shock_absorbers():
    t1 = "Yıldızan Terra Organik Maysan Amortisör Ön Sağ Gazlı Bmw 3 Serisi E46 01-05 MAY PS9715205"
    t2 = "Yıldızan Terra Organik Maysan Amortisör Ön Sol Gazlı Rav 4 I 94-00 MAY PS9719327"
    t3 = "Yıldızan Terra Organik Maysan Amortisör Arka Sağ Gazlı Avensis 97-02 MAY PS9719310"
    assert is_accessory_for_category(t1, "İşlemci") is True
    assert is_accessory_for_category(t2, "İşlemci") is True
    assert is_accessory_for_category(t3, "İşlemci") is True
    assert is_accessory_for_category(t1, "Ekran Kartı") is True
    assert is_accessory_for_category(t1, "") is True


def test_is_accessory_rejects_hazard_flashers_and_fire_detectors():
    t_flasor = "Yıldızansrdshop Kırmızı Üçgen Dörtlü Flaşör Düğmesi 6N0953235B VW Transporter"
    t_yangin = "Yıldızanzkra shop LR-5100R Resetlenebilir Yangın İhbar Butonu"
    t_co = "Yıldızan Karbonmonoksit Alarmı, Dijital LCD Ekranlı CO Dedektörü"
    assert is_accessory_for_category(t_flasor, "Oyuncu Monitörü") is True
    assert is_accessory_for_category(t_yangin, "Oyuncu Monitörü") is True
    assert is_accessory_for_category(t_co, "Oyuncu Monitörü") is True
    assert is_accessory_for_category(t_flasor, "İşlemci") is True


def test_is_accessory_rejects_industrial_drivers_and_stationery():
    t_drive = "Yılmaz Sürücü Yılmaz 0,75 Kw 3-faz 380/400 Volt Trifaze AC Sürücüsü Driver"
    t_stamp = "Greathings Matematik İşlem Rulosu Tek İşlem Seçenekli Toplama Çıkarma"
    t_boot = "Pollyboot Power Rigger Çizme Çelik Burunsuz 41 Numara"
    assert is_accessory_for_category(t_drive, "İşlemci") is True
    assert is_accessory_for_category(t_stamp, "İşlemci") is True
    assert is_accessory_for_category(t_boot, "İşlemci") is True


def test_is_accessory_preserves_genuine_cpus():
    t_9850 = "AMD Ryzen 7 9850X3D TRAY 5.60GHz 120MB AM5 İşlemci (Grafik Kart VAR, Fan YOK)"
    t_8700 = "AMD Ryzen 7 8700F İşlemci (8 Çekirdek, AM5 Soket, Wraith Stealth Soğutucu)"
    t_intel = "Intel Core i5-14600K 3.5 GHz 24MB Önbellek 1700p İşlemci"
    assert is_accessory_for_category(t_9850, "İşlemci") is False
    assert is_accessory_for_category(t_8700, "İşlemci") is False
    assert is_accessory_for_category(t_intel, "İşlemci") is False


def test_is_accessory_preserves_genuine_laptop_with_power_adapter():
    t_mac = "APPLE Z1KJ000N9/MacBook Pro/Apple M5 İşlemci(10 Çekirdek CPU-10 Çekirdek GPU)/16GB RAM/1TB SSD/14.2\"/96Watt Adaptör/Space Black"
    assert is_accessory_for_category(t_mac, "Laptop") is False


def test_is_accessory_rejects_cpu_motherboard_bundles():
    t_bundle = "ASUS B650M-AYW WIFI AM5 ANAKART + Amd Ryzen 7 7800X3D AM5 ANAKART+İŞLEMCİ BUNDLE"
    assert is_accessory_for_category(t_bundle, "İşlemci") is True


def test_is_accessory_rejects_shock_absorbers_and_vga_cables():
    t_shock1 = "YıldızanTerra Organik Maysan Amortisör Ön Sağ Gazlı Bmw 3 Serisi E46 01-05 MAY PS9715205 Terra Organik 10257"
    t_shock2 = "YıldızanTerra Organik Maysan Amortisör Ön Sol Gazlı Rav 4 I 94-00 MAY PS9719327 Terra Organik 1025782"
    t_vga = "Bk GiftS-LINK SL-VGA10, 15Pin, İki Ucu Erkek, 10mt, VGA Kablosu"
    t_hdmi = "Ugreen 8K Ultra Yüksek Hızlı HDMI 2.1 Bağlantı Kablosu 2 Metre"
    t_tv = "Grundig 43 GQF 6100 43\" 109 Ekran Uydu Alıcılı Full HD Google Smart QLED TV"

    assert is_accessory_for_category(t_shock1, "İşlemci") is True
    assert is_accessory_for_category(t_shock1, "Oyuncu Monitörü") is True
    assert is_accessory_for_category(t_shock2, "İşlemci") is True
    assert is_accessory_for_category(t_vga, "Oyuncu Monitörü") is True
    assert is_accessory_for_category(t_hdmi, "Oyuncu Monitörü") is True
    assert is_accessory_for_category(t_tv, "Oyuncu Monitörü") is True


def test_is_accessory_rejects_prebuilt_feet_and_mice_in_hazir_sistem():
    t_feet = "Goplast Premium PC Kasası Ayak Modifikasyon Ahtapotu, Bilgisayar Aksesuar"
    t_mouse = "LENOVO LECOO MS130 Usb+Kablolu 7200DPI+9 Tuşlu RGB Aydınlatmalı Gaming Mouse"
    t_stand = "James Donkey Mr20 17\"-32\" Amortisörlü Tekli Monitör Standı Beyaz"
    t_genuine_pc = "DRAGOS DRx9534 i7 14700KF 32GB 1TB NVMe 16GB RTX5080 Oyuncu Oem Paket"

    assert is_accessory_for_category(t_feet, "Hazır Sistem") is True
    assert is_accessory_for_category(t_mouse, "Hazır Sistem") is True
    assert is_accessory_for_category(t_stand, "Hazır Sistem") is True
    assert is_accessory_for_category(t_genuine_pc, "Hazır Sistem") is False


def test_is_valid_category_product_filters_miscategorized_items():
    t_cpu = "AMD Ryzen 7 7800X3D 4.2GHz 96MB AM5 Tray İşlemci"
    t_intel = "Intel Core i5 14400F 2.50GHz 20MB 1700P Tray"
    t_shock = "YıldızanTerra Organik Maysan Amortisör Ön Sağ Gazlı Bmw 3 Serisi E46"
    t_boot = "Mey İthalatı Pollyboot Power Rigger Çizme Çelik Burunsuz 41 Numara"
    t_drive = "Yılmaz 18.5 kw 3-Faz 380/400V Trifaze NZ2400-18.5G/22P-Y YA2"
    t_monitor = "ASUS ROG Strix OLED XG27AQDMG 27\" 240Hz 0.03ms QHD Gaming Monitör"
    t_vga = "Bk GiftS-LINK SL-VGA10, 15Pin, İki Ucu Erkek, 10mt, VGA Kablosu"

    assert is_valid_category_product(t_cpu, "İşlemci") is True
    assert is_valid_category_product(t_intel, "İşlemci") is True
    assert is_valid_category_product(t_shock, "İşlemci") is False
    assert is_valid_category_product(t_boot, "İşlemci") is False
    assert is_valid_category_product(t_drive, "İşlemci") is False
    assert is_accessory_for_category(t_vga, "Oyuncu Monitörü") is True



