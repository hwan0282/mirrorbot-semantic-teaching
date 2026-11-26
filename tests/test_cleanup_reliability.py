"""Fault-injected input cleanup plus real DIRECT owner shutdown, not webcam."""

import json
from pathlib import Path
import time
from types import SimpleNamespace

import pytest

from mirrorbot.interaction.runtime import HandInput, InputStatistics, TeachingRuntime


class FaultResource:
    def __init__(self, error=None):
        self.error = error
        self.calls = 0
        self.closed = False

    def close(self):
        self.calls += 1
        if self.error is not None:
            error, self.error = self.error, None
            raise error
        self.closed = True


def test_hand_input_close_attempts_both_resources_and_preserves_errors(record_property):
    capture_error = RuntimeError("capture release failed")
    tracker_error = RuntimeError("tracker release failed")
    capture, tracker = FaultResource(capture_error), FaultResource(tracker_error)
    pipeline = HandInput(0, Path("unused-model.task"))
    pipeline.capture, pipeline.tracker = capture, tracker
    with pytest.raises(RuntimeError) as caught:
        pipeline.close()
    assert caught.value is capture_error
    assert "tracker release failed" in "\n".join(caught.value.__notes__)
    assert capture.calls == tracker.calls == 1
    assert pipeline.capture is capture and pipeline.tracker is tracker
    pipeline.close()
    assert capture.closed and tracker.closed
    assert pipeline.capture is pipeline.tracker is None
    record_property("input_kind", "fault_injected_resources")
    record_property("capture_close_calls", capture.calls)
    record_property("tracker_close_calls", tracker.calls)
    record_property("secondary_error_preserved", True)


def test_open_failure_keeps_original_error_and_releases_partial_resources(monkeypatch, record_property):
    from mirrorbot.perception import capture, mediapipe_tracker

    original = RuntimeError("original acquisition failure")
    capture_resource = FaultResource(RuntimeError("capture cleanup failure"))
    tracker_resource = FaultResource(RuntimeError("tracker cleanup failure"))

    def fail_open():
        raise original

    capture_resource.open = fail_open
    monkeypatch.setattr(capture, "CaptureSource", lambda *args, **kwargs: capture_resource)
    monkeypatch.setattr(mediapipe_tracker, "MediaPipeHandTracker", lambda *args, **kwargs: tracker_resource)
    pipeline = HandInput(0, Path("not-loaded.task"))
    with pytest.raises(RuntimeError) as caught:
        pipeline.open()
    assert caught.value is original
    notes = "\n".join(original.__notes__)
    assert "capture cleanup failure" in notes and "tracker cleanup failure" in notes
    assert capture_resource.calls == tracker_resource.calls == 1
    pipeline.close()
    assert capture_resource.closed and tracker_resource.closed
    record_property("input_kind", "fault_injected_resources")
    record_property("original_open_error_preserved", True)
    record_property("both_cleanup_attempted", True)


class FaultPipeline:
    kind = "fault_injected_input"

    def __init__(self, errors=None, calls=None):
        self.active = False
        self.stats = InputStatistics()
        self.errors = list(errors or [])
        self.calls = calls if calls is not None else []

    def open(self):
        self.active = True

    def close(self):
        self.calls.append("input_close")
        if self.errors:
            raise self.errors.pop(0)
        self.active = False

    def read(self):
        raise AssertionError("Cleanup checks must never acquire real or synthetic frames")


def wait_ready(runtime):
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        runtime.poll()
        if runtime.error and not runtime.ready:
            pytest.fail(runtime.error)
        if runtime.ready:
            return
        time.sleep(0.005)
    pytest.fail("DIRECT owner did not become ready")


def direct_runtime(tmp_path, pipeline=None):
    pytest.importorskip("pybullet")
    pytest.importorskip("pybullet_data")
    return TeachingRuntime(manual=True, gui=False, input_pipeline=pipeline,
                           task_path=tmp_path / "task.json",
                           calibration_path=tmp_path / "calibration.json",
                           log_path=tmp_path / "session.json")


