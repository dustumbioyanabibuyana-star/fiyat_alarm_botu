"""
Adversarial Stress Test Suite — Gate Challenger 1
Focus: Analytics, ATL, Suffix Matching, Math Bounds, Extreme Inputs
"""

import math
import sqlite3
import pytest
from datetime import datetime, timedelta
from unittest.mock import MagicMock

from database import Database, extract_model_token
from analytics import analyze_discount, format_price_tr, parse_dt, format_tr_date
from notifier import TelegramNotifier


# ============================================================================
# 1. UNDER-3 HISTORY POINTS (len(history) < 3)
# ============================================================================

class TestUnderThreeHistoryPoints:
    """Stress tests verifying that products with < 3 history points never declare fake discounts."""

    @pytest.mark.parametrize("history_len", [0, 1, 2])
    def test_never_declares_fake_discount_under_3_records(self, history_len):
        """Even with an outrageous claimed_old_price (e.g. 10x higher), <3 records must remain safe."""
        mock_db = MagicMock()
        base_date = datetime.now() - timedelta(days=5)
        mock_history = [
            {"price": 1000.0, "recorded_at": (base_date + timedelta(days=i)).isoformat()}
            for i in range(history_len)
        ]
        mock_db.get_product_history.return_value = mock_history

        result = analyze_discount(
            db=mock_db,
            product_id=99,
            new_price=1000.0,
            claimed_old_price=99999.0,  # 100x claimed discount
        )

        assert result["is_fake"] is False, f"Failed for history_len={history_len}: declared fake!"
        assert "YENİ ÜRÜN" in result["compact_badge"]
        assert "Fiyat takibi başlatıldı" in result["compact_badge"]
        assert result["real_discount_pct"] == 0.0
        assert result["history_count"] == history_len

    def test_exactly_three_records_activates_full_analytics(self):
        """At exactly 3 records, genuine full analytics must kick in."""
        mock_db = MagicMock()
        base_date = datetime.now() - timedelta(days=5)
        # 3 historical records at 10,000 TL
        mock_db.get_product_history.return_value = [
            {"price": 10000.0, "recorded_at": (base_date + timedelta(days=i)).isoformat()}
            for i in range(3)
        ]

        # Case A: Massive fake spike (claimed 30,000 TL, current 10,500 TL >= median 10,000 TL)
        result_fake = analyze_discount(
            db=mock_db,
            product_id=101,
            new_price=10500.0,
            claimed_old_price=30000.0,
        )
        assert result_fake["is_fake"] is True
        assert "SAHTE İNDİRİM" in result_fake["compact_badge"]

        # Case B: Genuine drop (claimed 10,000 TL, new 8,000 TL < median 10,000 TL)
        result_genuine = analyze_discount(
            db=mock_db,
            product_id=102,
            new_price=8000.0,
            claimed_old_price=10000.0,
        )
        assert result_genuine["is_fake"] is False
        assert result_genuine["real_discount_pct"] == 20.0

    def test_invalid_and_zero_price_history_filtering(self):
        """History with price <= 0 or None should NOT count towards the 3-record threshold."""
        mock_db = MagicMock()
        mock_db.get_product_history.return_value = [
            {"price": 0.0, "recorded_at": "2026-01-01T00:00:00"},
            {"price": None, "recorded_at": "2026-01-02T00:00:00"},
            {"price": -50.0, "recorded_at": "2026-01-03T00:00:00"},
            {"price": 5000.0, "recorded_at": "2026-01-04T00:00:00"},
        ]
        # Only 1 valid record exists (5000.0) -> must be treated as < 3
        result = analyze_discount(
            db=mock_db,
            product_id=103,
            new_price=5000.0,
            claimed_old_price=25000.0,
        )
        assert result["is_fake"] is False
        assert "YENİ ÜRÜN" in result["compact_badge"]


# ============================================================================
# 2. ZERO-DIFFERENCE PRICES & MEDIAN BOUNDARIES
# ============================================================================

