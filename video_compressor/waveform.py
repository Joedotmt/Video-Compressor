"""Stream peak amplitudes from the source audio without retaining decoded PCM."""
import math

from PySide6.QtCore import QProcess, QTimer, Signal

from .encoder import ffmpeg


class Waveform(QProcess):
    updated = Signal()
    unavailable = Signal()
    SAMPLE_RATE = 48_000
    MAX_PEAKS = 2_000_000
    GROUP = 8

    def __init__(self, parent, duration):
        super().__init__(parent)
        self.duration = duration
        # Millisecond detail for short clips, 5 ms for longer recordings.
        self.samples = max(48 if duration <= 60 else 240,
                           math.ceil(self.SAMPLE_RATE * duration / self.MAX_PEAKS))
        self.levels = [bytearray()]
        self.partial = b""
        self.refresh = QTimer(self, singleShot=True, interval=100)
        self.refresh.timeout.connect(self.updated)
        self.readyReadStandardOutput.connect(self._read)
        self.finished.connect(self._done)
        self.errorOccurred.connect(self._error)
        self.setStandardErrorFile(QProcess.nullDevice())

    def load(self, path):
        # Pad delayed audio to the video's time origin. Measure all channels
        # together so opposite-phase stereo signals don't cancel in a downmix.
        filters = (f"aresample={self.SAMPLE_RATE}:async=1:first_pts=0,"
                   f"asetnsamples=n={self.samples}:p=0,"
                   "astats=metadata=1:reset=1:measure_perchannel=none:measure_overall=Peak_level,"
                   "ametadata=mode=print:key=lavfi.astats.Overall.Peak_level:file=-")
        try:
            program = ffmpeg()
        except (RuntimeError, OSError):
            self.unavailable.emit()
            return
        self.start(program, ["-nostdin", "-v", "error", "-filter_threads", "1", "-threads", "1",
                             "-i", str(path), "-map", "0:a:0", "-t", str(self.duration),
                             "-af", filters, "-f", "null", "-"])

    @property
    def decoded_seconds(self):
        if self.state() == QProcess.NotRunning:
            return self.duration
        return len(self.levels[0]) * self.samples / self.SAMPLE_RATE

    def _read(self, final=False):
        lines = (self.partial + bytes(self.readAllStandardOutput())).split(b"\n")
        self.partial = lines.pop()
        peaks = self.levels[0]
        for line in lines:
            if not line.startswith(b"lavfi.astats.Overall.Peak_level="):
                continue
            if len(peaks) >= self.MAX_PEAKS:
                break
            db = float(line.split(b"=", 1)[1])
            # A square-root amplitude scale keeps quiet speech visible.
            peaks.append(round(255 * 10 ** (min(0, db) / 40)) if db > -70 else 0)

        # Coarser levels bound the work per screen pixel for long recordings.
        # Flush a partial group at EOF so a final transient isn't lost.
        i = 0
        while len(self.levels[i]) >= self.GROUP:
            if i + 1 == len(self.levels):
                self.levels.append(bytearray())
            current, coarse = self.levels[i:i + 2]
            stop = len(current) if final else len(current) - self.GROUP + 1
            for start in range(len(coarse) * self.GROUP, stop, self.GROUP):
                coarse.append(max(current[start:start + self.GROUP]))
            i += 1
        if not self.refresh.isActive():
            self.refresh.start()

    def _done(self, code, status):
        self._read(final=True)
        self.refresh.stop()
        if code or status == QProcess.CrashExit or not self.levels[0]:
            self.unavailable.emit()
        else:
            self.updated.emit()

    def _error(self, error):
        if error == QProcess.FailedToStart:
            self.unavailable.emit()

    def columns(self, offset, pixels_per_second, width):
        """Yield one peak per visible pixel, anchored to the source timeline."""
        step = self.SAMPLE_RATE / self.samples / pixels_per_second
        peaks = self.levels[0]
        for level in self.levels[1:]:
            if step < self.GROUP:
                break
            step /= self.GROUP
            peaks = level
        for x in range(width):
            start = int((offset + x) * step)
            if start >= len(peaks):
                break
            end = math.ceil((offset + x + 1) * step)
            yield max(peaks[start:end])
