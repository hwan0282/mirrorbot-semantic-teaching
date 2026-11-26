"""Changed-start semantic replay and reset validation, with real DIRECT physics.

Task bytes stay unchanged; current simulator poses ground each fresh plan.
This is not camera object detection, learned policy generalization or hardware.
"""

from pathlib import Path
import math

import pytest

from mirrorbot.domain.models import Task, TaskAction, Vec3
from mirrorbot.sim.scene import (
    CUBE_HALF_EXTENT, DEFAULT_CUBE_POSITION, TABLE_TOP_Z,
    PyBulletScene, validate_cube_position,
)


def saved_task(tmp_path: Path):
    task = Task("same_semantic_task", (TaskAction("pick", object_id="red_cube"),
                                       TaskAction("place", zone_id="zone_B")))
    path = tmp_path / "task.json"
    task.save(path)
    return path


def test_reset_geometry_accepts_table_boundaries_without_claiming_reachability():
    assert validate_cube_position(None) == DEFAULT_CUBE_POSITION
    for position in (Vec3(0.125, -0.315, 0.07), Vec3(0.975, 0.315, 0.55),
                     Vec3(0.90, 0, 0.08), Vec3(0.45, 0.10, 0.12)):
        assert validate_cube_position(position) == position


@pytest.mark.parametrize("position", [
    Vec3(0.124, 0, 0.08), Vec3(0.976, 0, 0.08),
    Vec3(0.57, -0.316, 0.08), Vec3(0.57, 0.316, 0.08),
    Vec3(0.57, 0, 0.06), Vec3(0.57, 0, 0.551),
    Vec3(True, 0, 0.08), Vec3(0.57, False, 0.08),
])
def test_reset_geometry_rejects_unsafe_coordinates(position):
    with pytest.raises(ValueError):
        validate_cube_position(position)


@pytest.mark.parametrize("position", [[0.57, 0, 0.08], "0.57,0,0.08", False])
def test_reset_geometry_rejects_wrong_types(position):
    with pytest.raises(TypeError, match="Vec3"):
        validate_cube_position(position)


@pytest.mark.parametrize("value", [float("nan"), float("inf"), -float("inf"), "bad"])
def test_reset_geometry_rechecks_nonfinite_or_nonnumeric_typed_payloads(value):
    # A frozen dataclass is not a security boundary for externally supplied
    # typed messages. Recheck even if its normal constructor was bypassed.
    position = object.__new__(Vec3)
    object.__setattr__(position, "x", value)
    object.__setattr__(position, "y", 0)
    object.__setattr__(position, "z", 0.08)
    with pytest.raises(ValueError, match="finite"):
        validate_cube_position(position)


def require_physics():
    pytest.importorskip("pybullet")
    pytest.importorskip("pybullet_data")


def test_invalid_reset_preserves_existing_bodies_snapshot_and_revision():
    require_physics()
    with PyBulletScene() as world:
        snapshot = world.snapshot()
        identifiers = (world.robot_id, world.cube_id, world.table_id)
        revision = world.revision
        for invalid in (Vec3(0.99, 0, 0.08), Vec3(0.57, 0, 0.04), Vec3(True, 0, 0.08)):
            with pytest.raises(ValueError):
                world.reset(invalid)
            assert world.snapshot() == snapshot
            assert (world.robot_id, world.cube_id, world.table_id) == identifiers
            assert world.revision == revision
        world.step(1)


def test_same_saved_task_regrounds_from_different_starts_without_teleport(tmp_path, monkeypatch):
    require_physics()
    from mirrorbot.sim.demo import run_trial

    path = saved_task(tmp_path)
    original_bytes = path.read_bytes()
    starts = (Vec3(0.57, 0, 0.08), Vec3(0.45, -0.14, 0.08), Vec3(0.52, 0.18, 0.08))
    results = []
    with PyBulletScene() as world:
        for start in starts:
            world.reset(start)
            actual = world.snapshot().objects["red_cube"].as_list()
            with monkeypatch.context() as guard:
                def no_teleport(*args, **kwargs):
                    raise AssertionError("Replay must use motors and physics, never reset transforms")
                guard.setattr(world.p, "resetBasePositionAndOrientation", no_teleport)
                guard.setattr(world.p, "resetJointState", no_teleport)
                result = run_trial(world, Task.load(path))
            assert result.success, result.failure_reason
            assert result.start_m == actual
            assert result.motion_steps[0]["xyz_m"][:2] == actual[:2]
            assert result.motion_steps[1]["xyz_m"] == actual
            assert result.scene_revision == world.revision
            assert result.target_error_m <= 0.05
            assert result.max_lift_m >= 0.10
            assert result.released
            assert result.attached_travel_m >= result.required_attached_travel_m
            assert path.read_bytes() == original_bytes
            results.append(result)
    assert len({tuple(result.motion_steps[1]["xyz_m"]) for result in results}) == 3
    assert results[0].required_attached_travel_m == 0.15  # original default standard
    near = results[-1]
    assert near.initial_target_distance_m < 0.15
    assert near.required_attached_travel_m < 0.15
    assert near.attached_travel_m < 0.15  # would fail the old unconditional test


def test_valid_table_geometry_can_still_report_real_controller_rejection(tmp_path):
    require_physics()
    from mirrorbot.sim.demo import run_trial

    path = saved_task(tmp_path)
    with PyBulletScene() as world:
        world.reset(Vec3(0.90, 0, 0.08))
        actual = world.cube_position().as_list()
        result = run_trial(world, Task.load(path))
        assert not result.success
        assert "workspace" in result.failure_reason
        assert result.motion_steps[0]["xyz_m"][:2] == actual[:2]
        assert len(result.motion_steps) == 1
        assert not any(sample.attached for sample in result.trace)
        assert math.dist(actual[:2], result.final_m[:2]) < 0.002
