"""Run native tools asynchronously, keeping the previous destination until success."""
import json
import os
from pathlib import Path
import tempfile

from PySide6.QtCore import QObject, QProcess, QProcessEnvironment, QTimer, Signal

from .encoder import ffmpeg, metadata


class MediaProcess(QObject):
    progress = Signal(float)
    log = Signal(str)
    finished = Signal(object, str)  # Source or saved Path, error message

    def __init__(self, parent):
        super().__init__(parent)
        self.process = QProcess(self)
        self.process.finished.connect(self._done)
        self.process.errorOccurred.connect(self._failed)
        self.process.readyReadStandardError.connect(self._logs)
        self.process.readyReadStandardOutput.connect(self._read)
        self.busy = False
        self.temp = None
        self.timeout = QTimer(self, singleShot=True)
        self.timeout.timeout.connect(lambda: self.cancel("Reading the video timed out."))

    def _start(self, program, args, environment=None):
        self.stdout = bytearray()
        self.error = ""
        self.last_log = ""
        self.busy = True
        self.log.emit(f"{program} " + " ".join(args))
        env = QProcessEnvironment.systemEnvironment()
        for key, value in (environment or {}).items():
            env.insert(key, value)
        self.process.setProcessEnvironment(env)
        self.process.start(program, args)

    def probe(self, path):
        self.source = path
        self.temp = None
        self.timeout.start(30000)
        self._start(os.environ.get("FFPROBE", "ffprobe"), [
            "-v", "error", "-show_format", "-show_streams", "-of", "json", str(path)])

    def render(self, path, destination, args, duration, environment=None):
        if destination.resolve() == path.resolve() or (destination.exists() and destination.samefile(path)):
            raise ValueError("Choose a different file so the original video is preserved.")
        program = ffmpeg()
        self.destination = destination
        self.duration = duration
        with tempfile.NamedTemporaryFile(dir=destination.parent, prefix=".render-", suffix=".mp4",
                                         delete=False) as temp:
            self.temp = Path(temp.name)
        self._start(program, ["-hide_banner", "-nostdin", "-y", "-nostats", "-abort_on",
                              "empty_output_stream", "-progress", "pipe:1",
                              *args, str(self.temp)], environment)

    def cancel(self, message="Cancelled."):
        if self.busy:
            self.error = message
            self.process.kill()

    def _logs(self):
        chunk = bytes(self.process.readAllStandardError()).decode(errors="replace").strip()
        if chunk:
            self.last_log = chunk.splitlines()[-1]
            self.log.emit(chunk)

    def _read(self):
        self.stdout.extend(self.process.readAllStandardOutput().data())
        if self.temp:
            while b"\n" in self.stdout:
                line, _, self.stdout = self.stdout.partition(b"\n")
                if line.startswith(b"out_time_us="):
                    value = line.split(b"=")[1].strip()
                    if value.isdigit():
                        self.progress.emit(min(.999, int(value) / 1e6 / self.duration))

    def _failed(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self.error = f"Cannot start {self.process.program()}. Check the installation."
            self._done(1)
        elif not self.error:
            self.error = self.process.errorString()

    def _done(self, code, status=None):
        self.timeout.stop()
        self._logs()
        self._read()
        result = None
        try:
            if self.error or code or status == QProcess.ExitStatus.CrashExit:
                raise ValueError(self.error or self.last_log or "Media processing failed.")
            if self.temp is None:
                result = metadata(json.loads(self.stdout), self.source.stat().st_size)
            else:
                if not self.temp.stat().st_size:
                    raise ValueError("The encoder produced an empty file.")
                self.temp.replace(self.destination)
                result = self.destination
        except (OSError, ValueError, TypeError, KeyError, OverflowError) as exc:
            self.error = str(exc)
        finally:
            if self.temp is not None:
                try:
                    self.temp.unlink(missing_ok=True)
                except OSError as exc:
                    self.log.emit(str(exc))
                self.temp = None
            self.busy = False
            self.finished.emit(result, self.error)
