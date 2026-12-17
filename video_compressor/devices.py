"""Find usable video encoders with a small, isolated FFmpeg encode per codec."""
from dataclasses import dataclass, replace
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from threading import Event

from PySide6.QtCore import QCoreApplication, QObject, QSettings, QThreadPool, Signal, Slot

from .encoder import ffmpeg

CODECS = {"libx264": "H.264", "libx265": "H.265", "libaom-av1": "AV1"}
PREFIX = {"libx264": "h264", "libx265": "hevc", "libaom-av1": "av1"}


@dataclass(frozen=True)
class Device:
    # Save the hardware identity separately from potentially volatile device indices.
    identity: str
    label: str
    backend: str
    selector: str
    codecs: tuple[str, ...] = ()

    @property
    def input_options(self):
        if self.backend == "vaapi":
            return ["-vaapi_device", self.selector]
        if self.backend == "amf":
            return ["-init_hw_device", f"d3d11va=gpu:{self.selector}", "-filter_hw_device", "gpu"]
        if self.backend == "qsv":
            return ["-init_hw_device", f"qsv=gpu:hw,child_device={self.selector},child_device_type=d3d11va",
                    "-filter_hw_device", "gpu"]
        return []

    @property
    def upload(self):
        if self.backend in ("vaapi", "amf"):
            return ",format=nv12,hwupload"
        if self.backend == "qsv":
            return ",format=nv12,hwupload=extra_hw_frames=64"
        return ",format=nv12"

    def encoder_options(self, codec):
        result = ["-c:v", f"{PREFIX[codec]}_{self.backend}"]
        if self.backend == "nvenc":
            # The child process sees only the selected CUDA UUID.
            result += ["-gpu", "0"]
        if self.backend == "videotoolbox":
            result += ["-allow_sw", "0"]
        return result

    @property
    def environment(self):
        return {"CUDA_VISIBLE_DEVICES": self.selector} if self.backend == "nvenc" else {}


def _run(args, env=None):
    return subprocess.run(args, timeout=6, stdin=subprocess.DEVNULL, capture_output=True,
                          env=env, encoding="utf-8", errors="replace",
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def _read(path):
    try:
        return path.read_text(errors="replace").strip()
    except OSError:
        return ""


def _linux_devices():
    # Match the PCI revision too. Several different AMD models share a device ID.
    amd_names = {}
    for line in _read(Path("/usr/share/libdrm/amdgpu.ids")).splitlines():
        fields = [s.strip() for s in line.split(",", 2)]
        if len(fields) == 3:
            amd_names[fields[0].lower(), fields[1].lower().zfill(2)] = fields[2]
    for node in sorted(Path("/dev/dri").glob("renderD*")):
        device = Path("/sys/class/drm") / node.name / "device"
        slot = device.resolve().name if device.exists() else node.name
        vendor = _read(device / "vendor")
        model = _read(device / "device").removeprefix("0x")
        revision = _read(device / "revision").removeprefix("0x")
        label = amd_names.get((model, revision)) if vendor == "0x1002" else None
        if not label and shutil.which("lspci") and device.exists():
            try:
                line = _run(["lspci", "-s", slot]).stdout
                names = re.findall(r"\[([^]]+)\]", line)
                if names:
                    label = names[-1]
            except (OSError, subprocess.TimeoutExpired):
                pass
        label = label or {"0x1002": "AMD", "0x8086": "Intel"}.get(vendor, "GPU")
        yield Device(f"vaapi:{slot}:{vendor}:{model}", f"{label} · VA-API · {node.name}", "vaapi", str(node))


def candidates():
    if sys.platform == "darwin":
        yield Device("videotoolbox", "Apple VideoToolbox", "videotoolbox", "")
        return
    if sys.platform.startswith("linux"):
        yield from _linux_devices()
    elif sys.platform == "win32":
        # D3D11 indices are adapter indices, not vendor-specific card numbers.
        for i in range(8):
            for backend, name in (("amf", "AMD AMF"), ("qsv", "Intel Quick Sync")):
                yield Device(f"{backend}:{i}", f"{name} · Adapter {i}", backend, str(i))
    if shutil.which("nvidia-smi"):
        info = _run(["nvidia-smi", "--query-gpu=uuid,name", "--format=csv,noheader"])
        for line in info.stdout.splitlines():
            uuid, _, name = line.partition(",")
            if uuid.startswith("GPU-") and name:
                yield Device(uuid, f"{name.strip()} · NVENC · {uuid[4:12]}", "nvenc", uuid)


def probe_device(program, device, stopped=None):
    supported = []
    for codec in CODECS:
        if stopped and stopped.is_set():
            break
        args = [program, "-v", "error", "-nostdin", *device.input_options,
                "-f", "lavfi", "-i", "color=size=640x360:rate=30", "-frames:v", "2",
                "-vf", "setsar=1" + device.upload, *device.encoder_options(codec),
                "-b:v", "1000000", "-f", "null", "-"]
        try:
            if _run(args, {**os.environ, **device.environment}).returncode == 0:
                supported.append(codec)
        except subprocess.TimeoutExpired:
            break
    return replace(device, codecs=tuple(supported))


class RenderDevices(QObject):
    changed = Signal()
    finished = Signal(list, str)

    def __init__(self, config_dir):
        super().__init__()
        self.config = QSettings(str(config_dir / "settings.ini"), QSettings.IniFormat)
        self.selected = self.config.value("render/device", "", str)
        self.available = {}
        self.scanning = False
        self.scanned = False
        self.error = ""
        self.finished.connect(self._receive)
        self.stopped = Event()
        QCoreApplication.instance().aboutToQuit.connect(self.stopped.set)

    @property
    def current(self):
        return self.available.get(self.selected)

    def choose(self, identity):
        if identity != self.selected:
            self.config.setValue("render/device", identity)
            self.config.sync()
            if self.config.status() != QSettings.NoError:
                raise OSError("Could not save the render device in settings.ini.")
            self.selected = identity
            self.changed.emit()

    def refresh(self):
        if not self.scanning:
            self.scanning = True
            self.changed.emit()
            QThreadPool.globalInstance().start(self._scan)

    @Slot(list, str)
    def _receive(self, devices, message):
        self.scanning = False
        self.scanned = True
        self.available = {device.identity: device for device in devices}
        self.error = message
        self.changed.emit()

    def _scan(self):
        devices = []
        message = ""
        try:
            program = ffmpeg()
            for candidate in candidates():
                if self.stopped.is_set():
                    return
                device = probe_device(program, candidate, self.stopped)
                if device.codecs:
                    devices.append(device)
        except (RuntimeError, OSError, subprocess.TimeoutExpired) as exc:
            message = str(exc)
        if not self.stopped.is_set():
            self.finished.emit(devices, message)
