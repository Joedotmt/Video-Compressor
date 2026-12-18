"""One set of bindings for the editor, shortcut reference and control labels."""
from PySide6.QtCore import Qt, QSaveFile, QIODevice
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import QPushButton

ACTIONS = {
    "open": ("Open video", "Ctrl+O"),
    "export": ("Choose export location", "Ctrl+E"),
    "settings": ("Settings", "F1 | Ctrl+,"),
    "mark_in": ("Set In at playhead", "I | Q"),
    "mark_out": ("Set Out at playhead", "O | W"),
    "split": ("Split at playhead", "S"),
    "delete": ("Delete selected segment", "Del"),
    "play": ("Play or pause · hold and drag to pan", "Space"),
    "previous": ("Previous frame", ","),
    "next": ("Next frame", "."),
    "start": ("Start of video", "Home"),
    "end": ("End of video", "End"),
    "zoom_in": ("Zoom timeline in", "+ | ="),
    "zoom_out": ("Zoom timeline out", "-"),
    "fit_timeline": ("Fit timeline", "\\"),
    "crop": ("Crop", "V"),
    "scale": ("Scale", "R"),
    "hand": ("Hand", "H"),
    "fit_preview": ("Fit preview", "Z"),
    "select": ("Select rectangle", "Return | Enter"),
    "deselect": ("Deselect rectangle", "Esc"),
    "left": ("Back 1 second or adjust rectangle left", "Left"),
    "right": ("Forward 1 second or adjust rectangle right", "Right"),
    "up": ("Adjust rectangle up", "Up"),
    "down": ("Adjust rectangle down", "Down"),
    "fast_left": ("Back 5 seconds or adjust left ×10", "Shift+Left"),
    "fast_right": ("Forward 5 seconds or adjust right ×10", "Shift+Right"),
    "fast_up": ("Adjust up ×10", "Shift+Up"),
    "fast_down": ("Adjust down ×10", "Shift+Down"),
}


def shortcut_template(overrides):
    return """# One shortcut per action, e.g. mark_in = Ctrl+I
# Separate alternatives with | or leave a value blank to disable.
# Omitted actions use defaults. Lines starting with # are comments.

""" + "".join(f"{key} = {overrides.get(key, default)}\n" for key, (_, default) in ACTIONS.items())


DEFAULT_TEXT = shortcut_template({})
PREVIOUS_DEFAULTS = shortcut_template({"mark_in": "I", "mark_out": "O", "split": "B", "scale": "S"})


class Bindings:
    def __init__(self, text=""):
        values = {}
        for number, line in enumerate(text.splitlines(), 1):
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            key, sep, value = line.partition("=")
            key = key.strip()
            if not sep or key not in ACTIONS:
                raise ValueError(f"Line {number} needs a known action followed by = and a key.")
            if key in values:
                raise ValueError(f"Line {number} repeats {key}. Use | for alternatives.")
            values[key] = value.strip()
        self.keys = {}
        self.actions = {}
        for action, (_, default) in ACTIONS.items():
            value = values.get(action, default)
            self.keys[action] = []
            for alias in value.split("|") if value else []:
                seq = QKeySequence.fromString(alias.strip(), QKeySequence.PortableText)
                if seq.count() != 1 or seq[0].key() == Qt.Key_unknown:
                    raise ValueError(f"Invalid shortcut for {action} — {alias.strip() or 'empty alternative'}")
                code = seq[0].toCombined()
                if code in self.actions:
                    raise ValueError(f"{seq.toString()} is assigned to both {self.actions[code]} and {action}.")
                self.actions[code] = action
                self.keys[action].append(seq)

    def label(self, action):
        return "  /  ".join(seq.toString(QKeySequence.NativeText) for seq in self.keys[action])

    def match(self, event):
        code = event.keyCombination().toCombined()
        # The number pad and Shift+= should also work with the default bindings.
        if code not in self.actions:
            code &= ~Qt.KeypadModifier.value
        if code not in self.actions and event.key() == Qt.Key_Plus:
            code &= ~Qt.ShiftModifier.value
        return self.actions.get(code)

    def update_buttons(self, window):
        for btn in window.findChildren(QPushButton):
            action = btn.property("binding")
            if action:
                label = self.label(action)
                suffix = f" ({label})" if label else ""
                btn.setToolTip(ACTIONS[action][0] + suffix)
                if action in ("mark_in", "mark_out"):
                    btn.setText(("Set In" if action == "mark_in" else "Set Out") + suffix.replace("  /  ", "/"))


def read_shortcuts(path):
    try:
        text = path.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        return DEFAULT_TEXT
    # Older installs saved all the defaults when opening the reference file.
    # Only migrate an exact copy, never a user's edited bindings.
    if text == PREVIOUS_DEFAULTS:
        save_shortcuts(path, DEFAULT_TEXT)
        return DEFAULT_TEXT
    return text


def save_shortcuts(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    file = QSaveFile(str(path))
    data = text.encode("utf-8")
    if (not file.open(QIODevice.WriteOnly) or file.write(data) != len(data) or not file.commit()):
        raise OSError(file.errorString())