class TestZeroDifferencePrices:
    """Stress tests verifying behavior when price is exactly equal to historical median."""

    def test_zero_diff_on_fake_discount_has_no_zero_tl_artifacts(self):
        """When claimed price is inflated >10% but new_price == median_price:
        Must NOT output '+0 TL', '+0.00 TL', or '(0 TL)' in text."""
        mock_db = MagicMock()
        base_date = datetime.now() - timedelta(days=10)
        # Median is 20,000 TL
        mock_db.get_product_history.return_value = [
            {"price": 20000.0, "recorded_at": (base_date + timedelta(days=i)).isoformat()}
            for i in range(5)
        ]

        result = analyze_discount(
            db=mock_db,
            product_id=201,
            new_price=20000.0,  # Exactly median!
            claimed_old_price=35000.0,  # 75% inflated
        )

        assert result["is_fake"] is True
        badge = result["compact_badge"]
        verdict = result["verdict"]

        # Ensure NO awkward '+0 TL' or '+0,00 TL' artifacts exist
        assert "+0 TL" not in badge
        assert "+0,00 TL" not in badge
        assert "(0 TL)" not in badge
        assert "+0 TL" not in verdict
        assert "+0,00 TL" not in verdict

        # Verify correct phrasing
        assert "Normal medyan fiyatta" in badge
        assert "standart medyan seviyesinde" in verdict

    def test_zero_diff_on_normal_price_has_no_fake_alarm(self):
        """When claimed_old_price is normal (<= 1.10x) and new_price == median_price:
        Must be marked NORMAL FİYAT."""
        mock_db = MagicMock()
        base_date = datetime.now() - timedelta(days=10)
        mock_db.get_product_history.return_value = [
            {"price": 15000.0, "recorded_at": (base_date + timedelta(days=i)).isoformat()}
            for i in range(4)
        ]

        result = analyze_discount(
            db=mock_db,
            product_id=202,
            new_price=15000.0,
            claimed_old_price=15500.0,  # only 3.3% higher
        )

        assert result["is_fake"] is False
        assert result["real_discount_pct"] == 0.0
        assert "NORMAL FİYAT" in result["verdict"]

    def test_micro_difference_near_median(self):
        """Test prices within 0.01 TL of median (diff <= 0.01) vs slightly above (diff = 0.02)."""
        mock_db = MagicMock()
        base_date = datetime.now() - timedelta(days=10)
        mock_db.get_product_history.return_value = [
            {"price": 1000.0, "recorded_at": (base_date + timedelta(days=i)).isoformat()}
            for i in range(3)
        ]

        # 0.005 TL above median: diff <= 0.01 -> treated as 'Normal medyan fiyatta'
        res_micro = analyze_discount(
            db=mock_db,
            product_id=203,
            new_price=1000.005,
            claimed_old_price=2000.0,
        )
        assert res_micro["is_fake"] is True
        assert "Normal medyan fiyatta" in res_micro["compact_badge"]

        # 0.05 TL above median: diff > 0.01 -> outputs formatted difference
        res_above = analyze_discount(
            db=mock_db,
            product_id=204,
            new_price=1000.05,
            claimed_old_price=2000.0,
        )
        assert res_above["is_fake"] is True
        assert "Normalden pahalı" in res_above["compact_badge"]
        assert "+0,05 TL" in res_above["compact_badge"]


# ============================================================================
# 3. ATL VS STORE LOW TOLERANCE BOUNDARY (0.50 TL)
# ============================================================================

