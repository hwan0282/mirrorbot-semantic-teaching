"""Scene-driven A/B teaching and saved replay on real DIRECT, never webcam."""

from dataclasses import replace
import json
from queue import Empty
from threading import Event
import time

import pytest

pytest.importorskip("pybullet")
pytest.importorskip("pybullet_data")

from mirrorbot.domain.models import Task, TaskAction, Vec3
from mirrorbot.domain.scene_definition import DEFAULT_SCENE, SceneDefinition
from mirrorbot.interaction.runtime import HandInput, TeachingRuntime
from mirrorbot.interaction.teaching import TeachingState
from mirrorbot.sim.session import SessionEventKind, SimulationSession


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
    pytest.fail(f"Scene runtime timed out: {runtime.message}; {runtime.error}")


def make_runtime(tmp_path, definition=DEFAULT_SCENE):
    return TeachingRuntime(manual=True, gui=False, scene_definition=definition,
                           task_path=tmp_path / "task.json",
                           calibration_path=tmp_path / "calibration.json",
                           log_path=tmp_path / "session.json")


def task_for(zone):
    return Task("saved_scene_task", (TaskAction("pick", object_id="red_cube"),
                                    TaskAction("place", zone_id=zone)))


def select(runtime, zone):
    runtime.begin()
    wait(runtime, lambda: not runtime.session.busy)
    runtime.manual_pointer(0.28, 0.5)
    runtime.manual_pinch()
    target = next(target for target in runtime.controller.targets if target.target_id == zone)
    runtime.manual_pointer(*target.center)
    runtime.manual_pinch()
    assert runtime.controller.state == TeachingState.CONFIRM
    assert runtime.controller.selected_zone == zone


