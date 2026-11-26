"""Runs only on machines where PyBullet is actually installed."""

import pytest

pytest.importorskip("pybullet")
pytest.importorskip("pybullet_data")

from mirrorbot.sim.scene import PyBulletScene


def test_headless_scene_loads_and_unloads():
    with PyBulletScene(gui=False) as scene:
        assert scene.robot_id is not None
        assert scene.cube_id is not None
        scene.step(5)
