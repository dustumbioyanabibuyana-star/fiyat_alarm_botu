import pytest
from unittest.mock import MagicMock
from main import PriceTrackerEngine


def test_engine_close_cancels_pending_futures():
    engine = PriceTrackerEngine(db=None, dashboard_enabled=False)
    engine.circuit_breaker.reset_all()

    # Mock the executor's shutdown method to verify cancel_futures=True is passed
    engine.executor.shutdown = MagicMock()

    engine.close()

    engine.executor.shutdown.assert_called_once()
    _, kwargs = engine.executor.shutdown.call_args
    assert kwargs.get("cancel_futures") is True, f"Expected cancel_futures=True, got {kwargs}"
