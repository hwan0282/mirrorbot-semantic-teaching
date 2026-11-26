"""Pure interaction tests: no camera, model, GUI, simulator or robot evidence."""

import pytest

from mirrorbot.domain.models import Task, TaskAction
from mirrorbot.interaction.gestures import PinchInterpreter
from mirrorbot.interaction.teaching import (
    Calibration, DESTINATION_TARGET, OBJECT_TARGET, PinchEvent, PointerEvent,
    TeachingController, TeachingState,
)
from mirrorbot.perception.ports import HandObservation, Landmark


def selected_task() -> TeachingController:
    controller = TeachingController()
    controller.begin()
    controller.pointer(*OBJECT_TARGET.center)
    controller.pinch()
    controller.pointer(*DESTINATION_TARGET.center)
    controller.pinch()
    return controller


def test_two_virtual_selections_and_confirmation_make_existing_task_schema(tmp_path):
    controller = TeachingController(task_name="my_taught_task")
    assert controller.state == TeachingState.IDLE
    assert controller.task is None
    controller.begin()
    controller.pointer(0.28, 0.50)
    assert controller.hover_id == "red_cube"
    assert controller.pinch() is None
    assert controller.state == TeachingState.SELECT_DESTINATION
    assert controller.selected_object == "red_cube"
    controller.pointer(0.72, 0.50)
    assert controller.hover_id == "zone_B"
    assert controller.pinch() is None
    assert controller.state == TeachingState.CONFIRM
    assert controller.selected_zone == "zone_B"

    task = controller.confirm()
    assert controller.state == TeachingState.EXECUTING
    assert controller.hover_id is None
    assert task.as_dict() == {
        "schema_version": 1, "name": "my_taught_task", "actions": [
            {"action": "pick", "object_id": "red_cube"},
            {"action": "place", "zone_id": "zone_B"},
        ],
    }
    saved = tmp_path / "taught.json"
    task.save(saved)
    assert Task.load(saved) == task
    controller.execution_finished(True)
    assert controller.state == TeachingState.RECORDED
    assert controller.task == task
    assert "Save" in controller.status


def test_third_valid_pinch_can_confirm_but_needs_current_pointer():
    controller = selected_task()
    controller.pointer(None)
    assert controller.pinch() is None
    assert controller.state == TeachingState.CONFIRM
    controller.handle(PointerEvent(0.72, 0.5))
    task = controller.handle(PinchEvent())
    assert task == controller.task
    assert controller.state == TeachingState.EXECUTING


@pytest.mark.parametrize("pointer", [(0.72, 0.5), (0.5, 0.5), (0.1, 0.1)])
def test_wrong_or_outside_card_cannot_select_object(pointer):
    controller = TeachingController()
    controller.begin()
    controller.pointer(*pointer)
    controller.pinch()
    assert controller.state == TeachingState.SELECT_OBJECT
    assert controller.selected_object is None
    assert controller.task is None


def test_selected_object_cannot_be_used_as_destination():
    controller = TeachingController()
    controller.begin()
    controller.pointer(*OBJECT_TARGET.center)
    controller.pinch()
    controller.pinch()
    assert controller.state == TeachingState.SELECT_DESTINATION
    assert controller.selected_zone is None
    assert controller.task is None


def test_confirm_requires_both_selections():
    controller = TeachingController()
    with pytest.raises(ValueError, match="both targets"):
        controller.confirm()
    controller.begin()
    with pytest.raises(ValueError, match="both targets"):
        controller.confirm()
    controller.pointer(*OBJECT_TARGET.center)
    controller.pinch()
    with pytest.raises(ValueError, match="both targets"):
        controller.confirm()


def test_tracking_loss_clears_hover_and_cannot_select_previous_pointer():
    controller = TeachingController()
    controller.begin()
    controller.pointer(*OBJECT_TARGET.center)
    controller.pointer(None)
    controller.pinch()
    assert controller.hover_id is None
    assert controller.selected_object is None
    assert controller.state == TeachingState.SELECT_OBJECT


@pytest.mark.parametrize("coordinates", [(float("nan"), 0.5), (1.1, 0.5), (0.5, None)])
def test_bad_pointer_clears_previous_selection_candidate(coordinates):
    controller = TeachingController()
    controller.begin()
    controller.pointer(*OBJECT_TARGET.center)
    with pytest.raises(ValueError):
        controller.pointer(*coordinates)
    controller.pinch()
    assert controller.hover_id is None
    assert controller.selected_object is None


def test_executing_ignores_camera_inputs_and_rejects_session_replacement():
    controller = selected_task()
    task = controller.confirm()
    for event in (PointerEvent(0.28, 0.5), PointerEvent(None, None), PinchEvent()):
        assert controller.handle(event) is None
    controller.pointer(float("nan"), None)  # Isolated entirely while executing.
    assert controller.pinch() is None
    assert controller.hover_id is None
    assert controller.task is task
    assert controller.state == TeachingState.EXECUTING
    for operation in (controller.begin, controller.cancel, lambda: controller.loaded(task)):
        with pytest.raises(ValueError, match="Stop the robot"):
            operation()
    assert controller.state == TeachingState.EXECUTING


def test_failed_execution_keeps_task_for_retry_after_application_reset():
    controller = selected_task()
    task = controller.confirm()
    controller.execution_finished(False, "Stopped by operator")
    assert controller.state == TeachingState.ERROR
    assert controller.status == "Stopped by operator"
    assert controller.task is task
    # The app owns physical reset. Retrying does not require any hand input.
    assert controller.confirm() is task
    controller.execution_finished(True)
    assert controller.state == TeachingState.RECORDED


