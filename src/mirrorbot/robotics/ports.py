"""Robot API implemented by the simulator; physical adapters remain future work."""

from typing import Protocol
from mirrorbot.domain.models import Vec3


class RobotController(Protocol):
    def move_tcp(self, pose_m: Vec3, *, timeout_s: float = 8.0) -> bool:
        """Move tool center point safely; return whether target was reached."""
        ...

    def grasp(self, object_id: str) -> bool:
        """Attempt grasp; return confirmed outcome, not a commanded intention."""
        ...

    def release(self) -> bool:
        ...

    def stop(self) -> None:
        """Immediately halt motion; a real implementation needs actual safety measures."""
        ...
