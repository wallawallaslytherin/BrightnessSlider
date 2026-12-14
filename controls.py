from functools import partial
from pathlib import Path
from PySide6.QtCore import Qt, QTime, QSignalBlocker
from PySide6.QtGui import QShortcut, QKeySequence
from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QComboBox,
    QInputDialog,
    QMessageBox,
    QFileDialog,
    QCheckBox,
    QKeySequenceEdit,
    QTimeEdit,
    QSlider,
    QListWidget,
    QTabWidget,
    QScrollArea,
    QLineEdit,
)
from profiles import FIELDS, read, write

ACTIONS = {
    "brighter": "Brightness up",
    "dimmer": "Brightness down",
    "warmer": "Filter up",
    "cooler": "Filter down",
    "toggle": "Disable / restore effects",
    "next": "Next preset",
}


def button(text, func):
    item = QPushButton(text)
    item.clicked.connect(lambda: func())
    return item


def line(layout, *items):
    row = QHBoxLayout()
    for item in items:
        row.addWidget(item)
    layout.addLayout(row)


class Settings(QWidget):
    def __init__(self, panel):
        super().__init__(panel, Qt.Window)
        self.p = panel
        self.setWindowTitle("Brightness settings")
        self.setWindowIcon(panel.windowIcon())
        self.resize(480, 500)
        self.setStyleSheet("""
        QWidget {background:#19202b;color:#f6f8fb;font:11pt 'Segoe UI'}
        QLineEdit,QComboBox,QListWidget,QTimeEdit,QPushButton,QTabBar::tab {
            background:#293342;border:1px solid #465368;border-radius:5px;padding:6px}
        QPushButton:hover,QTabBar::tab:selected {background:#40516a}
        QSlider::groove:horizontal {height:5px;background:#475365}
        QSlider::handle:horizontal {width:16px;margin:-6px 0;background:#ffcb59;border-radius:8px}
        """)
        box = QVBoxLayout(self)
        self.tabs = QTabWidget()
        box.addWidget(self.tabs)
        self.colors = {}
        page = self.page("Color")
        self.monitor = QComboBox()
        self.monitor.activated.connect(
            lambda i: panel.select_screen(self.monitor.itemData(i))
        )
        page.addWidget(self.monitor)
        for key, (label, low, default, high) in list(FIELDS.items())[2:-1]:
            title = QLabel(label)
            value = QLabel()
            value.setAlignment(Qt.AlignRight)
            line(page, title, value)
            slider = QSlider(Qt.Horizontal)
            slider.setAccessibleName(label)
            slider.setRange(low, high)
            if key == "temperature":
                slider.setSingleStep(100)
            slider.valueChanged.connect(partial(panel.manual, key))
            self.colors[key] = slider, value
            page.addWidget(slider)
        self.gray = QCheckBox("Grayscale")
        self.gray.toggled.connect(lambda state: panel.manual("gray", int(state)))
        page.addWidget(self.gray)
        page.addWidget(button("Reset advanced colors", panel.reset_colors))
        page.addStretch()

        page = self.page("Presets")
        self.names = QListWidget()
        self.names.itemDoubleClicked.connect(lambda _: self.manage("load"))
        page.addWidget(self.names)
        for group in [("Load", "Update", "Rename"), ("Move up", "Move down", "Delete")]:
            line(page, *(button(t, partial(self.manage, t.lower())) for t in group))
        line(
            page,
            button("Import", self.import_file),
            button("Export selected", self.export_one),
            button("Export all", lambda: self.export_file(None)),
        )

        page = self.page("Shortcuts")
        self.actions = QComboBox()
        self.actions.currentIndexChanged.connect(self.show_key)
        self.key = QKeySequenceEdit()
        self.key.setMaximumSequenceLength(1)
        page.addWidget(self.actions)
        page.addWidget(self.key)
        line(
            page,
            button("Assign", self.assign),
            button("Remove", lambda: self.assign(True)),
        )
        self.bindings = QListWidget()
        page.addWidget(self.bindings)

        page = self.page("Rules")
        self.preset = QComboBox()
        page.addWidget(QLabel("Apply preset"))
        page.addWidget(self.preset)
        self.time = QTimeEdit(QTime.currentTime())
        self.time.setDisplayFormat("HH:mm")
        self.days = [QCheckBox(d) for d in ("M", "Tu", "W", "Th", "F", "Sa", "Su")]
        for check in self.days:
            check.setChecked(True)
        line(page, *self.days)
        line(page, self.time, button("Add schedule", self.schedule))
        self.exe = QLineEdit()
        self.exe.setPlaceholderText("Application.exe")
        line(page, self.exe, button("Browse", self.browse))
        page.addWidget(button("Add application rule", self.application))
        self.rules = QListWidget()
        page.addWidget(self.rules)
        page.addWidget(button("Remove selected rule", self.remove_rule))
        QShortcut(Qt.Key_Escape, self, activated=self.hide)
        self.refresh()

    def page(self, name):
        body = QWidget()
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(body)
        self.tabs.addTab(scroll, name)
        return QVBoxLayout(body)

    def refresh(self):
        p = self.p
        selected = self.names.currentRow()
        self.names.clear()
        self.names.addItems(list(p.presets))
        self.names.setCurrentRow(max(0, min(selected, self.names.count() - 1)))
        before = self.preset.currentText()
        self.preset.clear()
        self.preset.addItems(list(p.presets))
        self.preset.setCurrentText(before)
        self.monitor.clear()
        for identifier, screen in p.screens.items():
            self.monitor.addItem(
                screen.name() + " · " + str(self.monitor.count() + 1), identifier
            )
        self.monitor.setCurrentIndex(self.monitor.findData(p.target))
        self.monitor.setVisible(len(p.screens) > 1)
        action = self.actions.currentData()
        self.actions.clear()
        self.bindings.clear()
        for k, label in p.actions().items():
            self.actions.addItem(label, k)
            if k in p.data["keys"]:
                self.bindings.addItem(label + "   " + p.data["keys"][k])
        self.actions.setCurrentIndex(max(0, self.actions.findData(action)))
        self.show_key()
        self.rules.clear()
        for days, clock, name in p.data["schedule"]:
            self.rules.addItem(
                " ".join(self.days[i].text() for i in days) + f"  {clock} → {name}"
            )
        for exe, name in p.data["apps"].items():
            self.rules.addItem(exe + " → " + name)
        self.sync()

    def sync(self):
        for k, (slider, label) in self.colors.items():
            with QSignalBlocker(slider):
                slider.setValue(self.p.values[k])
            label.setText(str(self.p.values[k]) + (" K" if k == "temperature" else "%"))
        with QSignalBlocker(self.gray):
            self.gray.setChecked(bool(self.p.values["gray"]))

    def manage(self, op):
        if not self.names.currentItem():
            return
        name = self.names.currentItem().text()
        arg = None
        if op in ("delete", "update"):
            detail = (
                " and its shortcuts and rules"
                if op == "delete"
                else " with current settings"
            )
            if (
                QMessageBox.question(self, "Presets", f"{op.title()} “{name}”{detail}?")
                != QMessageBox.Yes
            ):
                return
        if op == "rename":
            arg, ok = QInputDialog.getText(self, "Rename preset", "Name", text=name)
            if not ok:
                return
        self.p.safe(self.p.edit, op, name, arg)
        if op.startswith("move"):
            self.names.setCurrentRow(list(self.p.presets).index(name))

    def export_one(self):
        if self.names.currentItem():
            self.export_file(self.names.currentItem().text())

    def export_file(self, name):
        path, _ = QFileDialog.getSaveFileName(
            self, "Export presets", "Brightness presets.json", "JSON (*.json)"
        )
        if path:
            self.p.safe(write, path, self.p.export(name))

    def import_file(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Import presets", "", "JSON (*.json)"
        )
        if path:
            self.p.safe(lambda: self.p.merge(read(path)))

    def show_key(self):
        self.key.setKeySequence(
            QKeySequence(self.p.data["keys"].get(self.actions.currentData(), ""))
        )

    def assign(self, remove=False):
        sequence = "" if remove else self.key.keySequence().toString()
        if remove or sequence:
            self.p.safe(self.p.bind, self.actions.currentData(), sequence)

    def schedule(self):
        days = [i for i, c in enumerate(self.days) if c.isChecked()]
        self.p.safe(
            self.p.add_rule,
            self.preset.currentText(),
            days,
            self.time.time().toString("HH:mm"),
            None,
        )

    def browse(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Choose application", "", "Programs (*.exe)"
        )
        if path:
            self.exe.setText(Path(path).name)

    def application(self):
        self.p.safe(
            self.p.add_rule, self.preset.currentText(), None, None, self.exe.text()
        )

    def remove_rule(self):
        if self.rules.currentRow() >= 0:
            self.p.safe(self.p.remove_rule, self.rules.currentRow())
