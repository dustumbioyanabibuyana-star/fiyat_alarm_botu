"""
Adversarial Stress Test Suite for templates/dashboard.html
Empirical Challenger: teamwork_challenger_1
Milestone: M1 Adversarial Verification
"""

import re
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from jinja2 import Environment, FileSystemLoader, select_autoescape
import pytest

TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "templates"
TEMPLATE_NAME = "dashboard.html"


@pytest.fixture(scope="module")
def template_env():
    return Environment(
        loader=FileSystemLoader(str(TEMPLATES_DIR)),
        autoescape=select_autoescape(["html", "xml"]),
    )


@pytest.fixture(scope="module")
def raw_template_html():
    return (TEMPLATES_DIR / TEMPLATE_NAME).read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def base_context():
    return {
        "stats": {
            "total_products": 150,
            "stores_count": 7,
            "top_discounts": [{"id": 1, "discount": 20}],
        },
        "stores": ["Amazon", "Vatan", "İtopya", "Gaming.gen.tr", "Tebilon", "Hepsiburada", "Sinerji"],
        "products": [
            {
                "id": 1,
                "title": "MSI RTX 5080 Gaming Trio",
                "store": "Vatan",
                "current_price": 55000.0,
                "normal_price": 60000.0,
                "campaign_price": 55000.0,
                "url": "https://vatanbilgisayar.com/5080",
                "category": "Ekran Kartı",
                "is_in_stock": True,
            }
        ],
        "gaming_mode": {"active": False, "remaining_minutes": 0},
    }


class TestDashboardContractsAndMarkup:
    """Verifies DOM IDs, text invariants, SVG well-formedness, and JS handlers."""

    def test_text_invariants(self, raw_template_html):
        assert "Fiyat Alarm Botu" in raw_template_html
        assert "Kontrol Paneli" in raw_template_html

    def test_28_critical_dom_ids(self, raw_template_html):
        expected_ids = [
            "soundAlertBtn",
            "soundIcon",
            "soundText",
            "scanStatusBadge",
            "scanStatusDotPing",
            "scanStatusDot",
            "scanStatusText",
            "gamingModeBtn",
            "gamingBtnText",
            "stat-total",
            "stat-stores",
            "stat-deals",
            "searchInput",
            "storeFilter",
            "productsBody",
            "chartModal",
            "modalChartTitle",
            "modalChartImg",
            "bulkAddModal",
            "bulkUrls",
            "bulkCategory",
            "bulkSubmitBtn",
            "addTargetModal",
            "addTargetForm",
            "targetUrl",
            "targetPrice",
            "targetCategory",
            "toastContainer",
        ]
        missing = []
        for dom_id in expected_ids:
            if not re.search(rf'id=["\']{re.escape(dom_id)}["\']', raw_template_html):
                missing.append(dom_id)
        assert len(missing) == 0, f"Missing critical DOM IDs: {missing}"

    def test_svg_markup_xml_validity(self, raw_template_html):
        svg_matches = re.findall(r'(<svg[\s\S]*?</svg>)', raw_template_html)
        assert len(svg_matches) >= 30, f"Expected at least 30 inline SVGs, found {len(svg_matches)}"

        for i, svg in enumerate(svg_matches):
            xml_clean = svg.replace('&quot;', '"').replace('&amp;', '&').replace('&nbsp;', ' ')
            root = ET.fromstring(xml_clean)
            assert root.tag.endswith('svg'), f"SVG #{i} root tag is not svg: {root.tag}"

        # Test JS string SVGs
        js_svgs = re.findall(r'(\'(<svg[\s\S]*?</svg>)\')', raw_template_html)
        for i, (full, svg) in enumerate(js_svgs):
            root = ET.fromstring(svg)
            assert root.tag.endswith('svg')

    def test_client_js_safety(self, raw_template_html):
        assert "Escape" in raw_template_html
        assert "closeAllModals" in raw_template_html
        assert "AudioContext" in raw_template_html
        assert "try {" in raw_template_html
        assert "document.getElementById('searchInput')" in raw_template_html
        assert "document.getElementById('storeFilter')" in raw_template_html
        assert "document.getElementById('productsBody')" in raw_template_html


