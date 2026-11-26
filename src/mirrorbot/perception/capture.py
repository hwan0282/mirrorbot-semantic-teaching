"""Explicitly opened OpenCV webcam/video capture with owned resources.

Constructing CaptureSource never opens a camera. Camera frames use elapsed
monotonic time; video frames use decoded-frame index / FPS. Both are strictly
increasing integer milliseconds, including cameras delivering frames in <1 ms.
"""

from __future__ import annotations

from collections.abc import Callable
import math
from pathlib import Path
import sys
import time


class CaptureSource:
    def __init__(self, source: int | Path = 0, mirror: bool = True, *,
                 capture_factory: Callable | None = None,
                 clock: Callable[[], float] | None = None):
        if type(source) is int:
            if source < 0:
                raise ValueError("Camera index must be nonnegative")
            self.source: int | Path = source
        elif isinstance(source, (str, Path)):
            self.source = Path(source)
        else:
            raise ValueError("Capture source must be a camera index or video path")
        self.mirror = mirror
        self._factory = capture_factory
        self._clock = clock or time.monotonic
        self._capture = None
        self._cv2 = None
        self._epoch = 0.0
        self._timestamp_origin = 0
        self._last_timestamp = -1
        self._frame_index = 0
        self._fps = 0.0
        self._frame_count: int | None = None
        self._eof = False
        self.backend: str | None = None
        self.read_failures = 0

    @property
    def is_camera(self) -> bool:
        return type(self.source) is int

    @property
    def is_open(self) -> bool:
        return self._capture is not None and self._capture.isOpened()

    def open(self) -> CaptureSource:
        if self.is_open:
            return self
        self.close()
        if not self.is_camera and not self.source.is_file():
            raise RuntimeError(f"Video file not found: {self.source}")
        try:
            import cv2
        except ImportError as exc:
            raise RuntimeError("Capture requires OpenCV; install the optional vision dependencies") from exc
        self._cv2 = cv2
        factory = self._factory or cv2.VideoCapture
        backends = [("ANY", cv2.CAP_ANY)]
        if self.is_camera and sys.platform == "win32":
            backends = [("DSHOW", cv2.CAP_DSHOW), ("MSMF", cv2.CAP_MSMF), *backends]
        failures = []
        for name, backend in backends:
            try:
                candidate = factory(self.source if self.is_camera else str(self.source), backend)
            except (OSError, RuntimeError, cv2.error) as exc:
                failures.append(f"{name}: {exc}")
                continue
            if candidate.isOpened():
                self._capture = candidate
                self.backend = name
                break
            candidate.release()
            failures.append(f"{name}: not opened")
        if self._capture is None:
            kind = "camera" if self.is_camera else "video"
            raise RuntimeError(f"Cannot open {kind} {self.source}; " + "; ".join(failures))
        self._frame_index = 0
        self._timestamp_origin = self._last_timestamp + 1
        self._eof = False
        self.read_failures = 0
        if self.is_camera:
            self._epoch = self._clock()
        else:
            self._fps = float(self._capture.get(cv2.CAP_PROP_FPS))
            if not math.isfinite(self._fps) or self._fps <= 0:
                self.close()
                raise RuntimeError("Video frame rate is unavailable; cannot create reliable timestamps")
            count = float(self._capture.get(cv2.CAP_PROP_FRAME_COUNT))
            self._frame_count = int(count) if math.isfinite(count) and count > 0 else None
        return self

    def read(self) -> tuple[object, int] | None:
        if self._eof:
            return None
        if not self.is_open:
            raise RuntimeError("Capture source is not open; call open() explicitly")
        for _ in range(3 if self.is_camera else 1):
            try:
                ok, frame = self._capture.read()
            except (OSError, RuntimeError, self._cv2.error) as exc:
                self.close()
                raise RuntimeError(f"Capture failed while reading {self.source}: {exc}") from exc
            if ok and frame is not None:
                break
            self.read_failures += 1
        else:
            if self.is_camera:
                self.close()
                raise RuntimeError("Camera stopped returning frames after 3 read attempts")
            premature = self._frame_count is not None and self._frame_index < self._frame_count
            self._eof = True
            self.close()
            if premature:
                raise RuntimeError("Video decoding failed before the reported end of the file")
            return None
        if self.is_camera:
            timestamp = self._timestamp_origin + int((self._clock() - self._epoch) * 1000)
        else:
            timestamp = self._timestamp_origin + round(self._frame_index * 1000 / self._fps)
        timestamp = max(0, self._last_timestamp + 1, timestamp)
        self._last_timestamp = timestamp
        self._frame_index += 1
        if self.mirror:
            frame = self._cv2.flip(frame, 1)
        return frame, timestamp

    def close(self) -> None:
        capture = self._capture
        if capture is not None:
            capture.release()
        # A native release failure must leave the owned handle reachable for
        # an explicit retry, rather than making the adapter look closed.
        self._capture = None

    def __enter__(self) -> CaptureSource:
        return self.open()

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()
