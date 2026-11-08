import sys
import types
from pathlib import Path
from unittest.mock import MagicMock
import pytest
import requests

root_dir = Path(__file__).resolve().parent.parent
if str(root_dir) not in sys.path:
    sys.path.insert(0, str(root_dir))

mod = types.ModuleType("fiyat_alarm_botu")
mod.__path__ = [str(root_dir)]
sys.modules["fiyat_alarm_botu"] = mod


@pytest.fixture(autouse=True)
def prevent_external_notifications_in_tests(monkeypatch):
    """
    CRITICAL SAFETY GATE:
    Prevents any test in the test suite from making real outbound HTTP calls
    to Telegram API (api.telegram.org) or Discord webhooks (discord.com).
    """
    orig_post = requests.Session.post
    orig_get = requests.Session.get

    def safe_post(self, url, *args, **kwargs):
        if isinstance(url, str) and ("api.telegram.org" in url or "discord.com/api/webhooks" in url):
            mock_resp = MagicMock()
            mock_resp.status_code = 200
            mock_resp.json.return_value = {"ok": True, "result": {"message_id": 999999}}
            mock_resp.text = '{"ok": true, "result": {"message_id": 999999}}'
            return mock_resp
        return orig_post(self, url, *args, **kwargs)

    def safe_get(self, url, *args, **kwargs):
        if isinstance(url, str) and ("api.telegram.org" in url or "discord.com/api/webhooks" in url):
            mock_resp = MagicMock()
            mock_resp.status_code = 200
            mock_resp.json.return_value = {"ok": True, "result": []}
            mock_resp.text = '{"ok": true, "result": []}'
            return mock_resp
        return orig_get(self, url, *args, **kwargs)

    monkeypatch.setattr(requests.Session, "post", safe_post)
    monkeypatch.setattr(requests.Session, "get", safe_get)
    try:
        from curl_cffi import requests as c_requests
        def safe_c_post(url, *args, **kwargs):
            if isinstance(url, str) and ("api.telegram.org" in url or "discord.com/api/webhooks" in url):
                mock_resp = MagicMock()
                mock_resp.status_code = 200
                mock_resp.json.return_value = {"ok": True, "result": {"message_id": 999999}}
                mock_resp.text = '{"ok": true, "result": {"message_id": 999999}}'
                return mock_resp
            return c_requests.post(url, *args, **kwargs)

        def safe_c_get(url, *args, **kwargs):
            if isinstance(url, str) and ("api.telegram.org" in url or "discord.com/api/webhooks" in url):
                mock_resp = MagicMock()
                mock_resp.status_code = 200
                mock_resp.json.return_value = {"ok": True, "result": []}
                mock_resp.text = '{"ok": true, "result": []}'
                return mock_resp
            return c_requests.get(url, *args, **kwargs)

        monkeypatch.setattr(c_requests, "post", safe_c_post)
        monkeypatch.setattr(c_requests, "get", safe_c_get)
    except ImportError:
        pass
