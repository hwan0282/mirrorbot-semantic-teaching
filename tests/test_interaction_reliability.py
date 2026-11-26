"""Synthetic 21-point streams through Runtime, with real DIRECT execution.

No camera, MediaPipe or GUI is opened. The counters describe generated input
packets and state transitions, never detector accuracy or real camera FPS.
"""

from collections import deque
import time

import pytest

from mirrorbot.domain.models import Task
from mirrorbot.interaction.runtime import HandInput, InputStatistics, TeachingRuntime
from mirrorbot.interaction.teaching import Calibration, TeachingState
from mirrorbot.perception.ports import HandObservation, Landmark


class SyntheticInput:
    kind = "synthetic_landmarks"

    def __init__(self):
        self.active = False
        self.stats = InputStatistics()
        self.packets = deque()
        self.timestamp_ms = 0
        self.close_calls = 0

    def open(self):
        self.active = True

    def close(self):
        self.active = False
        self.close_calls += 1

    def read(self):
        assert self.active, "Synthetic provider read after closure"
        assert self.packets, "Unexpected input read outside the declared synthetic stream"
        self.stats.frames_read += 1
        return object(), self.packets.popleft()

    def hand(self, pointer, distance, *, timestamp_ms=None):
        if timestamp_ms is None:
            self.timestamp_ms += 33
            timestamp_ms = self.timestamp_ms
        x, y = pointer
        points = [Landmark(x, y, 0) for _ in range(21)]
        points[4] = Landmark(x - distance, y, 0)
        self.packets.append([HandObservation(tuple(points), timestamp_ms)])

    def lost(self):
        self.timestamp_ms += 33
        self.packets.append([])


def wait(runtime, predicate, timeout=25):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        runtime.poll()
        if runtime.error and not runtime.ready:
            pytest.fail(runtime.error)
        if predicate():
            runtime.poll()
            return
        time.sleep(0.005)
    pytest.fail(f"Synthetic-input protocol timed out: {runtime.message}; {runtime.error}")


def feed(runtime, pipeline, pointer, distances):
    for distance in distances:
        pipeline.hand(pointer, distance)
        runtime.read_input()


def new_runtime(tmp_path, pipeline, *, preview=False):
    return TeachingRuntime(manual=False, gui=False, preview_only=preview,
                           input_pipeline=pipeline, task_path=tmp_path / "task.json",
                           calibration_path=tmp_path / "calibration.json",
                           log_path=tmp_path / "session.json")


