"""Dynamic-start CLI/script forwarding and app events; explicit manual input."""

import json
from pathlib import Path
import shutil
import subprocess
import sys
from types import ModuleType, SimpleNamespace

import pytest

from mirrorbot import app
from mirrorbot.cli import ROOT, main
from mirrorbot.domain.models import Vec3
from mirrorbot.interaction.runtime import HandInput


@pytest.fixture
def app_calls(monkeypatch):
    calls = []
    module = ModuleType("mirrorbot.app")
    module.run_app = lambda args: calls.append(args) or 0
    monkeypatch.setitem(sys.modules, "mirrorbot.app", module)
    return calls


def test_teaching_cli_validates_and_forwards_world_position(app_calls):
    assert main(["teach", "--manual", "--cube-position", "0.57", "-0.1", "0.08"]) == 0
    assert app_calls[0].cube_position == Vec3(0.57, -0.1, 0.08)


def test_geometric_position_does_not_claim_robot_reachability(app_calls):
    assert main(["teach", "--manual", "--cube-position", "0.90", "0", "0.08"]) == 0
    assert app_calls[0].cube_position == Vec3(0.90, 0, 0.08)


@pytest.mark.parametrize("coordinates", [
    ["nan", "0", "0.08"], ["0.57", "inf", "0.08"],
    ["1.1", "0", "0.08"], ["0.57", "0", "0.01"],
])
def test_bad_cube_positions_fail_before_opening_the_app(app_calls, coordinates):
    with pytest.raises(SystemExit) as caught:
        main(["teach", "--cube-position", *coordinates])
    assert caught.value.code == 1
    assert app_calls == []


def test_hand_preview_rejects_irrelevant_cube_position(app_calls):
    with pytest.raises(SystemExit) as caught:
        main(["hand-preview", "--cube-position", "0.57", "0", "0.08"])
    assert caught.value.code == 2
    assert app_calls == []


@pytest.mark.parametrize("expected", [True, False])
def test_evaluation_cli_forwards_paths_and_uses_expectations_exit_status(tmp_path, monkeypatch, expected):
    calls = []
    module = ModuleType("mirrorbot.sim.evaluation")

    def evaluate(task, scenarios, output, csv_path, repeat=1):
        calls.append((task, scenarios, output, csv_path, repeat))
        return {"expectations_met": expected}

    module.evaluate_starts = evaluate
    monkeypatch.setitem(sys.modules, "mirrorbot.sim.evaluation", module)
    task, output, csv_path = (tmp_path / name for name in ("saved.json", "out.json", "out.csv"))
    code = main(["evaluate-starts", "--task", str(task), "--output", str(output), "--csv", str(csv_path)])
    assert code == (0 if expected else 1)
    assert calls == [(task, ROOT / "examples/dynamic_starts.json", output, csv_path, 1)]


def test_evaluation_cli_rejects_invalid_repeat_before_import(tmp_path, monkeypatch):
    module = ModuleType("mirrorbot.sim.evaluation")
    module.evaluate_starts = lambda *args, **kwargs: pytest.fail("Invalid repeat must not start evaluation")
    monkeypatch.setitem(sys.modules, "mirrorbot.sim.evaluation", module)
    with pytest.raises(SystemExit) as caught:
        main(["evaluate-starts", "--task", "task.json", "--output", str(tmp_path / "out.json"),
              "--csv", str(tmp_path / "out.csv"), "--repeat", "0"])
    assert caught.value.code == 1


def forbidden_camera_or_gui(*args, **kwargs):
    raise AssertionError("Dynamic manual scenario must not open camera input or GUI")


