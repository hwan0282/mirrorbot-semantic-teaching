"""Changed reset starts through real DIRECT sessions; no camera or GUI."""

from threading import Event, get_ident
import time

import pytest

pytest.importorskip("pybullet")
pytest.importorskip("pybullet_data")

from mirrorbot.domain.models import Task, TaskAction, Vec3
from mirrorbot.interaction.runtime import HandInput, TeachingRuntime
from mirrorbot.sim.scene import PyBulletScene
from mirrorbot.sim.session import SessionEventKind, SimulationSession


START_A = Vec3(0.57, -0.10, 0.08)
START_B = Vec3(0.50, -0.10, 0.08)


def wait_runtime(runtime, predicate, timeout=20):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        runtime.poll()
        if predicate():
            runtime.poll()
            return
        if runtime.error and not runtime.ready:
            pytest.fail(runtime.error)
        time.sleep(0.005)
    pytest.fail(f"Dynamic runtime timed out: {runtime.message}; {runtime.error}")


def wait_event(session, kind, timeout=15):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        event = session.events.get(timeout=max(0.01, deadline - time.monotonic()))
        if event.kind == SessionEventKind.ERROR:
            pytest.fail(event.traceback_text)
        if event.kind == kind:
            return event
    pytest.fail(f"No {kind} event")


def saved_runtime(tmp_path, *, position=START_A):
    task_path = tmp_path / "saved-task.json"
    Task("same_semantic_task", (
        TaskAction("pick", object_id="red_cube"),
        TaskAction("place", zone_id="zone_B"),
    )).save(task_path)
    return TeachingRuntime(manual=True, gui=False, cube_position=position,
                           task_path=task_path, calibration_path=tmp_path / "calibration.json",
                           log_path=None)


def forbidden_input(*args, **kwargs):
    raise AssertionError("Changed-start replay must not open/read camera input")


def test_session_initial_and_later_resets_use_payload_on_one_physics_thread(monkeypatch):
    reset_calls = []
    original_reset = PyBulletScene.reset

    def reset(world, cube_position=None):
        reset_calls.append((get_ident(), cube_position))
        return original_reset(world, cube_position)

    monkeypatch.setattr(PyBulletScene, "reset", reset)
    session = SimulationSession(gui=False, cube_position=START_A)
    try:
        session.start()
        ready = wait_event(session, SessionEventKind.READY)
        assert ready.scene.objects["red_cube"].x == pytest.approx(START_A.x, abs=0.002)
        assert ready.scene.objects["red_cube"].y == pytest.approx(START_A.y, abs=0.002)
        session.reset(request_id=23, cube_position=START_B)
        changed = wait_event(session, SessionEventKind.RESET)
        assert changed.request_id == 23
        assert changed.scene.objects["red_cube"].x == pytest.approx(START_B.x, abs=0.002)
        # An omitted pose retains this session's configured start.
        while session.busy:
            time.sleep(0.001)
        session.reset(request_id=24)
        repeated = wait_event(session, SessionEventKind.RESET)
        assert repeated.request_id == 24
        assert repeated.scene.objects["red_cube"].x == pytest.approx(START_B.x, abs=0.002)
        assert session.cube_position == START_B
    finally:
        session.close()
    assert {owner for owner, _ in reset_calls} != {get_ident()}
    assert len({owner for owner, _ in reset_calls}) == 1
    assert [position for _, position in reset_calls][-2:] == [START_B, START_B]


def test_same_saved_task_replays_from_two_live_starts_without_camera_or_file_rewrite(tmp_path, monkeypatch):
    monkeypatch.setattr(HandInput, "open", forbidden_input)
    monkeypatch.setattr(HandInput, "read", forbidden_input)
    runtime = saved_runtime(tmp_path)
    original_task = runtime.task_path.read_bytes()
    try:
        wait_runtime(runtime, lambda: runtime.ready)
        runtime.confirm(replay=True)
        wait_runtime(runtime, lambda: len(runtime.executions) == 1 and not runtime.session.busy)
        runtime.reset(cube_position=START_B)
        wait_runtime(runtime, lambda: not runtime.session.busy)
        runtime.confirm(replay=True)
        wait_runtime(runtime, lambda: len(runtime.executions) == 2 and not runtime.session.busy)
        for execution, position in zip(runtime.executions, (START_A, START_B)):
            result = execution["result"]
            assert execution["mode"] == "replay"
            assert execution["camera_reads_during"] == 0
            assert result["success"], result["failure_reason"]
            assert result["start_m"][:2] == pytest.approx([position.x, position.y], abs=0.002)
            assert result["motion_steps"][1]["xyz_m"] == result["start_m"]
            assert result["released"]
            assert result["target_error_m"] <= 0.05
        results = [item["result"] for item in runtime.executions]
        assert results[0]["motion_steps"][1] != results[1]["motion_steps"][1]
        assert results[1]["scene_revision"] > results[0]["scene_revision"]
        assert runtime.camera_reads == 0
        assert runtime.report()["cube_reset_position_m"] == START_B.as_list()
        assert runtime.task_path.read_bytes() == original_task
    finally:
        runtime.close()


