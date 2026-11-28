import inspect
from pathlib import Path
from scrapers.teknosa import TeknosaScraper
from scrapers.mediamarkt import MediaMarktScraper


def test_teknosa_does_not_disable_ssl_verification():
    scraper = TeknosaScraper()
    src = inspect.getsource(scraper.fetch_html)
    assert "verify=False" not in src, "TeknosaScraper still has verify=False!"


def test_mediamarkt_does_not_disable_ssl_verification():
    scraper = MediaMarktScraper()
    src = inspect.getsource(scraper.fetch_html)
    assert "verify=False" not in src, "MediaMarktScraper still has verify=False!"


def test_no_verify_false_anywhere_in_engine_or_scrapers():
    root = Path(__file__).resolve().parent.parent
    files_to_check = [root / "main.py"] + sorted((root / "scrapers").glob("*.py"))
    offenders = []
    for path in files_to_check:
        text = path.read_text(encoding="utf-8", errors="ignore")
        if "verify=False" in text:
            offenders.append(str(path.relative_to(root)))
    assert offenders == [], f"TLS verification bypass (verify=False) found in: {offenders}"
