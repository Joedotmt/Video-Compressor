"""Frame-based edit decisions. Only the terminal boundary can be a partial frame."""
from dataclasses import dataclass
import math
import re


def clamp(n, low, high):
    return min(max(n, low), high)


def nearest(n):
    return math.floor(n + 0.5)


def timecode(seconds):
    seconds, ms = divmod(nearest(max(0, seconds) * 1000), 1000)
    minutes, s = divmod(seconds, 60)
    h, m = divmod(minutes, 60)
    return f"{h:02}:{m:02}:{s:02}.{ms:03}"


def parse_time(text):
    if not re.fullmatch(r"[0-9]+(?::[0-9]{1,2}){0,2}(?:\.[0-9]+)?", text.strip()):
        raise ValueError("Use seconds or HH:MM:SS.mmm.")
    first, *parts = map(float, text.split(":"))
    for value in parts:
        if value >= 60:
            raise ValueError("Minutes and seconds must be below 60.")
        first = first * 60 + value
    if not math.isfinite(first):
        raise ValueError("Enter a valid time.")
    return first


@dataclass(frozen=True)
class AudioTrack:
    index: int  # Audio stream ordinal, as used by FFmpeg's 0:a:N selectors.
    kbps: int
    title: str = ""
    language: str = ""
    sample_rate: int = 48_000


@dataclass(frozen=True)
class Source:
    width: int
    height: int
    fps: float
    duration: float
    size_mb: float
    audio_tracks: tuple[AudioTrack, ...]
    codec: str
    video_bps: int = 0

    @property
    def frames(self):
        return math.ceil(self.duration * self.fps - 1e-7)

    def index(self, seconds):
        return self.frames if seconds >= self.duration else clamp(nearest(seconds * self.fps), 0, self.frames)

    def seconds(self, frame):
        return min(max(0, frame) / self.fps, self.duration)


@dataclass
class Segment:
    start: int
    end: int


class Cuts:
    """Replace adjacent like marks, pair Out before In on ties, infer open edges."""

    def __init__(self, frames):
        self.frames = frames
        self.ranges: list[Segment] = []
        self.selected = None
        self.remove = False
        # The inferred edges must stay implicit when adding more marks.
        self.leading_out = self.trailing_in = False

    @property
    def selection(self):
        return self.ranges[self.selected] if self.selected is not None else None

    def marks(self):
        for i, segment in enumerate(self.ranges):
            if i or not self.leading_out:
                yield segment.start, True
            if i != len(self.ranges) - 1 or not self.trailing_in:
                yield segment.end, False

    def mark(self, frame, is_in):
        if not (0 <= frame < self.frames if is_in else 0 < frame <= self.frames):
            raise ValueError("Place In before the end." if is_in else "Place Out after the start.")
        point = frame, is_in
        marks = sorted(set(self.marks()) | {point})
        first = last = marks.index(point)
        while first and marks[first - 1][1] == is_in:
            first -= 1
        while last + 1 < len(marks) and marks[last + 1][1] == is_in:
            last += 1
        marks[first:last + 1] = [point]
        self.leading_out = not marks[0][1]
        self.trailing_in = marks[-1][1]
        self.selected = (first + int(self.leading_out)) // 2
        if self.leading_out:
            marks.insert(0, (0, True))
        if self.trailing_in:
            marks.append((self.frames, False))
        self.ranges = [Segment(a[0], b[0]) for a, b in zip(marks[::2], marks[1::2])]

    def split(self, frame):
        for i, segment in enumerate(self.ranges or [Segment(0, self.frames)]):
            if segment.start < frame < segment.end:
                if not self.ranges:
                    self.trailing_in = True
                self.ranges[i:i + 1] = [Segment(segment.start, frame), Segment(frame, segment.end)]
                self.selected = i + 1
                return
        raise ValueError("Move the playhead inside a segment to split it.")

    def delete(self):
        if self.selected is not None:
            del self.ranges[self.selected]
            self.selected = None
            self.leading_out = self.trailing_in = False

    def bounds(self, i):
        return (self.ranges[i - 1].end if i else 0,
                self.ranges[i + 1].start if i + 1 < len(self.ranges) else self.frames)

    def boundary(self, i, start, frame, *, drag=False):
        low, high = self.bounds(i)
        segment = self.ranges[i]
        if start:
            high = segment.end - 1
        else:
            low = segment.start + 1
        if not drag and not low <= frame <= high:
            raise ValueError("Keep at least one frame and avoid overlapping segments.")
        if start:
            segment.start = clamp(frame, low, high)
            if i == 0:
                self.leading_out = False
        else:
            segment.end = clamp(frame, low, high)
            if i == len(self.ranges) - 1:
                self.trailing_in = False

    def move(self, i, start):
        low, high = self.bounds(i)
        length = self.ranges[i].end - self.ranges[i].start
        start = clamp(start, low, high - length)
        if i == 0:
            self.leading_out = False
        if i == len(self.ranges) - 1:
            self.trailing_in = False
        self.ranges[i] = Segment(start, start + length)

    def kept(self):
        if not self.ranges:
            return [(0, self.frames)]
        result = []
        cursor = 0
        for s in self.ranges:
            if self.remove:
                if cursor < s.start:
                    result.append((cursor, s.start))
            elif result and result[-1][1] == s.start:
                result[-1] = (result[-1][0], s.end)
            else:
                result.append((s.start, s.end))
            cursor = s.end
        if self.remove and cursor < self.frames:
            result.append((cursor, self.frames))
        if not result:
            raise ValueError("These cuts remove the entire video. Keep at least one frame.")
        return result


