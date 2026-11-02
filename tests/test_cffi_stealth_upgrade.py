import pytest
from unittest.mock import MagicMock, patch
from scrapers.base import BaseScraper
from scrapers.trendyol import TrendyolScraper
from scrapers.itopya import ItopyaScraper
from scrapers.n11 import N11Scraper
from scrapers.idefix import IdefixScraper


def test_base_scraper_has_cffi_session():
    scraper = TrendyolScraper()
    assert hasattr(scraper, "cffi_session")
    assert scraper.cffi_session is not None


def test_custom_session_disables_cffi_session():
    mock_s = MagicMock()
    scraper = TrendyolScraper(session=mock_s)
    # When a custom session is passed (e.g. in tests), cffi_session should be None
    assert scraper.cffi_session is None


def test_base_scraper_fetch_html_uses_cffi_session():
    scraper = N11Scraper()
    mock_cffi = MagicMock()
    mock_resp = MagicMock()
    mock_resp.text = "<html>n11 cffi content</html>"
    mock_cffi.get.return_value = mock_resp

    with patch.object(scraper, "_local") as mock_local:
        mock_local.cffi_session = mock_cffi
        html = scraper.fetch_html("https://www.n11.com/test-url")
        assert html == "<html>n11 cffi content</html>"
        mock_cffi.get.assert_called_once()


def test_cffi_fallback_to_requests_on_error():
    scraper = IdefixScraper()
    mock_cffi = MagicMock()
    mock_cffi.get.side_effect = Exception("CFFI Connection Error")

    mock_resp = MagicMock()
    mock_resp.text = "<html>idefix fallback content</html>"

    with patch.object(IdefixScraper, "cffi_session", new_callable=lambda: property(lambda self: mock_cffi)):
        with patch.object(scraper.session, "get", return_value=mock_resp) as mock_s_get:
            html = scraper.fetch_html("https://www.idefix.com/test-url")
            assert html == "<html>idefix fallback content</html>"
            mock_cffi.get.assert_called_once()
            mock_s_get.assert_called_once()


def test_itopya_uses_cffi_session_with_fallback():
    scraper = ItopyaScraper()
    assert hasattr(scraper, "cffi_session")
    assert scraper.cffi_session is not None
