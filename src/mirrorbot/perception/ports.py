"""Interface used by future MediaPipe / RDK hand landmark adapters."""

from dataclasses import dataclass
import math
from typing import Protocol, Sequence


@dataclass(frozen=True)
class Landmark:
    x: float  # normalized image horizontal coordinate
    y: float  # normalized image vertical coordinate
    z: float  # model-relative depth; not a real-world meter coordinate

    def __post_init__(self) -> None:
        if not all(math.isfinite(v) for v in (self.x, self.y, self.z)):
            raise ValueError("Landmark coordinates must be finite")


@dataclass(frozen=True)
class HandObservation:
    landmarks: tuple[Landmark, ...]
    timestamp_ms: int

    def __post_init__(self) -> None:
        if len(self.landmarks) != 21:
            raise ValueError("Expected 21 hand landmarks")
        if type(self.timestamp_ms) is not int or self.timestamp_ms < 0:
            raise ValueError("timestamp_ms must be a nonnegative integer")


class HandTracker(Protocol):
    def detect(self, frame: object, timestamp_ms: int) -> Sequence[HandObservation]:
        """Return hand landmarks; concrete camera/model adapter is not implemented."""
        ...
