"""Map normalized camera coordinates into a bounded XY region (meters)."""

from dataclasses import dataclass
import math


@dataclass(frozen=True)
class WorkspaceMapper:
    x_min: float = 0.35
    x_max: float = 0.75
    y_min: float = -0.30
    y_max: float = 0.30
    mirror_x: bool = False

    def __post_init__(self) -> None:
        bounds = (self.x_min, self.x_max, self.y_min, self.y_max)
        if not all(math.isfinite(v) for v in bounds) or not self.x_min < self.x_max or not self.y_min < self.y_max:
            raise ValueError("Invalid workspace bounds")

    def map_xy(self, image_x: float, image_y: float) -> tuple[float, float]:
        if not (math.isfinite(image_x) and math.isfinite(image_y)):
            raise ValueError("Coordinates must be finite")
        if not 0 <= image_x <= 1 or not 0 <= image_y <= 1:
            raise ValueError("Expected normalized camera coordinates in [0, 1]")
        x = 1 - image_x if self.mirror_x else image_x
        return (self.x_min + x * (self.x_max - self.x_min),
                self.y_min + image_y * (self.y_max - self.y_min))