def test_busy_position_change_is_rejected_before_config_mutation_then_stop_reset_recovers(tmp_path, monkeypatch):
    runtime = saved_runtime(tmp_path)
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
                raise RuntimeError("Test failed to release dynamic-reset gate")

    monkeypatch.setattr(runtime.session.events, "put", put)
    try:
        wait_runtime(runtime, lambda: runtime.ready)
        runtime.confirm(replay=True)
        assert reached.wait(10)
        with pytest.raises(ValueError, match="Stop"):
            runtime.reset(cube_position=START_B)
        assert runtime.cube_position == START_A
        assert runtime.session.cube_position == START_A
        assert runtime._pending_reset_request is None
        runtime.stop()
        resume.set()
        wait_runtime(runtime, lambda: len(runtime.executions) == 1 and not runtime.session.busy)
        assert runtime.software_stopped
        assert not runtime.executions[0]["result"]["success"]
        runtime.reset(cube_position=START_B)
        wait_runtime(runtime, lambda: not runtime.session.busy and not runtime.software_stopped)
        assert runtime.cube_position == START_B
        runtime.confirm(replay=True)
        wait_runtime(runtime, lambda: len(runtime.executions) == 2 and not runtime.session.busy)
        assert runtime.executions[-1]["result"]["success"]
        assert runtime.executions[-1]["result"]["start_m"][:2] == pytest.approx([START_B.x, START_B.y], abs=0.002)
    finally:
        resume.set()
        runtime.close()


def test_implicit_begin_reset_retains_position_without_clearing_stop(tmp_path):
    runtime = saved_runtime(tmp_path)
    try:
        wait_runtime(runtime, lambda: runtime.ready)
        runtime.stop()
        generation = runtime._stop_generation
        runtime.begin()
        wait_runtime(runtime, lambda: not runtime.session.busy)
        assert runtime.software_stopped
        assert runtime._stop_generation == generation
        assert runtime._pending_reset_request is None
        assert runtime.session.cube_position == START_A
        with pytest.raises(ValueError, match="software stop"):
            runtime.confirm(replay=True)
        runtime.reset(cube_position=START_B)
        wait_runtime(runtime, lambda: not runtime.session.busy and not runtime.software_stopped)
        assert runtime.session.cube_position == START_B
    finally:
        runtime.close()


def test_invalid_reset_does_not_change_position_or_acknowledge_stop(tmp_path):
    runtime = saved_runtime(tmp_path)
    try:
        wait_runtime(runtime, lambda: runtime.ready)
        runtime.stop()
        serial = runtime._reset_request_serial
        with pytest.raises(ValueError, match="footprint"):
            runtime.reset(cube_position=Vec3(1.1, 0, 0.08))
        assert runtime.cube_position == START_A
        assert runtime.session.cube_position == START_A
        assert runtime.software_stopped
        assert runtime._pending_reset_request is None
        assert runtime._reset_request_serial == serial
        assert not runtime.session.busy
    finally:
        runtime.close()


def test_reconnected_session_retains_last_configured_start(tmp_path):
    runtime = saved_runtime(tmp_path, position=START_B)
    try:
        wait_runtime(runtime, lambda: runtime.ready)
        runtime.session.close()
        runtime.poll()
        assert not runtime.ready
        runtime.reset()
        wait_runtime(runtime, lambda: runtime.ready and not runtime.session.busy)
        assert runtime.cube_position == START_B
        assert runtime.session.cube_position == START_B
        runtime.confirm(replay=True)
        wait_runtime(runtime, lambda: len(runtime.executions) == 1 and not runtime.session.busy)
        assert runtime.executions[0]["result"]["success"]
        assert runtime.executions[0]["result"]["start_m"][:2] == pytest.approx([START_B.x, START_B.y], abs=0.002)
    finally:
        runtime.close()
