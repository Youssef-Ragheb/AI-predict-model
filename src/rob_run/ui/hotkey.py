"""A system-wide key that shows and hides this program's own window.

It uses the ordinary Windows `RegisterHotKey` call. It reads no keys, sends no keys and touches no
other program; Windows simply tells this program when the one registered key was pressed.
"""

from __future__ import annotations

from collections.abc import Callable
import ctypes
from ctypes import wintypes
import sys

from PySide6.QtCore import QAbstractNativeEventFilter, QCoreApplication

WM_HOTKEY = 0x0312
VK_INSERT = 0x2D
MOD_NOREPEAT = 0x4000
HOTKEY_ID = 0x0B0B


class _Filter(QAbstractNativeEventFilter):
    def __init__(self, pressed: Callable[[], None]) -> None:
        super().__init__()
        self._pressed = pressed

    def nativeEventFilter(self, event_type, message):  # noqa: N802 - Qt name
        if bytes(event_type) == b"windows_generic_MSG":
            msg = wintypes.MSG.from_address(int(message))
            if msg.message == WM_HOTKEY and msg.wParam == HOTKEY_ID:
                self._pressed()
                return True, 0
        return False, 0


class ToggleKey:
    """The Insert key, registered while `active` is True."""

    def __init__(self, pressed: Callable[[], None]) -> None:
        self._filter = _Filter(pressed)
        self.active = False

    def register(self) -> bool:
        """Claim the key; False if Windows refuses (another program holds it) or this is not Windows."""
        if self.active:
            return True
        if sys.platform != "win32":
            return False
        if not ctypes.windll.user32.RegisterHotKey(None, HOTKEY_ID, MOD_NOREPEAT, VK_INSERT):
            return False
        QCoreApplication.instance().installNativeEventFilter(self._filter)
        self.active = True
        return True

    def release(self) -> None:
        """Give the key back."""
        if self.active:
            ctypes.windll.user32.UnregisterHotKey(None, HOTKEY_ID)
            QCoreApplication.instance().removeNativeEventFilter(self._filter)
            self.active = False