@pytest.fixture(autouse=True)
def never_construct_a_camera(monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("Manual scene tests must not create a camera pipeline")
    monkeypatch.setattr(HandInput, "__init__", forbidden)


@pytest.mark.parametrize("zone", ["zone_A", "zone_B"])
def test_scene_teach_autosave_restore_and_changed_start_replay(tmp_path, zone):
    runtime = make_runtime(tmp_path)
    try:
        wait(runtime, lambda: runtime.ready)
        select(runtime, zone)
        runtime.confirm()
        wait(runtime, lambda: len(runtime.executions) == 1 and not runtime.session.busy)
        result = runtime.executions[0]["result"]
        assert result["success"], result["failure_reason"]
        assert result["target_zone_id"] == zone
        assert result["target_m"] == DEFAULT_SCENE.destination(zone).center.as_list()
        assert runtime.controller.task.name == "gesture_taught_task"
        assert Task.load(runtime.task_path).actions[1].zone_id == zone
        saved_bytes = runtime.task_path.read_bytes()
    finally:
        runtime.close()

    restored = make_runtime(tmp_path)
    try:
        # The same definition is installed before READY, so A is not rejected
        # by an old B-only default during startup restoration.
        assert restored.controller.state == TeachingState.RECORDED
        assert restored.controller.selected_zone == zone
        assert restored.controller.scene_definition is restored.scene_definition
        assert restored.session.scene_definition is restored.scene_definition
        wait(restored, lambda: restored.ready)
        restored.reset(cube_position=Vec3(0.50, -0.10, 0.08))
        wait(restored, lambda: not restored.session.busy)
        restored.confirm(replay=True)
        wait(restored, lambda: len(restored.executions) == 1 and not restored.session.busy)
        execution = restored.executions[0]
        assert execution["result"]["success"], execution["result"]["failure_reason"]
        assert execution["result"]["target_zone_id"] == zone
        assert execution["result"]["target_m"] == DEFAULT_SCENE.destination(zone).center.as_list()
        assert execution["result"]["start_m"][:2] == pytest.approx([0.50, -0.10], abs=0.002)
        assert execution["camera_reads_before"] == execution["camera_reads_after"] == 0
        assert restored.task_path.read_bytes() == saved_bytes
        assert restored.report()["scene_definition"] == DEFAULT_SCENE.as_dict()
    finally:
        restored.close()


def test_injected_definition_survives_reconnect_and_loads_its_own_ids(tmp_path):
    destination = replace(DEFAULT_SCENE.destination("zone_A"), zone_id="custom_bin", label="甲收纳箱")
    definition = SceneDefinition((destination,), object_label="配置方块")
    task_for("custom_bin").save(tmp_path / "task.json")
    runtime = make_runtime(tmp_path, definition)
    try:
        assert runtime.controller.selected_zone == "custom_bin"
        wait(runtime, lambda: runtime.ready)
        runtime.session.close()
        runtime.poll()
        assert not runtime.ready
        runtime.reset(cube_position=Vec3(0.57, -0.05, 0.08))
        wait(runtime, lambda: runtime.ready and not runtime.session.busy)
        assert runtime.session.scene_definition is definition
        runtime.confirm(replay=True)
        wait(runtime, lambda: len(runtime.executions) == 1 and not runtime.session.busy)
        result = runtime.executions[0]["result"]
        assert result["success"], result["failure_reason"]
        assert result["target_zone_id"] == "custom_bin"
        assert result["target_m"] == destination.center.as_list()
        assert runtime.camera_reads == 0
        assert runtime.report()["scene_definition"] == definition.as_dict()
    finally:
        runtime.close()


def test_unknown_loaded_ids_do_not_replace_task_or_overwrite_source_file(tmp_path):
    task_for("zone_A").save(tmp_path / "task.json")
    runtime = make_runtime(tmp_path)
    try:
        wait(runtime, lambda: runtime.ready)
        original_task = runtime.controller.task
        runtime.task_path.write_text(json.dumps(task_for("not_in_scene").as_dict()), encoding="utf-8")
        unknown_bytes = runtime.task_path.read_bytes()
        with pytest.raises(ValueError, match="Unknown zone"):
            runtime.load()
        assert runtime.controller.task is original_task
        assert runtime.controller.selected_zone == "zone_A"
        assert runtime.task_path.read_bytes() == unknown_bytes
        assert runtime.executions == []
        assert not runtime.session.busy
    finally:
        runtime.close()


def test_a_replay_busy_stop_and_dynamic_reset_preserve_camera_and_task(tmp_path, monkeypatch):
    task_for("zone_A").save(tmp_path / "task.json")
    runtime = make_runtime(tmp_path)
    before = runtime.task_path.read_bytes()
    reached, resume = Event(), Event()
    original_put = runtime.session.events.put
    blocked_once = False

    def put(event, *args, **kwargs):
        nonlocal blocked_once
        original_put(event, *args, **kwargs)
        if (not blocked_once and event.kind == SessionEventKind.PROGRESS
                and event.message.startswith("Step 4/")):
            blocked_once = True
            reached.set()
            if not resume.wait(10):
                raise RuntimeError("Test did not release A replay gate")

    monkeypatch.setattr(runtime.session.events, "put", put)
    try:
        wait(runtime, lambda: runtime.ready)
        runtime.confirm(replay=True)
        assert reached.wait(10)
        with pytest.raises(ValueError, match="Stop"):
            runtime.reset(cube_position=Vec3(0.50, -0.1, 0.08))
        assert runtime.cube_position is None
        runtime.stop()
        resume.set()
        wait(runtime, lambda: len(runtime.executions) == 1 and not runtime.session.busy)
        assert runtime.software_stopped
        with pytest.raises(ValueError, match="software stop"):
            runtime.confirm(replay=True)
        runtime.reset(cube_position=Vec3(0.50, -0.10, 0.08))
        wait(runtime, lambda: not runtime.session.busy and not runtime.software_stopped)
        runtime.confirm(replay=True)
        wait(runtime, lambda: len(runtime.executions) == 2 and not runtime.session.busy)
        assert runtime.executions[-1]["result"]["success"]
        assert runtime.executions[-1]["result"]["target_zone_id"] == "zone_A"
        assert runtime.executions[-1]["camera_reads_during"] == 0
        assert runtime.task_path.read_bytes() == before
    finally:
        resume.set()
        runtime.close()


def test_session_unknown_ids_are_rejected_before_submit_without_clearing_stop():
    definition = SceneDefinition((DEFAULT_SCENE.destination("zone_B"),))
    position = Vec3(0.57, -0.10, 0.08)
    session = SimulationSession(gui=False, cube_position=position, scene_definition=definition)

    def next_event(kind):
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            event = session.events.get(timeout=max(0.01, deadline - time.monotonic()))
            if event.kind == SessionEventKind.ERROR:
                pytest.fail(event.traceback_text)
            if event.kind == kind:
                return event
        pytest.fail(f"Missing {kind} event")

    try:
        session.start()
        next_event(SessionEventKind.READY)
        session.stop()
        invalid = [
            Task("unknown_object", (TaskAction("pick", object_id="other_cube"),
                                     TaskAction("place", zone_id="zone_B"))),
            task_for("unknown_zone"),
            task_for("zone_A"),  # Present in DEFAULT_SCENE, absent in this scene.
        ]
        for task in invalid:
            with pytest.raises(ValueError, match="Unknown"):
                session.execute(task)
            assert session._stop.is_set()
            assert session._ready.is_set()
            assert not session.busy
            assert session._thread.is_alive()
            assert session.cube_position == position
            assert session.scene_definition is definition
            with pytest.raises(Empty):
                session.events.get_nowait()
        session.reset(request_id=17)
        reset = next_event(SessionEventKind.RESET)
        assert reset.request_id == 17
        while session.busy:
            time.sleep(0.001)
        assert not session._stop.is_set()
        session.execute(task_for("zone_B"))
        finished = next_event(SessionEventKind.FINISHED)
        assert finished.result.success, finished.result.failure_reason
        assert finished.result.target_zone_id == "zone_B"
    finally:
        session.close()
    assert not session._thread.is_alive()