class TestAtlVsStoreLowTolerance:
    """Stress tests verifying the 0.50 TL tolerance boundary for ATL vs Store Low."""

    @pytest.fixture
    def notifier(self):
        return TelegramNotifier(bot_token="TEST", chat_id="123", dry_run=True)

    @pytest.mark.parametrize(
        "comp_offset, expected_atl, expected_badge_prefix, expected_header",
        [
            (-0.01, False, "🏷️ <b>MAĞAZA DİBİ:</b>", "🏪 <b>VATAN DİP FİYATI</b>"),  # Competitor is 0.01 TL cheaper
            (0.00, False, "🏷️ <b>MAĞAZA DİBİ:</b>", "🏪 <b>VATAN DİP FİYATI</b>"),   # Competitor has identical price
            (0.49, False, "🏷️ <b>MAĞAZA DİBİ:</b>", "🏪 <b>VATAN DİP FİYATI</b>"),   # Competitor is 0.49 TL higher (within tolerance)
            (0.50, False, "🏷️ <b>MAĞAZA DİBİ:</b>", "🏪 <b>VATAN DİP FİYATI</b>"),   # Competitor is exactly 0.50 TL higher (on boundary)
            (0.51, True, "🏆 <b>REKOR DİP:</b>", "🔥 <b>TÜM ZAMANLARIN EN DİP FİYATI (ATL)</b>"),  # Competitor is 0.51 TL higher -> ATL allowed!
            (5.00, True, "🏆 <b>REKOR DİP:</b>", "🔥 <b>TÜM ZAMANLARIN EN DİP FİYATI (ATL)</b>"),  # Competitor is 5.00 TL higher -> ATL allowed!
        ],
    )
    def test_tolerance_boundary_analytics_and_notifier(
        self, notifier, comp_offset, expected_atl, expected_badge_prefix, expected_header
    ):
        target_price = 10000.0
        comp_price = target_price + comp_offset

        mock_db = MagicMock()
        base_date = datetime.now() - timedelta(days=20)
        # Store history: 12000, 11000, 10500
        mock_db.get_product_history.return_value = [
            {"price": 12000.0, "recorded_at": (base_date).isoformat()},
            {"price": 11000.0, "recorded_at": (base_date + timedelta(days=5)).isoformat()},
            {"price": 10500.0, "recorded_at": (base_date + timedelta(days=10)).isoformat()},
        ]

        cross_store = [
            {"store": "Hepsiburada", "price": comp_price, "title": "Test Product", "url": "https://hb.com/test"}
        ]

        # 1. Test analytics.py
        analysis = analyze_discount(
            db=mock_db,
            product_id=301,
            new_price=target_price,
            claimed_old_price=10500.0,
            cross_store_matches=cross_store,
        )

        assert expected_badge_prefix in analysis["compact_badge"]

        # 2. Test notifier.py format_price_drop_message
        product = {
            "id": 301,
            "title": "Test Product",
            "url": "https://vatan.com/test",
            "store": "Vatan",
            "category": "Ekran Kartı",
        }
        msg = notifier.format_price_drop_message(
            product=product,
            old_price=10500.0,
            new_price=target_price,
            is_lowest=True,
            is_all_time_low=True,
            fake_analysis=analysis,
            cross_store_matches=cross_store,
        )

        assert expected_header in msg
        assert expected_badge_prefix in msg

    def test_cross_store_reports_cheapest_when_multiple_competitors(self, notifier):
        """When multiple competitors are available, the cheapest must be cited in the badge."""
        target_price = 20000.0
        cross_store = [
            {"store": "Amazon", "price": 20000.40, "title": "GPU", "url": "https://amazon/1"},
            {"store": "Hepsiburada", "price": 19500.0, "title": "GPU", "url": "https://hb/1"},  # Cheapest
            {"store": "Trendyol", "price": 20000.45, "title": "GPU", "url": "https://ty/1"},
        ]

        mock_db = MagicMock()
        mock_db.get_product_history.return_value = [
            {"price": 22000.0, "recorded_at": "2026-01-01T00:00:00"},
            {"price": 21000.0, "recorded_at": "2026-01-05T00:00:00"},
            {"price": 20500.0, "recorded_at": "2026-01-10T00:00:00"},
        ]

        analysis = analyze_discount(
            db=mock_db,
            product_id=302,
            new_price=target_price,
            claimed_old_price=20500.0,
            cross_store_matches=cross_store,
        )

        assert "Hepsiburada 19.500 TL" in analysis["compact_badge"]


# ============================================================================
# 4. GPU SUFFIX COLLISION RESISTANCE
# ============================================================================