class TestDashboardJinjaRobustness:
    """Stress tests Jinja2 rendering under high scale and adversarial edge cases."""

    def test_standard_render_passes(self, template_env, base_context):
        tmpl = template_env.get_template(TEMPLATE_NAME)
        rendered = tmpl.render(base_context)
        assert len(rendered) > 1000

    def test_5000_products_performance(self, template_env, base_context):
        tmpl = template_env.get_template(TEMPLATE_NAME)
        prods = []
        for i in range(5000):
            prods.append({
                "id": i,
                "title": f"GPU RTX {5000 + (i % 100)}",
                "store": "Vatan",
                "current_price": 20000.0 + i,
                "normal_price": 22000.0 + i,
                "campaign_price": 19000.0 + i if i % 2 == 0 else None,
                "url": f"https://example.com/{i}",
                "category": "Ekran Kartı",
                "is_in_stock": True,
            })
        ctx = dict(base_context)
        ctx["products"] = prods

        t0 = time.perf_counter()
        rendered = tmpl.render(ctx)
        elapsed = time.perf_counter() - t0

        assert elapsed < 1.0, f"5,000 products took {elapsed:.3f}s (target < 1.0s)"
        assert len(rendered) > 5 * 1024 * 1024

    def test_null_normal_price_with_campaign_price_bug(self, template_env, base_context):
        """Reproduces bug: campaign_price < normal_price fails when normal_price is None."""
        tmpl = template_env.get_template(TEMPLATE_NAME)
        ctx = dict(base_context)
        ctx["products"] = [
            {
                "id": 991,
                "title": "Bug Probe: Campaign price with None normal price",
                "store": "Vatan",
                "current_price": 1000.0,
                "normal_price": None,
                "campaign_price": 900.0,
                "url": "http://x",
                "is_in_stock": True,
            }
        ]
        # Expecting TypeError if unpatched, or clean render if patched
        try:
            tmpl.render(ctx)
        except TypeError as e:
            pytest.fail(f"VULNERABILITY CONFIRMED: Jinja crashed on None normal_price -> {e}")

    def test_null_current_price_with_normal_price_bug(self, template_env, base_context):
        """Reproduces bug: normal_price > current_price fails when current_price is None."""
        tmpl = template_env.get_template(TEMPLATE_NAME)
        ctx = dict(base_context)
        ctx["products"] = [
            {
                "id": 992,
                "title": "Bug Probe: Normal price with None current price",
                "store": "Vatan",
                "current_price": None,
                "normal_price": 1200.0,
                "campaign_price": None,
                "url": "http://x",
                "is_in_stock": True,
            }
        ]
        try:
            tmpl.render(ctx)
        except TypeError as e:
            pytest.fail(f"VULNERABILITY CONFIRMED: Jinja crashed on None current_price -> {e}")

    def test_null_current_price_formatting_bug(self, template_env, base_context):
        """Reproduces bug: format(None) crashes on line 720."""
        tmpl = template_env.get_template(TEMPLATE_NAME)
        ctx = dict(base_context)
        ctx["products"] = [
            {
                "id": 993,
                "title": "Bug Probe: Both prices None",
                "store": "Vatan",
                "current_price": None,
                "normal_price": None,
                "campaign_price": None,
                "url": "http://x",
                "is_in_stock": True,
            }
        ]
        try:
            tmpl.render(ctx)
        except TypeError as e:
            pytest.fail(f"VULNERABILITY CONFIRMED: format(None) crashed -> {e}")

    def test_null_top_discounts_len_bug(self, template_env, base_context):
        """Reproduces bug: {{ stats.top_discounts|length }} crashes when top_discounts is None."""
        tmpl = template_env.get_template(TEMPLATE_NAME)
        ctx = dict(base_context)
        ctx["stats"] = {"total_products": 10, "stores_count": 2, "top_discounts": None}
        try:
            tmpl.render(ctx)
        except TypeError as e:
            pytest.fail(f"VULNERABILITY CONFIRMED: len(None) crashed -> {e}")
