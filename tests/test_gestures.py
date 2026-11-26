import pytest

from mirrorbot.interaction.gestures import PinchInterpreter
from mirrorbot.interaction.workspace_mapper import WorkspaceMapper
from mirrorbot.perception.ports import HandObservation, Landmark


def hand(distance: float, timestamp: int) -> HandObservation:
    lm = [Landmark(0.5, 0.5, 0) for _ in range(21)]
    lm[4] = Landmark(0.5, 0.5, 0)
    lm[8] = Landmark(0.5 + distance, 0.5, 0)
    return HandObservation(tuple(lm), timestamp)


def test_pinch_hysteresis_and_debounce():
    detector = PinchInterpreter(stable_frames=3)
    assert [detector.update(hand(0.02, n)) for n in (1, 2, 3)] == ["none", "none", "pinch_start"]
    assert detector.update(hand(0.06, 4)) == "none"  # held until exit threshold
    assert [detector.update(hand(0.1, n)) for n in (5, 6, 7)] == ["none", "none", "pinch_end"]


def test_hand_missing_does_not_trigger_release():
    detector = PinchInterpreter(stable_frames=1)
    assert detector.update(hand(0.02, 1)) == "pinch_start"
    assert detector.update(None) == "none"
    assert detector.is_pinching is False


def test_workspace_mapper_bounds():
    mapper = WorkspaceMapper(x_min=0.4, x_max=0.8, y_min=-0.2, y_max=0.2, mirror_x=True)
    assert mapper.map_xy(0.0, 0.0) == pytest.approx((0.8, -0.2))
    assert mapper.map_xy(1.0, 1.0) == pytest.approx((0.4, 0.2))
    with pytest.raises(ValueError):
        mapper.map_xy(-0.1, 0.2)


def test_hand_timestamp_must_increase():
    detector = PinchInterpreter()
    detector.update(hand(0.02, 50))
    with pytest.raises(ValueError, match="timestamps"):
        detector.update(hand(0.02, 50))


def test_occluded_pinch_requires_stable_open_hand_before_new_start():
    detector = PinchInterpreter(stable_frames=3)
    assert [detector.update(hand(0.02, n)) for n in (1, 2, 3)][-1] == "pinch_start"
    assert detector.update(None) == "none"
    assert detector.is_pinching is False
    assert detector.armed is False

    # Keeping the same pinch while returning must never select another target.
    assert [detector.update(hand(0.02, n)) for n in (4, 5, 6, 7)] == ["none"] * 4
    assert detector.update(hand(0.10, 8)) == "none"
    assert detector.update(hand(0.10, 9)) == "none"
    # A value in the hysteresis gap is not a reliably open hand: restart count.
    assert detector.update(hand(0.06, 10)) == "none"
    assert detector.armed is False
    assert [detector.update(hand(0.10, n)) for n in (11, 12, 13)] == ["none"] * 3
    assert detector.armed is True
    assert detector.is_pinching is False
    assert [detector.update(hand(0.02, n)) for n in (14, 15, 16)] == [
        "none", "none", "pinch_start",
    ]


def test_initial_no_hand_requires_open_hand_and_never_synthesizes_release():
    detector = PinchInterpreter(stable_frames=1)
    assert detector.update(None) == "none"
    assert detector.update(hand(0.02, 1)) == "none"
    assert detector.update(hand(0.10, 2)) == "none"
    assert detector.armed is True
    assert detector.update(hand(0.02, 3)) == "pinch_start"
    assert detector.update(hand(0.10, 4)) == "pinch_end"


def test_another_occlusion_restarts_open_hand_rearming():
    detector = PinchInterpreter(stable_frames=2)
    detector.update(None)
    detector.update(hand(0.10, 1))
    detector.update(None)
    detector.update(hand(0.10, 2))
    assert detector.armed is False
    detector.update(hand(0.10, 3))
    assert detector.armed is True


@pytest.mark.parametrize("stable_frames", [0, -1, 1.5, True, "3"])
def test_stable_frames_requires_positive_integer(stable_frames):
    with pytest.raises(ValueError, match="positive integer"):
        PinchInterpreter(stable_frames=stable_frames)


@pytest.mark.parametrize("thresholds", [
    {"enter_distance": float("nan")}, {"exit_distance": float("inf")},
    {"enter_distance": 0.1, "exit_distance": 0.05},
])
def test_pinch_thresholds_must_be_finite_and_ordered(thresholds):
    with pytest.raises(ValueError):
        PinchInterpreter(**thresholds)
