import json
from engine import Features
from desktop import tray_rect
from profiles import matrix, DEFAULT, checked
import ctypes
import getpass
import os
import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

from PySide6.QtCore import Qt, QSettings
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap, QShortcut
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import (
    QApplication,
    QWidget,
    QSlider,
    QLabel,
    QHBoxLayout,
    QVBoxLayout,
    QSystemTrayIcon,
    QMenu,
)

folder = Path(os.environ["LOCALAPPDATA"]) / "BrightnessSlider"
channel = "BrightnessSlider-" + getpass.getuser()


def sun():
    image = QPixmap(64, 64)
    image.fill(Qt.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.translate(32, 32)
    gold = QColor("#ffcb59")
    painter.setPen(Qt.NoPen)
    painter.setBrush(gold)
    painter.drawEllipse(-15, -15, 30, 30)
    painter.setPen(QPen(gold, 5, Qt.SolidLine, Qt.RoundCap))
    for _ in range(8):
        painter.drawLine(0, 22, 0, 29)
        painter.rotate(45)
    painter.end()
    return QIcon(image)


class ColorFilter:
    Matrix = ctypes.c_float * 25

    def __init__(self):
        self.api = ctypes.WinDLL("Magnification", use_last_error=True)
        self.ready = self.api.MagInitialize()
        self.original = None
        self.last = None

    def apply(self, values):
        transform = matrix(values)
        neutral = transform == matrix(DEFAULT)
        if neutral and self.original is None:
            return
        current = self.Matrix()
        if not self.ready or not self.api.MagGetFullscreenColorEffect(current):
            raise ctypes.WinError(ctypes.get_last_error())
        if self.last is None or bytes(current) != bytes(self.last):
            # Respect another application's changes when releasing the filter.
            self.original = None
            self.last = None
            if neutral:
                return
            self.original = current
        effect = self.Matrix(
            *(
                sum(self.original[i * 5 + k] * transform[k * 5 + j] for k in range(5))
                for i in range(5)
                for j in range(5)
            )
        )
        if not self.api.MagSetFullscreenColorEffect(effect):
            raise ctypes.WinError(ctypes.get_last_error())
        self.last = effect
        if neutral:
            self.original = self.last = None

    def close(self):
        try:
            self.apply(DEFAULT)
        finally:
            if self.ready:
                self.api.MagUninitialize()


class Shade(QWidget):
    def __init__(self):
        super().__init__(
            None,
            Qt.FramelessWindowHint
            | Qt.Tool
            | Qt.WindowStaysOnTopHint
            | Qt.WindowTransparentForInput
            | Qt.WindowDoesNotAcceptFocus,
        )
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setStyleSheet("background:black")
        self.setWindowTitle("Brightness dimming layer")

    def apply(self, value):
        if value == 100:
            self.hide()
            return
        self.setGeometry(QApplication.primaryScreen().geometry())
        self.setWindowOpacity((100 - value) / 100)
        self.show()


class LevelSlider(QSlider):
    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            handle = 18
            span = max(1, self.width() - handle)
            fraction = (event.position().x() - handle / 2) / span
            self.setValue(
                round(self.minimum() + fraction * (self.maximum() - self.minimum()))
            )
        super().mousePressEvent(event)


class Panel(Features, QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Brightness")
        self.setWindowIcon(sun())
        self.settings = QSettings(str(folder / "preferences.ini"), QSettings.IniFormat)
        self.shade = Shade()
        self.tray = QSystemTrayIcon(self.windowIcon(), self)
        self.menu = QMenu()
        self.menu.addAction("Open Brightness", self.open_panel)
        self.tray.setContextMenu(self.menu)
        self.tray.activated.connect(self.activate)
        self.setStyleSheet("""
            QWidget { background:#19202b; color:#f6f8fb; font: 12pt 'Segoe UI'; }
            QLabel#number { color:#ffd17a; font: bold 15pt 'Segoe UI'; }
            QSlider::groove:horizontal { height:6px; border-radius:3px; background:#475365; }
            QSlider::sub-page:horizontal { background:#ffcb59; border-radius:3px; }
            QSlider::handle:horizontal { width:18px; margin:-6px 0; border-radius:9px; background:#fff2d6; }
            QSlider::handle:horizontal:hover { background:#ffcb59; }
            QLabel#warm { color:#ff9866; font: bold 15pt 'Segoe UI'; }
            QSlider#filter::sub-page:horizontal { background:#ff8954; border-radius:3px; }
            QSlider#filter::handle:horizontal:hover { background:#ff8954; }
        """)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 16, 22, 16)
        self.slider, self.number = self.add_level(
            layout, "Brightness", 10, "percent", 100
        )
        self.filter_slider, self.warm = self.add_level(
            layout, "Blue light filter", 0, "filter", 0
        )
        self.color = ColorFilter()
        self.resize(360, 242)
        self.setup(layout, folder)
        QShortcut(Qt.Key_Escape, self, activated=self.hide)

    def add_level(self, layout, title, minimum, key, default):
        row = QHBoxLayout()
        icon = QLabel()
        if key == "filter":
            icon.setText(chr(0x263E))
            icon.setStyleSheet("color:#ff985c; font: 17pt 'Segoe UI Symbol'")
            icon.setFixedWidth(24)
        else:
            icon.setPixmap(self.windowIcon().pixmap(24))
        row.addWidget(icon)
        row.addWidget(QLabel(title))
        row.addStretch()
        number = QLabel("100%")
        number.setObjectName("warm" if key == "filter" else "number")
        row.addWidget(number)
        layout.addLayout(row)
        slider = LevelSlider(Qt.Horizontal)
        slider.setObjectName(key)
        slider.setAccessibleName(title + " percent")
        slider.setRange(minimum, 100)
        slider.setMinimumHeight(36)
        slider.setValue(self.settings.value(key, default, int))
        layout.addWidget(slider)
        return slider, number

    def open_panel(self):
        area = QApplication.primaryScreen().availableGeometry()
        self.showNormal()
        self.move(
            area.right() - self.frameGeometry().width() - 12,
            max(area.top(), area.bottom() - self.frameGeometry().height() - 272),
        )
        self.raise_()
        self.activateWindow()
        self.slider.setFocus()

    def api(self, obj):
        op = obj["op"]
        name = obj.get("name")
        if op == "state":
            return dict(
                values=self.values,
                active=self.active,
                disabled=self.paused,
                tray=tray_rect(),
                target=self.target,
                screens=list(self.screens),
                error=self.error,
                actions=self.actions(),
                shortcuts=self.data["keys"],
                schedule=self.data["schedule"],
                apps=self.data["apps"],
                presets=list(self.presets),
            )
        if op == "export":
            return self.export(name)
        if op == "import":
            self.merge(obj)
        elif op == "set":
            self.fade.stop()
            self.values = checked(self.values | obj["values"])
            self.resume()
            self.render()
        elif op == "action":
            self.fire(obj["action"])
        elif op == "load":
            self.load(name)
        elif op == "bind":
            self.bind(obj["action"], obj["key"])
        elif op == "rule":
            self.add_rule(name, obj.get("days"), obj.get("time"), obj.get("exe"))
        elif op == "remove rule":
            self.remove_rule(obj["index"])
        elif op == "screen":
            self.select_screen(obj["target"])
        else:
            self.edit(op, name, obj.get("new"))
        return {"ok": not self.error}

    def command(self, request):
        if request.startswith("{"):
            try:
                return json.dumps(self.api(json.loads(request)))
            except (
                ValueError,
                TypeError,
                KeyError,
                IndexError,
                AttributeError,
                OSError,
            ) as exc:
                return json.dumps({"error": str(exc)})
        if request.startswith("filter:"):
            value = request[7:]
            if not value.isdecimal() or not 0 <= int(value) <= 100:
                return "error"
            self.filter_slider.setValue(int(value))
        if request.startswith("filter:") or request == "filter":
            return "error" if self.error else str(self.filter_slider.value())
        if request == "show":
            self.open_panel()
        elif request.isdecimal() and 10 <= int(request) <= 100:
            self.slider.setValue(int(request))
        elif request not in ("tray", "get"):
            return "error"
        return str(self.slider.value())


def main():
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    request = sys.argv[1] if len(sys.argv) > 1 else "show"
    if request == "-" and sys.stdin:
        request = json.dumps(json.load(sys.stdin))
    socket = QLocalSocket()
    socket.connectToServer(channel)
    if socket.waitForConnected(500):
        socket.write((request + "\n").encode())
        socket.flush()
        if not socket.waitForReadyRead(2000):
            return 1
        response = bytearray(socket.readAll())
        while socket.state() != QLocalSocket.UnconnectedState:
            if not socket.waitForReadyRead(2000):
                break
            response.extend(socket.readAll())
        reply = response.decode()
        if sys.stdout:
            print(reply)
        return int(reply == "error")
    if request not in ("show", "tray"):
        return 1
    server = QLocalServer()
    server.setSocketOptions(QLocalServer.UserAccessOption)
    if not server.listen(channel):
        return 1
    folder.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        handlers=[
            RotatingFileHandler(
                folder / "brightness.log", maxBytes=32768, backupCount=1
            )
        ],
    )
    sys.excepthook = lambda *exc: logging.error("Application failure", exc_info=exc)
    panel = Panel()

    def accept():
        client = server.nextPendingConnection()

        def respond():
            if client.canReadLine():
                result = panel.command(
                    bytes(client.readLine()).decode("utf-8", "replace").strip()
                )
                client.write(result.encode())
                client.disconnectFromServer()

        client.disconnected.connect(client.deleteLater)
        client.readyRead.connect(respond)
        respond()

    server.newConnection.connect(accept)
    panel.tray.show()
    logging.info("Started; tray available: %s", panel.tray.isSystemTrayAvailable())
    panel.command(request)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
