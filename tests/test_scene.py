"""Real DIRECT-mode checks for world lifecycle and measured scene state."""

import pytest

pytest.importorskip("pybullet")
pytest.importorskip("pybullet_data")

from mirrorbot.domain.models import Vec3
from mirrorbot.sim.scene import CUBE_HALF_EXTENT, TABLE_TOP_Z, ZONE_CENTER, PyBulletScene


def test_panda_metadata_and_settled_scene_snapshot():
    with PyBulletScene() as scene:
        assert len(scene.arm_joints) == 7
        assert len(scene.finger_joints) == 2
        assert next(j for j in scene.joints if j.index == scene.tcp_link).link_name == "panda_grasptarget"
        assert all(j.lower <= scene.p.getJointState(
            scene.robot_id, j.index, physicsClientId=scene.client_id,
        )[0] <= j.upper for j in scene.arm_joints)
        snapshot = scene.snapshot()
        assert snapshot.objects["red_cube"].z == pytest.approx(TABLE_TOP_Z + CUBE_HALF_EXTENT, abs=0.002)
        assert snapshot.zones["zone_B"] == ZONE_CENTER


def test_reset_repositions_and_settles_current_cube_state():
    with PyBulletScene() as scene:
        scene.reset(Vec3(0.45, 0.10, 0.12))
        actual = scene.snapshot().objects["red_cube"]
        assert actual.x == pytest.approx(0.45, abs=0.002)
        assert actual.y == pytest.approx(0.10, abs=0.002)
        assert actual.z == pytest.approx(TABLE_TOP_Z + CUBE_HALF_EXTENT, abs=0.002)
        scene.reset()
        assert scene.cube_position().x == pytest.approx(0.57, abs=0.002)


def test_reset_keeps_other_pybullet_clients_independent():
    with PyBulletScene() as first, PyBulletScene() as second:
        second_before = second.cube_position()
        first.reset(Vec3(0.45, 0.10, 0.12))
        assert second.cube_position() == second_before
        assert first.cube_position().x == pytest.approx(0.45, abs=0.002)


def test_scene_rejects_negative_steps_and_closed_access():
    scene = PyBulletScene()
    with scene:
        with pytest.raises(ValueError, match="nonnegative"):
            scene.step(-1)
    scene.close()
    with pytest.raises(RuntimeError, match="not open"):
        scene.step(1)
    with pytest.raises(RuntimeError, match="not open"):
        scene.reset()
