"""FFprobe metadata, output budgeting and native FFmpeg arguments."""
import ast
from dataclasses import dataclass
from fractions import Fraction
import math
import operator
import os
import re

from .model import Source, nearest

BITS_PER_MB = 8 * 1024 * 1024
VIDEO_SHARE = .97  # Leave room for MP4 overhead after budgeting for audio.
MIN_AUTO_VIDEO_BPS = 8_000

PRESETS = {"Very fast": "ultrafast", "Fast": "fast", "Balanced": "medium", "Slow": "slow"}
AV1_PRESETS = {name: str(i) for i, name in enumerate(
    ("Highest quality", "Very high quality", "High quality", "Quality", "Balanced", "Fast", "Fastest"))}
TUNES = {"libx264": ["film", "animation", "grain", "stillimage"],
         "libx265": ["animation", "grain"], "libaom-av1": []}
OPERATORS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
             ast.Div: operator.truediv, ast.USub: operator.neg, ast.UAdd: operator.pos}


def expression(text):
    """Only decimal numbers, parentheses and basic arithmetic are supported."""
    def calculate(node):
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return float(node.value)
        if isinstance(node, ast.UnaryOp):
            return OPERATORS[type(node.op)](calculate(node.operand))
        if isinstance(node, ast.BinOp):
            return OPERATORS[type(node.op)](calculate(node.left), calculate(node.right))
        raise ValueError

    try:
        if not re.fullmatch(r"[0-9.()+*/\s-]{1,256}", text):
            raise ValueError
        value = calculate(ast.parse(text.strip(), mode="eval").body)
        if math.isfinite(value):
            return value
    except (SyntaxError, ArithmeticError, ValueError, KeyError):
        pass
    raise ValueError("Enter a number or an arithmetic expression.")


def number(text, name, low, high):
    try:
        value = expression(text)
    except ValueError as exc:
        raise ValueError(f"{name} needs a number or expression.") from exc
    if not low <= value <= high:
        raise ValueError(f"{name} must be between {low} and {high}.")
    return value


def metadata(data, size):
    streams = data.get("streams", [])
    video = next((s for s in streams if s["codec_type"] == "video"
                  and not s.get("disposition", {}).get("attached_pic")), {})
    audio = next((s for s in streams if s["codec_type"] == "audio"), None)
    duration = float(data.get("format", {}).get("duration") or video.get("duration") or 0)
    w, h = video.get("width", 0), video.get("height", 0)
    if not math.isfinite(duration) or duration <= 0 or min(w, h) < 2:
        raise ValueError("The file has no readable video or duration.")
    rotation = next((d["rotation"] for d in video.get("side_data_list", []) if "rotation" in d),
                    video.get("tags", {}).get("rotate", 0))
    if round(float(rotation) / 90) % 2:
        w, h = h, w
    fps = 30
    for key in ("avg_frame_rate", "r_frame_rate"):
        try:
            rate = float(Fraction(video.get(key, "0")))
            if 0 < rate <= 1000:
                fps = rate
                break
        except (ValueError, ArithmeticError):
            continue
    kbps = (nearest(int(audio.get("bit_rate") or 0) / 1000) or 128) if audio else 0
    return Source(w, h, fps, duration, size / 1048576, kbps, video.get("codec_name", ""))


@dataclass(frozen=True)
class Job:
    size: tuple[int, int]
    fps: float
    speed: float
    codec: str
    preset: str
    tune: str
    audio_bps: int
    video_bps: int
    duration: float
    ranges: list[tuple[float, float]]
    filters: str
    target_mb: float


def video_budget(source, size, fps, duration, audio_bps, target):
    """Auto keeps the source's approximate bits per pixel per frame."""
    if target is None:
        # Scale the video portion only. Trimming and playback speed change
        # the file size through duration, without inflating the video rate.
        source_bps = source.size_mb * BITS_PER_MB / source.duration - source.audio_kbps * 1000
        w, h = size
        ratio = (w * h * fps) / (source.width * source.height * source.fps)
        # A purely proportional rate can drop below one bit/s for tiny crops.
        video_bps = max(MIN_AUTO_VIDEO_BPS, math.floor(source_bps * ratio * VIDEO_SHARE))
        target_mb = (video_bps / VIDEO_SHARE + audio_bps) * duration / BITS_PER_MB
    else:
        target_mb = number(target, "Target size", .000001, 1000000)
        video_bps = math.floor((target_mb * BITS_PER_MB / duration - audio_bps) * VIDEO_SHARE)
        if video_bps < 1:
            raise ValueError("Target too small. Increase the size or reduce the audio bitrate.")
    return video_bps, target_mb


