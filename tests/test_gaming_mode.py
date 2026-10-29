import asyncio
import time
import pytest
from unittest.mock import MagicMock, AsyncMock, patch
from main import PriceTrackerEngine
from scrapers.base import ParsedProduct


def test_gaming_mode_state_management(tmp_path):
    cfg_file = tmp_path / "config.yaml"
    import yaml
    with open(cfg_file, "w", encoding="utf-8") as f:
        yaml.dump({"categories": [], "products": []}, f)

    engine = PriceTrackerEngine(config_path=str(cfg_file), db_path=str(tmp_path / "test.db"))
    
    # Initial state
    assert not engine.is_gaming_mode_active()
    assert engine.get_gaming_mode_remaining_seconds() == 0

    # Enable gaming mode for 30 minutes
    engine.set_gaming_mode(duration_minutes=30)
    assert engine.is_gaming_mode_active()
    assert 1700 <= engine.get_gaming_mode_remaining_seconds() <= 1800

    # Clear gaming mode
    engine.clear_gaming_mode()
    assert not engine.is_gaming_mode_active()
    assert engine.get_gaming_mode_remaining_seconds() == 0


def test_web_dashboard_gaming_mode_api(tmp_path):
    from fastapi.testclient import TestClient
    from web_dashboard import create_app
    from database import Database

    db = Database(str(tmp_path / "db.db"))
    db.init_db()

    mock_engine = MagicMock()
    mock_engine.is_gaming_mode_active.return_value = False
    mock_engine.get_gaming_mode_remaining_seconds.return_value = 0

    app = create_app(db=db, engine=mock_engine)
    client = TestClient(app)

    # 1. GET /api/gaming-mode (initially inactive)
    res = client.get("/api/gaming-mode")
    assert res.status_code == 200
    assert res.json()["active"] is False

    # 2. POST /api/gaming-mode (activate for 60 min)
    mock_engine.set_gaming_mode.return_value = time.time() + 3600
    mock_engine.is_gaming_mode_active.return_value = True
    mock_engine.get_gaming_mode_remaining_seconds.return_value = 3600

    res = client.post("/api/gaming-mode", json={"duration_minutes": 60})
    assert res.status_code == 200
    assert res.json()["success"] is True
    assert res.json()["active"] is True
    mock_engine.set_gaming_mode.assert_called_with(60)

    # 3. DELETE /api/gaming-mode (deactivate)
    mock_engine.is_gaming_mode_active.return_value = False
    mock_engine.get_gaming_mode_remaining_seconds.return_value = 0

    res = client.delete("/api/gaming-mode")
    assert res.status_code == 200
    assert res.json()["success"] is True
    assert res.json()["active"] is False
    mock_engine.clear_gaming_mode.assert_called_once()


def test_telegram_bot_gaming_mode_commands():
    from telegram_bot import TelegramBotService

    mock_notifier = MagicMock()
    mock_notifier.chat_id = "123"
    mock_db = MagicMock()
    mock_engine = MagicMock()

    service = TelegramBotService(notifier=mock_notifier, db=mock_db, engine=mock_engine)

    # 1. /oyun 45
    reply = service.handle_message(chat_id=123, text="/oyun 45")
    mock_engine.set_gaming_mode.assert_called_with(45)
    assert "OYUN MODU AKTİF EDİLDİ (45 Dakika)" in reply
    assert "PUBG/oyun" in reply

    # 2. /normal
    reply = service.handle_message(chat_id=123, text="/normal")
    mock_engine.clear_gaming_mode.assert_called_once()
    assert "NORMAL TARAMA MODUNA DÖNÜLDÜ" in reply
