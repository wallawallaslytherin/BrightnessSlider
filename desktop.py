import ctypes as c
from ctypes import wintypes as w
import os
import win32gui
import win32process
import psutil
from PySide6.QtCore import QAbstractNativeEventFilter, Qt, QTimer
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import QApplication, QWidget
from profiles import matrix, DEFAULT

user = c.WinDLL("user32", use_last_error=True)


class Device(c.Structure):
    _fields_ = [
        ("page", w.WORD),
        ("usage", w.WORD),
        ("flags", w.DWORD),
        ("target", w.HWND),
    ]


class RawHeader(c.Structure):
    _fields_ = [
        ("kind", w.DWORD),
        ("size", w.DWORD),
        ("device", w.HANDLE),
        ("param", w.WPARAM),
    ]


class TrayID(c.Structure):
    _fields_ = [
        ("size", w.DWORD),
        ("handle", w.HWND),
        ("uid", w.UINT),
        ("guid", c.c_byte * 16),
    ]


def tray_rect():
    # The Qt Windows shell icon uses identifier zero on its own message window.
    handles = []

    def find(hwnd, unused):
        if win32gui.GetClassName(hwnd).endswith("TrayIconMessageWindowClass"):
            handles.append(hwnd)
        return True

    win32gui.EnumThreadWindows(c.windll.kernel32.GetCurrentThreadId(), find, None)
    for handle in handles:
        identifier = TrayID(c.sizeof(TrayID), handle, 0)
        rect = w.RECT()
        if (
            c.windll.shell32.Shell_NotifyIconGetRect(c.byref(identifier), c.byref(rect))
            == 0
        ):
            return rect.left, rect.top, rect.right, rect.bottom
    return 0, 0, 0, 0


def over_tray():
    point = win32gui.GetCursorPos()
    root = win32gui.GetAncestor(win32gui.WindowFromPoint(point), 2)
    if not root or win32gui.GetClassName(root) not in {
        "Shell_TrayWnd",
        "Shell_SecondaryTrayWnd",
        "TopLevelWindowForOverflowXamlIsland",
        "NotifyIconOverflowWindow",
    }:
        return False
    x, y = point
    left, top, right, bottom = tray_rect()
    return left <= x < right and top <= y < bottom


class Inputs(QAbstractNativeEventFilter):
    def __init__(self, panel):
        super().__init__()
        self.panel = panel
        self.ids = {}
        self.serial = 100
        self.partial = 0
        self.device = Device(1, 2, 0x100, int(panel.winId()))
        if not user.RegisterRawInputDevices(c.byref(self.device), 1, c.sizeof(Device)):
            raise c.WinError(c.get_last_error())
        QApplication.instance().installNativeEventFilter(self)

    def bind(self, action, sequence):
        if self.ids.get(action, (None, ""))[1] == sequence:
            return
        if sequence:
            key = QKeySequence(sequence)
            if key.count() != 1:
                raise ValueError("Choose a single key combination.")
            combo = key[0]
            code = combo.key().value
            if Qt.Key_F1.value <= code <= Qt.Key_F24.value:
                vk = 112 + code - Qt.Key_F1.value
            elif 48 <= code <= 57 or 65 <= code <= 90:
                vk = code
            else:
                vk = {
                    Qt.Key_Up: 38,
                    Qt.Key_Down: 40,
                    Qt.Key_Left: 37,
                    Qt.Key_Right: 39,
                    Qt.Key_Space: 32,
                    Qt.Key_PageUp: 33,
                    Qt.Key_PageDown: 34,
                }.get(combo.key())
            if not vk:
                raise ValueError(
                    "Use a letter, number, arrow, Space, Page Up/Down or function key."
                )
            flags = sum(
                n
                for mod, n in [
                    (Qt.AltModifier, 1),
                    (Qt.ControlModifier, 2),
                    (Qt.ShiftModifier, 4),
                    (Qt.MetaModifier, 8),
                ]
                if combo.keyboardModifiers() & mod
            )
            if not flags and vk < 112:
                raise ValueError("Include a modifier such as Ctrl or Alt.")
            self.serial += 1
            if not user.RegisterHotKey(None, self.serial, flags | 0x4000, vk):
                raise ValueError("That shortcut is already in use.")
        if action in self.ids:
            user.UnregisterHotKey(None, self.ids.pop(action)[0])
        if sequence:
            self.ids[action] = self.serial, sequence

    def nativeEventFilter(self, kind, message):
        msg = w.MSG.from_address(int(message))
        if msg.message == 0x312:
            for action, (identifier, _) in self.ids.items():
                if identifier == msg.wParam:
                    QTimer.singleShot(0, lambda a=action: self.panel.fire(a))
                    return True, 0
        if (
            msg.message == 0xFF
            and msg.hWnd == self.device.target
            and bytes(kind) == b"windows_generic_MSG"
        ):
            raw = c.create_string_buffer(c.sizeof(RawHeader) + 24)
            size = w.UINT(len(raw))
            offset = c.sizeof(RawHeader)
            if user.GetRawInputData(
                w.HANDLE(msg.lParam), 0x10000003, raw, c.byref(size), offset
            ) == len(raw):
                if c.c_ushort.from_buffer(raw, offset + 4).value & 0x400:
                    self.wheel(c.c_short.from_buffer(raw, offset + 6).value)
        return False, 0

    def wheel(self, delta):
        if over_tray():
            self.partial += delta
            ticks = int(self.partial / 120)
            self.partial -= ticks * 120
            if ticks:
                field = "filter" if user.GetAsyncKeyState(16) & 0x8000 else "percent"
                self.panel.step(field, ticks * 5)

    def close(self):
        QApplication.instance().removeNativeEventFilter(self)
        for action in list(self.ids):
            self.bind(action, "")


