"""Manual/fake-input orchestration with real DIRECT robot execution.

These checks are explicitly not evidence of a real webcam or human teaching.
"""

import json
from threading import Event
import time

import pytest

pytest.importorskip("pybullet")
pytest.importorskip("pybullet_data")

from mirrorbot.domain.models import Task
from mirrorbot.interaction.runtime import InputStatistics, TeachingRuntime
from mirrorbot.interaction.teaching import TeachingState
from mirrorbot.sim.session import SessionEventKind


def wait_runtime(runtime, predicate, timeout=15):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        runtime.poll()
        if predicate():
            return
        if not runtime.ready and runtime.error:
            pytest.fail(runtime.error)
        time.sleep(0.005)
    pytest.fail(f"Runtime timed out: state={runtime.controller.state}; message={runtime.message}")


def new_runtime(tmp_path, **kwargs):
    return TeachingRuntime(
        gui=False, manual=True,
        task_path=tmp_path / "task.json",
        calibration_path=tmp_path / "calibration.json",
        log_path=tmp_path / "session.json",
        **kwargs,
    )


def select_manual_task(runtime):
    runtime.begin()
    wait_runtime(runtime, lambda: not runtime.session.busy)
    runtime.manual_pointer(0.28, 0.5)
    runtime.manual_pinch()
    assert runtime.controller.state == TeachingState.SELECT_DESTINATION
    runtime.manual_pointer(0.72, 0.5)
    runtime.manual_pinch()
    assert runtime.controller.state == TeachingState.CONFIRM


class FakeInputPipeline:
    kind = "fake_test_input"

    def __init__(self):
        self.stats = InputStatistics()
        self.active = False
        self.opens = 0
        self.closes = 0
        self.read_calls = 0
        self.failure = None

    def open(self):
        self.active = True
        self.opens += 1

    def close(self):
        self.active = False
        self.closes += 1

    def read(self):
        assert self.active, "Fake input was read after close"
        self.read_calls += 1
        if self.failure:
            raise self.failure
        self.stats.frames_read += 1
        return object(), []


def test_manual_teach_save_reset_load_and_hands_free_replay(tmp_path):
    runtime = new_runtime(tmp_path)
    try:
        wait_runtime(runtime, lambda: runtime.ready)
        select_manual_task(runtime)
        runtime.confirm()
        assert runtime.controller.state == TeachingState.EXECUTING
        wait_runtime(runtime, lambda: len(runtime.executions) == 1)
        assert runtime.controller.state == TeachingState.RECORDED
        taught_task = runtime.controller.task
        runtime.save()
        saved = json.loads(runtime.task_path.read_text(encoding="utf-8"))
        assert set(saved) == {"schema_version", "name", "actions"}
        assert saved["schema_version"] == 1
        assert saved["actions"] == [
            {"action": "pick", "object_id": "red_cube"},
            {"action": "place", "zone_id": "zone_B"},
        ]
        assert Task.load(runtime.task_path) == taught_task
        runtime.reset()
        wait_runtime(runtime, lambda: not runtime.session.busy)
        runtime.load()
        assert runtime.controller.task == taught_task
        runtime.confirm(replay=True)
        wait_runtime(runtime, lambda: len(runtime.executions) == 2)
        assert [e["mode"] for e in runtime.executions] == ["teach", "replay"]
        for execution in runtime.executions:
            assert execution["input_source"] == "manual"
            assert execution["camera_reads_during"] == 0
            assert execution["result"]["success"], execution["result"]["failure_reason"]
            assert execution["result"]["released"]
            assert execution["result"]["target_error_m"] <= 0.05
        assert runtime.camera_reads == 0
    finally:
        runtime.close()
    report = json.loads(runtime.log_path.read_text(encoding="utf-8"))
    assert report["input_mode"] == "manual_events_or_mouse"
    assert len(report["executions"]) == 2
    assert report["events"][-1]["event"] == "application_closed"
    assert not runtime.session._thread.is_alive()


def test_real_execution_closes_input_before_submit_and_never_reads_it(tmp_path, monkeypatch):
    pipeline = FakeInputPipeline()
    runtime = new_runtime(tmp_path, input_pipeline=pipeline)
    submitted_after_close = []
    try:
        wait_runtime(runtime, lambda: runtime.ready)
        select_manual_task(runtime)
        runtime.read_input()
        assert pipeline.stats.frames_read == 1
        original_execute = runtime.session.execute

        def execute(task):
            assert not pipeline.active
            assert pipeline.closes >= 1
            submitted_after_close.append(True)
            original_execute(task)

        monkeypatch.setattr(runtime.session, "execute", execute)
        runtime.confirm()
        reads_before = pipeline.read_calls
        # Even an incorrectly reactivated provider cannot be read while the
        # teaching controller is EXECUTING; the state guard is independent.
        pipeline.active = True
        for _ in range(10):
            runtime.read_input()
        pipeline.active = False
        assert pipeline.read_calls == reads_before
        wait_runtime(runtime, lambda: len(runtime.executions) == 1)
        assert submitted_after_close == [True]
        assert runtime.executions[0]["camera_reads_during"] == 0
        assert runtime.executions[0]["result"]["success"]
        assert pipeline.stats.frames_read == 1
    finally:
        runtime.close()


