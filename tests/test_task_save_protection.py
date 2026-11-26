"""Saved-task protection; manual DIRECT checks never acquire a camera."""

from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import sys
from threading import Barrier
import time
from types import SimpleNamespace

import pytest

from mirrorbot import app
from mirrorbot.domain.models import Task, TaskAction, TaskSaveConflictError
from mirrorbot.interaction.runtime import HandInput, TeachingRuntime
from mirrorbot.interaction.ui_text import chinese


ROOT = Path(__file__).resolve().parents[1]


def task(zone="zone_B", name="saved_task"):
    return Task(name, (TaskAction("pick", object_id="red_cube"),
                       TaskAction("place", zone_id=zone)))


def forbid_input(*args, **kwargs):
    raise AssertionError("Save-protection checks must not acquire a camera/SDK or window")


@pytest.fixture(autouse=True)
def no_camera_or_window(monkeypatch):
    monkeypatch.setattr(HandInput, "__init__", forbid_input)
    monkeypatch.setattr(HandInput, "open", forbid_input)
    monkeypatch.setattr(HandInput, "read", forbid_input)
    monkeypatch.setattr(app, "DesktopWindow", forbid_input)


def preview_runtime(tmp_path, **kwargs):
    return TeachingRuntime(manual=True, gui=False, preview_only=True,
                           task_path=tmp_path / "task.json",
                           calibration_path=tmp_path / "calibration.json",
                           log_path=tmp_path / "session.json", **kwargs)