def plan(geometry, cuts, *, target, fps, speed, audio_kbps, codec, preset, tune):
    source, crop = geometry.source, geometry.crop
    crop.validate(source)
    w, h = geometry.size
    if max(w, h) > 16384:
        raise ValueError("Reduce the output dimensions to 16384 pixels or less.")
    speed = number(speed, "Playback speed", .01, 10000)
    fps = number(fps, "Frame rate", .01, 1000)
    if abs(fps - round(fps)) < .0001:
        fps = round(fps)
    audio = 0
    if source.audio_kbps and audio_kbps is not None:
        audio = nearest(number(audio_kbps, "Audio bitrate", 1, 10000) * 1000)
    ranges = [(source.seconds(a), source.seconds(b)) for a, b in cuts.kept()]
    duration = sum(b - a for a, b in ranges) / speed
    bitrate, target_mb = video_budget(source, (w, h), fps, duration, audio, target)
    filters = []
    if (crop.w, crop.h) != (source.width, source.height):
        filters.append(f"crop={crop.w}:{crop.h}:{crop.x}:{crop.y}:exact=1")
    if (w, h) != (crop.w, crop.h):
        filters.append(f"scale={w}:{h}")
    filters.append("setsar=1")
    if speed != 1:
        filters.extend(["settb=AVTB", f"setpts=(PTS-STARTPTS)/{speed}"])
    filters.append(f"fps={Fraction(fps).limit_denominator(1001)}")
    return Job((w, h), fps, speed, codec, preset, tune, audio, bitrate, duration,
               ranges, ",".join(filters), target_mb)


def tempo(speed):
    factors = []
    while speed < .5:
        factors.append(.5)
        speed /= .5
    while speed > 100:
        factors.append(100)
        speed /= 100
    if speed != 1:
        factors.append(speed)
    return ",".join(f"atempo={f:.12g}" for f in factors)


def command(job, path, device=None):
    """Seek straight to a single selection. Join multiple kept ranges in source order."""
    if device and job.codec not in device.codecs:
        raise ValueError("This GPU cannot encode the current codec. Change codec or choose CPU in Settings.")
    filters = job.filters + (device.upload if device else "")
    audio = bool(job.audio_bps)
    af = tempo(job.speed)
    if len(job.ranges) == 1:
        start, end = job.ranges[0]
        args = ["-ss", str(start)] if start else []
        args += ["-t", str(end - start), "-i", str(path), "-map", "0:V:0", "-vf", filters]
        if audio:
            args += ["-map", "0:a:0"]
            if af:
                args += ["-af", af]
    else:
        n = len(job.ranges)
        graph = ["[0:V:0]split=" + str(n) + "".join(f"[v{i}]" for i in range(n))]
        if audio:
            graph.append("[0:a:0]asplit=" + str(n) + "".join(f"[a{i}]" for i in range(n)))
        join = ""
        for i, (start, end) in enumerate(job.ranges):
            trim = f"trim=start={start}:end={end}"
            graph.append(f"[v{i}]{trim},setpts=PTS-STARTPTS[vt{i}]")
            join += f"[vt{i}]"
            if audio:
                graph.append(f"[a{i}]a{trim},asetpts=PTS-STARTPTS[at{i}]")
                join += f"[at{i}]"
        graph.append(f"{join}concat=n={n}:v=1:a={int(audio)}[video]" + ("[audio]" if audio else ""))
        graph.append(f"[video]{filters}[outv]")
        if audio:
            graph.append(f"[audio]{af or 'anull'}[outa]")
        args = ["-i", str(path), "-filter_complex", ";".join(graph), "-map", "[outv]"]
        if audio:
            args += ["-map", "[outa]"]
    if device:
        args = device.input_options + args + device.encoder_options(job.codec)
    else:
        args += ["-c:v", job.codec, "-pix_fmt", "yuv420p"]
        if job.codec == "libaom-av1":
            args += ["-cpu-used", job.preset, "-row-mt", "1"]
        else:
            args += ["-preset", job.preset]
            if job.tune:
                args += ["-tune", job.tune]
    args += ["-b:v", str(job.video_bps)]
    if job.codec == "libx265":
        args += ["-tag:v", "hvc1"]
    args += ["-c:a", "aac", "-b:a", str(job.audio_bps)] if audio else ["-an"]
    return args + ["-map_chapters", "-1", "-movflags", "+faststart"]


def preview_command(path):
    return ["-i", str(path), "-map", "0:V:0", "-map", "0:a:0?", "-vf",
            "scale='trunc(min(iw,960)/2)*2':-2", "-pix_fmt", "yuv420p",
            "-c:v", "libx264", "-preset", "ultrafast", "-crf", "25", "-g", "15",
            "-c:a", "aac", "-b:a", "96k"]


def ffmpeg():
    # Distribution FFmpeg builds sometimes omit x264/H.265. Prefer the wheel's binary.
    if os.environ.get("FFMPEG"):
        return os.environ["FFMPEG"]
    from imageio_ffmpeg import get_ffmpeg_exe
    return get_ffmpeg_exe()
