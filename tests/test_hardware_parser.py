"""
Birim Testleri: Donanım Ayrıştırıcı & Sapma Tespit Motoru (`hardware_parser.py`)
"""
import pytest
from fiyat_alarm_botu.hardware_parser import (
    extract_hardware_spec,
    detect_hardware_drift,
    format_spec_summary,
)


class TestHardwareParserSpecExtraction:
    """extract_hardware_spec fonksiyonu için testler."""

    @pytest.mark.parametrize("title,expected_gpu", [
        ("ASUS TUF GeForce RTX 5090 32GB Gaming PC", "RTX 5090"),
        ("MSI GAMING TRIO RTX 5080 16GB Hazır Sistem", "RTX 5080"),
        ("GIGABYTE RTX 5070 TI AORUS MASTER 16GB", "RTX 5070 TI"),
        ("ASUS Dual GeForce RTX 5070 12GB GDDR7", "RTX 5070"),
        ("Inno3D RTX 5060 TI TWIN X2 8GB OEM Sistem", "RTX 5060 TI"),
        ("ZOTAC Gaming GeForce RTX 5060 Twin Edge", "RTX 5060"),
        ("Palit RTX 5050 StormX 6GB Hazır Kasa", "RTX 5050"),
        ("ASUS ROG Strix RTX 4090 24GB White Edition", "RTX 4090"),
        ("Galax RTX 4080 SUPER SG 16GB", "RTX 4080 SUPER"),
        ("PNY RTX 4080 16GB XLR8 Gaming", "RTX 4080"),
        ("MSI GeForce RTX 4070 Ti SUPER 16G Ventus 3X", "RTX 4070 TI SUPER"),
        ("Gainward RTX 4070 Ti Phoenix 12GB", "RTX 4070 TI"),
        ("ZOTAC RTX 4070 SUPER Twin Edge 12GB", "RTX 4070 SUPER"),
        ("ASUS DUAL GeForce RTX 4070 OC 12GB", "RTX 4070"),
        ("MSI RTX 4060 Ti VENTUS 2X BLACK 8GB", "RTX 4060 TI"),
        ("Gigabyte RTX 4060 Eagle OC 8GB", "RTX 4060"),
        ("ASUS Dual RTX 3050 OC 6GB", "RTX 3050"),
        ("MSI GTX 1650 D6 Ventus XS OC 4GB", "GTX 1650"),
        ("Gigabyte GTX 1660 SUPER OC 6GB", "GTX 1660 SUPER"),
    ])
    def test_extract_gpu_nvidia(self, title, expected_gpu):
        spec = extract_hardware_spec(title)
        assert spec["gpu"] == expected_gpu

    @pytest.mark.parametrize("title,expected_gpu", [
        ("PowerColor Radeon RX 9070 XT Hellhound 16GB", "RX 9070 XT"),
        ("Sapphire Pure RX 9070 16GB Gaming PC", "RX 9070"),
        ("Sapphire Nitro+ Radeon RX 7900 XTX Vapor-X 24GB", "RX 7900 XTX"),
        ("XFX Speedster MERC310 Radeon RX 7900 XT 20GB", "RX 7900 XT"),
        ("Gigabyte Radeon RX 7800 XT GAMING OC 16GB", "RX 7800 XT"),
        ("ASUS TUF Radeon RX 7700 XT OC Edition 12GB", "RX 7700 XT"),
        ("PowerColor Fighter RX 7600 XT 16GB", "RX 7600 XT"),
        ("Sapphire Pulse AMD Radeon RX 7600 8GB", "RX 7600"),
        ("XFX Speedster SWFT 210 Radeon RX 6600 8GB", "RX 6600"),
    ])
    def test_extract_gpu_amd(self, title, expected_gpu):
        spec = extract_hardware_spec(title)
        assert spec["gpu"] == expected_gpu

    @pytest.mark.parametrize("title,expected_gpu", [
        ("Sparkle Intel Arc A770 Titan OC 16GB", "Arc A770"),
        ("ASRock Challenger Intel Arc A750 8GB", "Arc A750"),
        ("Intel Arc B580 Limited Edition 12GB", "Arc B580"),
        ("Gunnir Intel Arc B570 Photon 10GB", "Arc B570"),
    ])
    def test_extract_gpu_intel(self, title, expected_gpu):
        spec = extract_hardware_spec(title)
        assert spec["gpu"] == expected_gpu

    @pytest.mark.parametrize("title,expected_cpu", [
        ("AMD Ryzen 9 9950X 4.3GHz AM5 İşlemcili Sistem", "Ryzen 9 9950X"),
        ("AMD Ryzen 7 9800X3D Sekiz Çekirdek 4.7GHz", "Ryzen 7 9800X3D"),
        ("AMD Ryzen 7 7800X3D 4.2GHz 96MB AM5", "Ryzen 7 7800X3D"),
        ("AMD Ryzen 5 7600X 4.7GHz AM5 Kutusuz", "Ryzen 5 7600X"),
        ("AMD Ryzen 5 7500F 3.7GHz 32MB AM5 MPK", "Ryzen 5 7500F"),
        ("AMD Ryzen 7 5700X 3.4GHz AM4 Tray", "Ryzen 7 5700X"),
        ("AMD Ryzen 5 5600 3.5GHz AM4 35MB Box", "Ryzen 5 5600"),
        ("AMD Ryzen 5 5500 3.6GHz AM4 MPK İşlemci", "Ryzen 5 5500"),
        ("Sistem R7 7800X3D / RTX 4070 Super", "Ryzen 7 7800X3D"),
        ("Hazır Sistem R5 7500F 16GB 1TB SSD", "Ryzen 5 7500F"),
    ])
    def test_extract_cpu_amd_ryzen(self, title, expected_cpu):
        spec = extract_hardware_spec(title)
        assert spec["cpu"] == expected_cpu

    @pytest.mark.parametrize("title,expected_cpu", [
        ("Intel Core i9 14900K 3.2GHz LGA1700", "Core i9 14900K"),
        ("Intel Core i7 14700K 3.4GHz LGA1700 Kutusuz", "Core i7 14700K"),
        ("Intel Core i5 14400F 2.5GHz 20MB LGA1700", "Core i5 14400F"),
        ("Intel Core i5 13400F 2.5GHz LGA1700 MPK", "Core i5 13400F"),
        ("Intel Core i5 12400F 2.50GHz LGA1700", "Core i5 12400F"),
        ("Intel Core Ultra 7 265K 3.9GHz LGA1851", "Core Ultra 7 265K"),
        ("Intel Core Ultra 5 245K 4.2GHz LGA1851", "Core Ultra 5 245K"),
        ("Monster Tulpar T7 V20.6 i7-13620H 16GB 1TB SSD", "i7-13620H"),
        ("Acer Nitro 5 i5-13420H RTX 4050 16GB 512GB SSD", "i5-13420H"),
        ("Gaming PC i5 14400F RTX 4060 Ti 16GB DDR5", "Core i5 14400F"),
    ])
    def test_extract_cpu_intel(self, title, expected_cpu):
        spec = extract_hardware_spec(title)
        assert spec["cpu"] == expected_cpu

    @pytest.mark.parametrize("title,expected_ram", [
        ("Gamer PC Ryzen 7 7800X3D 64 GB DDR5 RTX 4090", "64 GB DDR5"),
        ("Sistem Ryzen 5 7500F 32GB DDR5 RTX 4070 1TB SSD", "32 GB DDR5"),
        ("Hazır Kasa i5 14400F 16 GB DDR5 RTX 4060", "16 GB DDR5"),
        ("PC Ryzen 5 5600 32 GB DDR4 RTX 3060", "32 GB DDR4"),
        ("Hazır Sistem i5 12400F 16GB DDR4 RTX 3050", "16 GB DDR4"),
        ("Ekonomik Sistem Ryzen 5 5500 8 GB DDR4 GTX 1650", "8 GB DDR4"),
        ("Sistem Ryzen 7 7800X3D 2x16GB DDR5 RTX 4070", "32 GB DDR5"),
        ("Sistem Ryzen 5 5600 2x8GB DDR4 RTX 3060", "16 GB DDR4"),
        ("Hyper PC 32GB (2x16GB) 6000MHz DDR5 RTX 4080", "32 GB DDR5"),
        ("Modart PC 16GB 5600MHz DDR5 RTX 4060", "16 GB DDR5"),
    ])
    def test_extract_ram(self, title, expected_ram):
        spec = extract_hardware_spec(title)
        assert spec["ram"] == expected_ram

    @pytest.mark.parametrize("title,expected_ssd", [
        ("Ultra PC 4 TB SSD RTX 5090 Ryzen 9 9950X", "4 TB SSD"),
        ("Gaming PC 2 TB SSD RTX 4080 32GB DDR5", "2 TB SSD"),
        ("Sistem 1 TB SSD RTX 4070 Ryzen 5 7500F", "1 TB SSD"),
        ("Hazır Kasa 512 GB SSD RTX 4060 16GB DDR5", "512 GB SSD"),
        ("PC 500 GB SSD RTX 3060 Ryzen 5 5600", "500 GB SSD"),
        ("Ekonomik Kasa 256 GB SSD GTX 1650 8GB", "256 GB SSD"),
        ("PC 1TB NVMe M.2 SSD RTX 4060 Ti 16GB", "1 TB SSD"),
        ("Sistem 500GB NVME M.2 SSD Ryzen 5 7500F", "500 GB SSD"),
        ("Monster 2TB NVMe SSD RTX 4070 32GB DDR5", "2 TB SSD"),
    ])
    def test_extract_ssd(self, title, expected_ssd):
        spec = extract_hardware_spec(title)
        assert spec["ssd"] == expected_ssd

    def test_extract_full_prebuilt_system_canonical_signature(self):
        title = "Hyper Edge | AMD Ryzen 5 7500F | 16 GB DDR5 | ASUS RTX 5060 TI 8 GB | 1 TB SSD OEM Paket"
        spec = extract_hardware_spec(title)

        assert spec["gpu"] == "RTX 5060 TI"
        assert spec["cpu"] == "Ryzen 5 7500F"
        assert spec["ram"] == "16 GB DDR5"
        assert spec["ssd"] == "1 TB SSD"
        assert spec["raw_signature"] == "GPU:RTX 5060 TI|CPU:Ryzen 5 7500F|RAM:16 GB DDR5|SSD:1 TB SSD"

    def test_extract_turkish_store_format_with_slashes(self):
        title = "DH-TIGER/AMD Ryzen 5 7500F/ASUS GeForce RTX 4060 DUAL OC 8GB/16GB DDR5/500GB NVME M.2 SSD/GAMING BILGISAYAR"
        spec = extract_hardware_spec(title)

        assert spec["gpu"] == "RTX 4060"
        assert spec["cpu"] == "Ryzen 5 7500F"
        assert spec["ram"] == "16 GB DDR5"
        assert spec["ssd"] == "500 GB SSD"
        assert spec["raw_signature"] == "GPU:RTX 4060|CPU:Ryzen 5 7500F|RAM:16 GB DDR5|SSD:500 GB SSD"

    def test_extract_standalone_gpu_only(self):
        title = "ASUS GeForce RTX 4070 SUPER 12GB GDDR6X 192 Bit Ekran Kartı"
        spec = extract_hardware_spec(title)

        assert spec["gpu"] == "RTX 4070 SUPER"
        assert spec["cpu"] is None
        assert spec["ram"] is None
        assert spec["ssd"] is None
        assert spec["raw_signature"] == "GPU:RTX 4070 SUPER"

    def test_extract_standalone_cpu_only(self):
        title = "AMD Ryzen 7 7800X3D 4.2 GHz 8 Çekirdek 104MB Cache AM5 İşlemci"
        spec = extract_hardware_spec(title)

        assert spec["gpu"] is None
        assert spec["cpu"] == "Ryzen 7 7800X3D"
        assert spec["ram"] is None
        assert spec["ssd"] is None
        assert spec["raw_signature"] == "CPU:Ryzen 7 7800X3D"

    def test_extract_generic_product_returns_empty_signature(self):
        title = "Logitech G502 Hero Yüksek Performanslı Oyuncu Mouse"
        spec = extract_hardware_spec(title)

        assert spec["gpu"] is None
        assert spec["cpu"] is None
        assert spec["ram"] is None
        assert spec["ssd"] is None
        assert spec["raw_signature"] == ""


