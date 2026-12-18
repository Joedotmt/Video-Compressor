import os
from pathlib import Path
import sys

from PySide6.QtWidgets import QApplication

from . import APP_ID
from .widgets import apply_theme
from .window import Window, TITLE


def configure_file_picker():
    # Qt selects its platform theme when QApplication is constructed. GNOME's
    # portal delegates both OpenFile and SaveFile to the desktop file manager.
    if sys.platform.startswith("linux"):
        desktop = os.environ.get("XDG_CURRENT_DESKTOP", "").lower().split(":")
        if "gnome" in desktop or os.environ.get("QT_QPA_PLATFORMTHEME", "") in ("", "gtk3"):
            os.environ["QT_QPA_PLATFORMTHEME"] = "xdgdesktopportal"


def main():
    configure_file_picker()
    app = QApplication(sys.argv)
    app.setApplicationName(TITLE)
    if sys.platform.startswith("linux"):
        app.setDesktopFileName(APP_ID)
    apply_theme(app)
    window = Window()
    window.showMaximized()
    if len(app.arguments()) > 1:
        window.open_file(Path(app.arguments()[1]))
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
