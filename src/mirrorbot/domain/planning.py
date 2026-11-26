"""Ground semantic commands in current object positions.

Output is a *geometric plan only*: no IK, collision planning or grasp physics yet.
"""

from dataclasses import dataclass
from typing import Literal

from .models import SceneState, Task, Vec3

MotionKind = Literal["move", "grasp", "release"]


@dataclass(frozen=True)
class MotionStep:
    action: MotionKind
    position: Vec3 | None = None
    object_id: str | None = None

    def as_dict(self) -> dict:
        record = {"action": self.action}
        if self.position is not None:
            record["xyz_m"] = self.position.as_list()
        if self.object_id is not None:
            record["object_id"] = self.object_id
        return record


def ground_task(task: Task, scene: SceneState, *, approach_z: float = 0.32) -> list[MotionStep]:
    """Build an instructional pick/place plan using live scene positions (meters)."""
    if approach_z <= 0 or approach_z > 2:
        raise ValueError("approach_z must be in (0, 2] meters")
    plan = []
    active_object: str | None = None
    for action in task.actions:
        if action.action == "pick":
            if action.object_id not in scene.objects:
                raise ValueError(f"Unknown object: {action.object_id}")
            active_object = action.object_id
            pose = scene.objects[active_object]
            if approach_z <= pose.z:
                raise ValueError("approach_z must exceed pick target z")
            plan.extend((
                MotionStep("move", Vec3(pose.x, pose.y, approach_z)),
                MotionStep("move", pose),
                MotionStep("grasp", object_id=active_object),
                MotionStep("move", Vec3(pose.x, pose.y, approach_z)),
            ))
        else:
            if action.zone_id not in scene.zones:
                raise ValueError(f"Unknown zone: {action.zone_id}")
            pose = scene.zones[action.zone_id]
            if approach_z <= pose.z:
                raise ValueError("approach_z must exceed place target z")
            plan.extend((
                MotionStep("move", Vec3(pose.x, pose.y, approach_z)),
                MotionStep("move", pose),
                MotionStep("release", object_id=active_object),
                MotionStep("move", Vec3(pose.x, pose.y, approach_z)),
            ))
            active_object = None
    return plan