def test_input_close_failure_still_stops_and_joins_real_owner_then_retries(tmp_path, monkeypatch, record_property):
    original = RuntimeError("injected input close failure")
    calls = []
    pipeline = FaultPipeline([original], calls)
    runtime = direct_runtime(tmp_path, pipeline)
    try:
        wait_ready(runtime)
        runtime.start_input()
        original_stop, original_close = runtime.session.stop, runtime.session.close

        def stop():
            calls.append("physics_stop")
            original_stop()

        def close():
            calls.append("physics_close")
            original_close()

        monkeypatch.setattr(runtime.session, "stop", stop)
        monkeypatch.setattr(runtime.session, "close", close)
        with pytest.raises(RuntimeError) as caught:
            runtime.close()
        assert caught.value is original
        assert calls[:3] == ["physics_stop", "input_close", "physics_close"]
        assert not runtime.session._thread.is_alive()
        assert not runtime._closed
        assert runtime.controller.hover_id is None
        assert not runtime.interpreter.armed
        report = json.loads(runtime.log_path.read_text(encoding="utf-8"))
        assert report["events"][-1]["event"] == "application_close_failed"
        assert report["events"][-1]["cleanup_errors"][0]["message"] == str(original)
        assert not any(event["event"] == "application_closed" for event in report["events"])
        runtime.close()
        assert runtime._closed and not pipeline.active
        assert runtime.events[-1]["event"] == "application_closed"
        record_property("input_kind", pipeline.kind)
        record_property("worker_joined", not runtime.session._thread.is_alive())
        record_property("stop_preceded_input_cleanup", calls[0] == "physics_stop")
        record_property("close_retry_succeeded", runtime._closed)
    finally:
        pipeline.errors.clear()
        runtime.close()


def test_failed_physics_close_does_not_latch_closed_or_block_retry(tmp_path, monkeypatch, record_property):
    runtime = direct_runtime(tmp_path)
    original_close = runtime.session.close
    fail = True

    def close():
        nonlocal fail
        if fail:
            fail = False
            raise RuntimeError("injected join failure before native close")
        original_close()

    monkeypatch.setattr(runtime.session, "close", close)
    try:
        wait_ready(runtime)
        with pytest.raises(RuntimeError, match="join failure"):
            runtime.close()
        assert not runtime._closed
        assert runtime.session._stop.is_set()
        assert runtime.session._thread.is_alive()
        assert runtime.events[-1]["event"] == "application_close_failed"
        runtime.close()
        assert runtime._closed and not runtime.session._thread.is_alive()
        record_property("input_kind", "no_input_real_direct")
        record_property("worker_joined", True)
        record_property("close_retry_succeeded", True)
    finally:
        original_close()


def test_failed_final_log_write_is_not_reported_as_successful_close(tmp_path, monkeypatch, record_property):
    runtime = direct_runtime(tmp_path)
    original_flush = runtime.flush_log

    def fail_log():
        raise OSError("injected shutdown log write failure")

    try:
        wait_ready(runtime)
        monkeypatch.setattr(runtime, "flush_log", fail_log)
        with pytest.raises(OSError, match="log write failure"):
            runtime.close()
        assert not runtime._closed
        assert not runtime.session._thread.is_alive()
        assert runtime.events[-1]["event"] == "application_close_failed"
        assert not any(event["event"] == "application_closed" for event in runtime.events)
        monkeypatch.setattr(runtime, "flush_log", original_flush)
        runtime.close()
        assert runtime._closed
        record_property("input_kind", "no_input_real_direct")
        record_property("worker_joined", True)
        record_property("failed_close_not_marked_success", True)
    finally:
        monkeypatch.setattr(runtime, "flush_log", original_flush)
        runtime.close()


def app_args(tmp_path):
    return SimpleNamespace(camera=0, video=None, manual=True, events=None,
                           headless=False, preview_only=False, max_seconds=0,
                           model=tmp_path / "unused.task", task=tmp_path / "task.json",
                           calibration=tmp_path / "calibration.json", log=tmp_path / "session.json")


