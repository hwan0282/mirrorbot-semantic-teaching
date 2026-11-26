"""Measured DIRECT/GUI demo; success is judged from physics, not commands."""

from dataclasses import asdict, dataclass, field
from collections.abc import Callable
import math

from mirrorbot.domain.models import Task
from mirrorbot.robotics.execution import ExecutionError, execute_task
from mirrorbot.domain.planning import MotionStep
from .controller import MotionSample, PyBulletRobotController
from .scene import PyBulletScene, CUBE_HALF_EXTENT, TABLE_TOP_Z


@dataclass(frozen=True)
class TrialResult:
    success: bool
    failure_reason: str | None
    start_m: list[float]
    final_m: list[float]
    target_m: list[float]
    target_error_m: float
    max_lift_m: float
    attached_travel_m: float
    stable_drift_m: float
    final_speed_m_s: float
    final_angular_speed_rad_s: float
    released: bool
    trace: list[MotionSample]
    motion_steps: list[dict] = field(default_factory=list)
    scene_revision: int = 0
    initial_target_distance_m: float = 0.0
    required_attached_travel_m: float = 0.15
    object_id: str = "red_cube"
    target_zone_id: str = "zone_B"

    def as_dict(self):
        return asdict(self)


def run_trial(world: PyBulletScene, task: Task, *, verbose: bool = False,
              stop_requested: Callable[[], bool] | None = None,
              on_step: Callable[[int, MotionStep], None] | None = None) -> TrialResult:
    """One trial from an already reset scene. Read actual live state, not JSON."""
    world.scene_definition.validate_task(task)
    object_id = task.actions[0].object_id
    zone_id = task.actions[1].zone_id
    destination = world.scene_definition.destination(zone_id)
    robot = PyBulletRobotController(world, stop_requested=stop_requested)
    snapshot = world.snapshot()
    start = snapshot.objects[object_id].as_list()
    target = snapshot.zones[zone_id].as_list()
    revision = world.revision
    initial_distance = math.dist(start[:2], target[:2])
    # Keep the original 15 cm requirement for the default/long moves. Short
    # valid tasks cannot travel 15 cm toward a destination already nearby.
    # Allow the existing grasp/TCP tolerances, while still requiring lift,
    # attachment, release, zone containment and a stable physical result.
    required_travel = min(0.15, max(
        0.0, initial_distance - robot.grasp_tolerance - robot.position_tolerance,
    ))
    motion_steps: list[dict] = []
    failure = None

    def announce(index, step):
        motion_steps.append(step.as_dict())
        if on_step:
            on_step(index, step)
        if verbose:
            print(f"Step {index + 1}/8: {step.action}", flush=True)
        if world.gui:
            world.p.addUserDebugText(
                f"SIMULATION | {index + 1}: {step.action} | Q/Esc: stop",
                [0.28, -0.27, 0.50], textSize=1.2, lifeTime=4,
                physicsClientId=world.client_id)

    try:
        execute_task(task, snapshot, robot, before_step=announce)
    except ExecutionError as exc:
        failure = str(exc)
    # Independent post-release observation, after both retreat and settling.
    world.step(240)
    settled = world.cube_position().as_list()
    world.step(240)
    final = world.cube_position().as_list()
    velocity, angular = world.p.getBaseVelocity(world.cube_id, physicsClientId=world.client_id)
    error = math.dist(final, target)
    lift = max(sample.cube_m[2] for sample in robot.trace) - start[2]
    held = [sample.cube_m for sample in robot.trace if sample.attached]
    travel = max((math.dist(point[:2], start[:2]) for point in held), default=0.0)
    drift = math.dist(settled, final)
    speed = math.sqrt(sum(v * v for v in velocity))
    angular_speed = math.sqrt(sum(v * v for v in angular))
    released = robot.constraint_id is None and world.p.getNumConstraints(physicsClientId=world.client_id) == 0
    lower, upper = world.p.getAABB(world.cube_id, physicsClientId=world.client_id)
    inside = all(lower[i] >= target[i] - destination.half_extent
                 and upper[i] <= target[i] + destination.half_extent for i in (0, 1))
    minimum_center_z = robot.minimum_cube_center_z
    checks = {
        "placement error exceeds 5 cm": error <= 0.05,
        f"cube does not fit inside {zone_id}": inside,
        "cube was not lifted at least 10 cm": lift >= 0.10,
        "insufficient attached transport for the current start": travel >= required_travel,
        "cube penetrated table / fell below surface": minimum_center_z >= TABLE_TOP_Z + CUBE_HALF_EXTENT - 0.003,
        "final height is not on table": abs(final[2] - target[2]) <= 0.005,
        "cube did not remain settled": drift <= 0.002 and speed <= 0.01 and angular_speed <= 0.10,
        "attachment was not released": released,
    }
    failed_checks = [reason for reason, passed in checks.items() if not passed]
    if failure is None and failed_checks:
        failure = "; ".join(failed_checks)
    return TrialResult(failure is None, failure, start, final, target, error, lift, travel,
                       drift, speed, angular_speed, released, robot.trace,
                       motion_steps, revision, initial_distance, required_travel,
                       object_id, zone_id)
