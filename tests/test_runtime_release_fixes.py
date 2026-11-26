"""Release regressions: real DIRECT and fault resources, never a camera."""

import json
from pathlib import Path
import time

import pytest

from mirrorbot.domain.models import Task, TaskAction
from mirrorbot.interaction import runtime as runtime_module
from mirrorbot.interaction.runtime import HandInput, InputStatistics, TeachingRuntime
from mirrorbot.interaction.teaching import Calibration, TeachingState


class FaultInput:
    kind = "fault_injected_resources"

    def __init__(self, error=None):
        self.stats = InputStatistics()
        self.active = True
        self.error = error
        self.closes = 0

    def open(self):
        self.active = True

    def close(self):
        self.closes += 1
        if self.error is not None:
            error, self.error = self.error, None
            raise error
        self.active = False

    def read(self):
        raise AssertionError("No camera or frames may be acquired by release-fix checks")


@pytest.fixture(autouse=True)
def never_construct_real_input(monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("Release-fix tests never construct a real camera/SDK")
    monkeypatch.setattr(HandInput, "__init__", forbidden)


def saved_task():
    return Task("release_fix_task", (TaskAction("pick", object_id="red_cube"),
                                     TaskAction("place", zone_id="zone_B")))


def make_runtime(tmp_path, **kwargs):
    pytest.importorskip("pybullet")
    return TeachingRuntime(manual=True, gui=False, task_path=tmp_path / "task.json",
                           calibration_path=tmp_path / "calibration.json",
                           log_path=tmp_path / "session.json", **kwargs)


def wait(runtime, predicate, timeout=25):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        runtime.poll()
        if predicate():
            runtime.poll()
            return
        if runtime.error and not runtime.ready:
            pytest.fail(runtime.error)
        time.sleep(.005)
    pytest.fail(f"Timed out: {runtime.controller.state}; {runtime.message}; {runtime.error}")


@pytest.mark.parametrize("stop_also_fails", [False, True], ids=["close-only", "close-and-stop"])
@pytest.mark.parametrize("recovery", ["direct-reset", "stop-reset"])
def test_input_close_failure_submits_nothing_and_reset_recovers_real_execution(tmp_path, monkeypatch, stop_also_fails, recovery):
    original = RuntimeError("injected capture close failure")
    original.add_note("tracker secondary failure retained from adapter")
    pipeline = FaultInput(original)
    saved_task().save(tmp_path / "task.json")
    runtime = make_runtime(tmp_path, input_pipeline=pipeline)
    submitted = []
    real_execute, real_stop = runtime.session.execute, runtime.session.stop

    def execute(task):
        submitted.append(task)
        return real_execute(task)

    stop_failure = RuntimeError("injected stop notification failure")

    def stop():
        nonlocal stop_failure
        real_stop()
        if stop_also_fails and stop_failure is not None:
            failure, stop_failure = stop_failure, None
            raise failure

    monkeypatch.setattr(runtime.session, "execute", execute)
    monkeypatch.setattr(runtime.session, "stop", stop)
    try:
        wait(runtime, lambda: runtime.ready)
        with pytest.raises(RuntimeError) as caught:
            runtime.confirm()
        assert caught.value is original
        assert runtime.controller.state == TeachingState.ERROR
        assert runtime.controller.task == saved_task()
        assert runtime.software_stopped
        assert runtime.session._stop.is_set()
        assert not runtime.session.busy
        assert submitted == [] and runtime.executions == []
        assert not any(event["event"] == "execution_started" for event in runtime.events)
        notes = "\n".join(original.__notes__)
        assert "tracker secondary failure" in notes
        if stop_also_fails:
            assert "stop notification failure" in notes
        runtime.read_input()  # retained input may still report active after a failed release
        if recovery == "stop-reset":
            stopped_generation = runtime._stop_generation
            runtime.stop()  # the public Stop action must remain usable after the close failure
            assert runtime._stop_generation == stopped_generation + 1
            assert runtime.software_stopped and runtime.session._stop.is_set()
            assert runtime.controller.state == TeachingState.ERROR
            assert runtime.controller.task == saved_task()
            assert not runtime.session.busy and not pipeline.active
            assert submitted == [] and runtime.executions == []
        with pytest.raises(ValueError, match="Reset Scene"):
            runtime.confirm()
        runtime.reset()
        wait(runtime, lambda: not runtime.session.busy and not runtime.software_stopped)
        assert runtime.error is None
        runtime.read_input()
        assert not pipeline.active
        runtime.confirm()
        wait(runtime, lambda: len(runtime.executions) == 1)
        result = runtime.executions[0]
        assert submitted == [saved_task()]
        assert result["result"]["success"] and result["result"]["released"]
        assert result["camera_reads_during"] == 0
        assert runtime.controller.state == TeachingState.RECORDED
        rejected = next(event for event in runtime.events if event["event"] == "execution_rejected")
        assert rejected["reason"] == "input_close_failed"
        assert "tracker secondary failure" in "\n".join(rejected["error_notes"])
    finally:
        runtime.close()
    assert not runtime.session._thread.is_alive()


@pytest.mark.parametrize("contents", [b'{"x_min":', b'{"unexpected": true}', b'\xff\xfe'],
                         ids=["broken-json", "wrong-structure", "invalid-utf8"])
def test_invalid_calibration_starts_direct_with_defaults_warning_and_unchanged_file(tmp_path, capsys, contents):
    path = tmp_path / "calibration.json"
    path.write_bytes(contents)
    runtime = make_runtime(tmp_path)
    try:
        wait(runtime, lambda: runtime.ready)
        assert runtime.calibration == Calibration()
        assert runtime.calibration_warning
        assert runtime.error is None
        assert path.read_bytes() == contents
        warning = next(event for event in runtime.events if event["event"] == "calibration_load_warning")
        assert warning["path"] == str(path)
        assert warning["fallback_bounds"] == Calibration().as_dict()
        assert "WARNING:" in capsys.readouterr().err
        assert "calibration" in runtime.message.lower()
    finally:
        runtime.close()
    log = json.loads(runtime.log_path.read_text(encoding="utf-8"))
    assert log["calibration_warning"]
    assert any(event["event"] == "calibration_load_warning" for event in log["events"])
    assert path.read_bytes() == contents
    assert not runtime.session._thread.is_alive()


def test_direct_reset_after_close_failure_never_reads_retained_input(tmp_path):
    pipeline = FaultInput(RuntimeError("injected close failure before direct Reset"))
    saved_task().save(tmp_path / "task.json")
    runtime = make_runtime(tmp_path, input_pipeline=pipeline)
    try:
        wait(runtime, lambda: runtime.ready)
        with pytest.raises(RuntimeError, match="close failure"):
            runtime.confirm()
        assert pipeline.active and runtime.software_stopped
        assert runtime.executions == []
        runtime.reset()  # intentionally no public Stop to release the failed input first
        wait(runtime, lambda: not runtime.session.busy and not runtime.software_stopped)
        assert runtime.error is None
        runtime.read_input()
        assert not pipeline.active
        assert runtime.executions == []
    finally:
        runtime.close()
    assert not runtime.session._thread.is_alive()


def test_direct_reset_keeps_stop_and_rejects_submit_if_input_close_fails_again_then_recovers(tmp_path, monkeypatch):
    pipeline = FaultInput(RuntimeError("first input release failure"))
    saved_task().save(tmp_path / "task.json")
    runtime = make_runtime(tmp_path, input_pipeline=pipeline)
    reset_requests = []
    submitted = []
    real_reset, real_execute = runtime.session.reset, runtime.session.execute

    def reset(**kwargs):
        reset_requests.append(kwargs)
        return real_reset(**kwargs)

    def execute(task):
        submitted.append(task)
        return real_execute(task)

    monkeypatch.setattr(runtime.session, "reset", reset)
    monkeypatch.setattr(runtime.session, "execute", execute)
    try:
        wait(runtime, lambda: runtime.ready)
        with pytest.raises(RuntimeError, match="first input release"):
            runtime.confirm()
        retry_failure = RuntimeError("retry input release still failed")
        retry_failure.add_note("native tracker remains owned for another retry")
        pipeline.error = retry_failure
        with pytest.raises(RuntimeError) as caught:
            runtime.reset()
        assert caught.value is retry_failure
        assert runtime.software_stopped and runtime.session._stop.is_set()
        assert runtime.controller.state == TeachingState.ERROR
        assert pipeline.active and not runtime.session.busy
        assert reset_requests == [] and submitted == [] and runtime.executions == []
        assert runtime._pending_reset_request is None
        runtime.read_input()
        rejected = next(event for event in runtime.events if event["event"] == "reset_rejected")
        assert rejected["reason"] == "input_close_failed"
        assert "native tracker remains" in "\n".join(rejected["error_notes"])
        with pytest.raises(ValueError, match="Reset Scene"):
            runtime.confirm()
        runtime.reset()
        wait(runtime, lambda: not runtime.session.busy and not runtime.software_stopped)
        assert runtime.error is None
        assert len(reset_requests) == 1 and not pipeline.active
        runtime.read_input()
        runtime.confirm()
        wait(runtime, lambda: len(runtime.executions) == 1)
        assert submitted == [saved_task()]
        assert runtime.executions[0]["result"]["success"]
        assert runtime.executions[0]["result"]["released"]
        assert runtime.executions[0]["camera_reads_during"] == 0
    finally:
        runtime.close()
    assert not runtime.session._thread.is_alive()


@pytest.mark.parametrize("message", ["Input cleanup failed; Reset not submitted. Retry after input cleanup.",
                                     "Input cleanup failed before reset: retry input release still failed"])
def test_reset_cleanup_error_explains_that_reset_was_not_submitted(message):
    from mirrorbot.interaction.ui_text import chinese

    translated = chinese(message)
    assert "资源仍未关闭" in translated
    assert "重置尚未提交" in translated
    assert "重试重置" in translated


def preview_runtime(tmp_path):
    return TeachingRuntime(manual=False, preview_only=True, input_pipeline=FaultInput(),
                           task_path=tmp_path / "task.json", calibration_path=tmp_path / "calibration.json",
                           log_path=None, clock=lambda: 10.)


def finish_sampling(runtime):
    runtime.calibration_stage = "sampling"
    runtime._calibration_deadline = 5.
    runtime._calibration_points = [(.2, .2), (.8, .8)] * 10
    runtime.poll()


def test_calibration_replace_failure_preserves_previous_file_and_bounds_and_cleans_temp(tmp_path, monkeypatch):
    path = tmp_path / "calibration.json"
    previous = Calibration(.1, .15, .85, .9)
    original = (json.dumps(previous.as_dict(), separators=(",", ":")) + "\r\n").encode()
    path.write_bytes(original)
    runtime = preview_runtime(tmp_path)
    actual_replace = Path.replace
    attempted = []

    def fail_replace(self, target):
        if Path(target) == path:
            attempted.append(self)
            assert path.read_bytes() == original
            raise OSError("injected calibration replace failure")
        return actual_replace(self, target)

    monkeypatch.setattr(Path, "replace", fail_replace)
    try:
        finish_sampling(runtime)
        assert runtime.calibration == previous
        assert path.read_bytes() == original
        assert "replace failure" in runtime.error
        assert len(attempted) == 1
        assert not attempted[0].exists()
        assert runtime.calibration_stage is None
        assert not any(event["event"] == "calibration_saved" for event in runtime.events)
        assert runtime.events[-1]["event"] == "calibration_failed"
    finally:
        runtime.close()


def test_successful_calibration_atomically_replaces_and_never_touches_old_fixed_temp_name(tmp_path, monkeypatch):
    path = tmp_path / "calibration.json"
    path.write_text(json.dumps(Calibration().as_dict()), encoding="utf-8")
    occupied = tmp_path / "calibration.json.tmp"
    saved_task().save(occupied)
    occupied_bytes = occupied.read_bytes()
    runtime = preview_runtime(tmp_path)
    actual_replace = Path.replace
    committed = []

    def replace(self, target):
        if Path(target) == path:
            committed.append(self)
            assert self != occupied and self.parent == path.parent
            assert Calibration.from_dict(json.loads(self.read_text(encoding="utf-8"))) == Calibration(.2, .2, .8, .8)
        return actual_replace(self, target)

    monkeypatch.setattr(Path, "replace", replace)
    try:
        finish_sampling(runtime)
        assert committed and not committed[0].exists()
        assert runtime.calibration == Calibration(.2, .2, .8, .8)
        assert Calibration.from_dict(json.loads(path.read_text())) == runtime.calibration
        assert occupied.read_bytes() == occupied_bytes
        assert runtime.error is None
    finally:
        runtime.close()


def test_interrupted_calibration_temp_write_keeps_original_and_removes_partial_temp(tmp_path, monkeypatch):
    path = tmp_path / "calibration.json"
    previous = Calibration(.1, .15, .85, .9)
    original = json.dumps(previous.as_dict()).encode()
    path.write_bytes(original)
    runtime = preview_runtime(tmp_path)
    real_temporary = runtime_module.NamedTemporaryFile
    created = []

    class InterruptedWrite:
        def __init__(self, resource):
            self.resource = resource
            self.name = resource.name

        def __enter__(self):
            self.resource.__enter__()
            return self

        def __exit__(self, *args):
            return self.resource.__exit__(*args)

        def write(self, document):
            self.resource.write(document[:9])
            self.resource.flush()
            assert path.read_bytes() == original
            raise OSError("injected interruption during calibration temp write")

    def temporary(*args, **kwargs):
        resource = real_temporary(*args, **kwargs)
        created.append(Path(resource.name))
        return InterruptedWrite(resource)

    monkeypatch.setattr(runtime_module, "NamedTemporaryFile", temporary)
    try:
        finish_sampling(runtime)
        assert created and not created[0].exists()
        assert path.read_bytes() == original
        assert runtime.calibration == previous
        assert "interruption" in runtime.error
        assert runtime.events[-1]["event"] == "calibration_failed"
        assert not any(event["event"] == "calibration_saved" for event in runtime.events)
    finally:
        runtime.close()


def test_valid_task_misused_as_calibration_is_still_rejected_before_physics(tmp_path, monkeypatch):
    from mirrorbot.sim.session import SimulationSession

    def forbidden(*args, **kwargs):
        raise AssertionError("Role validation must precede physics startup")
    monkeypatch.setattr(SimulationSession, "__init__", forbidden)
    path = tmp_path / "calibration.json"
    saved_task().save(path)
    original = path.read_bytes()
    with pytest.raises(ValueError):
        make_runtime(tmp_path)
    assert path.read_bytes() == original
