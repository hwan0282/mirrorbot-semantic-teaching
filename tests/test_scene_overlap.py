"""Real-region AABB validation, distinct from virtual-card hit testing.

Edge/corner contact is permitted; overlap no wider than 1e-9 m is treated as
floating-point contact, matching the existing tabletop geometry tolerance.
"""

import json

import pytest

from mirrorbot.domain.models import Task, TaskAction, Vec3
from mirrorbot.domain.scene_definition import DEFAULT_SCENE, DestinationDefinition, SceneDefinition


def region(zone, x, y, half=0.055):
    return DestinationDefinition(zone, zone, Vec3(x, y, 0.07), half_extent=half)


@pytest.mark.parametrize("first,second", [
    (region("zone_A", 0.50, 0), region("zone_B", 0.50, 0)),  # same footprint
    (region("zone_A", 0.45, 0), region("zone_B", 0.50, 0)),  # partial overlap
    (region("zone_A", 0.50, 0, 0.09), region("zone_B", 0.54, 0.02, 0.03)),  # containment
    (region("zone_A", 0.50, 0), region("zone_B", 0.60, 0.10)),  # square corners overlap
    (region("zone_A", 0.50, 0, 0.08), region("zone_B", 0.60, 0.04, 0.04)),  # unequal sizes
    (region("zone_A", 0.50, 0), region("zone_B", 0.61 - 2e-9, 0)),  # above tolerance
])
@pytest.mark.parametrize("reverse", [False, True])
def test_overlapping_region_interiors_are_rejected_in_either_order(first, second, reverse):
    destinations = (second, first) if reverse else (first, second)
    with pytest.raises(ValueError, match="Destination regions overlap") as caught:
        SceneDefinition(destinations)
    assert "zone_A" in str(caught.value) and "zone_B" in str(caught.value)


@pytest.mark.parametrize("second", [
    region("zone_B", 0.61, 0),  # vertical common edge
    region("zone_B", 0.50, 0.11),  # horizontal common edge
    region("zone_B", 0.61, 0.11),  # one shared corner
    region("zone_B", 0.50, 0.14),  # X overlap alone is insufficient
    region("zone_B", 0.65, 0),  # Y overlap alone is insufficient
    region("zone_B", 0.61 - 5e-10, 0),  # numerical contact within tolerance
])
def test_disjoint_or_touching_regions_are_valid_and_keep_task_v1(second):
    definition = SceneDefinition((region("zone_A", 0.50, 0), second))
    for zone in definition.zone_ids:
        task = Task("valid_touching_regions", (TaskAction("pick", object_id="red_cube"),
                                               TaskAction("place", zone_id=zone)))
        before = task.as_dict()
        definition.validate_task(task)
        assert task.as_dict() == before
        assert set(before) == {"schema_version", "name", "actions"}


def test_json_and_load_reject_overlapping_regions_without_changing_the_file(tmp_path):
    document = DEFAULT_SCENE.as_dict()
    document["destinations"][1]["center_m"] = document["destinations"][0]["center_m"][:]
    with pytest.raises(ValueError, match="overlap"):
        SceneDefinition.from_dict(document)
    path = tmp_path / "overlapping-scene.json"
    path.write_text(json.dumps(document), encoding="utf-8")
    original = path.read_bytes()
    with pytest.raises(ValueError, match="overlap"):
        SceneDefinition.load(path)
    assert path.read_bytes() == original


def test_default_and_valid_unequal_custom_regions_still_roundtrip():
    assert SceneDefinition.from_dict(DEFAULT_SCENE.as_dict()) == DEFAULT_SCENE
    assert DEFAULT_SCENE.zone_ids == ("zone_B", "zone_A")
    single = SceneDefinition((region("custom_bin", 0.60, -0.17, 0.07),))
    assert SceneDefinition.from_dict(single.as_dict()) == single
    separate = SceneDefinition((region("zone_A", 0.40, 0, 0.08), region("zone_B", 0.70, 0.05, 0.04)))
    assert SceneDefinition.from_dict(separate.as_dict()) == separate
