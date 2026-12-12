"""Security hardening regression tests for public-repo readiness."""

from pathlib import Path
from unittest.mock import patch

import yaml
from fastapi.testclient import TestClient

from database import Database
from discord_notifier import _mask_secrets as mask_discord
from main import PriceTrackerEngine
from notifier import _mask_secrets as mask_telegram
from telegram_bot import _mask_secrets as mask_tgbot
from web_dashboard import create_app, start_dashboard_background


def test_web_dashboard_ssrf_csrf_headers_and_docs_disabled(tmp_path):
    db = Database(str(tmp_path / "sec_dash.db"))
    db.init_db()
    client = TestClient(create_app(db=db, engine=None))

    # OpenAPI / Swagger disabled
    assert client.get("/docs").status_code == 404
    assert client.get("/openapi.json").status_code == 404

    # Security headers on HTML and JSON responses
    home = client.get("/")
    assert home.status_code == 200
    assert home.headers.get("x-content-type-options") == "nosniff"
    assert home.headers.get("x-frame-options") == "DENY"
    assert home.headers.get("referrer-policy") == "no-referrer"

    # SSRF targets rejected
    ssrf_urls = [
        "http://127.0.0.1:8080/api/stats",
        "http://localhost/admin",
        "http://169.254.169.254/latest/meta-data/",
        "http://192.168.1.1/",
        "http://[::1]/",
        "http://intranet/",
    ]
    for bad in ssrf_urls:
        r = client.post("/api/add", json={"url": bad, "category": "Test"})
        assert r.status_code == 400, f"SSRF URL should be rejected: {bad}"

    bulk = client.post("/api/bulk-add", json={"urls": ssrf_urls, "category": "Test"})
    assert bulk.status_code == 200
    assert bulk.json()["added"] == 0
    assert bulk.json()["failed"] == len(ssrf_urls)

    # Cross-origin CSRF protection
    csrf = client.post(
        "/api/add",
        json={"url": "https://www.vatanbilgisayar.com/test.html"},
        headers={"Origin": "https://attacker.example"},
    )
    assert csrf.status_code == 403


def test_web_dashboard_optional_auth_token_and_remote_bind_guard(tmp_path):
    db = Database(str(tmp_path / "sec_auth.db"))
    db.init_db()
    client = TestClient(create_app(db=db, engine=None, auth_token="super-secret-token"))

    assert client.get("/api/stats").status_code == 401
    assert client.get("/api/stats", headers={"X-API-Key": "wrong"}).status_code == 401
    assert client.get("/api/stats", headers={"X-API-Key": "super-secret-token"}).status_code == 200
    assert client.get("/api/stats", headers={"Authorization": "Bearer super-secret-token"}).status_code == 200

    # Unauthenticated 0.0.0.0 bind should be forced back to 127.0.0.1
    with patch("web_dashboard.uvicorn.Config") as mock_cfg, patch("web_dashboard.uvicorn.Server") as mock_srv:
        mock_srv.return_value.run.return_value = None
        th = start_dashboard_background(db=db, host="0.0.0.0", port=0)
        assert th is not None
        th.join(timeout=2)
        assert mock_cfg.call_args[1]["host"] == "127.0.0.1"


def test_env_var_overrides_yaml_placeholders(tmp_path, monkeypatch):
    cfg = {
        "telegram": {
            "bot_token": "YOUR_TELEGRAM_BOT_TOKEN_HERE",
            "chat_id": "YOUR_TELEGRAM_CHAT_ID_HERE",
        },
        "discord": {"webhook_url": "", "enabled": False},
        "settings": {"database_path": str(tmp_path / "env_test.db")},
        "categories": [],
        "products": [],
    }
    cfg_path = tmp_path / "config.yaml"
    cfg_path.write_text(yaml.safe_dump(cfg), encoding="utf-8")

    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "999888777:AAABBBCCCDDDEEEFFFGGGHHHIIIJJJKKK")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "1122334455")
    monkeypatch.setenv("DISCORD_WEBHOOK_URL", "https://discord.com/api/webhooks/111/secret")
    monkeypatch.setenv("DISCORD_ENABLED", "true")

    engine = PriceTrackerEngine(config_path=str(cfg_path))
    assert engine.telegram_bot_token == "999888777:AAABBBCCCDDDEEEFFFGGGHHHIIIJJJKKK"
    assert engine.telegram_chat_id == "1122334455"
    assert engine.discord_webhook_url == "https://discord.com/api/webhooks/111/secret"
    assert engine.discord_enabled is True


def test_secret_masking_in_log_helpers():
    tg_err = "HTTPSConnectionPool: url=https://api.telegram.org/bot123456789:AAABBBCCCDDDEEEFFFGGGHHHIII/sendMessage failed"
    dc_err = "Failed posting to https://discord.com/api/webhooks/987654321/VerySecretWebhookTokenHere"

    assert "AAABBBCCCDDDEEE" not in mask_telegram(tg_err)
    assert "AAABBBCCCDDDEEE" not in mask_tgbot(tg_err)
    assert "VerySecretWebhookTokenHere" not in mask_discord(dc_err)
