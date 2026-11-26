"""Small hysteretic pinch recognizer independent of camera inference."""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Literal

from mirrorbot.perception.ports import HandObservation

PinchEvent = Literal["pinch_start", "pinch_end", "none"]


@dataclass
class PinchInterpreter:
    enter_distance: float = 0.045
    exit_distance: float = 0.075
    stable_frames: int = 3

    def __post_init__(self) -> None:
        if (not math.isfinite(self.enter_distance) or not math.isfinite(self.exit_distance)
                or not 0 < self.enter_distance < self.exit_distance):
            raise ValueError("Require 0 < enter_distance < exit_distance")
        if type(self.stable_frames) is not int or self.stable_frames < 1:
            raise ValueError("stable_frames must be a positive integer")
        self.is_pinching = False
        self.armed = True
        self._rearm_count = 0
        self._candidate: bool | None = None
        self._count = 0
        self._last_timestamp: int | None = None

    def update(self, observation: HandObservation | None) -> PinchEvent:
        if observation is None:
            # No hand is not a release. On re-entry require a stable open hand
            # before another pinch may start, including an initially lost hand.
            self._candidate = None
            self._count = 0
            self.is_pinching = False
            self.armed = False
            self._rearm_count = 0
            self._last_timestamp = None
            return "none"
        if self._last_timestamp is not None and observation.timestamp_ms <= self._last_timestamp:
            raise ValueError("Hand timestamps must increase strictly")
        self._last_timestamp = observation.timestamp_ms
        thumb = observation.landmarks[4]
        index = observation.landmarks[8]
        distance = math.hypot(thumb.x - index.x, thumb.y - index.y)
        if not self.armed:
            self._rearm_count = self._rearm_count + 1 if distance >= self.exit_distance else 0
            if self._rearm_count >= self.stable_frames:
                self.armed = True
                self._rearm_count = 0
            return "none"
        wants_pinch = distance <= self.enter_distance if not self.is_pinching else distance < self.exit_distance
        if wants_pinch == self.is_pinching:
            self._candidate = None
            self._count = 0
            return "none"
        if self._candidate != wants_pinch:
            self._candidate = wants_pinch
            self._count = 0
        self._count += 1
        if self._count < self.stable_frames:
            return "none"
        self.is_pinching = wants_pinch
        self._candidate = None
        self._count = 0
        return "pinch_start" if wants_pinch else "pinch_end"
