"""Scene-defined teaching and offscreen text checks, not webcam evidence."""

from dataclasses import replace
from types import SimpleNamespace

import pytest

from mirrorbot.domain.models import Task, TaskAction
from mirrorbot.domain.scene_definition import DEFAULT_SCENE, SceneDefinition
from mirrorbot.interaction.teaching import (
    OBJECT_TARGET, DESTINATION_TARGET, TARGETS, TeachingController, TeachingState,
)


def task_for(zone, *, object_id="red_cube", name="saved task"):
    return Task(name, (TaskAction("pick", object_id=object_id), TaskAction("place", zone_id=zone)))


def select_zone(controller, zone):
    controller.begin()
    object_card = next(target for target in controller.targets if target.target_id == "red_cube")
    destination_card = next(target for target in controller.targets if target.target_id == zone)
    controller.pointer(*object_card.center)
    controller.pinch()
    controller.pointer(*destination_card.center)
    controller.pinch()


def test_default_cards_add_a_without_changing_legacy_object_or_b_hitboxes():
    controller = TeachingController()
    cards = {target.target_id: target for target in controller.targets}
    assert tuple(cards) == ("red_cube", "zone_B", "zone_A")
    assert cards["red_cube"].bounds == OBJECT_TARGET.bounds == (0.12, 0.30, 0.44, 0.70)
    assert cards["zone_B"].bounds == DESTINATION_TARGET.bounds == (0.56, 0.30, 0.88, 0.70)
    assert cards["red_cube"].center == pytest.approx((0.28, 0.50))
    assert cards["zone_B"].center == pytest.approx((0.72, 0.50))
    assert cards["zone_A"].bounds == (0.56, 0.05, 0.88, 0.27)
    assert cards["zone_A"].center == pytest.approx((0.72, 0.16))
    assert cards["zone_A"].bounds[3] < cards["zone_B"].bounds[1]
    assert TARGETS == (OBJECT_TARGET, DESTINATION_TARGET)
    for zone in DEFAULT_SCENE.destinations:
        assert cards[zone.zone_id].label == zone.label
        assert cards[zone.zone_id].color == zone.color


@pytest.mark.parametrize("zone", ["zone_A", "zone_B"])
def test_scene_destination_selection_confirmation_and_v1_roundtrip(tmp_path, zone):
    controller = TeachingController(task_name="new_teaching")
    select_zone(controller, zone)
    assert controller.state == TeachingState.CONFIRM
    assert controller.selected_object == "red_cube"
    assert controller.selected_zone == zone
    assert DEFAULT_SCENE.destination(zone).label in controller.status
    task = controller.confirm()
    assert task.as_dict() == {"schema_version": 1, "name": "new_teaching", "actions": [
        {"action": "pick", "object_id": "red_cube"}, {"action": "place", "zone_id": zone},
    ]}
    controller.execution_finished(True)
    saved = tmp_path / "task.json"
    task.save(saved)
    restored = TeachingController()
    restored.loaded(Task.load(saved))
    assert restored.selected_zone == zone
    assert restored.confirm() == task


def test_static_validation_accepts_legacy_b_and_new_a_but_uses_explicit_scene():
    TeachingController._validate_supported_task(task_for("zone_B", name="gesture_taught_red_cube_to_B"))
    TeachingController._validate_supported_task(task_for("zone_A"))
    only_a = SceneDefinition((DEFAULT_SCENE.destination("zone_A"),))
    with pytest.raises(ValueError, match="Only one schema-v1.*Unknown zone"):
        TeachingController._validate_supported_task(task_for("zone_B"), only_a)


def test_custom_scene_ids_and_labels_drive_hit_testing_status_and_loaded_selection():
    destination = replace(DEFAULT_SCENE.destination("zone_A"), zone_id="bin_one", label="甲收纳箱")
    definition = SceneDefinition((destination,), object_label="样例方块")
    controller = TeachingController(scene_definition=definition)
    assert controller.scene_definition is definition
    assert [target.target_id for target in controller.targets] == ["red_cube", "bin_one"]
    assert controller.targets[0].label == "样例方块"
    select_zone(controller, "bin_one")
    assert controller.selected_zone == "bin_one"
    assert controller.task_description == "抓取样例方块 → 放到甲收纳箱"
    assert "甲收纳箱" in controller.status
    task = controller.task
    controller.loaded(task)
    assert controller.selected_zone == "bin_one"
    assert controller.selected_object == task.actions[0].object_id
    with pytest.raises(ValueError, match="Unknown zone"):
        controller.loaded(task_for("zone_A"))
    assert controller.task is task
    assert controller.selected_zone == "bin_one"


