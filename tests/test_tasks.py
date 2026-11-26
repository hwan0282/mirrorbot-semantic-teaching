import json
from pathlib import Path

import pytest

from mirrorbot.domain.models import SceneState, Task, TaskAction, Vec3
from mirrorbot.domain.planning import ground_task


ROOT = Path(__file__).resolve().parents[1]


def test_demo_task_generates_eight_motion_steps():
    task = Task.load(ROOT / "examples/demo_task.json")
    scene = SceneState.load(ROOT / "examples/demo_scene.json")
    plan = ground_task(task, scene)
    assert [step.action for step in plan] == ["move", "move", "grasp", "move", "move", "move", "release", "move"]
    assert plan[1].position == Vec3(0.57, 0, 0.07)
    assert plan[5].position == Vec3(0.52, 0.23, 0.07)


def test_semantic_task_roundtrip_and_reground(tmp_path):
    task = Task("teach", (TaskAction("pick", object_id="red_cube"), TaskAction("place", zone_id="zone_B")))
    saved = tmp_path / "task.json"
    task.save(saved)
    assert Task.load(saved) == task
    scene_a = SceneState.from_dict({"objects": {"red_cube": [0.57, 0, 0.07]}, "zones": {"zone_B": [0.52, 0.2, 0.07]}})
    scene_b = SceneState.from_dict({"objects": {"red_cube": [0.4, 0.1, 0.07]}, "zones": {"zone_B": [0.52, 0.2, 0.07]}})
    assert ground_task(task, scene_a)[1].position != ground_task(task, scene_b)[1].position


@pytest.mark.parametrize("actions", [[], [{"action": "place", "zone_id": "B"}], [{"action": "pick", "object_id": "cube"}], [{"action": "pick", "object_id": "cube"}, {"action": "pick", "object_id": "cube"}]])
def test_rejects_invalid_task_sequence(actions):
    with pytest.raises(ValueError):
        Task.from_dict({"schema_version": 1, "name": "bad", "actions": actions})


def test_rejects_nonfinite_scene_positions():
    with pytest.raises(ValueError):
        SceneState.from_dict({"objects": {"a": [0.1, float("nan"), 0]}, "zones": {"b": [1, 2, 3]}})


def test_rejects_unknown_object():
    task = Task("x", (TaskAction("pick", object_id="missing"), TaskAction("place", zone_id="B")))
    scene = SceneState.from_dict({"objects": {}, "zones": {"B": [0.5, 0, 0.1]}})
    with pytest.raises(ValueError, match="Unknown object"):
        ground_task(task, scene)
