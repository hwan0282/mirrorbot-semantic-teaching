"""Real PyBullet DIRECT integration. No mocked physics or object teleportation."""

from pathlib import Path
import math

import pytest

pytest.importorskip("pybullet")
pytest.importorskip("pybullet_data")

from mirrorbot.domain.models import Task, Vec3
from mirrorbot.sim.scene import PyBulletScene, TABLE_TOP_Z, CUBE_HALF_EXTENT
from mirrorbot.sim.controller import PyBulletRobotController
from mirrorbot.sim.demo import run_trial


ROOT = Path(__file__).resolve().parents[1]


def test_five_independent_real_pick_place_trials(monkeypatch):
    task = Task.load(ROOT / "examples/demo_task.json")
    with PyBulletScene() as world:
        results = []
        for number in range(5):
            if number:
                world.reset()
            # These APIs are legitimate during reset, prohibited during action.
            with monkeypatch.context() as guard:
                def no_teleport(*args, **kwargs):
                    raise AssertionError("Execution must use motor control and physics")
                guard.setattr(world.p, "resetBasePositionAndOrientation", no_teleport)
                guard.setattr(world.p, "resetJointState", no_teleport)
                result = run_trial(world, task)
            results.append(result)
            assert result.success, result.failure_reason
            assert result.target_error_m <= 0.05
            assert result.max_lift_m >= 0.10
            assert result.attached_travel_m >= 0.15
            assert result.released
            assert result.stable_drift_m <= 0.002
            assert any(sample.attached for sample in result.trace)
            assert not result.trace[-1].attached
            assert math.dist(result.trace[0].tcp_m, result.trace[10].tcp_m) > 0.01
        assert sum(result.success for result in results) >= 4


def test_far_grasp_is_rejected_without_constraint():
    with PyBulletScene() as world:
        robot = PyBulletRobotController(world)
        assert not robot.grasp("red_cube")
        assert "proximity" in robot.last_error
        assert world.p.getNumConstraints(physicsClientId=world.client_id) == 0
        assert robot.stopped
        assert not robot.move_tcp(Vec3(0.57, 0, 0.32))


@pytest.mark.parametrize("target,timeout,message", [
    (Vec3(2, 0, 0.3), 8, "workspace"),
    (Vec3(0.57, 0, 0.32), 0, "timeout"),
    (Vec3(0.57, 0, 0.32), 0.0001, "timeout"),
    (Vec3(0.57, 0, 0.32), float("nan"), "timeout"),
])
def test_motion_rejects_unsafe_or_timed_out_commands(target, timeout, message):
    with PyBulletScene() as world:
        robot = PyBulletRobotController(world)
        assert not robot.move_tcp(target, timeout_s=timeout)
        assert message in robot.last_error.lower()
        assert robot.stopped


def test_ik_failure_stops_and_reset_recovers(monkeypatch):
    with PyBulletScene() as world:
        robot = PyBulletRobotController(world)
        monkeypatch.setattr(robot, "_ik", lambda _: None)
        assert not robot.move_tcp(Vec3(0.57, 0, 0.32))
        assert "IK" in robot.last_error
        world.reset()
        fresh = PyBulletRobotController(world)
        assert not fresh.stopped
        assert fresh.move_tcp(Vec3(0.57, 0, 0.32)), fresh.last_error


def test_attachment_has_no_jump_and_reset_removes_it():
    with PyBulletScene() as world:
        robot = PyBulletRobotController(world)
        assert robot.move_tcp(Vec3(0.57, 0, 0.32)), robot.last_error
        assert robot.move_tcp(world.cube_position()), robot.last_error
        before = world.cube_position()
        assert robot.grasp("red_cube"), robot.last_error
        assert math.dist(before.as_list(), world.cube_position().as_list()) < 0.012
        assert world.p.getNumConstraints(physicsClientId=world.client_id) == 1
        robot.stop()
        assert not robot.release()  # do not silently drop held cube on stop
        world.reset()
        assert world.p.getNumConstraints(physicsClientId=world.client_id) == 0
        assert world.cube_position().z == pytest.approx(TABLE_TOP_Z + CUBE_HALF_EXTENT, abs=0.002)


@pytest.mark.parametrize("key", [27, ord("q"), ord("Q")])
def test_gui_stop_accepts_short_released_key_events(monkeypatch, key):
    with PyBulletScene() as world:
        robot = PyBulletRobotController(world)
        world.gui = True
        monkeypatch.setattr(world.p, "getKeyboardEvents", lambda **_: {key: world.p.KEY_WAS_RELEASED})
        assert not robot._tick()
        assert robot.stopped
        assert "Stopped by GUI" in robot.last_error


def test_old_controller_cannot_move_a_reset_scene():
    with PyBulletScene() as world:
        old = PyBulletRobotController(world)
        world.reset()
        before = world.p.getJointStates(world.robot_id, [j.index for j in world.arm_joints],
                                        physicsClientId=world.client_id)
        assert not old.move_tcp(Vec3(0.57, 0, 0.32))
        assert "Scene reset" in old.last_error
        after = world.p.getJointStates(world.robot_id, [j.index for j in world.arm_joints],
                                       physicsClientId=world.client_id)
        assert before == after


def test_real_ik_rejects_unreachable_downward_pose_inside_box():
    with PyBulletScene() as world:
        robot = PyBulletRobotController(world)
        assert not robot.move_tcp(Vec3(0.72, 0.32, 0.55)), "This downward pose must be rejected"
        assert robot.stopped
        assert any(word in robot.last_error for word in ("IK", "timeout", "unreachable"))