def test_destination_order_cannot_move_b_away_from_its_legacy_card():
    definition = SceneDefinition(tuple(reversed(DEFAULT_SCENE.destinations)))
    cards = {card.target_id: card for card in TeachingController(scene_definition=definition).targets}
    assert cards["zone_B"].bounds == DESTINATION_TARGET.bounds
    assert cards["zone_A"].center == pytest.approx((0.72, 0.16))


@pytest.mark.parametrize("task", [
    task_for("missing_zone"), task_for("zone_A", object_id="missing_cube"),
    Task("multiple", task_for("zone_A").actions + task_for("zone_B").actions),
])
def test_unsupported_task_never_replaces_previous_valid_task(task):
    controller = TeachingController()
    valid = task_for("zone_A")
    controller.loaded(valid)
    with pytest.raises(ValueError, match="Only one schema-v1"):
        controller.loaded(task)
    assert controller.task is valid
    assert controller.selected_zone == "zone_A"
    assert controller.state == TeachingState.RECORDED


def test_a_confirmation_still_ignores_held_inputs_while_executing():
    controller = TeachingController()
    select_zone(controller, "zone_A")
    task = controller.pinch()  # third valid debounced start confirms, as before
    assert task.actions[1].zone_id == "zone_A"
    assert controller.state == TeachingState.EXECUTING
    controller.pointer(*DESTINATION_TARGET.center)
    assert controller.pinch() is None
    assert controller.task is task
    assert controller.selected_zone == "zone_A"


def test_offscreen_renderer_uses_scene_labels_and_actual_selected_destination():
    cv2 = pytest.importorskip("cv2")
    numpy = pytest.importorskip("numpy")
    from mirrorbot.app import DesktopWindow

    definition = SceneDefinition((replace(DEFAULT_SCENE.destination("zone_A"), label="甲箱"),),
                                 object_label="样例方块")
    controller = TeachingController(scene_definition=definition)
    select_zone(controller, "zone_A")
    runtime = SimpleNamespace(controller=controller, manual=True, input=None,
                              preview_only=False, frame=None, camera_reads=0,
                              last_observation=None, pointer_xy=None, tracking=False,
                              gesture="OPEN", pinch_distance=None, calibration_stage=None,
                              error=None, message="")
    window = DesktopWindow.__new__(DesktopWindow)
    window.cv, window.np, window.runtime = cv2, numpy, runtime
    rendered_text = []
    window._text = lambda image, text, *args, **kwargs: rendered_text.append(str(text))
    image = window.render()
    assert image.shape == (800, 1200, 3)
    assert "甲箱" in rendered_text
    assert "物体：样例方块" in rendered_text
    assert "目标：甲箱" in rendered_text
    assert "抓取样例方块 → 放到甲箱" in rendered_text
    assert "目标 B 区" not in rendered_text


@pytest.mark.parametrize("definition", [None, DEFAULT_SCENE])
def test_app_forwards_optional_definition_without_changing_input_setup(tmp_path, monkeypatch, definition):
    from mirrorbot import app
    calls = []

    class Runtime:
        def __init__(self, **kwargs):
            calls.append(kwargs)

        def close(self):
            pass

    monkeypatch.setattr(app, "TeachingRuntime", Runtime)
    monkeypatch.setattr(app, "run_events", lambda runtime, path: 0)
    args = SimpleNamespace(camera=0, video=None, manual=False, headless=True,
                           events=tmp_path / "manual.json", preview_only=False,
                           max_seconds=0, model=tmp_path / "model.task", task=tmp_path / "task.json",
                           calibration=tmp_path / "calibration.json", log=tmp_path / "log.json")
    if definition is not None:
        args.scene_definition = definition
    assert app.run_app(args) == 0
    assert calls[0]["scene_definition"] is definition
    assert calls[0]["manual"] is True and calls[0]["gui"] is False
