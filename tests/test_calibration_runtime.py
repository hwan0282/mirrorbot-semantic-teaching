"""Deterministic calibration and input isolation; no camera or physics mocks passed off as evidence."""

from pathlib import Path
import json

import pytest

from mirrorbot.domain.models import Task, TaskAction
from mirrorbot.interaction.runtime import InputStatistics, TeachingRuntime
from mirrorbot.interaction.teaching import Calibration, TeachingState
from mirrorbot.perception.ports import HandObservation, Landmark


class Clock:
    value = 0.0

    def __call__(self):
        return self.value


class Input:
    kind = "fake_test_input"

    def __init__(self):
        self.stats = InputStatistics()
        self.active = False
        self.position = (0.5, 0.5)
        self.pinched = False
        self.timestamp = 0

    def open(self):
        self.active = True

    def close(self):
        self.active = False

    def read(self):
        self.stats.frames_read += 1
        self.timestamp += 100
        x, y = self.position
        landmarks = [Landmark(x, y, 0) for _ in range(21)]
        landmarks[4] = Landmark(x + (0.02 if self.pinched else 0.15), y, 0)
        return object(), [HandObservation(tuple(landmarks), self.timestamp)]


def runtime(tmp_path):
    clock, source = Clock(), Input()
    app = TeachingRuntime(preview_only=True, input_pipeline=source, clock=clock,
                          calibration_path=tmp_path / "calibration.json", log_path=None)
    return app, clock, source


@pytest.mark.parametrize("reverse", [False, True])
def test_one_click_calibration_samples_range_in_any_movement_order(tmp_path, reverse):
    app, clock, source = runtime(tmp_path)
    try:
        app.controller.begin()
        app.calibrate()
        for index in range(25):
            source.position = ((0.8, 0.8) if bool(index % 2) ^ reverse else (0.2, 0.2))
            source.pinched = 5 <= index <= 10
            app.read_input()
            clock.value += 0.21
            app.poll()
        assert app.calibration_stage is None
        assert app.error is None
        assert app.calibration == Calibration(0.2, 0.2, 0.8, 0.8)
        assert Calibration.from_dict(json.loads(app.calibration_path.read_text())) == app.calibration
        assert app.controller.state == TeachingState.SELECT_OBJECT  # calibration pinches never select targets
        assert any(event["event"] == "calibration_saved" for event in app.events)
    finally:
        app.close()


@pytest.mark.parametrize("samples,position,reason", [(5, (0.2, 0.2), "Not enough"), (25, (0.5, 0.5), "farther")])
def test_calibration_failure_preserves_previous_valid_bounds(tmp_path, samples, position, reason):
    app, clock, source = runtime(tmp_path)
    try:
        before = app.calibration
        app.calibrate()
        for _ in range(samples):
            source.position = position
            app.read_input()
        clock.value = 5.1
        app.poll()
        assert app.calibration == before
        assert app.calibration_stage is None
        assert reason in app.error
        assert not app.calibration_path.exists()
    finally:
        app.close()


def test_cancelling_calibration_keeps_the_recorded_task(tmp_path):
    app, clock, source = runtime(tmp_path)
    task = Task("saved", (TaskAction("pick", object_id="red_cube"), TaskAction("place", zone_id="zone_B")))
    try:
        app.controller.loaded(task)
        app.calibrate()
        app.cancel()
        clock.value = 10
        app.poll()
        assert app.calibration_stage is None
        assert app.controller.state == TeachingState.RECORDED
        assert app.controller.task == task
        assert not app.calibration_path.exists()
    finally:
        app.close()


def test_new_input_session_requires_open_hand_before_first_pinch(tmp_path):
    app, clock, source = runtime(tmp_path)
    try:
        app.controller.begin()
        app.start_input()
        source.position = (0.3, 0.5)
        source.pinched = True
        for _ in range(5):
            app.read_input()
        assert source.stats.pinch_starts == 0
        assert app.controller.state == TeachingState.SELECT_OBJECT
        source.pinched = False
        for _ in range(3):
            app.read_input()
        source.pinched = True
        for _ in range(3):
            app.read_input()
        assert source.stats.pinch_starts == 1
        assert app.controller.state == TeachingState.SELECT_DESTINATION
    finally:
        app.close()