def test_app_preserves_business_error_and_attempts_window_after_real_shutdown_failure(tmp_path, monkeypatch, record_property):
    from mirrorbot import app

    business = ValueError("original business failure")
    pipeline = FaultPipeline([RuntimeError("injected input cleanup failure")])
    runtime = direct_runtime(tmp_path, pipeline)
    window_closed = []

    class Window:
        def __init__(self, received):
            assert received is runtime

        def loop(self, max_seconds):
            wait_ready(runtime)
            runtime.start_input()
            raise business

        def close(self):
            window_closed.append(True)
            raise RuntimeError("injected window cleanup failure")

    monkeypatch.setattr(app, "_prepare_desktop_dependencies", lambda: None)
    monkeypatch.setattr(app, "TeachingRuntime", lambda **kwargs: runtime)
    monkeypatch.setattr(app, "DesktopWindow", Window)
    try:
        with pytest.raises(ValueError) as caught:
            app.run_app(app_args(tmp_path))
        assert caught.value is business
        assert window_closed == [True]
        assert not runtime.session._thread.is_alive()
        notes = "\n".join(business.__notes__)
        assert "input cleanup failure" in notes and "window cleanup failure" in notes
        assert any(event["event"] == "application_close_failed" for event in runtime.events)
        assert runtime.events[-1]["event"] == "application_cleanup_error"
        logged = json.loads(runtime.log_path.read_text(encoding="utf-8"))["events"][-1]
        assert "input cleanup failure" in logged["cleanup_errors"][0]["message"]
        assert "window cleanup failure" in logged["cleanup_errors"][1]["message"]
        record_property("input_kind", pipeline.kind)
        record_property("worker_joined", True)
        record_property("window_cleanup_attempted", True)
        record_property("original_business_error_preserved", True)
    finally:
        pipeline.errors.clear()
        runtime.close()


def test_app_normal_return_still_exposes_primary_cleanup_error_and_closes_window(tmp_path, monkeypatch, record_property):
    from mirrorbot import app

    cleanup = RuntimeError("first runtime cleanup failure")
    calls = []

    class Runtime:
        def __init__(self, **kwargs):
            pass

        def close(self):
            calls.append("runtime_close")
            raise cleanup

    class Window:
        def __init__(self, runtime):
            pass

        def loop(self, max_seconds):
            return 0

        def close(self):
            calls.append("window_close")
            raise RuntimeError("secondary window cleanup failure")

    monkeypatch.setattr(app, "_prepare_desktop_dependencies", lambda: None)
    monkeypatch.setattr(app, "TeachingRuntime", Runtime)
    monkeypatch.setattr(app, "DesktopWindow", Window)
    with pytest.raises(RuntimeError) as caught:
        app.run_app(app_args(tmp_path))
    assert caught.value is cleanup
    assert calls == ["runtime_close", "window_close"]
    assert "secondary window cleanup failure" in "\n".join(cleanup.__notes__)
    record_property("input_kind", "fault_injected_resources")
    record_property("window_cleanup_attempted", True)
    record_property("cleanup_error_not_swallowed", True)


def test_desktop_read_error_remains_primary_when_input_cleanup_also_fails(record_property):
    from mirrorbot.app import DesktopWindow

    original = RuntimeError("original input read failure")
    events = []

    def read():
        raise original

    def close_input():
        raise OSError("secondary input release failure")

    runtime = SimpleNamespace(preview_only=True, start_input=lambda: None, poll=lambda: None,
                              read_input=read, close_input=close_input,
                              record=lambda kind, **details: events.append((kind, details)), error=None)
    window = DesktopWindow.__new__(DesktopWindow)
    window.runtime = runtime
    window.quit = False
    window._started = time.monotonic()
    # The error occurs before any native window operation or render call.
    with pytest.raises(RuntimeError) as caught:
        window.loop()
    assert caught.value is original
    assert "secondary input release failure" in "\n".join(original.__notes__)
    assert runtime.error == "original input read failure"
    assert events[0][0] == "input_error"
    assert events[0][1]["message"] == "original input read failure"
    assert events[0][1]["cleanup_errors"][0]["message"] == "secondary input release failure"
    record_property("input_kind", "fault_injected_resources")
    record_property("original_read_error_preserved", True)


