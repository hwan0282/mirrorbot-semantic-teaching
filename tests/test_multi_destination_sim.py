"""Real DIRECT placement into two configured regions, without camera input."""

import math

import pytest

pytest.importorskip("pybullet")
pytest.importorskip("pybullet_data")

from mirrorbot.domain.models import Task, TaskAction, Vec3
from mirrorbot.domain.scene_definition import (
    DEFAULT_SCENE, DestinationDefinition, SceneDefinition,
)
from mirrorbot.sim.demo import run_trial
from mirrorbot.sim.scene import PyBulletScene, ZONE_CENTER, ZONE_HALF_EXTENT


def task(zone="zone_B"):
    return Task("two_destination_task", (TaskAction("pick", object_id="red_cube"),
                                        TaskAction("place", zone_id=zone)))


def test_scene_builds_both_markers_and_keeps_b_alias_across_reset():
    with PyBulletScene() as world:
        assert tuple(world.zone_ids) == ("zone_B", "zone_A")
        assert world.zone_id == world.zone_ids["zone_B"]
        assert world.snapshot().zones == {
            zone.zone_id: zone.center for zone in DEFAULT_SCENE.destinations
        }
        assert world.snapshot().zones["zone_B"] == ZONE_CENTER
        assert DEFAULT_SCENE.destination("zone_B").half_extent == ZONE_HALF_EXTENT
        world.reset(Vec3(0.45, -0.14, 0.08))
        assert world.zone_id == world.zone_ids["zone_B"]
        assert set(world.snapshot().zones) == {"zone_A", "zone_B"}
    assert world.zone_ids == {}


@pytest.mark.parametrize("zone", ["zone_B", "zone_A"])
@pytest.mark.parametrize("start", [None, Vec3(0.45, -0.14, 0.08)])
def test_both_v1_tasks_use_current_start_and_selected_destination(zone, start, tmp_path, monkeypatch):
    semantic = task(zone)
    path = tmp_path / f"{zone}.json"
    semantic.save(path)
    original_bytes = path.read_bytes()
    with PyBulletScene() as world:
        if start is not None:
            world.reset(start)
        actual_start = world.cube_position().as_list()
        with monkeypatch.context() as guard:
            def no_teleport(*args, **kwargs):
                raise AssertionError("Task execution must not reset joint or cube transforms")
            guard.setattr(world.p, "resetBasePositionAndOrientation", no_teleport)
            guard.setattr(world.p, "resetJointState", no_teleport)
            result = run_trial(world, Task.load(path))
        assert result.success, result.failure_reason
        selected = world.scene_definition.destination(zone)
        assert result.object_id == "red_cube"
        assert result.target_zone_id == zone
        assert result.target_m == selected.center.as_list()
        assert result.motion_steps[1]["xyz_m"] == actual_start
        assert result.motion_steps[5]["xyz_m"] == selected.center.as_list()
        assert result.target_error_m <= 0.05
        assert result.released
        assert result.stable_drift_m <= 0.002
        other = "zone_A" if zone == "zone_B" else "zone_B"
        assert math.dist(result.final_m, world.snapshot().zones[other].as_list()) > 0.40
        assert path.read_bytes() == original_bytes


def test_custom_center_and_extent_drive_marker_snapshot_plan_and_result():
    destination = DestinationDefinition("zone_A", "自定义 A 区", Vec3(0.60, -0.17, 0.07),
                                        half_extent=0.07, color=(0.2, 0.4, 0.9, 0.9))
    definition = SceneDefinition((destination,))
    with PyBulletScene(scene_definition=definition) as world:
        assert world.zone_id is None  # no B destination in this configuration
        assert tuple(world.zone_ids) == ("zone_A",)
        marker, _ = world.p.getBasePositionAndOrientation(
            world.zone_ids["zone_A"], physicsClientId=world.client_id,
        )
        assert marker[:2] == pytest.approx(destination.center.as_list()[:2])
        assert world.snapshot().zones == {"zone_A": destination.center}
        result = run_trial(world, task("zone_A"))
        assert result.success, result.failure_reason
        assert result.target_m == destination.center.as_list()
        assert result.motion_steps[5]["xyz_m"] == destination.center.as_list()
        assert math.dist(result.final_m, DEFAULT_SCENE.destination("zone_A").center.as_list()) > 0.08
        lower, upper = world.p.getAABB(world.cube_id, physicsClientId=world.client_id)
        assert all(lower[i] >= result.target_m[i] - destination.half_extent
                   and upper[i] <= result.target_m[i] + destination.half_extent for i in (0, 1))


def test_a_tight_custom_region_is_not_judged_with_the_legacy_larger_extent():
    # This region fits an ideal cube exactly. The measured residual/rotation
    # must still make real AABB containment fail; proximity alone is not enough.
    destination = DestinationDefinition("zone_A", "紧边界 A 区", Vec3(0.60, -0.17, 0.07),
                                        half_extent=0.025)
    with PyBulletScene(scene_definition=SceneDefinition((destination,))) as world:
        result = run_trial(world, task("zone_A"))
        assert result.target_error_m < 0.05
        assert result.released
        assert not result.success
        assert "cube does not fit inside zone_A" in result.failure_reason


def test_unknown_destination_is_rejected_before_controller_or_motor_actions(monkeypatch):
    with PyBulletScene() as world:
        before = world.snapshot()
        with monkeypatch.context() as guard:
            def no_motor(*args, **kwargs):
                raise AssertionError("Unknown destination must be rejected before motor commands")
            guard.setattr(world.p, "setJointMotorControl2", no_motor)
            with pytest.raises(ValueError, match="Only one schema-v1.*Unknown zone"):
                run_trial(world, task("missing_zone"))
        assert world.snapshot() == before
