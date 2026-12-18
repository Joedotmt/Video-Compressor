"""FFprobe metadata, output budgeting and native FFmpeg arguments."""
import ast
from dataclasses import dataclass
from fractions import Fraction
import math
import operator
import os
import re

from .model import AudioTrack, Source, nearest

BYTES_PER_MB = 1_000_000
BITS_PER_MB = 8 * BYTES_PER_MB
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


def positive_int(value):
    return int(value) if str(value).isdecimal() else 0


def stream_bps(stream):
    # Matroska files may report a rate only in the track statistics.
    tags = stream.get("tags", {})
    return positive_int(stream.get("bit_rate")) or positive_int(tags.get("BPS")) or positive_int(tags.get("BPS-eng"))


def metadata(data, size):
    streams = data.get("streams", [])
    video = next((s for s in streams if s["codec_type"] == "video"
                  and not s.get("disposition", {}).get("attached_pic")), {})
    tracks = []
    for stream in streams:
        if stream["codec_type"] != "audio":
            continue
        tags = stream.get("tags", {})
        title = tags.get("title") or tags.get("handler_name", "")
        language = tags.get("language", "")
        kbps = nearest(stream_bps(stream) / 1000)
        sample_rate = positive_int(stream.get("sample_rate")) or 48_000
        tracks.append(AudioTrack(len(tracks), kbps or 128, "" if title == "SoundHandler" else title,
                                 "" if language == "und" else language, sample_rate))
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
    return Source(w, h, fps, duration, size / BYTES_PER_MB, tuple(tracks),
                  video.get("codec_name", ""), stream_bps(video))


@dataclass(frozen=True)
class Job:
    size: tuple[int, int]
    fps: float
    speed: float
    codec: str
    preset: str
    tune: str
    audio_tracks: tuple[AudioTrack, ...]
    track_bps: int
    video_bps: int
    duration: float
    ranges: list[tuple[float, float]]
    filters: str
    target_mb: float

    @property
    def audio_bps(self):
        return len(self.audio_tracks) * self.track_bps


def mp4_overhead(duration, fps, tracks):
    """Approximate MP4 headers and sample tables in bytes, excluding media data."""
    frames = max(1, nearest(duration * fps))
    # Measured with FFmpeg's non-fragmented MP4 muxer. Each frame has a
    # size entry and may have a composition offset for reordered video.
    overhead = 850 + 10 * frames
    audio_packets = 0
    for track in tracks:
        packets = math.ceil(duration * track.sample_rate / 1024) + 1  # AAC priming
        audio_packets += packets
        overhead += 650 + 8 * packets
    # Interleaved video chunks have offsets. A single AAC stream also
    # needs a chunk map for varying numbers of packets per video frame.
    overhead += min(frames, audio_packets) * (12 if len(tracks) == 1 else 4)
    return overhead


def video_budget(source, size, fps, duration, tracks, track_bps, target):
    """Auto keeps the source's approximate bits per pixel per frame."""
    other_bits = len(tracks) * track_bps * duration + 8 * mp4_overhead(duration, fps, tracks)
    # Only complete frames are written by the fps filter. Audio retains the
    # selected duration even if the last video frame rounds up or down.
    video_seconds = max(1, nearest(duration * fps)) / fps
    if target is None:
        source_bps = source.video_bps
        if not source_bps:
            # Fall back to the file size only when the stream rate is missing.
            source_audio = sum(track.kbps for track in source.audio_tracks) * 1000
            overhead = mp4_overhead(source.duration, source.fps, source.audio_tracks)
            source_bps = (source.size_mb * BITS_PER_MB - 8 * overhead) / source.duration - source_audio
        w, h = size
        ratio = (w * h * fps) / (source.width * source.height * source.fps)
        video_bps = max(MIN_AUTO_VIDEO_BPS, math.floor(source_bps * ratio))
        target_mb = (video_bps * video_seconds + other_bits) / BITS_PER_MB
    else:
        target_mb = number(target, "Target size", .000001, 1000000)
        video_bps = math.floor((target_mb * BITS_PER_MB - other_bits) / video_seconds)
        if video_bps < 1:
            raise ValueError("Target too small. Increase the size or reduce the audio bitrate.")
    return video_bps, target_mb