def test_runtime_busy_rejection_stop_then_reset_recovers(tmp_path, monkeypatch):
    runtime = new_runtime(tmp_path)
    reached, resume = Event(), Event()
    original_put = runtime.session.events.put

    def put(event, *args, **kwargs):
        original_put(event, *args, **kwargs)
        if event.kind == SessionEventKind.PROGRESS and event.message.startswith("Step 4/"):
            reached.set()
            if not resume.wait(10):
                raise RuntimeError("Test did not release the runtime progress gate")

    monkeypatch.setattr(runtime.session.events, "put", put)
    try:
        wait_runtime(runtime, lambda: runtime.ready)
        select_manual_task(runtime)
        runtime.confirm()
        assert reached.wait(10)
        with pytest.raises(ValueError, match="Stop"):
            runtime.reset()
        with pytest.raises(ValueError, match="busy"):
            runtime.confirm(replay=True)
        runtime.stop()
        resume.set()
        wait_runtime(runtime, lambda: len(runtime.executions) == 1)
        assert runtime.controller.state == TeachingState.ERROR
        assert "Stopped by application" in runtime.error
        assert not runtime.executions[0]["result"]["released"]
        runtime.reset()
        wait_runtime(runtime, lambda: not runtime.session.busy)
        runtime.confirm(replay=True)
        wait_runtime(runtime, lambda: len(runtime.executions) == 2)
        assert runtime.controller.state == TeachingState.RECORDED
        assert runtime.executions[-1]["result"]["success"]
        assert runtime.executions[-1]["camera_reads_during"] == 0
    finally:
        resume.set()
        runtime.close()


def test_runtime_missing_and_invalid_task_files_report_errors_without_execution(tmp_path):
    runtime = new_runtime(tmp_path)
    try:
        wait_runtime(runtime, lambda: runtime.ready)
        with pytest.raises(FileNotFoundError):
            runtime.load()
        runtime.task_path.write_text("{broken json", encoding="utf-8")
        with pytest.raises(json.JSONDecodeError):
            runtime.load()
        runtime.task_path.write_text('{"schema_version": 99, "name":"bad", "actions":[]}', encoding="utf-8")
        with pytest.raises(ValueError, match="schema"):
            runtime.load()
        assert runtime.controller.state == TeachingState.IDLE
        assert runtime.executions == []
        assert not runtime.session.busy
    finally:
        runtime.close()


def test_runtime_input_failure_propagates_and_close_releases_fake_provider(tmp_path):
    pipeline = FakeInputPipeline()
    runtime = new_runtime(tmp_path, input_pipeline=pipeline)
    try:
        wait_runtime(runtime, lambda: runtime.ready)
        runtime.start_input()
        pipeline.failure = RuntimeError("fake input disconnected")
        with pytest.raises(RuntimeError, match="input disconnected"):
            runtime.read_input()
        assert runtime.executions == []
    finally:
        runtime.close()
    assert not pipeline.active
    assert pipeline.closes >= 1


def test_idle_software_stop_closes_input_and_requires_reset_before_motion(tmp_path):
    pipeline = FakeInputPipeline()
    runtime = new_runtime(tmp_path, input_pipeline=pipeline)
    try:
        wait_runtime(runtime, lambda: runtime.ready)
        select_manual_task(runtime)
        assert pipeline.active
        runtime.stop()
        assert not pipeline.active
        assert runtime.software_stopped
        with pytest.raises(ValueError, match="software stop"):
            runtime.confirm()
        assert runtime.executions == []
        assert runtime.controller.state == TeachingState.CONFIRM  # rejected before starting execution
        runtime.reset()
        wait_runtime(runtime, lambda: not runtime.session.busy and not runtime.software_stopped)
        runtime.confirm(replay=True)
        wait_runtime(runtime, lambda: len(runtime.executions) == 1)
        assert runtime.executions[0]["result"]["success"]
    finally:
        runtime.close()


def test_successful_teaching_auto_saves_and_next_session_restores_for_replay(tmp_path):
    runtime = new_runtime(tmp_path)
    try:
        wait_runtime(runtime, lambda: runtime.ready)
        select_manual_task(runtime)
        runtime.confirm()
        wait_runtime(runtime, lambda: len(runtime.executions) == 1)
        assert runtime.task_path.is_file()  # no explicit Save call was needed
        task = Task.load(runtime.task_path)
        assert task == runtime.controller.task
        assert any(e["event"] == "task_saved" and e.get("automatic") for e in runtime.events)
    finally:
        runtime.close()
    restored = new_runtime(tmp_path)
    try:
        wait_runtime(restored, lambda: restored.ready)
        assert restored.controller.state == TeachingState.RECORDED
        assert restored.controller.task == task
        assert restored.camera_reads == 0
        restored.confirm(replay=True)
        wait_runtime(restored, lambda: len(restored.executions) == 1)
        assert restored.executions[0]["result"]["success"]
        assert restored.executions[0]["camera_reads_during"] == 0
    finally:
        restored.close()


def test_replay_loads_saved_task_after_an_unfinished_new_teaching_session(tmp_path):
    from mirrorbot.domain.models import TaskAction
    saved = Task("previously_taught", (TaskAction("pick", object_id="red_cube"),
                                      TaskAction("place", zone_id="zone_B")))
    saved.save(tmp_path / "task.json")
    runtime = new_runtime(tmp_path)
    try:
        wait_runtime(runtime, lambda: runtime.ready)
        runtime.begin()
        wait_runtime(runtime, lambda: not runtime.session.busy)
        assert runtime.controller.task is None
        assert runtime.controller.state == TeachingState.SELECT_OBJECT
        runtime.confirm(replay=True)
        wait_runtime(runtime, lambda: len(runtime.executions) == 1)
        assert runtime.controller.task == saved
        assert runtime.executions[0]["mode"] == "replay"
        assert runtime.executions[0]["result"]["success"]
        assert runtime.executions[0]["camera_reads_during"] == 0
    finally:
        runtime.close()