@pytest.fixture(autouse=True)
def no_camera_pipeline(monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("Synthetic protocol must not construct a real camera pipeline")
    monkeypatch.setattr(HandInput, "__init__", forbidden)


@pytest.mark.parametrize("zone_id", ["zone_A", "zone_B"])
def test_synthetic_jitter_hold_loss_rearm_teach_and_saved_replay(tmp_path, zone_id, record_property):
    pytest.importorskip("pybullet")
    pytest.importorskip("pybullet_data")
    pipeline = SyntheticInput()
    runtime = new_runtime(tmp_path, pipeline)
    try:
        wait(runtime, lambda: runtime.ready)
        runtime.begin()
        wait(runtime, lambda: not runtime.session.busy)
        runtime.calibration = Calibration(0, 0, 1, 1)
        object_xy = (0.28, 0.5)
        destination_xy = next(target.center for target in runtime.controller.targets
                              if target.target_id == zone_id)
        feed(runtime, pipeline, object_xy, [0.10] * 3)
        assert runtime.interpreter.armed
        feed(runtime, pipeline, object_xy, [0.02, 0.02, 0.10, 0.02, 0.10])
        assert runtime.controller.state == TeachingState.SELECT_OBJECT
        assert pipeline.stats.pinch_starts == pipeline.stats.pinch_ends == 0
        feed(runtime, pipeline, object_xy, [0.02] * 3)
        assert runtime.controller.state == TeachingState.SELECT_DESTINATION
        feed(runtime, pipeline, object_xy, [0.02] * 10)
        feed(runtime, pipeline, destination_xy, [0.02] * 3)
        assert pipeline.stats.pinch_starts == 1
        assert runtime.controller.state == TeachingState.SELECT_DESTINATION
        for _ in range(2):
            pipeline.lost()
            runtime.read_input()
        assert runtime.pointer_xy is None and runtime.controller.hover_id is None
        assert pipeline.stats.pinch_ends == 0
        assert not runtime.interpreter.armed
        feed(runtime, pipeline, destination_xy, [0.02] * 5)
        feed(runtime, pipeline, destination_xy, [0.10, 0.10, 0.02])
        assert not runtime.interpreter.armed
        assert pipeline.stats.pinch_starts == 1
        assert runtime.controller.state == TeachingState.SELECT_DESTINATION
        feed(runtime, pipeline, destination_xy, [0.10] * 3)
        assert runtime.interpreter.armed
        assert pipeline.stats.pinch_ends == 0  # reopening after loss is not a release event
        feed(runtime, pipeline, destination_xy, [0.02] * 3)
        assert runtime.controller.state == TeachingState.CONFIRM
        assert runtime.controller.selected_zone == zone_id
        feed(runtime, pipeline, destination_xy, [0.02] * 10)
        assert runtime.executions == []
        assert pipeline.stats.pinch_starts == 2
        feed(runtime, pipeline, destination_xy, [0.10] * 3)
        assert pipeline.stats.pinch_ends == 1
        feed(runtime, pipeline, destination_xy, [0.02] * 3)
        assert runtime.controller.state == TeachingState.EXECUTING
        assert not pipeline.active
        input_count = pipeline.stats.frames_read
        for _ in range(5):
            runtime.read_input()
        assert pipeline.stats.frames_read == input_count
        wait(runtime, lambda: len(runtime.executions) == 1 and not runtime.session.busy)
        taught = runtime.executions[0]
        assert taught["input_source"] == pipeline.kind
        assert taught["result"]["success"], taught["result"]["failure_reason"]
        assert taught["result"]["target_zone_id"] == zone_id
        assert Task.load(runtime.task_path).actions[1].zone_id == zone_id
        saved_bytes = runtime.task_path.read_bytes()
        runtime.reset()
        wait(runtime, lambda: not runtime.session.busy)
        runtime.load()
        runtime.confirm(replay=True)
        for _ in range(5):
            runtime.read_input()
        wait(runtime, lambda: len(runtime.executions) == 2 and not runtime.session.busy)
        replay = runtime.executions[-1]
        assert replay["result"]["success"], replay["result"]["failure_reason"]
        assert replay["result"]["target_zone_id"] == zone_id
        assert replay["input_source"] == pipeline.kind
        assert taught["camera_reads_during"] == replay["camera_reads_during"] == 0
        assert replay["camera_reads_before"] == replay["camera_reads_after"] == input_count
        assert runtime.camera_reads == input_count
        assert runtime.task_path.read_bytes() == saved_bytes
        assert runtime.report()["input_mode"] == pipeline.kind
        assert pipeline.stats.pinch_starts == 3 and pipeline.stats.pinch_ends == 1
        assert pipeline.stats.tracking_losses == 1
        assert pipeline.stats.frames_read == 56
        assert pipeline.stats.frames_with_hand == 54
    finally:
        runtime.close()
    assert not runtime.session._thread.is_alive()
    record_property("input_kind", pipeline.kind)
    record_property("zone_id", zone_id)
    record_property("observations_read", pipeline.stats.frames_read)
    record_property("frames_with_synthetic_hand", pipeline.stats.frames_with_hand)
    record_property("pinch_starts", pipeline.stats.pinch_starts)
    record_property("pinch_ends", pipeline.stats.pinch_ends)
    record_property("tracking_losses", pipeline.stats.tracking_losses)
    record_property("teach_success", taught["result"]["success"])
    record_property("replay_success", replay["result"]["success"])
    record_property("execution_read_increment", replay["camera_reads_during"])
    record_property("worker_joined", not runtime.session._thread.is_alive())


def test_duplicate_synthetic_timestamp_cannot_select_destination(tmp_path, record_property):
    pipeline = SyntheticInput()
    runtime = new_runtime(tmp_path, pipeline, preview=True)
    try:
        runtime.begin()
        runtime.calibration = Calibration(0, 0, 1, 1)
        feed(runtime, pipeline, (0.28, 0.5), [0.10] * 3 + [0.02] * 3)
        assert runtime.controller.state == TeachingState.SELECT_DESTINATION
        pipeline.hand((0.72, 0.16), 0.02, timestamp_ms=pipeline.timestamp_ms)
        with pytest.raises(ValueError, match="timestamps"):
            runtime.read_input()
        assert runtime.controller.state == TeachingState.SELECT_DESTINATION
        assert runtime.controller.selected_zone is None
        assert pipeline.stats.pinch_starts == 1
        runtime.close_input()  # same explicit failure cleanup performed by the UI
        assert runtime.controller.hover_id is None and not pipeline.active
    finally:
        runtime.close()
    record_property("input_kind", pipeline.kind)
    record_property("duplicate_timestamp_rejected", True)
    record_property("pinch_starts", pipeline.stats.pinch_starts)


def test_loss_during_confirmation_cannot_auto_execute_a_returning_held_pinch(tmp_path, record_property):
    pipeline = SyntheticInput()
    runtime = new_runtime(tmp_path, pipeline, preview=True)
    try:
        runtime.begin()
        runtime.calibration = Calibration(0, 0, 1, 1)
        feed(runtime, pipeline, (0.28, 0.5), [0.10] * 3 + [0.02] * 3 + [0.10] * 3)
        feed(runtime, pipeline, (0.72, 0.16), [0.02] * 3)
        assert runtime.controller.state == TeachingState.CONFIRM
        starts, ends = pipeline.stats.pinch_starts, pipeline.stats.pinch_ends
        pipeline.lost()
        runtime.read_input()
        feed(runtime, pipeline, (0.72, 0.16), [0.02] * 8)
        assert runtime.controller.state == TeachingState.CONFIRM
        assert runtime.executions == []
        assert pipeline.stats.pinch_starts == starts
        assert pipeline.stats.pinch_ends == ends
        assert not runtime.interpreter.armed
    finally:
        runtime.close()
    record_property("input_kind", pipeline.kind)
    record_property("held_reentry_did_not_execute", True)
    record_property("pinch_starts", starts)
    record_property("pinch_ends", ends)
