import pytest
from scrapers.teknosa import TeknosaScraper
from scrapers.mediamarkt import MediaMarktScraper


def test_teknosa_does_not_disable_ssl_verification():
    scraper = TeknosaScraper()
    # Check source code of fetch_html or mock session to ensure verify=False is never passed
    import inspect
    src = inspect.getsource(scraper.fetch_html)
    assert "verify=False" not in src, "TeknosaScraper still has verify=False!"


def test_mediamarkt_does_not_disable_ssl_verification():
    scraper = MediaMarktScraper()
    import inspect
    src = inspect.getsource(scraper.fetch_html)
    assert "verify=False" not in src, "MediaMarktScraper still has verify=False!"