class TestHardwareDriftDetection:
    """detect_hardware_drift fonksiyonu için testler."""

    def test_detect_gpu_drift_upgrade_or_sidegrade(self):
        old_spec = {
            "gpu": "RTX 5070",
            "cpu": "Ryzen 5 7500F",
            "ram": "16 GB DDR5",
            "ssd": "1 TB SSD",
        }
        new_spec = {
            "gpu": "RX 9070",
            "cpu": "Ryzen 5 7500F",
            "ram": "16 GB DDR5",
            "ssd": "1 TB SSD",
        }

        drift, changes = detect_hardware_drift(old_spec, new_spec)
        assert drift is True
        assert len(changes) == 1
        assert changes[0] == "Ekran Kartı: RTX 5070 ➔ RX 9070"

    def test_detect_gpu_downgrade_drift(self):
        old_spec = {
            "gpu": "RTX 5070",
            "cpu": "Ryzen 5 7500F",
            "ram": "16 GB DDR5",
            "ssd": "1 TB SSD",
        }
        new_spec = {
            "gpu": "RTX 5060",
            "cpu": "Ryzen 5 7500F",
            "ram": "16 GB DDR5",
            "ssd": "1 TB SSD",
        }

        drift, changes = detect_hardware_drift(old_spec, new_spec)
        assert drift is True
        assert changes == ["Ekran Kartı: RTX 5070 ➔ RTX 5060"]

    def test_detect_cpu_drift(self):
        old_spec = {
            "gpu": "RTX 4060",
            "cpu": "Ryzen 5 7500F",
            "ram": "16 GB DDR5",
            "ssd": "1 TB SSD",
        }
        new_spec = {
            "gpu": "RTX 4060",
            "cpu": "Ryzen 5 5600",
            "ram": "16 GB DDR5",
            "ssd": "1 TB SSD",
        }

        drift, changes = detect_hardware_drift(old_spec, new_spec)
        assert drift is True
        assert changes == ["İşlemci: Ryzen 5 7500F ➔ Ryzen 5 5600"]

    def test_detect_ram_and_ssd_drift(self):
        old_spec = {
            "gpu": "RTX 4070",
            "cpu": "Ryzen 7 7800X3D",
            "ram": "32 GB DDR5",
            "ssd": "1 TB SSD",
        }
        new_spec = {
            "gpu": "RTX 4070",
            "cpu": "Ryzen 7 7800X3D",
            "ram": "16 GB DDR5",
            "ssd": "500 GB SSD",
        }

        drift, changes = detect_hardware_drift(old_spec, new_spec)
        assert drift is True
        assert "RAM: 32 GB DDR5 ➔ 16 GB DDR5" in changes
        assert "SSD: 1 TB SSD ➔ 500 GB SSD" in changes
        assert len(changes) == 2

    def test_detect_multi_component_drift(self):
        old_spec = {
            "gpu": "RTX 5070",
            "cpu": "Ryzen 7 7800X3D",
            "ram": "32 GB DDR5",
            "ssd": "2 TB SSD",
        }
        new_spec = {
            "gpu": "RX 9070 XT",
            "cpu": "Ryzen 7 9800X3D",
            "ram": "64 GB DDR5",
            "ssd": "4 TB SSD",
        }

        drift, changes = detect_hardware_drift(old_spec, new_spec)
        assert drift is True
        assert len(changes) == 4
        assert changes[0] == "Ekran Kartı: RTX 5070 ➔ RX 9070 XT"
        assert changes[1] == "İşlemci: Ryzen 7 7800X3D ➔ Ryzen 7 9800X3D"
        assert changes[2] == "RAM: 32 GB DDR5 ➔ 64 GB DDR5"
        assert changes[3] == "SSD: 2 TB SSD ➔ 4 TB SSD"

    def test_no_drift_when_specs_identical(self):
        spec = {
            "gpu": "RTX 4060",
            "cpu": "Ryzen 5 7500F",
            "ram": "16 GB DDR5",
            "ssd": "1 TB SSD",
        }
        drift, changes = detect_hardware_drift(spec, spec)
        assert drift is False
        assert changes == []

    def test_no_drift_when_old_spec_is_none_or_empty(self):
        new_spec = {
            "gpu": "RTX 4060",
            "cpu": "Ryzen 5 7500F",
        }
        assert detect_hardware_drift(None, new_spec) == (False, [])
        assert detect_hardware_drift({}, new_spec) == (False, [])

    def test_no_drift_when_old_spec_lacks_core_hardware(self):
        old_spec = {"ram": "16 GB DDR5", "ssd": "1 TB SSD"}
        new_spec = {"gpu": "RTX 4060", "cpu": "Ryzen 5 7500F"}
        assert detect_hardware_drift(old_spec, new_spec) == (False, [])


class TestFormatSpecSummary:
    """format_spec_summary fonksiyonu için testler."""

    def test_format_complete_spec(self):
        spec = {
            "gpu": "RTX 5070",
            "cpu": "Ryzen 5 7500F",
            "ram": "16 GB DDR5",
            "ssd": "1 TB SSD",
        }
        summary = format_spec_summary(spec)
        assert summary == "RTX 5070 | Ryzen 5 7500F | 16 GB DDR5 | 1 TB SSD"

    def test_format_partial_spec(self):
        spec = {
            "gpu": "RTX 4060",
            "cpu": "Ryzen 5 5600",
            "ram": None,
            "ssd": None,
        }
        summary = format_spec_summary(spec)
        assert summary == "RTX 4060 | Ryzen 5 5600"

    def test_format_single_component(self):
        spec = {"gpu": "RTX 5080"}
        assert format_spec_summary(spec) == "RTX 5080"

    def test_format_empty_or_none(self):
        assert format_spec_summary(None) == ""
        assert format_spec_summary({}) == ""
        assert format_spec_summary({"gpu": None, "cpu": ""}) == ""
