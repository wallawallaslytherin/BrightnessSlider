import logging
from datetime import datetime
from pathlib import Path
from PySide6.QtCore import QTimer, QElapsedTimer, QSignalBlocker, QTime
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QInputDialog,
    QMessageBox,
    QSystemTrayIcon,
    QSizePolicy,
    QLabel,
)
from profiles import DEFAULT, FIELDS, checked, read, write, import_presets, due
from desktop import Inputs, foreground, ScreenEffect
from controls import Settings, ACTIONS, button


class Features:
    def setup(self, layout, folder):
        self.file = folder / "profiles.json"
        self.data = dict(presets={}, keys={}, schedule=[], apps={}, displays={})
        if self.file.exists():
            self.data.update(read(self.file))
        else:
            starters = {
                "Daylight": (100, 0),
                "Everyday": (85, 50),
                "Reading": (70, 60),
                "Late Night": (45, 80),
                "Deep Red": (25, 95),
            }
            self.data["presets"] = {
                name: checked({"percent": level, "filter": strength})
                for name, (level, strength) in starters.items()
            }
        self.presets = self.data["presets"]
        self.options = None
        self.paused = False
        self.active = ""
        self.override = None
        self.previous = None
        self.layers = {}
        self.target = ""
        self.error = ""
        self.screens = {}
        self.values = DEFAULT | {
            "percent": self.slider.value(),
            "filter": self.filter_slider.value(),
        }
        self.picker = QComboBox()
        self.picker.setAccessibleName("Load preset")
        self.picker.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.picker.setMinimumContentsLength(7)
        self.picker.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.picker.activated.connect(self.choose)
        self.setStyleSheet(
            self.styleSheet()
            + """
            QComboBox,QPushButton {background:#293342;border:1px solid #475365;
                border-radius:6px;padding:5px 9px;font:10pt 'Segoe UI'}
            QPushButton:hover,QComboBox:hover {border-color:#ffcb59}
            QComboBox QAbstractItemView {selection-background-color:#465368}
        """
        )
        from PySide6.QtWidgets import QHBoxLayout

        row = QHBoxLayout()
        row.addWidget(self.picker)
        row.addWidget(button("Save as…", self.save_as))
        row.addWidget(button("Manage", lambda: self.show_options(1)))
        layout.insertLayout(0, row)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.hide()
        layout.addWidget(self.status)
        self.fade = QTimer(self, interval=16)
        self.elapsed = QElapsedTimer()
        self.fade.timeout.connect(self.tick)
        self.save_timer = QTimer(self, singleShot=True, interval=300)
        self.save_timer.timeout.connect(self.save)
        self.slider.valueChanged.connect(lambda v: self.manual("percent", v))
        self.filter_slider.valueChanged.connect(lambda v: self.manual("filter", v))
        self.inputs = Inputs(self)
        for action, key in self.data["keys"].items():
            try:
                self.inputs.bind(action, key)
            except ValueError:
                logging.exception("Shortcut unavailable: %s", action)
                self.status.setText("Shortcut unavailable: " + key)
                self.status.show()
        self.poll = QTimer(self)
        self.poll.timeout.connect(self.rules)
        self.reconfigure()
        self.menu.aboutToShow.connect(self.build_menu)
        self.rebuild()
        self.rules()
        app = QApplication.instance()
        app.screenAdded.connect(self.reconfigure)
        app.screenRemoved.connect(self.reconfigure)
        app.primaryScreenChanged.connect(self.reconfigure)
        app.aboutToQuit.connect(self.shutdown)

    def reconfigure(self, *args):
        self.fade.stop()
        if self.target:
            self.remember()
        for layer in self.layers.values():
            layer.timer.stop()
            layer.hide()
            layer.deleteLater()
        self.layers.clear()
        for screen in self.screens.values():
            if screen in QApplication.screens():
                screen.geometryChanged.disconnect(self.reconfigure)
        self.screens.clear()
        self.shade.hide()
        self.color.apply(DEFAULT)
        for i, screen in enumerate(QApplication.screens()):
            key = screen.name() + ":" + (screen.serialNumber() or str(i))
            if key in self.screens:
                key += ":" + str(i)
            self.screens[key] = screen
            screen.geometryChanged.connect(self.reconfigure)
        if not self.screens:
            self.target = ""
            return
        self.target = next(iter(self.screens))
        if len(self.screens) > 1:
            for k, screen in self.screens.items():
                self.layers[k] = ScreenEffect(screen, self.color.api)
        self.values = checked(self.data["displays"].get(self.target, self.values))
        self.good = self.values.copy()
        self.active = ""
        self.render()
        if self.options:
            self.options.refresh()

    def select_screen(self, key):
        if key not in self.screens:
            raise ValueError("Unknown display")
        self.fade.stop()
        self.remember()
        self.target = key
        self.values = checked(self.data["displays"].get(key, DEFAULT))
        self.active = ""
        self.render()
        if self.options:
            self.options.refresh()

    def remember(self):
        if self.target:
            self.data["displays"][self.target] = self.values.copy()

    def output(self):
        v = DEFAULT if self.paused else self.values
        if not self.layers:
            self.color.apply(v)
            self.shade.apply(v["percent"])
        else:
            excluded = [int(layer.winId()) for layer in self.layers.values()]
            for k, layer in self.layers.items():
                settings = self.data["displays"].get(k, DEFAULT)
                layer.apply(
                    DEFAULT if self.paused else (v if k == self.target else settings),
                    excluded,
                )

    def render(self):
        try:
            self.output()
        except OSError as exc:
            self.fade.stop()
            logging.exception("Display effect failure")
            self.error = str(exc)
            self.values = getattr(self, "good", DEFAULT).copy()
            self.active = ""
            self.status.setText("Display effect failed: " + self.error)
            self.status.show()
        else:
            self.good = self.values.copy()
            if self.error:
                self.status.hide()
                self.error = ""
        for slider, label, k in [
            (self.slider, self.number, "percent"),
            (self.filter_slider, self.warm, "filter"),
        ]:
            with QSignalBlocker(slider):
                slider.setValue(self.values[k])
            label.setText(str(self.values[k]) + "%")
        if self.options:
            self.options.sync()
        if not self.fade.isActive():
            self.identify()
            self.save_timer.start()

    def identify(self):
        if self.presets.get(self.active) != self.values:
            self.active = next(
                (n for n, v in self.presets.items() if v == self.values), ""
            )
        with QSignalBlocker(self.picker):
            self.picker.setCurrentIndex(
                self.picker.findText(self.active) if self.active else 0
            )
        label = self.active or "Custom"
        self.picker.setToolTip(label)
        state = "Disabled · " if self.paused else ""
        self.tray.setToolTip(
            f"{state}Brightness {self.number.text()} · Filter {self.warm.text()}\n{label}"
        )

    def save(self):
        self.remember()
        if self.override and self.target:
            self.data["displays"][self.target] = self.before.copy()
        try:
            write(self.file, self.data)
            for k in ("percent", "filter"):
                self.settings.setValue(k, self.values[k])
            self.settings.sync()
            logging.info(
                "Saved brightness %s filter %s; presets %s",
                self.values["percent"],
                self.values["filter"],
                len(self.presets),
            )
        except OSError as exc:
            logging.exception("Settings write")
            self.status.setText("Could not save: " + str(exc))
            self.status.show()

    def shutdown(self):
        self.inputs.close()
        if self.override:
            self.values = self.before.copy()
        elif self.fade.isActive():
            self.values = self.end_values.copy()
        self.save()
        self.color.close()

    def manual(self, k, value):
        self.fade.stop()
        self.resume()
        self.values = checked(self.values | {k: value})
        self.render()

    def step(self, k, delta):
        _, low, _, high = FIELDS[k]
        self.manual(k, max(low, min(high, self.values[k] + delta)))

    def reset_colors(self):
        self.transition(DEFAULT | {k: self.values[k] for k in ("percent", "filter")})

    def transition(self, values, name="", duration=500):
        self.resume()
        self.start_values = self.values.copy()
        self.end_values = checked(values)
        self.active = name
        self.duration = duration
        self.elapsed.restart()
        self.fade.start()
        self.save_timer.stop()

    def tick(self):
        t = min(1, self.elapsed.elapsed() / self.duration)
        if t >= 1:
            self.fade.stop()
        t = t * t * (3 - 2 * t)
        self.values = {
            k: round(v + (self.end_values[k] - v) * t)
            for k, v in self.start_values.items()
        }
        self.render()

    def resume(self):
        if self.paused:
            self.paused = False
            self.status.hide()

    def toggle(self):
        self.fade.stop()
        self.paused = not self.paused
        self.status.setText("Effects disabled - adjust a slider to restore")
        self.status.setVisible(self.paused)

        self.render()

    def choose(self, index):
        if index > 0:
            self.load(self.picker.itemText(index))
        else:
            self.identify()

    def load(self, name, duration=500):
        if name not in self.presets:
            raise ValueError("Unknown preset")
        self.transition(self.presets[name], name, duration)

    def actions(self):
        return ACTIONS | {"load:" + n: "Load " + n for n in self.presets}

    def fire(self, key):
        if key == "toggle":
            self.toggle()
        elif key == "next":
            names = list(self.presets)
            if names:
                self.load(
                    names[(names.index(self.active) + 1) % len(names)]
                    if self.active in names
                    else names[0]
                )
        elif key.startswith("load:"):
            self.load(key[5:])
        else:
            field, delta = {
                "brighter": ("percent", 5),
                "dimmer": ("percent", -5),
                "warmer": ("filter", 5),
                "cooler": ("filter", -5),
            }[key]
            self.step(field, delta)

    def activate(self, reason):
        if reason == QSystemTrayIcon.MiddleClick:
            self.toggle()
        elif reason == QSystemTrayIcon.Trigger:
            if self.isVisible() and not self.isMinimized():
                self.hide()
            else:
                self.open_panel()

    def build_menu(self):
        self.menu.clear()
        self.menu.addAction("Open Brightness", self.open_panel)
        self.menu.addSeparator()
        for n in self.presets:
            action = self.menu.addAction(n.replace("&", "&&"))
            action.setCheckable(True)
            action.setChecked(n == self.active and not self.paused)
            action.triggered.connect(lambda _, name=n: self.load(name))
        if self.presets:
            self.menu.addSeparator()
        self.menu.addAction(
            "Restore effects" if self.paused else "Disable effects", self.toggle
        )
        self.menu.addAction("Color and settings…", lambda: self.show_options(0))
        self.menu.addAction("Exit", QApplication.quit)

    def show_options(self, tab):
        if not self.options:
            self.options = Settings(self)
        self.options.tabs.setCurrentIndex(tab)
        self.options.showNormal()
        self.options.raise_()
        self.options.activateWindow()

    def safe(self, func, *args):
        try:
            func(*args)
        except (ValueError, OSError, KeyError, TypeError) as exc:
            QMessageBox.warning(QApplication.activeWindow(), "Brightness", str(exc))

    def save_as(self):
        name, ok = QInputDialog.getText(self, "Save preset", "Preset name")
        if ok:
            self.safe(self.edit, "save", name)

    def rebuild(self):
        with QSignalBlocker(self.picker):
            self.picker.clear()
            self.picker.addItems(["Custom"] + list(self.presets))
            self.picker.model().item(0).setEnabled(False)
        self.identify()
        if self.options:
            self.options.refresh()
        self.poll.stop()
        if self.data["apps"] or self.data["schedule"]:
            self.poll.start(750 if self.data["apps"] else 5000)

    def commit(self):
        self.data["presets"] = self.presets
        self.save()
        self.rebuild()

    def edit(self, op, name, arg=None):
        name = name.strip()
        if op != "save" and name not in self.presets:
            raise ValueError("Unknown preset")
        if op in ("save", "rename"):
            new = name if op == "save" else (arg or "").strip()
            used = {
                n.casefold() for n in self.presets if not (op == "rename" and n == name)
            }
            if not new or not new.isprintable() or new.casefold() in used | {"custom"}:
                raise ValueError(
                    "Choose a unique preset name. Use Update to replace an existing preset."
                )
        if op in ("save", "update"):
            self.presets[name] = self.values.copy()
            self.active = name
        elif op in ("move up", "move down"):
            names = list(self.presets)
            i = names.index(name)
            j = i + (1 if op == "move down" else -1)
            if 0 <= j < len(names):
                names[i], names[j] = names[j], names[i]
                self.presets = {n: self.presets[n] for n in names}
        elif op in ("rename", "delete"):
            if op == "delete":
                new = None
            self.presets = {
                new if n == name else n: v
                for n, v in self.presets.items()
                if n != name or new
            }
            self.data["apps"] = {
                a: new if n == name else n
                for a, n in self.data["apps"].items()
                if n != name or new
            }
            self.data["schedule"] = [
                [d, t, new if n == name else n]
                for d, t, n in self.data["schedule"]
                if n != name or new
            ]
            key = "load:" + name
            if key in self.data["keys"]:
                sequence = self.data["keys"].pop(key)
                if new:
                    self.data["keys"]["load:" + new] = sequence
                    if key in self.inputs.ids:
                        self.inputs.ids["load:" + new] = self.inputs.ids.pop(key)
                else:
                    self.inputs.bind(key, "")
            if self.active == name:
                self.active = new or ""
        else:
            raise ValueError("Unknown operation")
        self.commit()

    def export(self, name=None):
        return {"presets": self.presets if name is None else {name: self.presets[name]}}

    def merge(self, data):
        self.presets = import_presets(self.presets, data)
        self.commit()

    def bind(self, action, sequence):
        if action not in self.actions():
            raise ValueError("Unknown action")
        self.inputs.bind(action, sequence)
        if sequence:
            self.data["keys"][action] = sequence
        else:
            self.data["keys"].pop(action, None)
        self.commit()

    def add_rule(self, name, days, clock, exe):
        if name not in self.presets:
            raise ValueError("Save a preset first.")
        if exe is not None:
            exe = Path(exe.strip()).name.casefold()
            if not exe.endswith(".exe") or exe in self.data["apps"]:
                raise ValueError("Choose an application without an existing rule.")
            self.data["apps"][exe] = name
        else:
            if (
                not days
                or any(d not in range(7) for d in days)
                or not QTime.fromString(clock, "HH:mm").isValid()
            ):
                raise ValueError("Select days and a valid time.")
            for existing, t, n in self.data["schedule"]:
                if t == clock and set(existing) & set(days):
                    raise ValueError("That time already has a rule on a selected day.")
            self.data["schedule"].append([days, clock, name])
        self.commit()
        self.rules()

    def remove_rule(self, index):
        count = len(self.data["schedule"])
        if index < 0:
            raise ValueError("Invalid rule")
        if index < count:
            self.data["schedule"].pop(index)
        else:
            del self.data["apps"][list(self.data["apps"])[index - count]]
        self.commit()
        self.rules()

    def rules(self):
        if self.paused:
            return
        last = due(self.data["schedule"], datetime.now())
        if last != self.previous:
            self.previous = last
            if last:
                if self.override:
                    self.before = self.presets[last[1]].copy()
                else:
                    self.load(last[1], 2000)
        app = foreground() if self.data["apps"] else ""
        if app is None:
            return
        wanted = self.data["apps"].get(app)
        if wanted != self.override:
            if wanted:
                if not self.override:
                    self.before = (
                        self.end_values if self.fade.isActive() else self.values
                    ).copy()
                self.load(wanted)
            elif self.override:
                self.transition(self.before)
            self.override = wanted