class TestGpuSuffixCollisionResistance:
    """Stress tests verifying zero false cross-matching across GPU suffix variants."""

    @pytest.fixture
    def isolated_db(self, tmp_path):
        """Creates an isolated database with all 7 distinct GPU variants across different stores."""
        db_path = str(tmp_path / "gpu_suffix_test.db")
        db = Database(db_path=db_path)
        db.init_db()

        gpu_catalog = [
            # Store 1: Amazon
            ("https://amazon/rtx4070", "ASUS Dual GeForce RTX 4070 12GB GDDR6X", "Amazon", 24000.0),
            ("https://amazon/rtx4070ti", "MSI Gaming X Slim GeForce RTX 4070 Ti 12GB", "Amazon", 32000.0),
            ("https://amazon/rtx4070super", "Gigabyte Windforce GeForce RTX 4070 Super 12GB", "Amazon", 27000.0),
            ("https://amazon/rtx4070tisuper", "Zotac Trinity GeForce RTX 4070 Ti Super 16GB", "Amazon", 36000.0),
            ("https://amazon/rx7900xt", "Sapphire Pulse AMD Radeon RX 7900 XT 20GB", "Amazon", 30000.0),
            ("https://amazon/rx7900xtx", "PowerColor Hellhound AMD Radeon RX 7900 XTX 24GB", "Amazon", 42000.0),
            ("https://amazon/rx7900gre", "ASRock Steel Legend AMD Radeon RX 7900 GRE 16GB", "Amazon", 25000.0),
            # Store 2: Hepsiburada
            ("https://hb/rtx4070", "Palit Dual GeForce RTX 4070 12GB", "Hepsiburada", 23900.0),
            ("https://hb/rtx4070ti", "PNY XLR8 GeForce RTX 4070 Ti 12GB", "Hepsiburada", 31900.0),
            ("https://hb/rtx4070super", "Inno3D Twin X2 GeForce RTX 4070 Super 12GB", "Hepsiburada", 26900.0),
            ("https://hb/rtx4070tisuper", "Gainward Panther GeForce RTX 4070 Ti Super 16GB", "Hepsiburada", 35900.0),
            ("https://hb/rx7900xt", "XFX Speedster MERC310 AMD Radeon RX 7900 XT 20GB", "Hepsiburada", 29900.0),
            ("https://hb/rx7900xtx", "Sapphire Nitro+ AMD Radeon RX 7900 XTX 24GB", "Hepsiburada", 41900.0),
            ("https://hb/rx7900gre", "PowerColor Fighter AMD Radeon RX 7900 GRE 16GB", "Hepsiburada", 24900.0),
        ]

        for url, title, store, price in gpu_catalog:
            db.upsert_product(
                url=url,
                title=title,
                store=store,
                normal_price=price,
                category="Ekran Kartı",
            )

        return db

    @pytest.mark.parametrize(
        "query_title, expected_sub_tokens, forbidden_tokens",
        [
            ("Gainward Ghost GeForce RTX 4070 12GB", ["RTX 4070"], ["TI", "SUPER", "TI SUPER"]),
            ("ASUS TUF Gaming GeForce RTX 4070 Ti 12GB", ["RTX 4070 TI"], ["SUPER", "TI SUPER"]),
            ("MSI Ventus 2X GeForce RTX 4070 Super 12GB", ["RTX 4070 SUPER"], ["TI SUPER"]),
            ("Galax GeForce RTX 4070 Ti Super EX Gamer 16GB", ["RTX 4070 TI SUPER"], []),
            ("ASRock Phantom Gaming AMD Radeon RX 7900 XT 20GB", ["RX 7900 XT"], ["XTX", "GRE"]),
            ("XFX Speedster Magnetic AMD Radeon RX 7900 XTX 24GB", ["RX 7900 XTX"], ["GRE"]),
            ("Sapphire Pure AMD Radeon RX 7900 GRE 16GB", ["RX 7900 GRE"], ["XTX"]),
        ],
    )
    def test_find_cross_store_prices_zero_variant_collision(
        self, isolated_db, query_title, expected_sub_tokens, forbidden_tokens
    ):
        """Cross-store search from Vatan must match ONLY identical variant in other stores."""
        results = isolated_db.find_cross_store_prices(
            title=query_title,
            current_store="Vatan",
            category="Ekran Kartı",
            limit=5,
        )

        assert len(results) > 0, f"Query '{query_title}' yielded 0 results!"

        for res in results:
            cand_title_upper = res["title"].upper()
            cand_words = set(cand_title_upper.split())

            # Verify all expected tokens are present
            for exp in expected_sub_tokens:
                assert exp in cand_title_upper, (
                    f"Result '{res['title']}' does not contain expected '{exp}' for query '{query_title}'"
                )

            # Suffix collision check: RTX 4070 vs Ti vs Super vs Ti Super
            if "RTX 4070" in query_title.upper() and "TI" not in query_title.upper() and "SUPER" not in query_title.upper():
                # Pure RTX 4070: must NOT have TI or SUPER
                assert "TI" not in cand_words, f"RTX 4070 matched Ti candidate: {res['title']}"
                assert "SUPER" not in cand_words, f"RTX 4070 matched Super candidate: {res['title']}"

            if "RTX 4070 TI" in query_title.upper() and "SUPER" not in query_title.upper():
                # RTX 4070 Ti: must have TI, must NOT have SUPER
                assert "TI" in cand_words
                assert "SUPER" not in cand_words, f"RTX 4070 Ti matched Super candidate: {res['title']}"

            if "RTX 4070 SUPER" in query_title.upper() and "TI" not in query_title.upper():
                # RTX 4070 Super: must have SUPER, must NOT have TI
                assert "SUPER" in cand_words
                assert "TI" not in cand_words, f"RTX 4070 Super matched Ti candidate: {res['title']}"

            if "RTX 4070 TI SUPER" in query_title.upper():
                # RTX 4070 Ti Super: must have BOTH
                assert "TI" in cand_words
                assert "SUPER" in cand_words

            # AMD RX 7900 Suffix checks
            if "RX 7900 XT" in query_title.upper() and "XTX" not in query_title.upper():
                assert "XTX" not in cand_title_upper, f"RX 7900 XT matched XTX candidate: {res['title']}"
                assert "GRE" not in cand_title_upper, f"RX 7900 XT matched GRE candidate: {res['title']}"

            if "RX 7900 XTX" in query_title.upper():
                assert "XTX" in cand_title_upper
                assert "GRE" not in cand_title_upper, f"RX 7900 XTX matched GRE candidate: {res['title']}"

            if "RX 7900 GRE" in query_title.upper():
                assert "GRE" in cand_title_upper
                assert "XTX" not in cand_title_upper, f"RX 7900 GRE matched XTX candidate: {res['title']}"
                # Also must not match RX 7900 XT (without GRE)
                if "XT" in cand_words and "GRE" not in cand_words:
                    pytest.fail(f"RX 7900 GRE matched XT candidate: {res['title']}")

    def test_extract_model_token_distinctions(self):
        """Verifies exact token extraction for all variants."""
        assert extract_model_token("ASUS RTX 4070 DUAL 12GB") == "RTX 4070"
        assert extract_model_token("MSI GeForce RTX 4070 Ti VENTUS 3X") == "RTX 4070 TI"
        assert extract_model_token("Gigabyte RTX 4070 SUPER EAGLE 12G") == "RTX 4070 SUPER"
        assert extract_model_token("ZOTAC GAMING GeForce RTX 4070 Ti SUPER Trinity") == "RTX 4070 TI SUPER"
        assert extract_model_token("Sapphire Pulse AMD Radeon RX 7900 XT 20GB") == "RX 7900 XT"
        assert extract_model_token("PowerColor Hellhound RX 7900 XTX 24GB") == "RX 7900 XTX"


