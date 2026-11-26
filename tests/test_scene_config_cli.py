"""Configured target identity across CLI, real DIRECT execution and launcher."""

import csv
import json
from pathlib import Path
import shutil
import subprocess
import sys
from types import ModuleType

import pytest

from mirrorbot.cli import ROOT, main
from mirrorbot.domain.scene_definition import DEFAULT_SCENE


def custom_config(tmp_path):
    document = DEFAULT_SCENE.as_dict()
    zone = next(z for z in document["destinations"] if z["id"] == "zone_A")
    zone.update(center_m=[0.48, -0.20, 0.07], half_extent_m=0.06, label="自定义 A 区")
    path = tmp_path / "自定义 scene.json"
    path.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")
    return path, document


def test_teaching_cli_passes_validated_definition_and_rejects_bad_config_before_ui(tmp_path, monkeypatch):
    calls = []
    module = ModuleType("mirrorbot.app")
    module.run_app = lambda args: calls.append(args) or 0
    monkeypatch.setitem(sys.modules, "mirrorbot.app", module)
    path, document = custom_config(tmp_path)
    assert main(["teach", "--manual", "--scene-config", str(path)]) == 0
    assert calls[0].scene_definition.as_dict() == document
    document["object"]["id"] = "blue_cube"
    path.write_text(json.dumps(document), encoding="utf-8")
    with pytest.raises(SystemExit) as exc:
        main(["teach", "--manual", "--scene-config", str(path)])
    assert exc.value.code == 1
    assert len(calls) == 1


def test_run_demo_and_evaluation_use_configured_destination_geometry(tmp_path):
    pytest.importorskip("pybullet")
    pytest.importorskip("pybullet_data")
    path, definition = custom_config(tmp_path)
    task = ROOT / "examples/demo_task_zone_A.json"
    output = tmp_path / "demo-result.json"
    assert main(["run-demo", "--task", str(task), "--scene-config", str(path),
                 "--output", str(output)]) == 0
    result = json.loads(output.read_text())
    assert result["scene_definition"] == definition
    assert result["successes"] == 1
    trial = result["trials"][0]
    assert trial["object_id"] == "red_cube" and trial["target_zone_id"] == "zone_A"
    assert trial["target_m"] == [0.48, -0.20, 0.07]
    assert trial["target_error_m"] < 0.05
    scenarios = tmp_path / "starts.json"
    scenarios.write_text(json.dumps({"schema_version": 1, "cases": [
        {"id": "configured_A", "cube_position_m": [0.45, -0.14, 0.08], "expected_outcome": "success"}
    ]}), encoding="utf-8")
    report_path, csv_path = tmp_path / "evaluation.json", tmp_path / "evaluation.csv"
    assert main(["evaluate-starts", "--task", str(task), "--scene-config", str(path),
                 "--scenarios", str(scenarios), "--output", str(report_path), "--csv", str(csv_path)]) == 0
    report = json.loads(report_path.read_text())
    assert report["scene_definition"] == definition
    assert report["trials"][0]["target_zone_id"] == "zone_A"
    assert report["trials"][0]["result"]["target_m"] == [0.48, -0.20, 0.07]
    with csv_path.open(newline="", encoding="utf-8") as stream:
        row = next(csv.DictReader(stream))
    assert row["object_id"] == "red_cube" and row["target_zone_id"] == "zone_A"


def test_unknown_task_destination_is_rejected_before_evaluation_outputs(tmp_path):
    task = tmp_path / "unknown.json"
    document = json.loads((ROOT / "examples/demo_task_zone_A.json").read_text())
    document["actions"][1]["zone_id"] = "missing_zone"
    task.write_text(json.dumps(document), encoding="utf-8")
    output, csv_path = tmp_path / "out.json", tmp_path / "out.csv"
    with pytest.raises(SystemExit) as exc:
        main(["evaluate-starts", "--task", str(task), "--output", str(output), "--csv", str(csv_path)])
    assert exc.value.code == 1
    assert not output.exists() and not csv_path.exists()


def ps_quote(value):
    return "'" + str(value).replace("'", "''") + "'"


@pytest.mark.skipif(sys.platform != "win32", reason="PowerShell launcher is Windows-specific")
def test_powershell_scene_config_reaches_teaching_and_independent_replay(tmp_path):
    pytest.importorskip("pybullet")
    shell = shutil.which("pwsh") or shutil.which("powershell")
    if shell is None:
        pytest.skip("PowerShell unavailable")
    config, definition = custom_config(tmp_path)
    task, log = tmp_path / "task-A.json", tmp_path / "manual-session.json"
    command = (
        f"& {ps_quote(ROOT / 'Start-Teaching.ps1')} "
        f"-EnvironmentPrefix {ps_quote(Path(sys.executable).parent)} "
        f"-SceneConfig {ps_quote(config)} -Headless "
        f"-Events {ps_quote(ROOT / 'examples/teaching_zone_A_events.json')} "
        f"-Task {ps_quote(task)} -Log {ps_quote(log)} "
        f"-Calibration {ps_quote(tmp_path / 'calibration.json')}"
    )
    completed = subprocess.run([shell, "-NoProfile", "-Command", command], capture_output=True,
                               text=True, timeout=60, cwd=ROOT)
    assert completed.returncode == 0, completed.stdout + completed.stderr
    report = json.loads(log.read_text())
    assert report["scene_definition"] == definition
    assert report["selected_zone"] == "zone_A"
    assert len(report["executions"]) == 2
    for execution in report["executions"]:
        assert execution["result"]["success"]
        assert execution["result"]["target_zone_id"] == "zone_A"
        assert execution["result"]["target_m"] == [0.48, -0.20, 0.07]
        assert execution["camera_reads_during"] == 0
    assert report["events"][-1]["event"] == "application_closed"
