"""App-entry manual events with real DIRECT physics, never camera evidence."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from mirrorbot import app
from mirrorbot.domain.models import Task
from mirrorbot.interaction.runtime import HandInput
from mirrorbot.interaction.teaching import TeachingController


ROOT = Path(__file__).resolve().parents[1]


def forbidden_camera_or_window(*args, **kwargs):
    raise AssertionError("Manual headless events must not acquire a camera or create a desktop window")


def test_app_manual_event_file_teaches_saves_loads_and_replays_real_direct(tmp_path, monkeypatch, capsys):
    pybullet = pytest.importorskip("pybullet")
    pytest.importorskip("pybullet_data")
    monkeypatch.setattr(HandInput, "open", forbidden_camera_or_window)
    monkeypatch.setattr(HandInput, "read", forbidden_camera_or_window)
    monkeypatch.setattr(app, "DesktopWindow", forbidden_camera_or_window)
    connections = []
    original_connect = pybullet.connect

    def connect(mode, *args, **kwargs):
        connections.append(mode)
        assert mode == pybullet.DIRECT, "App integration must never create a GUI during this test"
        return original_connect(mode, *args, **kwargs)

    monkeypatch.setattr(pybullet, "connect", connect)
    args = SimpleNamespace(
        camera=0, video=None, manual=False,
        events=ROOT / "examples" / "teaching_events.json",
        headless=True, preview_only=False, max_seconds=0,
        model=tmp_path / "not-required-manual-model.task",
        task=tmp_path / "task.json",
        calibration=tmp_path / "calibration.json",
        log=tmp_path / "session.json",
    )

    assert app.run_app(args) == 0
    assert connections == [pybullet.DIRECT]
    assert not args.model.exists()
    assert not args.calibration.exists()
    report = json.loads(args.log.read_text(encoding="utf-8"))
    task = Task.load(args.task)
    assert task.as_dict() == report["task"]
    assert task.schema_version == 1
    assert task.as_dict()["actions"] == [
        {"action": "pick", "object_id": "red_cube"},
        {"action": "place", "zone_id": "zone_B"},
    ]
    assert report["input_mode"] == "manual_events_or_mouse"
    assert report["state"] == "RECORDED"
    assert report["statistics"] == {}
    assert "not frictional grasp" in report["grasp_model"]
    assert report["object_pose_source"] == "PyBullet internal state"
    assert [execution["mode"] for execution in report["executions"]] == ["teach", "replay"]
    for execution in report["executions"]:
        assert execution["input_source"] == "manual"
        assert execution["camera_reads_before"] == 0
        assert execution["camera_reads_after"] == 0
        assert execution["camera_reads_during"] == 0
        result = execution["result"]
        assert result["success"], result["failure_reason"]
        assert result["released"]
        assert result["target_error_m"] <= 0.05
        assert result["max_lift_m"] >= 0.10
        assert result["attached_travel_m"] >= 0.15
        assert result["trace"]
    replay = report["executions"][1]
    assert replay["result"]["start_m"] == pytest.approx(
        report["executions"][0]["result"]["start_m"], abs=1e-4,
    )
    kinds = [event["event"] for event in report["events"]]
    assert "task_saved" in kinds
    assert "task_loaded" in kinds
    assert kinds.count("execution_finished") == 2
    assert kinds[-1] == "application_closed"
    manual_actions = [event["action"] for event in report["events"] if event["event"] == "manual_event"]
    fixture = json.loads(args.events.read_text(encoding="utf-8"))
    assert manual_actions == [event["action"] for event in fixture["events"]]
    output = capsys.readouterr().out
    assert "MANUAL EVENTS (not webcam)" in output
    assert "2 successful semantic executions" in output
    assert "replay camera reads=0" in output


class ValidationRuntime:
    """No physics/input resources: malformed files stop before execution."""

    def __init__(self):
        self.ready = True
        self.error = None
        self.session = SimpleNamespace(busy=False)
        self.controller = TeachingController()
        self.executions = []

    def poll(self):
        pass

    def record(self, *args, **kwargs):
        pass

    def manual_pointer(self, x, y):
        self.controller.pointer(x, y)


@pytest.mark.parametrize("document", [
    None,
    [],
    {"input_kind": "webcam", "events": []},
    {"input_kind": "manual_events", "events": None},
    {"input_kind": "manual_events", "events": "not a list"},
    {"input_kind": "manual_events", "events": [None]},
    {"input_kind": "manual_events", "events": [{}]},
    {"input_kind": "manual_events", "events": [{"action": "open_camera"}]},
    {"input_kind": "manual_events", "events": [{"action": "pointer", "x": 0.2}]},
    {"input_kind": "manual_events", "events": [{"action": "pointer", "y": 0.5}]},
    {"input_kind": "manual_events", "events": [{"action": "pointer", "x": "bad", "y": 0.5}]},
])
def test_event_files_reject_malformed_documents_and_unknown_actions(tmp_path, document):
    events = tmp_path / "bad-events.json"
    events.write_text(json.dumps(document), encoding="utf-8")
    runtime = ValidationRuntime()
    with pytest.raises(ValueError):
        app.run_events(runtime, events)
    assert runtime.executions == []


def test_event_files_reject_invalid_json(tmp_path):
    events = tmp_path / "bad-json.json"
    events.write_text('{"input_kind": ', encoding="utf-8")
    with pytest.raises(json.JSONDecodeError):
        app.run_events(ValidationRuntime(), events)
# Native window-close regression: no real UI or camera is opened by these tests.
@pytest.mark.parametrize("visible", [-1, 0])
def test_cleanup_does_not_destroy_already_closed_window(visible):
    from mirrorbot.app import DesktopWindow
    class FakeCV:
        WND_PROP_VISIBLE = 0
        error = RuntimeError
        def getWindowProperty(self, *args):
            return visible
        def destroyWindow(self, *args):
            raise AssertionError("Already closed window must not be destroyed again")
    window = DesktopWindow.__new__(DesktopWindow)
    window.cv = FakeCV()
    window.close()


def test_cleanup_accepts_only_known_missing_window_error():
    from mirrorbot.app import DesktopWindow
    class FakeCV:
        WND_PROP_VISIBLE = 0
        error = RuntimeError
        def getWindowProperty(self, *args):
            raise RuntimeError("NULL window: already destroyed")
    window = DesktopWindow.__new__(DesktopWindow)
    window.cv = FakeCV()
    window.close()


def test_desktop_dependencies_load_before_the_physics_owner_starts(tmp_path, monkeypatch):
    calls = []
    def dependencies():
        calls.append("dependencies")
    class Runtime:
        def __init__(self, **kwargs):
            assert calls == ["dependencies"]
            calls.append("runtime")
        def close(self):
            calls.append("runtime_close")
    class Window:
        def __init__(self, runtime):
            calls.append("window")
        def loop(self, max_seconds):
            return 0
        def close(self):
            calls.append("window_close")
    monkeypatch.setattr(app, "_prepare_desktop_dependencies", dependencies)
    monkeypatch.setattr(app, "TeachingRuntime", Runtime)
    monkeypatch.setattr(app, "DesktopWindow", Window)
    args = SimpleNamespace(camera=0, video=None, manual=True, events=None,
                           headless=False, preview_only=False, max_seconds=1,
                           model=tmp_path / "model.task", task=tmp_path / "task.json",
                           calibration=tmp_path / "calibration.json", log=tmp_path / "session.json")
    assert app.run_app(args) == 0
    assert calls == ["dependencies", "runtime", "window", "runtime_close", "window_close"]