def foreground():
    handle = win32gui.GetForegroundWindow()
    if not handle:
        return None
    try:
        pid = win32process.GetWindowThreadProcessId(handle)[1]
        if pid != os.getpid():
            return psutil.Process(pid).name().casefold()
    except (psutil.Error, OSError, win32gui.error):
        return ""


class ScreenEffect(QWidget):
    """Independent 1:1 Windows Magnifier surface for extended displays."""

    def __init__(self, screen, api):
        super().__init__(
            None,
            Qt.FramelessWindowHint
            | Qt.Tool
            | Qt.WindowStaysOnTopHint
            | Qt.WindowTransparentForInput
            | Qt.WindowDoesNotAcceptFocus,
        )
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_NativeWindow)
        self.setWindowTitle("Display color layer")
        self.api = api
        self.setScreen(screen)
        self.setGeometry(screen.geometry())
        self.child = win32gui.CreateWindowEx(
            0, "Magnifier", "", 0x50000000, 0, 0, 1, 1, int(self.winId()), 0, 0, None
        )
        self.timer = QTimer(self, interval=33)
        self.timer.timeout.connect(self.capture)
        self.source = w.RECT()

    def capture(self):
        self.api.MagSetWindowSource(w.HWND(self.child), self.source)
        win32gui.InvalidateRect(self.child, None, False)

    def apply(self, v, excluded):
        if v == DEFAULT:
            self.timer.stop()
            self.hide()
            return
        mat = matrix(v)
        for i in range(25):
            if i % 5 < 3:
                mat[i] *= v["percent"] / 100
        if not self.isVisible():
            host = int(self.winId())
            style = win32gui.GetWindowLong(host, -20)
            win32gui.SetWindowLong(host, -20, style | 0x80020)
            win32gui.SetLayeredWindowAttributes(host, 0, 255, 2)
            self.source = w.RECT(*win32gui.GetWindowRect(host))
            win32gui.MoveWindow(
                self.child,
                0,
                0,
                self.source.right - self.source.left,
                self.source.bottom - self.source.top,
                False,
            )
            windows = (w.HWND * len(excluded))(*excluded)
            if not self.api.MagSetWindowFilterList(
                w.HWND(self.child), 0, len(windows), windows
            ):
                raise c.WinError(c.get_last_error())
        if not self.api.MagSetColorEffect(w.HWND(self.child), (c.c_float * 25)(*mat)):
            raise c.WinError(c.get_last_error())
        if not self.isVisible():
            self.capture()
            self.show()
            self.timer.start()