# ============================================================================
# 5. MATHEMATICAL BOUNDS & EXTREME INPUTS
# ============================================================================

class TestMathBoundsAndExtremeInputs:
    """Stress tests on extreme numerical values, zero denominators, and edge inputs."""

    def test_extreme_large_prices(self):
        """Prices in hundreds of millions (e.g. enterprise servers) format properly without overflow."""
        huge_price = 125_000_000.0
        formatted = format_price_tr(huge_price)
        assert formatted == "125.000.000 TL"

        notifier_fmt = TelegramNotifier.format_price(huge_price)
        assert notifier_fmt == "125.000.000 TL"

    def test_extreme_decimal_precision(self):
        """Prices with tiny floating-point decimals round cleanly to 2 decimal places."""
        price = 1499.9999999
        # Rounding 1499.9999999 -> 1500.0 (integer)
        assert format_price_tr(price) == "1.500 TL"

        price_fractional = 1499.501
        formatted = format_price_tr(price_fractional)
        assert formatted == "1.499,50 TL"

    def test_zero_and_negative_prices_in_formatters(self):
        """Formatters must handle 0, negative, and None safely without exceptions."""
        assert format_price_tr(0.0) == "0 TL"
        assert format_price_tr(0) == "0 TL"
        assert format_price_tr(None) == "0 TL"
        assert TelegramNotifier.format_price(0.0) == "0 TL"
        assert TelegramNotifier.format_price(None) == "0 TL"

    def test_zero_median_division_safety(self):
        """If median_price is 0 for any reason, analyze_discount must not crash with ZeroDivisionError."""
        mock_db = MagicMock()
        mock_db.get_product_history.return_value = [
            {"price": 0.0, "recorded_at": "2026-01-01T00:00:00"},
            {"price": 0.0, "recorded_at": "2026-01-02T00:00:00"},
            {"price": 0.0, "recorded_at": "2026-01-03T00:00:00"},
        ]
        # All prices 0 -> valid_history will be empty, recorded_prices will fall back to [claimed, new]
        result = analyze_discount(
            db=mock_db,
            product_id=501,
            new_price=0.0,
            claimed_old_price=0.0,
        )
        assert result["real_discount_pct"] == 0.0
        assert "YENİ ÜRÜN" in result["compact_badge"]

    def test_alert_tier_edge_bounds(self):
        """Boundary tests on TelegramNotifier.get_alert_tier."""
        # Exact Tier 3 boundary: saving >= 1000 and discount >= 35%
        assert TelegramNotifier.get_alert_tier(saving_tl=1000.0, discount_pct=35.0) == 3
        # 34.99% discount with 1000 TL saving -> falls to Tier 2 (saving >= 7500 or disc >= 20%) -> 2
        assert TelegramNotifier.get_alert_tier(saving_tl=1000.0, discount_pct=34.99) == 2
        # Exactly 999.99 TL saving with 50% discount -> discount >= 20% -> Tier 2
        assert TelegramNotifier.get_alert_tier(saving_tl=999.99, discount_pct=50.0) == 2
        # Tier 3 high-value boundary: saving >= 25,000 and discount >= 30%
        assert TelegramNotifier.get_alert_tier(saving_tl=25000.0, discount_pct=30.0) == 3
        assert TelegramNotifier.get_alert_tier(saving_tl=24999.0, discount_pct=30.0) == 2
        # Tier 2 boundary: discount >= 20%
        assert TelegramNotifier.get_alert_tier(saving_tl=100.0, discount_pct=20.0) == 2
        # Tier 1: standard deal (e.g. 10%)
        assert TelegramNotifier.get_alert_tier(saving_tl=100.0, discount_pct=10.0) == 1
        # Negative discount / saving -> Tier 1
        assert TelegramNotifier.get_alert_tier(saving_tl=-100.0, discount_pct=-10.0) == 1


