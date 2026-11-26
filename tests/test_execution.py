"""Semantic execution contract tests with a fake port, not physics evidence."""

from pathlib import Path

import pytest

from mirrorbot.domain.models import SceneState, Task, Vec3
from mirrorbot.domain.planning import ground_task
from mirrorbot.robotics.execution import ExecutionError, execute_task


class FakeRobot:
    def __init__(self, *, fail_at=None, raise_at=None, error=None):
        self.calls = []
        self.fail_at = fail_at
        self.raise_at = raise_at
        self.error = error
        self.stop_count = 0
        self.last_error = "injected rejection"

    def _record(self, action, value=None):
        self.calls.append((action, value))
        index = len(self.calls)
        if index == self.raise_at:
            raise self.error
        return index != self.fail_at

    def move_tcp(self, pose_m: Vec3, *, timeout_s: float = 8.0) -> bool:
        return self._record("move", pose_m)

    def grasp(self, object_id: str) -> bool:
        return self._record("grasp", object_id)

    def release(self) -> bool:
        return self._record("release")

    def stop(self) -> None:
        self.stop_count += 1
        self.calls.append(("stop", None))


@pytest.fixture
def task():
    return Task.from_dict({
        "schema_version": 1,
        "name": "execution test",
        "actions": [
            {"action": "pick", "object_id": "red_cube"},
            {"action": "place", "zone_id": "zone_B"},
        ],
    })


@pytest.fixture
def scene():
    return SceneState.from_dict({
        "objects": {"red_cube": [0.57, 0.0, 0.07]},
        "zones": {"zone_B": [0.52, 0.23, 0.07]},
    })


def expected_calls():
    # Spell out the contract rather than deriving expected calls from the
    # executor or its returned plan.
    return [
        ("move", Vec3(0.57, 0.0, 0.32)),
        ("move", Vec3(0.57, 0.0, 0.07)),
        ("grasp", "red_cube"),
        ("move", Vec3(0.57, 0.0, 0.32)),
        ("move", Vec3(0.52, 0.23, 0.32)),
        ("move", Vec3(0.52, 0.23, 0.07)),
        ("release", None),
        ("move", Vec3(0.52, 0.23, 0.32)),
    ]


def test_execution_orders_all_eight_steps_without_stopping(task, scene):
    robot = FakeRobot()
    observed = []

    steps = execute_task(task, scene, robot,
                         before_step=lambda index, step: observed.append((index, step)))

    assert robot.calls == expected_calls()
    assert robot.stop_count == 0
    assert steps == ground_task(task, scene)
    assert observed == list(enumerate(steps))


@pytest.mark.parametrize("failed_step", range(1, 9))
def test_first_false_stops_without_executing_later_steps(task, scene, failed_step):
    robot = FakeRobot(fail_at=failed_step)
    observed_indices = []

    with pytest.raises(ExecutionError, match=rf"Step {failed_step} .*injected rejection"):
        execute_task(task, scene, robot,
                     before_step=lambda index, _step: observed_indices.append(index))

    assert robot.calls == expected_calls()[:failed_step] + [("stop", None)]
    assert robot.stop_count == 1
    assert observed_indices == list(range(failed_step))
    if failed_step < 7:
        assert not any(action == "release" for action, _value in robot.calls)


def test_grounding_failure_stops_before_any_robot_action(task):
    robot = FakeRobot()
    missing_object = SceneState.from_dict({
        "objects": {}, "zones": {"zone_B": [0.52, 0.23, 0.07]},
    })

    with pytest.raises(ValueError, match="Unknown object"):
        execute_task(task, missing_object, robot)

    assert robot.calls == [("stop", None)]
    assert robot.stop_count == 1


@pytest.mark.parametrize("raised_step", range(1, 9))
def test_controller_exception_stops_and_preserves_original_error(task, scene, raised_step):
    original = RuntimeError("injected controller failure")
    robot = FakeRobot(raise_at=raised_step, error=original)

    with pytest.raises(RuntimeError) as caught:
        execute_task(task, scene, robot)

    assert caught.value is original
    assert robot.calls == expected_calls()[:raised_step] + [("stop", None)]
    assert robot.stop_count == 1


def test_saved_version_one_task_executes_without_schema_migration(task, scene, tmp_path: Path):
    path = tmp_path / "taught-task.json"
    original_document = task.as_dict()
    task.save(path)
    loaded = Task.load(path)
    robot = FakeRobot()

    execute_task(loaded, scene, robot)

    assert loaded.as_dict() == original_document
    assert loaded.schema_version == 1
    assert robot.calls == expected_calls()
    assert robot.stop_count == 0


def test_stop_failure_does_not_hide_primary_driver_error(task, scene):
    original = RuntimeError("primary driver error")

    class BrokenStopRobot(FakeRobot):
        def stop(self):
            raise RuntimeError("stop driver disconnected")

    robot = BrokenStopRobot(raise_at=1, error=original)
    with pytest.raises(RuntimeError) as caught:
        execute_task(task, scene, robot)
    assert caught.value is original
    assert "stop driver disconnected" in original.__notes__[0]