def test_identical_task_save_preserves_original_bytes_and_timestamp(tmp_path):
    saved = tmp_path / "task.json"
    original = json.dumps(task().as_dict(), ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    saved.write_bytes(original)
    timestamp = saved.stat().st_mtime_ns
    task().save(saved)
    assert saved.read_bytes() == original
    assert saved.stat().st_mtime_ns == timestamp


@pytest.mark.parametrize("replacement", [task("zone_A"), task(name="different_name")],
                         ids=["different-actions", "different-name"])
def test_different_task_cannot_replace_existing_task(tmp_path, replacement):
    saved = tmp_path / "task.json"
    task().save(saved)
    original = saved.read_bytes()
    with pytest.raises(TaskSaveConflictError, match="different; preserved"):
        replacement.save(saved)
    assert saved.read_bytes() == original
    assert Task.load(saved) == task()


@pytest.mark.parametrize("original", [b"{broken JSON", b"\xff\xfe", b'{"schema_version":99}'],
                         ids=["invalid-json", "invalid-utf8", "invalid-task"])
def test_invalid_existing_file_is_preserved(tmp_path, original):
    saved = tmp_path / "task.json"
    saved.write_bytes(original)
    with pytest.raises(TaskSaveConflictError, match="invalid; preserved"):
        task().save(saved)
    assert saved.read_bytes() == original


def test_competing_task_creates_never_overwrite_each_other(tmp_path):
    saved = tmp_path / "task.json"
    barrier = Barrier(2)
    contenders = (task("zone_A"), task("zone_B"))

    def write(contender):
        barrier.wait(timeout=5)
        try:
            contender.save(saved)
        except TaskSaveConflictError:
            return False
        return True

    with ThreadPoolExecutor(max_workers=2) as writers:
        successes = list(writers.map(write, contenders))
    assert sum(successes) == 1
    assert Task.load(saved) == contenders[successes.index(True)]


def test_manual_save_conflict_uses_exclusive_candidates_and_reentry_is_idempotent(tmp_path, monkeypatch):
    original = tmp_path / "task.json"
    first = tmp_path / "task-001.json"
    second = tmp_path / "task-002.json"
    task().save(original)
    original_bytes = original.read_bytes()
    runtime = preview_runtime(tmp_path)
    contender = task("zone_A", "new_task")
    competing = task("zone_B", "another_writer")
    real_save = Task.save
    raced = False

    def claim_first_candidate(self, path):
        nonlocal raced
        if path == first and not raced:
            raced = True
            real_save(competing, first)
        return real_save(self, path)

    monkeypatch.setattr(Task, "save", claim_first_candidate)
    try:
        runtime.controller.loaded(contender)
        runtime.save()
        assert runtime.task_path == second
        assert original.read_bytes() == original_bytes
        assert Task.load(first) == competing
        assert Task.load(second) == contender
        saved_bytes = second.read_bytes()
        runtime.save()
        assert runtime.task_path == second
        assert second.read_bytes() == saved_bytes
        assert not (tmp_path / "task-003.json").exists()
        assert runtime.events[-1]["saved_as"] is False
        alternate = next(event for event in runtime.events if event.get("saved_as"))
        assert alternate["previous_path"] == str(original)
        assert alternate["path"] == str(second)
        assert runtime.report()["task_path"] == str(second)
        assert second.name in chinese(f"Saved new task as: {second.name}. Existing task kept.")
        runtime.controller.loaded(task("zone_B", "another_new_task"))
        runtime.save()
        assert runtime.task_path == tmp_path / "task-003.json"
        assert Task.load(second) == contender
        assert original.read_bytes() == original_bytes
        assert not (tmp_path / "task-002-001.json").exists()
    finally:
        runtime.close()


def test_failed_alternate_save_keeps_active_path_and_does_not_report_success(tmp_path, monkeypatch):
    original = tmp_path / "task.json"
    task().save(original)
    original_bytes = original.read_bytes()
    runtime = preview_runtime(tmp_path)
    contender = task("zone_A")
    real_save = Task.save

    def fail_candidate(self, path):
        if path != original:
            raise PermissionError("injected alternate write failure")
        return real_save(self, path)

    monkeypatch.setattr(Task, "save", fail_candidate)
    try:
        runtime.controller.loaded(contender)
        with pytest.raises(PermissionError, match="injected alternate write failure"):
            runtime.save()
        assert runtime.task_path == original
        assert runtime.controller.task == contender
        assert original.read_bytes() == original_bytes
        assert not any(event["event"] == "task_saved" for event in runtime.events)
        assert "Task save failed" in runtime.error
    finally:
        runtime.close()


@pytest.mark.parametrize("alias", ["log", "calibration", "log-calibration"])
def test_output_aliases_are_rejected_before_any_input_or_simulation_start(tmp_path, monkeypatch, alias):
    from mirrorbot.sim.session import SimulationSession

    monkeypatch.setattr(SimulationSession, "__init__", forbid_input)
    saved = tmp_path / "task.json"
    calibration = tmp_path / "calibration.json"
    log = tmp_path / "session.json"
    if alias == "log":
        log = tmp_path / "nested" / ".." / "task.json"
    elif alias == "calibration":
        calibration = saved
    else:
        log = calibration
    with pytest.raises(ValueError, match="paths must be distinct"):
        TeachingRuntime(task_path=saved, calibration_path=calibration, log_path=log)


def test_existing_task_cannot_be_used_as_another_runtimes_log(tmp_path, monkeypatch):
    from mirrorbot.sim.session import SimulationSession

    monkeypatch.setattr(SimulationSession, "__init__", forbid_input)
    log = tmp_path / "another-saved-task.json"
    task().save(log)
    original = log.read_bytes()
    with pytest.raises(ValueError, match="Log path contains a saved Task"):
        TeachingRuntime(task_path=tmp_path / "task.json", log_path=log,
                        calibration_path=tmp_path / "calibration.json")
    assert log.read_bytes() == original
    assert not (tmp_path / "task.json").exists()


def test_existing_non_task_log_can_still_be_updated(tmp_path):
    log = tmp_path / "session.json"
    log.write_text(json.dumps({"events": [{"event": "previous-session"}]}), encoding="utf-8")
    runtime = preview_runtime(tmp_path)
    try:
        runtime.record("new-session")
        runtime.flush_log()
        report = json.loads(log.read_text(encoding="utf-8"))
        assert report["events"][-1]["event"] == "new-session"
        assert report["task_path"] == str(runtime.task_path)
    finally:
        runtime.close()


@pytest.mark.parametrize("reserved", ["log", "calibration"])
def test_alternate_task_skips_reserved_output_path(tmp_path, reserved):
    original = tmp_path / "task.json"
    candidate = tmp_path / "task-001.json"
    task().save(original)
    kwargs = {"task_path": original, "manual": True, "gui": False, "preview_only": True,
              "calibration_path": tmp_path / "calibration.json", "log_path": tmp_path / "session.json"}
    kwargs["log_path" if reserved == "log" else "calibration_path"] = candidate
    runtime = TeachingRuntime(**kwargs)
    try:
        runtime.controller.loaded(task("zone_A"))
        runtime.save()
        assert runtime.task_path == tmp_path / "task-002.json"
        assert Task.load(runtime.task_path).actions[1].zone_id == "zone_A"
        assert Task.load(original) == task()
        if reserved == "log":
            assert json.loads(candidate.read_text(encoding="utf-8"))["task_path"] == str(runtime.task_path)
        else:
            assert not candidate.exists()
    finally:
        runtime.close()


def test_log_atomic_write_never_truncates_task_at_old_fixed_temporary_name(tmp_path):
    saved = tmp_path / "session.json.tmp"
    task().save(saved)
    original_bytes = saved.read_bytes()
    runtime = TeachingRuntime(manual=True, gui=False, preview_only=True, task_path=saved,
                              calibration_path=tmp_path / "calibration.json",
                              log_path=tmp_path / "session.json")
    try:
        runtime.controller.loaded(task())
        runtime.flush_log()
        assert saved.read_bytes() == original_bytes
        assert json.loads(runtime.log_path.read_text(encoding="utf-8"))["task_path"] == str(saved)
        assert list(tmp_path.glob(".session.json.*.tmp")) == []
    finally:
        runtime.close()
    assert saved.read_bytes() == original_bytes


def wait(runtime, predicate, timeout=25):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        runtime.poll()
        if predicate():
            runtime.poll()
            return
        if runtime.error and not runtime.ready:
            pytest.fail(runtime.error)
        time.sleep(0.005)
    pytest.fail(f"DIRECT runtime timed out: {runtime.message}; {runtime.error}")


def test_failed_automatic_save_reports_physical_success_separately_and_can_retry(tmp_path, monkeypatch):
    pytest.importorskip("pybullet")
    original = tmp_path / "task.json"
    task().save(original)
    old_bytes = original.read_bytes()
    real_save = Task.save

    def fail_candidate(self, path):
        if path != original:
            raise PermissionError("injected auto-save failure")
        return real_save(self, path)

    runtime = TeachingRuntime(manual=True, gui=False, task_path=original,
                              calibration_path=tmp_path / "calibration.json",
                              log_path=tmp_path / "session.json")
    try:
        wait(runtime, lambda: runtime.ready)
        runtime.begin()
        wait(runtime, lambda: not runtime.session.busy)
        runtime.manual_pointer(.28, .5)
        runtime.manual_pinch()
        runtime.manual_pointer(.72, .16)
        runtime.manual_pinch()
        monkeypatch.setattr(Task, "save", fail_candidate)
        runtime.confirm()
        wait(runtime, lambda: len(runtime.executions) == 1)
        assert runtime.executions[0]["result"]["success"]
        assert runtime.executions[0]["camera_reads_during"] == 0
        assert "Placement succeeded, but task save failed" in runtime.error
        assert runtime.task_path == original
        assert original.read_bytes() == old_bytes
        assert not any(event["event"] == "task_saved" for event in runtime.events)
        assert any(event["event"] == "save_error" for event in runtime.events)
        monkeypatch.setattr(Task, "save", real_save)
        runtime.save()
        assert runtime.task_path == tmp_path / "task-001.json"
        assert runtime.error is None
        assert Task.load(runtime.task_path).actions[1].zone_id == "zone_A"
        assert original.read_bytes() == old_bytes
    finally:
        runtime.close()
    assert not runtime.session._thread.is_alive()


def test_manual_app_saves_as_and_new_process_replays_old_and_new_tasks(tmp_path, capsys):
    pytest.importorskip("pybullet")
    original = tmp_path / "task.json"
    task().save(original)
    old_bytes = original.read_bytes()
    occupied = tmp_path / "task-001.json"
    occupied.write_bytes(b"existing unrelated file")
    events = tmp_path / "teach.json"
    events.write_text(json.dumps({"input_kind": "manual_events", "events": [
        {"action": "begin"}, {"action": "wait"},
        {"action": "pointer", "x": .28, "y": .5}, {"action": "pinch"},
        {"action": "pointer", "x": .72, "y": .16}, {"action": "pinch"},
        {"action": "confirm"}, {"action": "wait"}, {"action": "save"},
        {"action": "reset"}, {"action": "wait"}, {"action": "load"},
        {"action": "replay"}, {"action": "wait"},
    ]}), encoding="utf-8")
    log = tmp_path / "teaching.json"
    args = SimpleNamespace(camera=0, video=None, manual=False, events=events,
                           headless=True, preview_only=False, max_seconds=0,
                           model=tmp_path / "unused.task", task=original,
                           calibration=tmp_path / "calibration.json", log=log)
    assert app.run_app(args) == 0
    active = tmp_path / "task-002.json"
    assert original.read_bytes() == old_bytes
    assert occupied.read_bytes() == b"existing unrelated file"
    new_bytes = active.read_bytes()
    assert Task.load(active).actions[1].zone_id == "zone_A"
    report = json.loads(log.read_text(encoding="utf-8"))
    assert report["task_path"] == str(active)
    assert [item["mode"] for item in report["executions"]] == ["teach", "replay"]
    assert all(item["result"]["success"] and item["result"]["target_zone_id"] == "zone_A"
               and item["camera_reads_during"] == 0 for item in report["executions"])
    assert str(active) in capsys.readouterr().out
    replay = tmp_path / "replay.json"
    replay.write_text(json.dumps({"input_kind": "manual_events", "events": [
        {"action": "replay"}, {"action": "wait"},
    ]}), encoding="utf-8")
    environment = os.environ.copy()
    environment["PYTHONPATH"] = str(ROOT / "src")
    script = """import sys
from mirrorbot.interaction.runtime import HandInput
def forbidden(*args, **kwargs):
    raise AssertionError('Manual subprocess must never construct camera input')
HandInput.__init__ = forbidden
from mirrorbot.cli import main
raise SystemExit(main(sys.argv[1:]))
"""
    for path, zone in ((original, "zone_B"), (active, "zone_A")):
        child_log = tmp_path / f"restored-{zone}.json"
        result = subprocess.run([
            sys.executable, "-c", script, "teach", "--events", str(replay), "--headless",
            "--task", str(path), "--log", str(child_log),
            "--calibration", str(tmp_path / "unused-calibration.json"),
        ], cwd=ROOT, env=environment, capture_output=True, text=True, timeout=45)
        assert result.returncode == 0, result.stdout + result.stderr
        restored = json.loads(child_log.read_text(encoding="utf-8"))
        assert any(event["event"] == "task_restored" for event in restored["events"])
        assert restored["input_mode"] == "manual_events_or_mouse"
        assert restored["camera_reads"] == 0
        assert len(restored["executions"]) == 1
        assert restored["executions"][0]["result"]["success"]
        assert restored["executions"][0]["result"]["target_zone_id"] == zone
        assert restored["executions"][0]["camera_reads_during"] == 0
        assert restored["events"][-1]["event"] == "application_closed"
    assert original.read_bytes() == old_bytes
    assert active.read_bytes() == new_bytes