def test_manual_reset_event_changes_start_for_same_app_saved_task(tmp_path, monkeypatch):
    pytest.importorskip("pybullet")
    pytest.importorskip("pybullet_data")
    monkeypatch.setattr(HandInput, "open", forbidden_camera_or_gui)
    monkeypatch.setattr(HandInput, "read", forbidden_camera_or_gui)
    monkeypatch.setattr(app, "DesktopWindow", forbidden_camera_or_gui)
    document = json.loads((ROOT / "examples/teaching_events.json").read_text(encoding="utf-8"))
    for event in document["events"]:
        if event["action"] == "reset":
            event["cube_position_m"] = [0.50, -0.1, 0.08]
    events = tmp_path / "dynamic-events.json"
    events.write_text(json.dumps(document), encoding="utf-8")
    args = SimpleNamespace(camera=0, video=None, manual=False, events=events,
                           headless=True, preview_only=False, max_seconds=0,
                           model=tmp_path / "no-model.task", task=tmp_path / "saved.json",
                           calibration=tmp_path / "calibration.json", log=tmp_path / "session.json",
                           cube_position=[0.57, -0.1, 0.08])
    assert app.run_app(args) == 0
    report = json.loads(args.log.read_text(encoding="utf-8"))
    assert report["input_mode"] == "manual_events_or_mouse"
    assert len(report["executions"]) == 2
    for execution, x in zip(report["executions"], (0.57, 0.50)):
        assert execution["result"]["success"], execution["result"]["failure_reason"]
        assert execution["result"]["start_m"][0] == pytest.approx(x, abs=0.002)
        assert execution["camera_reads_during"] == 0
    assert report["executions"][0]["result"]["motion_steps"][1] != report["executions"][1]["result"]["motion_steps"][1]
    assert report["cube_reset_position_m"] == [0.50, -0.1, 0.08]


def test_run_demo_cli_uses_new_start_on_every_repeat(tmp_path):
    pytest.importorskip("pybullet")
    pytest.importorskip("pybullet_data")
    output = tmp_path / "demo.json"
    assert main(["run-demo", "--cube-position", "0.57", "-0.1", "0.08",
                 "--repeat", "2", "--output", str(output)]) == 0
    report = json.loads(output.read_text(encoding="utf-8"))
    assert report["configured_cube_position_m"] == [0.57, -0.1, 0.08]
    assert report["successes"] == report["attempts"] == 2
    assert all(trial["start_m"][1] == pytest.approx(-0.1, abs=0.002) for trial in report["trials"])


def ps_quote(value):
    return "'" + str(value).replace("'", "''") + "'"


@pytest.mark.skipif(sys.platform != "win32", reason="PowerShell launcher is Windows-specific")
def test_powershell_launcher_forwards_three_world_coordinates_invariantly(tmp_path):
    pytest.importorskip("pybullet")
    shell = shutil.which("pwsh") or shutil.which("powershell")
    if shell is None:
        pytest.skip("PowerShell unavailable")
    log, task, calibration = (tmp_path / name for name in ("script-session.json", "script-task.json", "script-calibration.json"))
    command = (
        f"& {ps_quote(ROOT / 'Start-Teaching.ps1')} "
        f"-EnvironmentPrefix {ps_quote(Path(sys.executable).parent)} "
        f"-Events {ps_quote(ROOT / 'examples/teaching_events.json')} -Headless "
        f"-CubePosition @(0.57,-0.1,0.08) -Task {ps_quote(task)} "
        f"-Calibration {ps_quote(calibration)} -Log {ps_quote(log)}"
    )
    completed = subprocess.run([shell, "-NoProfile", "-Command", command], capture_output=True,
                               text=True, timeout=45, cwd=ROOT)
    assert completed.returncode == 0, completed.stdout + completed.stderr
    report = json.loads(log.read_text(encoding="utf-8"))
    assert report["cube_reset_position_m"] == [0.57, -0.1, 0.08]
    assert all(item["result"]["success"] for item in report["executions"])
    assert all(item["result"]["start_m"][1] == pytest.approx(-0.1, abs=0.002)
               for item in report["executions"])
    assert "not webcam" in completed.stdout