def test_capture_adapter_preserves_failed_native_handle_for_real_retry(record_property):
    from mirrorbot.perception.capture import CaptureSource

    class NativeCapture:
        def __init__(self):
            self.release_calls = 0
            self.opened = True

        def isOpened(self):
            return self.opened

        def release(self):
            self.release_calls += 1
            if self.release_calls == 1:
                raise RuntimeError("injected native capture release failure")
            self.opened = False

    native = NativeCapture()
    adapter = CaptureSource(0)
    adapter._capture = native  # fake native handle; no VideoCapture constructor
    with pytest.raises(RuntimeError, match="native capture release failure"):
        adapter.close()
    assert adapter._capture is native and adapter.is_open
    adapter.close()
    assert adapter._capture is None and not adapter.is_open
    adapter.close()
    assert native.release_calls == 2
    record_property("input_kind", "fault_injected_native_handle")
    record_property("native_release_calls", native.release_calls)
    record_property("failed_handle_retried", True)


def test_tracker_adapter_preserves_failed_native_handle_for_real_retry(record_property):
    from mirrorbot.perception.mediapipe_tracker import Handedness, MediaPipeHandTracker

    native = FaultResource(RuntimeError("injected native landmarker close failure"))
    adapter = MediaPipeHandTracker.__new__(MediaPipeHandTracker)
    adapter._landmarker = native  # no MediaPipe SDK/model constructor
    adapter.latest_handedness = [Handedness("Left", 0.9)]
    with pytest.raises(RuntimeError, match="native landmarker close failure"):
        adapter.close()
    assert adapter._landmarker is native
    assert adapter.latest_handedness
    adapter.close()
    assert adapter._landmarker is None and adapter.latest_handedness == []
    adapter.close()
    assert native.closed and native.calls == 2
    record_property("input_kind", "fault_injected_native_handle")
    record_property("native_close_calls", native.calls)
    record_property("failed_handle_retried", True)


def test_partial_input_close_is_inactive_and_reopen_retries_before_recovery(monkeypatch, record_property):
    from mirrorbot.perception import capture, mediapipe_tracker

    class Capture:
        def __init__(self, fail_close=False):
            self.is_open = False
            self.fail_close = fail_close
            self.close_calls = 0
            self.read_calls = 0
            self.frame = object()

        def open(self):
            self.is_open = True
            return self

        def read(self):
            assert self.is_open
            self.read_calls += 1
            return self.frame, self.read_calls

        def close(self):
            self.close_calls += 1
            if self.fail_close:
                self.fail_close = False
                raise RuntimeError("first partial capture release failure")
            self.is_open = False

    class Tracker(FaultResource):
        def __init__(self):
            super().__init__()
            self.detect_calls = 0

        def detect(self, frame, timestamp):
            assert not self.closed
            self.detect_calls += 1
            return []

    old_capture, new_capture = Capture(fail_close=True), Capture()
    old_tracker, new_tracker = Tracker(), Tracker()
    captures, trackers = iter((old_capture, new_capture)), iter((old_tracker, new_tracker))
    monkeypatch.setattr(capture, "CaptureSource", lambda *args, **kwargs: next(captures))
    monkeypatch.setattr(mediapipe_tracker, "MediaPipeHandTracker", lambda *args, **kwargs: next(trackers))
    pipeline = HandInput(0, Path("fake-factory-model.task"))
    try:
        pipeline.open()
        assert pipeline.active
        with pytest.raises(RuntimeError, match="partial capture release failure"):
            pipeline.close()
        assert pipeline.capture is old_capture and old_capture.is_open
        assert pipeline.tracker is None and old_tracker.closed
        assert not pipeline.active
        assert pipeline.read() is None
        assert old_capture.read_calls == 0
        pipeline.open()
        assert old_capture.close_calls == 2 and not old_capture.is_open
        assert old_tracker.calls == 1
        assert pipeline.capture is new_capture and pipeline.tracker is new_tracker
        assert pipeline.active
        assert pipeline.read() == (new_capture.frame, [])
        assert new_capture.read_calls == new_tracker.detect_calls == 1
        assert pipeline.stats.frames_read == 1
    finally:
        pipeline.close()
    assert not pipeline.active
    assert new_capture.close_calls == new_tracker.calls == 1
    record_property("input_kind", "fault_injected_resources")
    record_property("partial_input_read_is_inactive", True)
    record_property("open_retried_residual_capture", True)
    record_property("recovered_input_read", True)
