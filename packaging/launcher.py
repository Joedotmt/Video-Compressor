"""Entry point for the standalone distributions."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def self_test():
    """Check Qt, video playback support and the bundled tools without a display."""
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from PySide6.QtWidgets import QApplication
    from video_compressor.window import Window

    app = QApplication([])
    with tempfile.TemporaryDirectory() as directory:
        window = Window(Path(directory))
        window.show()
        app.processEvents()
        if not window.editor.player.isAvailable() or window.windowIcon().isNull():
            return 1
        window.close()
        clip = str(Path(directory) / "test clip.mp4")
        for args in (
            [os.environ["FFMPEG"], "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=64x64",
             "-frames:v", "3", "-c:v", "libx264", clip],
            [os.environ["FFPROBE"], "-v", "error", "-show_entries", "stream=codec_name", clip],
        ):
            result = subprocess.run(args, stdin=subprocess.DEVNULL, capture_output=True, timeout=30)
            if result.returncode:
                if sys.stderr:
                    sys.stderr.write(result.stderr.decode(errors="replace"))
                return 2
        return 0 if b"h264" in result.stdout else 3


if __name__ == "__main__":
    base = Path(__file__).resolve().parent
    tools = base if os.name == "nt" else base / "tools" / "bin"
    for name in ("ffmpeg", "ffprobe"):
        os.environ.setdefault(name.upper(), str(tools / (name + (".exe" if os.name == "nt" else ""))))
    if sys.argv[1:] == ["--self-test"]:
        sys.exit(self_test())
    from video_compressor.__main__ import main
    sys.exit(main())
