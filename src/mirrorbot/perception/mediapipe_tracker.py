"""Optional synchronous MediaPipe Tasks VIDEO adapter for BGR camera frames.

Image landmarks use normalized image coordinates; landmark Z is model-relative
depth, never a robot coordinate. Handedness scores are classification scores,
not per-frame tracking confidence. No camera is opened by this adapter.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
from pathlib import Path

from .ports import HandObservation, Landmark


@dataclass(frozen=True)
class Handedness:
    label: str
    score: float


class MediaPipeHandTracker:
    def __init__(self, model_path: Path, min_detection_confidence: float = 0.5,
                 min_tracking_confidence: float = 0.5):
        self.model_path = Path(model_path)
        if not self.model_path.is_file():
            raise RuntimeError(f"Hand landmark model file not found: {self.model_path}")
        if self.model_path.stat().st_size == 0:
            raise RuntimeError(f"Hand landmark model file is empty: {self.model_path}")
        for name, value in (("min_detection_confidence", min_detection_confidence),
                            ("min_tracking_confidence", min_tracking_confidence)):
            if not math.isfinite(value) or not 0 <= value <= 1:
                raise ValueError(f"{name} must be finite and between 0 and 1")
        try:
            import cv2
            import mediapipe as mp
        except ImportError as exc:
            raise RuntimeError('Hand tracking requires the optional vision dependencies: '
                               'python -m pip install -e ".[vision]"') from exc
        self._cv2 = cv2
        self._mp = mp
        self._landmarker = None
        self._last_timestamp: int | None = None
        self.latest_handedness: list[Handedness | None] = []
        try:
            options = mp.tasks.vision.HandLandmarkerOptions(
                base_options=mp.tasks.BaseOptions(
                    model_asset_path=str(self.model_path),
                    delegate=mp.tasks.BaseOptions.Delegate.CPU,
                ),
                running_mode=mp.tasks.vision.RunningMode.VIDEO,
                num_hands=1,
                min_hand_detection_confidence=min_detection_confidence,
                min_hand_presence_confidence=min_detection_confidence,
                min_tracking_confidence=min_tracking_confidence,
            )
            self._landmarker = mp.tasks.vision.HandLandmarker.create_from_options(options)
        except AttributeError as exc:
            raise RuntimeError("Installed MediaPipe lacks the required Tasks HandLandmarker VIDEO API") from exc
        except (OSError, ValueError, RuntimeError) as exc:
            raise RuntimeError(f"Cannot load MediaPipe hand model {self.model_path}: {exc}") from exc

    def detect(self, frame: object, timestamp_ms: int) -> list[HandObservation]:
        if self._landmarker is None:
            raise RuntimeError("Hand tracker is closed")
        if type(timestamp_ms) is not int or timestamp_ms < 0:
            raise ValueError("timestamp_ms must be a nonnegative integer")
        if self._last_timestamp is not None and timestamp_ms <= self._last_timestamp:
            raise ValueError("Hand tracker timestamps must increase strictly")
        shape = getattr(frame, "shape", ())
        if (len(shape) != 3 or shape[2] != 3 or shape[0] <= 0 or shape[1] <= 0
                or str(getattr(frame, "dtype", "")) != "uint8"):
            raise ValueError("Expected a nonempty uint8 BGR frame with shape (height, width, 3)")
        rgb = self._cv2.cvtColor(frame, self._cv2.COLOR_BGR2RGB)
        image = self._mp.Image(image_format=self._mp.ImageFormat.SRGB, data=rgb)
        self.latest_handedness = []
        # A failed native call may already have consumed its timestamp.
        self._last_timestamp = timestamp_ms
        try:
            result = self._landmarker.detect_for_video(image, timestamp_ms)
        except (ValueError, RuntimeError) as exc:
            raise RuntimeError(f"MediaPipe VIDEO inference failed at {timestamp_ms} ms: {exc}") from exc
        observations = []
        metadata: list[Handedness | None] = []
        for index, points in enumerate(result.hand_landmarks):
            if len(points) != 21:
                raise RuntimeError(f"MediaPipe returned {len(points)} landmarks; expected 21")
            try:
                observations.append(HandObservation(
                    tuple(Landmark(float(p.x), float(p.y), float(p.z)) for p in points),
                    timestamp_ms,
                ))
            except ValueError as exc:
                raise RuntimeError("MediaPipe returned invalid hand landmark coordinates") from exc
            handedness = result.handedness[index] if index < len(result.handedness) else []
            if handedness:
                category = handedness[0]
                score = float(category.score)
                if not math.isfinite(score) or not 0 <= score <= 1:
                    raise RuntimeError("MediaPipe returned an invalid handedness score")
                metadata.append(Handedness(category.category_name or "Unknown", score))
            else:
                metadata.append(None)
        self.latest_handedness = metadata
        return observations

    def close(self) -> None:
        landmarker = self._landmarker
        if landmarker is not None:
            landmarker.close()
        self._landmarker = None
        self.latest_handedness = []

    def __enter__(self) -> MediaPipeHandTracker:
        if self._landmarker is None:
            raise RuntimeError("Hand tracker is closed")
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()