def plan(geometry, cuts, *, target, fps, speed, audio_kbps, codec, preset, tune, audio_indices=(0,)):
    source, crop = geometry.source, geometry.crop
    crop.validate(source)
    w, h = geometry.size
    if max(w, h) > 16384:
        raise ValueError("Reduce the output dimensions to 16384 pixels or less.")
    speed = number(speed, "Playback speed", .01, 10000)
    fps = number(fps, "Frame rate", .01, 1000)
    if abs(fps - round(fps)) < .0001:
        fps = round(fps)
    tracks = tuple(track for track in source.audio_tracks if track.index in audio_indices
                   and audio_kbps is not None)
    track_bps = nearest(number(audio_kbps, "Audio bitrate", 1, 10000) * 1000) if tracks else 0
    ranges = [(source.seconds(a), source.seconds(b)) for a, b in cuts.kept()]
    duration = sum(b - a for a, b in ranges) / speed
    bitrate, target_mb = video_budget(source, (w, h), fps, duration, tracks, track_bps, target)
    filters = []
    if (crop.w, crop.h) != (source.width, source.height):
        filters.append(f"crop={crop.w}:{crop.h}:{crop.x}:{crop.y}:exact=1")
    if (w, h) != (crop.w, crop.h):
        filters.append(f"scale={w}:{h}")
    filters.append("setsar=1")
    if speed != 1:
        filters.extend(["settb=AVTB", f"setpts=(PTS-STARTPTS)/{speed}"])
    filters.append(f"fps={Fraction(fps).limit_denominator(1001)}")
    return Job((w, h), fps, speed, codec, preset, tune, tracks, track_bps, bitrate, duration,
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


def align_audio(duration):
    # Fill late starts and early ends with silence before trimming or changing
    # speed. Even a selection outside a track's recorded span needs a stream.
    return f"aresample=async=1:first_pts=0,apad=whole_dur={duration}"


def command(job, path, device=None):
    """Seek straight to a single selection. Join multiple kept ranges in source order."""
    if device and job.codec not in device.codecs:
        raise ValueError("This GPU cannot encode the current codec. Change codec or choose CPU in Settings.")
    filters = job.filters + (device.upload if device else "")
    tracks = job.audio_tracks
    af = tempo(job.speed)
    if len(job.ranges) == 1:
        start, end = job.ranges[0]
        args = ["-ss", str(start)] if start else []
        args += ["-t", str(end - start), "-i", str(path), "-map", "0:V:0", "-vf", filters]
        for track in tracks:
            args += ["-map", f"0:a:{track.index}"]
        if tracks:
            audio = f"{align_audio(end - start)},atrim=duration={end - start}"
            args += ["-af", f"{audio},{af}" if af else audio]
    else:
        n = len(job.ranges)
        graph = ["[0:V:0]split=" + str(n) + "".join(f"[v{i}]" for i in range(n))]
        for track in tracks:
            graph.append(f"[0:a:{track.index}]{align_audio(job.ranges[-1][1])},asplit={n}" +
                         "".join(f"[a{track.index}_{i}]" for i in range(n)))
        join = ""
        for i, (start, end) in enumerate(job.ranges):
            trim = f"trim=start={start}:end={end}"
            graph.append(f"[v{i}]{trim},setpts=PTS-STARTPTS[vt{i}]")
            join += f"[vt{i}]"
            for track in tracks:
                label = f"{track.index}_{i}"
                graph.append(f"[a{label}]a{trim},asetpts=PTS-STARTPTS[at{label}]")
                join += f"[at{label}]"
        graph.append(f"{join}concat=n={n}:v=1:a={len(tracks)}[video]" +
                     "".join(f"[audio{t.index}]" for t in tracks))
        graph.append(f"[video]{filters}[outv]")
        for track in tracks:
            graph.append(f"[audio{track.index}]{af or 'anull'}[outa{track.index}]")
        args = ["-i", str(path), "-filter_complex", ";".join(graph), "-map", "[outv]"]
        for track in tracks:
            args += ["-map", f"[outa{track.index}]"]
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
    # On very short clips the initial keyframe can dominate the average.
    # Use a one-second x264 buffer and a shorter VA-API buffer with peak
    # headroom for variable bitrate. Leave very low bitrates unconstrained.
    if job.codec == "libx264" and job.duration <= 2 and job.video_bps >= 100_000:
        if not device:
            args += ["-maxrate:v", str(job.video_bps), "-bufsize:v", str(job.video_bps)]
        elif device.backend == "vaapi":
            args += ["-maxrate:v", str(round(job.video_bps * 1.05)), "-bufsize:v", str(job.video_bps // 4)]
    if job.codec == "libx265":
        args += ["-tag:v", "hvc1"]
    args += ["-c:a", "aac", "-b:a", str(job.track_bps)] if tracks else ["-an"]
    for i, track in enumerate(tracks):
        args += [f"-disposition:a:{i}", "default" if i == 0 else "0"]
        if track.title:
            args += [f"-metadata:s:a:{i}", f"handler_name={track.title}"]
        if track.language:
            args += [f"-metadata:s:a:{i}", f"language={track.language}"]
    return args + ["-map_chapters", "-1", "-movflags", "+faststart"]


def preview_command(path):
    return ["-i", str(path), "-map", "0:V:0", "-map", "0:a?", "-vf",
            "scale='trunc(min(iw,960)/2)*2':-2", "-pix_fmt", "yuv420p",
            "-c:v", "libx264", "-preset", "ultrafast", "-crf", "25", "-g", "15",
            "-c:a", "aac", "-b:a", "96k"]


def ffmpeg():
    # Distribution FFmpeg builds sometimes omit x264/H.265. Prefer the wheel's binary.
    if os.environ.get("FFMPEG"):
        return os.environ["FFMPEG"]
    from imageio_ffmpeg import get_ffmpeg_exe
    return get_ffmpeg_exe()