def test_loaded_task_replays_without_camera_and_new_teach_clears_old_task():
    original = selected_task().task
    controller = TeachingController()
    controller.loaded(original)
    assert controller.state == TeachingState.RECORDED
    assert controller.selected_object == "red_cube"
    assert controller.selected_zone == "zone_B"
    assert controller.hover_id is None
    assert controller.confirm() == original
    controller.execution_finished(True)
    assert controller.confirm() == original
    controller.execution_finished(True)
    controller.begin()
    assert controller.state == TeachingState.SELECT_OBJECT
    assert controller.task is None
    assert controller.selected_object is None
    assert controller.selected_zone is None


@pytest.mark.parametrize("actions", [
    (TaskAction("pick", object_id="other"), TaskAction("place", zone_id="zone_B")),
    (TaskAction("pick", object_id="red_cube"), TaskAction("place", zone_id="other")),
    (TaskAction("pick", object_id="red_cube"), TaskAction("place", zone_id="zone_B")) * 2,
])
def test_loading_unsupported_semantic_task_does_not_replace_valid_task(actions):
    controller = selected_task()
    valid = controller.task
    with pytest.raises(ValueError, match="Only one schema-v1"):
        controller.loaded(Task("unsupported", actions))
    assert controller.task is valid
    assert controller.state == TeachingState.CONFIRM


def test_loading_non_task_is_rejected():
    with pytest.raises(ValueError):
        TeachingController().loaded({"schema_version": 1})


def test_cancel_clears_partial_task_and_pointer():
    controller = selected_task()
    controller.cancel()
    assert controller.state == TeachingState.IDLE
    assert controller.task is None
    assert controller.selected_object is None
    assert controller.selected_zone is None
    assert controller.hover_id is None
    controller.pinch()
    assert controller.state == TeachingState.IDLE
    controller.begin()
    assert controller.state == TeachingState.SELECT_OBJECT


def test_execution_completion_requires_active_execution():
    controller = TeachingController()
    with pytest.raises(ValueError, match="No execution"):
        controller.execution_finished(True)


def hand(distance, timestamp):
    points = [Landmark(0.5, 0.5, 0) for _ in range(21)]
    points[8] = Landmark(0.5 + distance, 0.5, 0)
    return HandObservation(tuple(points), timestamp)


def test_held_pinch_and_repeated_frame_do_not_advance_next_card():
    controller = TeachingController()
    detector = PinchInterpreter(stable_frames=1)
    controller.begin()
    controller.pointer(*OBJECT_TARGET.center)
    assert detector.update(hand(0.02, 1)) == "pinch_start"
    controller.pinch()
    controller.pointer(*DESTINATION_TARGET.center)
    with pytest.raises(ValueError, match="timestamps"):
        detector.update(hand(0.02, 1))
    assert detector.update(hand(0.02, 2)) == "none"
    assert controller.state == TeachingState.SELECT_DESTINATION
    assert detector.update(hand(0.10, 3)) == "pinch_end"
    assert detector.update(hand(0.02, 4)) == "pinch_start"
    controller.pinch()
    assert controller.state == TeachingState.CONFIRM
    assert detector.update(hand(0.02, 5)) == "none"
    assert controller.state == TeachingState.CONFIRM


def test_occluded_hand_cannot_select_destination_until_open_hand_rearms():
    controller = TeachingController()
    detector = PinchInterpreter(stable_frames=1)
    controller.begin()
    controller.pointer(*OBJECT_TARGET.center)
    assert detector.update(hand(0.02, 1)) == "pinch_start"
    controller.pinch()
    assert detector.update(None) == "none"
    controller.pointer(None)
    controller.pointer(*DESTINATION_TARGET.center)
    assert detector.update(hand(0.02, 2)) == "none"
    assert controller.state == TeachingState.SELECT_DESTINATION
    assert detector.update(hand(0.10, 3)) == "none"
    assert detector.update(hand(0.02, 4)) == "pinch_start"
    controller.pinch()
    assert controller.state == TeachingState.CONFIRM


def test_calibration_maps_camera_rectangle_to_bounded_ui_and_roundtrips():
    calibration = Calibration(0.2, 0.1, 0.8, 0.9)
    assert calibration.map_xy(0.2, 0.1) == pytest.approx((0, 0))
    assert calibration.map_xy(0.8, 0.9) == pytest.approx((1, 1))
    assert calibration.map_xy(0.5, 0.5) == pytest.approx((0.5, 0.5))
    assert calibration.map_xy(-0.5, 2) == (0, 1)
    assert Calibration.from_dict(calibration.as_dict()) == calibration
    assert calibration.to_dict() == calibration.as_dict()
    assert Calibration(0.2, 0.1, 0.8, 0.9, mirror_x=True).map_xy(0.2, 0.9) == (1, 1)


@pytest.mark.parametrize("kwargs", [
    {"x_min": 0.9, "x_max": 0.1}, {"y_min": 0.5, "y_max": 0.5},
    {"x_max": 1.1}, {"y_min": float("nan")}, {"mirror_x": "yes"},
])
def test_calibration_rejects_invalid_rectangle(kwargs):
    with pytest.raises(ValueError):
        Calibration(**kwargs)


@pytest.mark.parametrize("coordinates", [(float("inf"), 0.5), (0.5, float("nan")), (True, 0.5)])
def test_calibration_rejects_nonfinite_or_nonnumeric_input(coordinates):
    with pytest.raises(ValueError):
        Calibration().map_xy(*coordinates)


def test_calibration_document_rejects_extra_and_missing_fields():
    with pytest.raises(ValueError):
        Calibration.from_dict({"x_min": 0.1})
    with pytest.raises(ValueError):
        Calibration.from_dict({**Calibration().as_dict(), "robot_z": 0.1})
