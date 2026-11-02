"""
FAZ 4.5.2 — Windows Console QuickEdit Root Cause Remediation Tests.

Validates:
1. Normal GetStdHandle success path disables QuickEdit and preserves other flags.
2. GetStdHandle failure with successful CONIN$ fallback path.
3. GetConsoleMode failure returns False cleanly without exception.
4. SetConsoleMode failure returns False cleanly.
5. Already-disabled QuickEdit returns True as a clean no-op.
6. Headless / no console attached returns False cleanly without crashing.
7. Redirected stdin properly falls back to CONIN$.
8. Fallback handle is guaranteed closed via finally even on errors/exceptions.
9. Multiple repeated calls are idempotent and safe.
10. Non-Windows platform safely returns False without calling Windows APIs.
11. Live Windows Console verification on active win32 environments.
"""

import ctypes
from ctypes import wintypes
import sys
from unittest.mock import MagicMock
import pytest

import main
from main import disable_windows_quick_edit


def _create_mock_kernel32(
    std_handle=100,
    std_mode=0x01F7,
    std_mode_ok=True,
    conin_handle=200,
    conin_mode=0x01F7,
    conin_mode_ok=True,
    set_mode_ok=True,
    verify_mode=0x01B7,
):
    """Helper to construct a mock kernel32 for testing Windows Console APIs."""
    mock_k32 = MagicMock()

    # GetStdHandle
    mock_k32.GetStdHandle = MagicMock(return_value=std_handle)

    # CreateFileW
    mock_k32.CreateFileW = MagicMock(return_value=conin_handle)

    # CloseHandle
    mock_k32.CloseHandle = MagicMock(return_value=1)

    # SetConsoleMode
    mock_k32.SetConsoleMode = MagicMock(return_value=1 if set_mode_ok else 0)

    # GetConsoleMode state tracking
    call_counts = {"std": 0, "conin": 0}

    def fake_get_console_mode(h, ptr):
        if h == std_handle:
            call_counts["std"] += 1
            if not std_mode_ok:
                return 0
            if hasattr(ptr, "_obj"):
                ptr._obj.value = std_mode if call_counts["std"] == 1 else verify_mode
            return 1
        elif h == conin_handle:
            call_counts["conin"] += 1
            if not conin_mode_ok:
                return 0
            if hasattr(ptr, "_obj"):
                ptr._obj.value = conin_mode if call_counts["conin"] == 1 else verify_mode
            return 1
        return 0

    mock_k32.GetConsoleMode = MagicMock(side_effect=fake_get_console_mode)
    return mock_k32


def test_01_normal_getstdhandle_success(monkeypatch):
    """Test 1: GetStdHandle succeeds, disables QuickEdit, standard handle is NOT closed."""
    mock_k32 = _create_mock_kernel32(
        std_handle=100,
        std_mode=0x01F7,  # QuickEdit enabled (0x0040)
        std_mode_ok=True,
        set_mode_ok=True,
        verify_mode=0x01B7,  # QuickEdit disabled
    )
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(ctypes.windll, "kernel32", mock_k32)

    res = disable_windows_quick_edit()
    assert res is True

    # SetConsoleMode must have been called on handle 100 with QuickEdit cleared & extended flags set
    expected_new_mode = (0x01F7 & ~0x0040) | 0x0080
    assert expected_new_mode == 0x01B7
    assert mock_k32.SetConsoleMode.call_count == 1
    call_h, call_mode = mock_k32.SetConsoleMode.call_args[0]
    assert call_h == 100
    assert getattr(call_mode, "value", call_mode) == expected_new_mode

    # Standard handles must NOT be closed
    mock_k32.CloseHandle.assert_not_called()
    mock_k32.CreateFileW.assert_not_called()


def test_02_getstdhandle_fails_conin_fallback_success(monkeypatch):
    """Test 2: GetStdHandle fails, fallback opens CONIN$, disables QuickEdit, closes CONIN$."""
    mock_k32 = _create_mock_kernel32(
        std_handle=100,
        std_mode_ok=False,  # GetConsoleMode on std fails
        conin_handle=200,
        conin_mode=0x01F7,
        conin_mode_ok=True,
        set_mode_ok=True,
        verify_mode=0x01B7,
    )
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(ctypes.windll, "kernel32", mock_k32)

    res = disable_windows_quick_edit()
    assert res is True

    # CONIN$ should be opened with generic read/write and share flags
    mock_k32.CreateFileW.assert_called_once()
    assert mock_k32.CreateFileW.call_args[0][0] == "CONIN$"

    # SetConsoleMode must be called on handle 200
    assert mock_k32.SetConsoleMode.call_count == 1
    call_h, call_mode = mock_k32.SetConsoleMode.call_args[0]
    assert call_h == 200
    assert getattr(call_mode, "value", call_mode) == 0x01B7

    # CONIN$ handle must be closed in finally block
    mock_k32.CloseHandle.assert_called_once_with(200)


def test_03_getconsolemode_fails_returns_false(monkeypatch):
    """Test 3: GetConsoleMode fails on both handles; returns False cleanly without exception."""
    mock_k32 = _create_mock_kernel32(
        std_handle=100,
        std_mode_ok=False,
        conin_handle=200,
        conin_mode_ok=False,
    )
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(ctypes.windll, "kernel32", mock_k32)

    res = disable_windows_quick_edit()
    assert res is False

    mock_k32.SetConsoleMode.assert_not_called()
    mock_k32.CloseHandle.assert_called_once_with(200)


