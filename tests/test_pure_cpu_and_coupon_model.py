import pytest
from scrapers.base import ParsedProduct, is_pure_cpu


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
