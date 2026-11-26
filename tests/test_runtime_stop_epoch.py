"""Real DIRECT regression for stale READY/RESET events clearing a newer stop.

The event-publication gates only control thread ordering; no physics, camera,
or runtime stop/reset behavior is replaced.
"""

from threading import Event
import time

import pytest

pytest.importorskip("pybullet")
pytest.importorskip("pybullet_data")

from mirrorbot.interaction.runtime import TeachingRuntime
from mirrorbot.sim.session import SessionEventKind, SimulationSession


def wait_for(runtime, predicate, timeout=15):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        runtime.poll()
        if predicate():
            return
        if runtime.error and not runtime.ready:
            pytest.fail(runtime.error)
        time.sleep(0.005)
    pytest.fail(f"Timed out: ready={runtime.ready}, busy={runtime.session.busy}, "
                f"stopped={runtime.software_stopped}, message={runtime.message}")


def make_runtime(tmp_path):
    return TeachingRuntime(
        manual=True, gui=False, log_path=None,
        task_path=tmp_path / "task.json",
        calibration_path=tmp_path / "calibration.json",
    )


def gate_publication(monkeypatch, session, kind, reached, resume):
    original_put = session.events.put
    blocked_once = False

    def put(event, *args, **kwargs):
        nonlocal blocked_once
        if event.kind == kind and not blocked_once:
            blocked_once = True
            reached.set()
            if not resume.wait(10):
                raise RuntimeError("Test did not release the lifecycle-event publication gate")
        original_put(event, *args, **kwargs)

    monkeypatch.setattr(session.events, "put", put)


def reset_event_count(runtime):
    return sum(event["event"] == "reset" for event in runtime.events)


def test_stop_before_initial_ready_stays_latched_until_a_new_explicit_reset(tmp_path, monkeypatch):
    reached, resume = Event(), Event()
    original_start = SimulationSession.start

    def start(session):
        gate_publication(monkeypatch, session, SessionEventKind.READY, reached, resume)
        original_start(session)

    monkeypatch.setattr(SimulationSession, "start", start)
    runtime = make_runtime(tmp_path)
    try:
        assert reached.wait(10), "Real DIRECT world never reached READY publication"
        assert not runtime.ready
        runtime.stop()
        assert runtime.software_stopped
        runtime.poll()
        assert runtime.software_stopped
        resume.set()
        wait_for(runtime, lambda: runtime.ready)
        assert runtime.software_stopped, "An older initial READY must not acknowledge a later Stop"
        with pytest.raises(ValueError, match="software stop"):
            runtime.confirm(replay=True)
        assert runtime.executions == []
        runtime.reset()
        wait_for(runtime, lambda: reset_event_count(runtime) == 1 and not runtime.session.busy)
        assert not runtime.software_stopped
        assert runtime.scene_clean
    finally:
        resume.set()
        runtime.close()
    assert not runtime.session._thread.is_alive()


def test_stop_during_reset_survives_the_old_response_and_new_reset_clears_it(tmp_path, monkeypatch):
    runtime = make_runtime(tmp_path)
    reached, resume = Event(), Event()
    try:
        wait_for(runtime, lambda: runtime.ready)
        gate_publication(monkeypatch, runtime.session, SessionEventKind.RESET, reached, resume)
        runtime.reset()
        assert reached.wait(10), "Real reset never reached RESET publication"
        assert runtime.session.busy
        runtime.stop()
        runtime.poll()
        assert runtime.software_stopped
        resume.set()
        wait_for(runtime, lambda: reset_event_count(runtime) == 1 and not runtime.session.busy)
        assert runtime.software_stopped, "A RESET requested before Stop must not clear that Stop"
        with pytest.raises(ValueError, match="software stop"):
            runtime.confirm(replay=True)
        assert runtime.executions == []
        runtime.reset()
        wait_for(runtime, lambda: reset_event_count(runtime) == 2 and not runtime.session.busy)
        assert not runtime.software_stopped
        assert runtime.scene_clean
    finally:
        resume.set()
        runtime.close()
    assert not runtime.session._thread.is_alive()


def test_queued_old_reset_cannot_acknowledge_a_new_explicit_reset(tmp_path, monkeypatch):
    runtime = make_runtime(tmp_path)
    old_published, new_reached, resume_new = Event(), Event(), Event()
    try:
        wait_for(runtime, lambda: runtime.ready)
        original_put = runtime.session.events.put
        reset_responses = 0

        def put(event, *args, **kwargs):
            nonlocal reset_responses
            if event.kind == SessionEventKind.RESET:
                reset_responses += 1
                if reset_responses == 1:
                    original_put(event, *args, **kwargs)
                    old_published.set()
                    return
                if reset_responses == 2:
                    new_reached.set()
                    if not resume_new.wait(10):
                        raise RuntimeError("Test did not release the newer RESET response")
            original_put(event, *args, **kwargs)

        monkeypatch.setattr(runtime.session.events, "put", put)
        runtime.reset()
        assert old_published.wait(10)
        # Deliberately let the worker finish without polling the UI's first
        # RESET response. It remains stale in the event queue across Stop.
        deadline = time.monotonic() + 10
        while runtime.session.busy and time.monotonic() < deadline:
            time.sleep(0.005)
        assert not runtime.session.busy
        assert reset_event_count(runtime) == 0
        runtime.stop()
        runtime.reset()
        assert new_reached.wait(10)
        assert runtime.session.busy
        runtime.poll()  # process any old response while the new one is blocked
        assert runtime.software_stopped, "The older RESET must not stand in for the new RESET acknowledgement"
        assert reset_event_count(runtime) == 1
        resume_new.set()
        wait_for(runtime, lambda: reset_event_count(runtime) == 2 and not runtime.session.busy)
        assert not runtime.software_stopped, "The matching new RESET must still be allowed to clear Stop"
        assert runtime.scene_clean
    finally:
        resume_new.set()
        runtime.close()
    assert not runtime.session._thread.is_alive()
