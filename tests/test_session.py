"""Real DIRECT sessions; thread gates make stop/race checks deterministic."""

from queue import Empty
from threading import Event
import time

import pytest

pytest.importorskip("pybullet")
pytest.importorskip("pybullet_data")

from mirrorbot.domain.models import Task, TaskAction
from mirrorbot.sim.scene import CUBE_HALF_EXTENT, TABLE_TOP_Z
from mirrorbot.sim.session import SessionEventKind, SimulationSession


def task():
    return Task("session_test", (TaskAction("pick", object_id="red_cube"),
                                 TaskAction("place", zone_id="zone_B")))


def wait_event(session, kind, timeout=15):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            event = session.events.get(timeout=min(0.1, max(0.001, deadline - time.monotonic())))
        except Empty:
            continue
        assert event.kind != SessionEventKind.ERROR, event.traceback_text or event.message
        if event.kind == kind:
            return event
    pytest.fail(f"Timed out waiting for {kind}; busy={session.busy}")


def gate_progress(monkeypatch, session, *, step=1):
    reached, resume = Event(), Event()
    original_put = session.events.put

    def put(event, *args, **kwargs):
        original_put(event, *args, **kwargs)
        if event.kind == SessionEventKind.PROGRESS and event.message.startswith(f"Step {step}/"):
            reached.set()
            if not resume.wait(10):
                raise RuntimeError("Test did not release the physics-thread progress gate")

    monkeypatch.setattr(session.events, "put", put)
    return reached, resume


def test_session_ready_reset_real_execution_and_close_cleanup():
    session = SimulationSession(gui=False)
    with session:
        ready = wait_event(session, SessionEventKind.READY)
        assert ready.scene.objects["red_cube"].z == pytest.approx(TABLE_TOP_Z + CUBE_HALF_EXTENT, abs=0.002)
        assert not session.busy
        with pytest.raises(RuntimeError, match="already started"):
            session.start()
        session.reset()
        reset = wait_event(session, SessionEventKind.RESET)
        assert reset.scene.objects["red_cube"].x == pytest.approx(0.57, abs=0.002)
        session.execute(task())
        finished = wait_event(session, SessionEventKind.FINISHED)
        assert finished.result.success, finished.result.failure_reason
        assert finished.result.target_error_m <= 0.05
        assert finished.result.released
        assert finished.result.max_lift_m >= 0.10
        actual = finished.scene.objects["red_cube"]
        target = finished.scene.zones["zone_B"]
        assert actual.x == pytest.approx(target.x, abs=0.005)
        assert actual.y == pytest.approx(target.y, abs=0.005)
        assert not session.busy
    assert not session._thread.is_alive()
    wait_event(session, SessionEventKind.CLOSED)
    session.close()
    with pytest.raises(RuntimeError, match="not ready"):
        session.execute(task())


def test_session_rejects_busy_commands_stops_and_reset_recovers(monkeypatch):
    session = SimulationSession(gui=False)
    reached, resume = gate_progress(monkeypatch, session, step=4)
    try:
        with session:
            wait_event(session, SessionEventKind.READY)
            session.execute(task())
            assert reached.wait(10), "Real execution did not reach the post-grasp progress gate"
            assert session.busy
            with pytest.raises(RuntimeError, match="busy"):
                session.reset()
            with pytest.raises(RuntimeError, match="busy"):
                session.execute(task())
            session.stop()
            resume.set()
            stopped = wait_event(session, SessionEventKind.FINISHED)
            assert not stopped.result.success
            assert "Stopped by application" in stopped.result.failure_reason
            assert not stopped.result.released
            assert not session.busy
            session.reset()
            reset = wait_event(session, SessionEventKind.RESET)
            assert reset.scene.objects["red_cube"].x == pytest.approx(0.57, abs=0.002)
            session.execute(task())
            recovered = wait_event(session, SessionEventKind.FINISHED)
            assert recovered.result.success, recovered.result.failure_reason
    finally:
        resume.set()
        session.close()
    assert not session._thread.is_alive()


def test_session_close_interrupts_a_real_execution_and_joins(monkeypatch):
    session = SimulationSession(gui=False)
    reached, resume = gate_progress(monkeypatch, session, step=1)
    session.start()
    try:
        wait_event(session, SessionEventKind.READY)
        session.execute(task())
        assert reached.wait(10)
        # Stop is a cross-thread Event, not a queued command behind EXECUTE.
        session.stop()
        resume.set()
        session.close()
        assert not session._thread.is_alive()
        assert not session.busy
        with pytest.raises(RuntimeError, match="not ready"):
            session.reset()
    finally:
        resume.set()
        session.close()


def test_session_rejects_execution_before_ready():
    session = SimulationSession(gui=False)
    with pytest.raises(RuntimeError, match="not ready"):
        session.execute(task())
    session.close()
