"""Scene configuration validation and unchanged semantic Task v1 contracts."""

from dataclasses import replace
import json

import pytest

from mirrorbot.domain.models import Task, TaskAction, Vec3
from mirrorbot.domain.scene_definition import (
    DEFAULT_SCENE, DestinationDefinition, SceneDefinition, ZONE_CENTER,
)


def task(zone="zone_B", object_id="red_cube"):
    return Task("configured_task", (TaskAction("pick", object_id=object_id),
                                    TaskAction("place", zone_id=zone)))


def test_default_scene_is_two_destinations_with_legacy_b_first():
    assert DEFAULT_SCENE.object_ids == ("red_cube",)
    assert DEFAULT_SCENE.zone_ids == ("zone_B", "zone_A")
    assert DEFAULT_SCENE.destination("zone_B").center == ZONE_CENTER
    for zone in DEFAULT_SCENE.zone_ids:
        DEFAULT_SCENE.validate_task(task(zone))


def test_scene_document_roundtrip_preserves_order_geometry_labels_and_task_v1(tmp_path):
    definition = SceneDefinition((
        DestinationDefinition("zone_A", "自定义目的地", Vec3(0.60, -0.17, 0.07),
                              half_extent=0.07, color=(0.2, 0.4, 0.8, 0.9)),
    ), object_label="唯一红方块")
    document = definition.as_dict()
    path = tmp_path / "scene.json"
    path.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")
    assert SceneDefinition.load(path) == definition
    assert SceneDefinition.from_dict(document).as_dict() == document
    semantic = task("zone_A")
    task_path = tmp_path / "task.json"
    semantic.save(task_path)
    original = task_path.read_bytes()
    definition.validate_task(Task.load(task_path))
    assert task_path.read_bytes() == original
    assert set(semantic.as_dict()) == {"schema_version", "name", "actions"}


@pytest.mark.parametrize("changes", [
    {"zone_id": ""}, {"label": "  "}, {"center": Vec3(True, 0, 0.07)},
    {"center": Vec3(0.99, 0, 0.07)}, {"center": Vec3(0.52, 0.33, 0.07)},
    {"center": Vec3(0.52, 0, 0.08)},
    {"half_extent": 0.024}, {"half_extent": float("nan")}, {"half_extent": True},
    {"color": (0.1, 0.2, 0.3)}, {"color": (0.1, 0.2, float("inf"), 1)},
    {"color": (0.1, 0.2, 0.3, 1.01)}, {"color": (0.1, 0.2, 0.3, True)},
])
def test_destination_rejects_invalid_identity_geometry_extent_or_color(changes):
    with pytest.raises(ValueError):
        replace(DEFAULT_SCENE.destinations[0], **changes)


def test_scene_rejects_duplicate_ids_second_object_and_wrong_destination_count():
    destination = DEFAULT_SCENE.destinations[0]
    for arguments in (
        {"destinations": ()},
        {"destinations": (destination,) * 3},
        {"destinations": (destination, destination)},
        {"destinations": (destination,), "object_id": "blue_cube"},
        {"destinations": (destination,), "object_label": ""},
        {"destinations": (replace(destination, zone_id="red_cube"),)},
    ):
        with pytest.raises(ValueError):
            SceneDefinition(**arguments)


@pytest.mark.parametrize("document", [
    None, {},
    {"schema_version": True, "object": {"id": "red_cube", "label": "方块"}, "destinations": []},
    {"schema_version": 2, "object": {"id": "red_cube", "label": "方块"}, "destinations": []},
    {"schema_version": 1, "object": {"id": "red_cube", "label": "方块"}, "destinations": "zone_A"},
])
def test_scene_document_rejects_bad_schema_and_field_types(document):
    with pytest.raises(ValueError):
        SceneDefinition.from_dict(document)


def test_scene_document_rejects_unknown_fields_and_nonfinite_geometry():
    document = DEFAULT_SCENE.as_dict()
    document["unknown"] = 1
    with pytest.raises(ValueError):
        SceneDefinition.from_dict(document)
    document = DEFAULT_SCENE.as_dict()
    document["destinations"][0]["center_m"][0] = float("nan")
    with pytest.raises(ValueError):
        SceneDefinition.from_dict(document)
    document = DEFAULT_SCENE.as_dict()
    document["destinations"][0]["trajectory"] = []
    with pytest.raises(ValueError):
        SceneDefinition.from_dict(document)


@pytest.mark.parametrize("semantic,reason", [
    (task(object_id="other_cube"), "Unknown object"),
    (task(zone="unknown_zone"), "Unknown zone"),
    (Task("multiple", task().actions * 2), "Only one schema-v1"),
])
def test_task_rejection_keeps_legacy_prefix_and_explains_unknown_ids(semantic, reason):
    with pytest.raises(ValueError, match=f"Only one schema-v1.*{reason}" if reason.startswith("Unknown") else reason):
        DEFAULT_SCENE.validate_task(semantic)
    with pytest.raises(ValueError, match="Unknown zone"):
        DEFAULT_SCENE.destination("unknown_zone")