# ============================================================================
# 6. EMPIRICALLY CONFIRMED VULNERABILITIES & BUGS (CRITIC REPRODUCERS)
# ============================================================================

class TestEmpiricalChallengerFindings:
    """
    Direct empirical verification of remediated bugs and vulnerabilities.
    These verify the fixes for flaws identified during adversarial analysis.
    """

    def test_bug_1_negative_or_zero_price_in_cross_store_falsely_downgrades_to_store_low(self):
        """
        REMEDIATION VERIFIED: In analytics.py and notifier.py:
        Negative price (-500 TL) or string '0' is safely filtered out via _safe_price.
        Genuine ATL is not falsely downgraded to MAĞAZA DİBİ and no negative prices appear.
        """
        mock_db = MagicMock()
        mock_db.get_product_history.return_value = [
            {"price": 10000.0, "recorded_at": "2026-01-01T00:00:00"},
            {"price": 9500.0, "recorded_at": "2026-01-05T00:00:00"},
            {"price": 9000.0, "recorded_at": "2026-01-10T00:00:00"},
        ]

        # Scraper glitch returning negative price
        corrupt_cross_store = [
            {"store": "GlitchStore", "price": -500.0, "title": "GPU", "url": "http://test"}
        ]

        analysis = analyze_discount(
            db=mock_db,
            product_id=601,
            new_price=8000.0,  # Genuine record low!
            claimed_old_price=9000.0,
            cross_store_matches=corrupt_cross_store,
        )

        assert "GlitchStore -500 TL" not in analysis["compact_badge"]
        assert "REKOR DİP" in analysis["compact_badge"]

    def test_bug_2_non_numeric_price_in_cross_store_raises_uncaught_value_error(self):
        """
        REMEDIATION VERIFIED: In analytics.py line 201:
        Competitor returning 'Stokta Yok' or 'N/A' is safely ignored without raising ValueError.
        """
        mock_db = MagicMock()
        mock_db.get_product_history.return_value = [
            {"price": 10000.0, "recorded_at": "2026-01-01T00:00:00"},
            {"price": 9500.0, "recorded_at": "2026-01-05T00:00:00"},
            {"price": 9000.0, "recorded_at": "2026-01-10T00:00:00"},
        ]

        analysis = analyze_discount(
            db=mock_db,
            product_id=602,
            new_price=8500.0,
            claimed_old_price=9000.0,
            cross_store_matches=[{"store": "HB", "price": "Stokta Yok"}],
        )
        assert analysis["is_fake"] is False
        assert "REKOR DİP" in analysis["compact_badge"]

    def test_bug_3_string_price_in_notifier_cross_store_raises_type_error(self):
        """
        REMEDIATION VERIFIED: In notifier.py line 537:
        Numeric string price '85' does not crash with TypeError and formats safely.
        """
        notifier = TelegramNotifier("TOKEN", "CHAT", dry_run=True)
        product = {"id": 1, "title": "Test", "url": "http", "store": "Vatan"}

        msg = notifier.format_price_drop_message(
            product=product,
            old_price=100.0,
            new_price=90.0,
            cross_store_matches=[{"store": "HB", "price": "85"}],
        )
        assert "HB: 85 TL" in msg

    def test_bug_4_rx_7900_gre_missing_from_extract_model_token_breaks_peer_benchmark(self, tmp_path):
        """
        REMEDIATION VERIFIED: In database.py line 55:
        RX 7900 GRE is included in extract_model_token regex patterns and peer benchmarking works.
        """
        token = extract_model_token("PowerColor Fighter AMD Radeon RX 7900 GRE 16GB")
        assert token == "RX 7900 GRE"

        # Demonstrate that find_peer_benchmark successfully matches RX 7900 GRE
        db_path = str(tmp_path / "rx7900gre_peer.db")
        db = Database(db_path=db_path)
        db.init_db()

        db.upsert_product(
            url="https://amazon/rx7900gre",
            title="Sapphire Pure AMD Radeon RX 7900 GRE 16GB",
            store="Amazon",
            normal_price=25000.0,
            category="Ekran Kartı",
        )

        benchmark = db.find_peer_benchmark("ASRock AMD Radeon RX 7900 GRE 16GB", category="Ekran Kartı")
        assert benchmark is not None
        assert benchmark["model_key"] == "RX 7900 GRE"
        assert benchmark["avg_price"] == 25000.0

    def test_bug_5_above_median_price_falsely_awarded_rekor_dip_badge(self):
        """
        REMEDIATION VERIFIED: In analytics.py lines 196-235:
        When new_price >= median_price and not fake, verdict is NORMAL FİYAT,
        and compact_badge correctly awards NORMAL FİYAT badge (never REKOR DİP).
        """
        mock_db = MagicMock()
        mock_db.get_product_history.return_value = [
            {"price": 10000.0, "recorded_at": "2026-01-01T00:00:00"},
            {"price": 10000.0, "recorded_at": "2026-01-10T00:00:00"},
            {"price": 10000.0, "recorded_at": "2026-01-20T00:00:00"},
        ]

        # Product is priced at 10,500 TL (500 TL ABOVE historical median of 10,000 TL)
        res = analyze_discount(
            db=mock_db,
            product_id=605,
            new_price=10500.0,
            claimed_old_price=10800.0,
        )

        # Verdict acknowledges it is normal price
        assert "NORMAL FİYAT" in res["verdict"]

        # REMEDIATED BEHAVIOR: compact_badge correctly displays NORMAL FİYAT, not REKOR DİP
        assert "REKOR DİP" not in res["compact_badge"]
        assert "NORMAL FİYAT" in res["compact_badge"]
        assert "10.000 TL" in res["compact_badge"]
