"""Execute existing semantic plans through the robot port (no simulator import)."""

from collections.abc import Callable
import sys

from mirrorbot.domain.models import SceneState, Task
from mirrorbot.domain.planning import MotionStep, ground_task
from .ports import RobotController


class ExecutionError(RuntimeError):
    pass


def execute_task(task: Task, scene: SceneState, robot: RobotController, *,
                 before_step: Callable[[int, MotionStep], None] | None = None) -> list[MotionStep]:
    """Ground once from the current snapshot; stop at the first failed action."""
    completed = False
    try:
        steps = ground_task(task, scene)
        for index, step in enumerate(steps):
            if before_step:
                before_step(index, step)
            if step.action == "move":
                ok = robot.move_tcp(step.position)
            elif step.action == "grasp":
                ok = robot.grasp(step.object_id)
            elif step.action == "release":
                ok = robot.release()
            else:
                raise ExecutionError(f"Unsupported motion step: {step.action}")
            if not ok:
                reason = getattr(robot, "last_error", None) or "controller rejected action"
                raise ExecutionError(f"Step {index + 1} ({step.action}) failed: {reason}")
        completed = True
        return steps
    finally:
        if not completed:
            original = sys.exception()
            try:
                robot.stop()
            except Exception as stop_error:
                # Cleanup must preserve the primary failure, including driver
                # exceptions. The stop failure remains visible in its notes.
                if original is None:
                    raise
                original.add_note(f"Software stop also failed: {stop_error!r}")