def test_04_setconsolemode_fails_returns_false(monkeypatch):
    """Test 4: SetConsoleMode fails; returns False cleanly and cleans up."""
    mock_k32 = _create_mock_kernel32(
        std_handle=100,
        std_mode_ok=False,
        conin_handle=200,
        conin_mode=0x01F7,
        conin_mode_ok=True,
        set_mode_ok=False,  # SetConsoleMode fails
    )
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(ctypes.windll, "kernel32", mock_k32)

    res = disable_windows_quick_edit()
    assert res is False

    mock_k32.CloseHandle.assert_called_once_with(200)


def test_05_already_disabled_quickedit_returns_true_noop(monkeypatch):
    """Test 5: QuickEdit is already disabled; returns True without calling SetConsoleMode."""
    mock_k32 = _create_mock_kernel32(
        std_handle=100,
        std_mode=0x01B7,  # QuickEdit bit 0x0040 is NOT set
        std_mode_ok=True,
    )
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(ctypes.windll, "kernel32", mock_k32)

    res = disable_windows_quick_edit()
    assert res is True

    # No write required
    mock_k32.SetConsoleMode.assert_not_called()
    mock_k32.CreateFileW.assert_not_called()


def test_06_no_console_attached_returns_false(monkeypatch):
    """Test 6: Detached background / daemon / CI environment with no console attached."""
    mock_k32 = MagicMock()
    mock_k32.GetStdHandle = MagicMock(return_value=wintypes.HANDLE(-1).value)
    mock_k32.CreateFileW = MagicMock(return_value=wintypes.HANDLE(-1).value)

    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(ctypes.windll, "kernel32", mock_k32)

    res = disable_windows_quick_edit()
    assert res is False
    mock_k32.CloseHandle.assert_not_called()


def test_07_redirected_stdin_fallback_to_conin(monkeypatch):
    """Test 7: Stdin redirected (e.g. pipe); fallback successfully acquires CONIN$."""
    # When redirected, GetStdHandle returns a pipe handle; GetConsoleMode fails with error 6
    mock_k32 = _create_mock_kernel32(
        std_handle=5555,
        std_mode_ok=False,
        conin_handle=7777,
        conin_mode=0x01F7,
        conin_mode_ok=True,
        set_mode_ok=True,
        verify_mode=0x01B7,
    )
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(ctypes.windll, "kernel32", mock_k32)

    res = disable_windows_quick_edit()
    assert res is True
    assert mock_k32.SetConsoleMode.call_count == 1
    call_h, call_mode = mock_k32.SetConsoleMode.call_args[0]
    assert call_h == 7777
    assert getattr(call_mode, "value", call_mode) == 0x01B7
    mock_k32.CloseHandle.assert_called_once_with(7777)


def test_08_fallback_handle_closed_in_finally_even_on_exception(monkeypatch):
    """Test 8: Even if SetConsoleMode or verification raises an unhandled exception, handle is closed."""
    mock_k32 = _create_mock_kernel32(
        std_handle=100,
        std_mode_ok=False,
        conin_handle=8888,
        conin_mode=0x01F7,
        conin_mode_ok=True,
    )
    mock_k32.SetConsoleMode.side_effect = RuntimeError("Simulated unexpected kernel failure")
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(ctypes.windll, "kernel32", mock_k32)

    res = disable_windows_quick_edit()
    assert res is False

    # CloseHandle must still be called in the finally block
    mock_k32.CloseHandle.assert_called_once_with(8888)


def test_09_idempotent_repeated_calls_safe(monkeypatch):
    """Test 9: Calling disable_windows_quick_edit repeatedly is safe and idempotent."""
    mock_k32 = _create_mock_kernel32(
        std_handle=100,
        std_mode=0x01B7,  # Already disabled
        std_mode_ok=True,
    )
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(ctypes.windll, "kernel32", mock_k32)

    for _ in range(5):
        assert disable_windows_quick_edit() is True


def test_10_non_windows_platform_returns_false(monkeypatch):
    """Test 10: Non-Windows OS (Linux/Darwin) cleanly returns False without attempting Win32 calls."""
    monkeypatch.setattr(sys, "platform", "linux")
    res = disable_windows_quick_edit()
    assert res is False


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only test")
def test_11_live_windows_console_quickedit_verification():
    """Test 11: Real Windows Console live verification using actual Win32 APIs."""
    # Run the real unmocked function
    res = disable_windows_quick_edit()
    assert res in (True, False)

    # If console is attached, inspect CONIN$ to verify QuickEdit bit 0x0040 is 0
    kernel32 = ctypes.windll.kernel32
    kernel32.CreateFileW.argtypes = [
        wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
        ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE
    ]
    kernel32.CreateFileW.restype = wintypes.HANDLE
    kernel32.GetConsoleMode.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    kernel32.GetConsoleMode.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL

    h_conin = kernel32.CreateFileW("CONIN$", 0xC0000000, 3, None, 3, 0, None)
    if h_conin and h_conin != wintypes.HANDLE(-1).value:
        try:
            mode = wintypes.DWORD()
            ok = kernel32.GetConsoleMode(h_conin, ctypes.byref(mode))
            if ok:
                # 0x0040 (ENABLE_QUICK_EDIT_MODE) MUST NOT be set
                assert not (mode.value & 0x0040), f"QuickEdit bit 0x0040 was unexpectedly set in mode 0x{mode.value:04X}"
        finally:
            kernel32.CloseHandle(h_conin)
