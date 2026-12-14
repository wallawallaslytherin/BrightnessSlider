import json
from datetime import timedelta
from pathlib import Path
from PySide6.QtCore import QSaveFile, QIODevice

# Display name, minimum, default, maximum
FIELDS = {
    "percent": ("Brightness", 10, 100, 100),
    "filter": ("Blue light filter", 0, 0, 100),
    "contrast": ("Contrast", 25, 100, 175),
    "saturation": ("Saturation", 0, 100, 200),
    "temperature": ("Temperature", 1800, 6500, 10000),
    "red": ("Red", 5, 100, 100),
    "green": ("Green", 5, 100, 100),
    "blue": ("Blue", 5, 100, 100),
    "gray": ("Grayscale", 0, 0, 1),
}
DEFAULT = {k: v[2] for k, v in FIELDS.items()}


def checked(values):
    if not isinstance(values, dict) or not {"percent", "filter"} <= values.keys():
        raise ValueError("Missing brightness or filter")
    for k, v in values.items():
        if (
            k not in FIELDS
            or type(v) is not int
            or not FIELDS[k][1] <= v <= FIELDS[k][3]
        ):
            raise ValueError("Invalid setting: " + k)
    return DEFAULT | values


def write(path, data):
    file = QSaveFile(str(path))
    raw = json.dumps(data, ensure_ascii=False, indent=2).encode()
    if (
        not file.open(QIODevice.WriteOnly)
        or file.write(raw) != len(raw)
        or not file.commit()
    ):
        raise OSError(file.errorString())


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def import_presets(existing, data):
    if not isinstance(data, dict) or not isinstance(data.get("presets"), dict):
        raise ValueError("Select a Brightness Slider preset file.")
    result = dict(existing)
    used = {n.casefold() for n in result} | {"custom"}
    for name, values in data["presets"].items():
        base = name.strip()
        if not base or not base.isprintable():
            raise ValueError("Invalid preset name")
        name = base
        i = 2
        while name.casefold() in used:
            name = f"{base} ({i})"
            i += 1
        result[name] = checked(values)
        used.add(name.casefold())
    return result


def due(rules, now):
    latest = None
    for days, clock, name in rules:
        h, m = map(int, clock.split(":"))
        point = now.replace(hour=h, minute=m, second=0, microsecond=0)
        for day in days:
            candidate = point - timedelta(days=(point.weekday() - day) % 7)
            if candidate > now:
                candidate -= timedelta(days=7)
            if latest is None or candidate >= latest[0]:
                latest = candidate, name
    return latest


def matrix(v):
    # Normalize the black-body approximation to neutral at 6500 K.
    t = v["temperature"] / 100
    warm = v["filter"] / 100
    r = 1 if t <= 65 else (t / 65) ** -0.48
    g = (t / 65) ** 0.46 if t <= 65 else (t / 65) ** -0.24
    b = max(0, (t - 18) / 47) ** 0.65 if t < 65 else 1
    gains = [
        r * v["red"] / 100,
        g * v["green"] / 100 * (1 - 0.9 * warm**2),
        b * v["blue"] / 100 * (1 - warm) ** 1.5,
    ]
    saturation = (1 - v["gray"]) * v["saturation"] / 100
    contrast = v["contrast"] / 100
    out = [0.0] * 25
    out[18] = out[24] = 1
    for j, gain in enumerate(gains):
        for i, luma in enumerate((0.2126, 0.7152, 0.0722)):
            out[i * 5 + j] = (
                gain * contrast * ((1 - saturation) * luma + saturation * (i == j))
            )
        out[20 + j] = gain * (1 - contrast) / 2
    return out
