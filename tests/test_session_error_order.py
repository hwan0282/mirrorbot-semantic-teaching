"""Real owner-thread publication ordering, with deterministic ERROR gates."""

from queue import Empty
from threading import Event
import time

import pytest

pytest.importorskip("pybullet")
pytest.importorskip("pybullet_data")

from mirrorbot.domain.models import Task, TaskAction
from mirrorbot.sim import session as session_module
from mirrorbot.sim.scene import PyBulletScene
from mirrorbot.sim.session import SessionEventKind, SimulationSession


def next_kind(session, kind, timeout=10):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        event = session.events.get(timeout=max(0.01, deadline - time.monotonic()))
        if event.kind == kind:
            return event
    pytest.fail(f"No {kind} event")


@pytest.mark.parametrize("operation", ["execute", "reset"])
def test_command_cannot_be_idle_before_original_error_is_published(monkeypatch, operation):
    reached, release, reset_should_fail = Event(), Event(), Event()
    original_reset = PyBulletScene.reset

    def reset(world, *args, **kwargs):
        if reset_should_fail.is_set():
            raise RuntimeError("injected reset owner failure")
        return original_reset(world, *args, **kwargs)

    def execute(*args, **kwargs):
        raise RuntimeError("injected execute owner failure")

    monkeypatch.setattr(PyBulletScene, "reset", reset)
    monkeypatch.setattr(session_module, "run_trial", execute)
    session = SimulationSession(gui=False)
    original_put = session.events.put

    def put(event, *args, **kwargs):
        if event.kind == SessionEventKind.ERROR:
            reached.set()
            if not release.wait(10):
                raise RuntimeError("Test did not release the ERROR publication gate")
        return original_put(event, *args, **kwargs)

    monkeypatch.setattr(session.events, "put", put)
    try:
        session.start()
        next_kind(session, SessionEventKind.READY)
        if operation == "reset":
            reset_should_fail.set()
            session.reset(request_id=5)
        else:
            task = Task("error_order", (TaskAction("pick", object_id="red_cube"),
                                        TaskAction("place", zone_id="zone_B")))
            session.execute(task)
        assert reached.wait(10), "Real owner never reached ERROR publication"
        assert session.busy, "Idle must not precede publication of the command's ERROR"
        with pytest.raises(Empty):
            session.events.get_nowait()
        release.set()
        error = next_kind(session, SessionEventKind.ERROR)
        assert error.message == f"injected {operation} owner failure"
        assert f"RuntimeError: injected {operation} owner failure" in error.traceback_text
        next_kind(session, SessionEventKind.CLOSED)
        assert not session.busy
    finally:
        release.set()
        session.close()
    assert not session._thread.is_alive()