@dataclass(frozen=True)
class Crop:
    x: int
    y: int
    w: int
    h: int

    def validate(self, source):
        if not (self.x >= 0 and self.y >= 0 and 2 <= self.w <= source.width - self.x
                and 2 <= self.h <= source.height - self.y):
            raise ValueError("The crop must fit the source and be at least 2 × 2 pixels.")

    @classmethod
    def fit(cls, source, ratio=0):
        w, h = source.width, source.height
        if ratio:
            w, h = max(2, min(w, nearest(h * ratio))), max(2, min(h, nearest(w / ratio)))
        return cls((source.width - w) // 2, (source.height - h) // 2, w, h)

    def drag(self, edge, dx, dy, source, ratio=0):
        sw, sh = source.width, source.height
        if edge == "move":
            return Crop(clamp(nearest(self.x + dx), 0, sw - self.w),
                        clamp(nearest(self.y + dy), 0, sh - self.h), self.w, self.h)
        fx, fy = anchor(edge)
        ax, ay = self.x + self.w * fx, self.y + self.h * fy
        mw = ax if fx == 1 else sw - ax if fx == 0 else 2 * min(ax, sw - ax)
        mh = ay if fy == 1 else sh - ay if fy == 0 else 2 * min(ay, sh - ay)
        w = clamp(nearest(self.w + dx * (1 - 2 * fx)), 2, mw)
        h = clamp(nearest(self.h + dy * (1 - 2 * fy)), 2, mh)
        if ratio:
            w = min(w if fx != .5 else h * ratio, mw, mh * ratio)
            w, h = max(2, nearest(w)), max(2, nearest(w / ratio))
        return Crop(clamp(nearest(ax - fx * w), 0, sw - w),
                    clamp(nearest(ay - fy * h), 0, sh - h), w, h)


def anchor(edge):
    """Fractional coordinates of the fixed point opposite a resize handle."""
    return (1 if "w" in edge else 0 if "e" in edge else .5,
            1 if "n" in edge else 0 if "s" in edge else .5)


def even(value):
    return max(2, math.floor((value + 1e-7) / 2) * 2)


class Geometry:
    def __init__(self, source):
        self.source = source
        self.crop = Crop.fit(source)
        self.sx = self.sy = 1.0

    @property
    def size(self):
        return even(self.crop.w * self.sx), even(self.crop.h * self.sy)

    def resize(self, w, h):
        if not (2 <= w <= 16384 and 2 <= h <= 16384):
            raise ValueError("Output dimensions must be between 2 and 16384 pixels.")
        self.sx, self.sy = even(w) / self.crop.w, even(h) / self.crop.h

    def drag_scale(self, size, edge, dx, dy, locked):
        w, h = size
        fx, fy = anchor(edge)
        dw, dh = dx * (1 - 2 * fx), dy * (1 - 2 * fy)
        if locked:
            factor = 1 + max(dw / w, dh / h, key=abs)
            factor = clamp(factor, 2 / min(size), 16384 / max(size))
            self.resize(w * factor, h * factor)
        else:
            self.resize(clamp(w + dw, 2, 16384), clamp(h + dh, 2, 16384))
