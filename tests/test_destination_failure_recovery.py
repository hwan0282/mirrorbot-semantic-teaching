"""Protocol accounting with real DIRECT failure/recovery and explicit injections.

Task fixtures are synthetic v1 documents. No fixture, injected error, or DIRECT
run is presented as a human webcam teaching experiment.
"""

import csv
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
from threading import current_thread, main_thread

import pytest

pytest.importorskip("pybullet")
pytest.importorskip("pybullet_data")

from mirrorbot.domain.models import Task, TaskAction
from mirrorbot.interaction.runtime import HandInput


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "verify_destination_failure.py"
SPEC = importlib.util.spec_from_file_location("mirrorbot_destination_failure_protocol", SCRIPT)
protocol = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(protocol)


@pytest.fixture
def tasks(tmp_path):
    paths = []
    for zone in ("zone_A", "zone_B"):
        path = tmp_path / f"{zone}.json"
        Task("synthetic_protocol_fixture", (
            TaskAction("pick", object_id="red_cube"), TaskAction("place", zone_id=zone),
        )).save(path)
        paths.append(path)
    return tuple(paths)


def test_real_failed_place_after_grasp_reset_recovery_and_native_cleanup(
        tasks, tmp_path, monkeypatch, record_property):
    def forbidden_camera(*args, **kwargs):
        raise AssertionError("Destination protocol must never construct a camera pipeline")

    monkeypatch.setattr(HandInput, "__init__", forbidden_camera)
    original_reset = protocol.PyBulletScene.reset
    reset_threads = []

    def reset(world, *args, **kwargs):
        reset_threads.append(current_thread())
        assert current_thread() is main_thread()
        return original_reset(world, *args, **kwargs)

    monkeypatch.setattr(protocol.PyBulletScene, "reset", reset)
    before = [path.read_bytes() for path in tasks]
    directory = tmp_path / "native-evidence"
    report = protocol.verify_destination_failure(*tasks, directory, repeat=1)
    assert report["completed"] and report["expectations_met"]
    assert report["attempts"] == report["attempts_planned"] == 2
    failed, recovery = report["trials"]
    assert failed["observed_outcome"] == "execution_failure"
    assert failed["success"] is False and failed["result"]["success"] is False
    assert len(failed["result"]["motion_steps"]) == 5
    assert failed["result"]["motion_steps"][-1]["xyz_m"][:2] == [0.90, 0.0]
    assert "Step 5" in failed["failure_reason"] and "workspace" in failed["failure_reason"]
    assert failed["native_constraint_count"] == 1 and not failed["result"]["released"]
    assert failed["result"]["max_lift_m"] >= 0.10
    assert recovery["success"] and recovery["result"]["success"]
    assert recovery["result"]["target_zone_id"] == "zone_B"
    assert recovery["reset_constraint_count"] == recovery["native_constraint_count"] == 0
    assert recovery["scene_revision"] > failed["scene_revision"]
    assert all(item["verified"] and item["native_connected_after_close"] is False
               for item in report["cleanup_checks"])
    assert len(reset_threads) == 2
    assert [path.read_bytes() for path in tasks] == before
    assert all(source["unchanged"] for source in report["task_sources"].values())
    assert json.loads((directory / "results.json").read_text(encoding="utf-8")) == json.loads(json.dumps(report))
    with (directory / "results.csv").open(encoding="utf-8", newline="") as stream:
        csv_rows = list(csv.DictReader(stream))
    assert len(csv_rows) == 2
    assert csv_rows[0]["success"] == "False"
    assert json.loads(csv_rows[0]["result"])["success"] is False
    assert list(directory.glob("*.tmp")) == []
    record_property("evidence_kind", "real_DIRECT_with_synthetic_v1_task_fixtures")
    record_property("failed_place_step", len(failed["result"]["motion_steps"]))
    record_property("constraint_count_after_failed_place", failed["native_constraint_count"])
    record_property("measured_failed_place_lift_m", failed["result"]["max_lift_m"])
    record_property("recovery_target_error_m", recovery["target_error_m"])
    record_property("native_connection_closed", report["cleanup_checks"][0]["verified"])


def test_actual_script_subprocess_records_both_attempts(tasks, tmp_path, record_property):
    directory = tmp_path / "subprocess-evidence"
    command = [sys.executable, str(SCRIPT), "--task-a", str(tasks[0]), "--task-b", str(tasks[1]),
               "--output-dir", str(directory), "--repeat", "1"]
    completed = subprocess.run(command, cwd=tmp_path, capture_output=True, text=True, timeout=60)
    assert completed.returncode == 0, completed.stdout + completed.stderr
    report = json.loads((directory / "results.json").read_text(encoding="utf-8"))
    assert report["completed"] and report["expectations_met"]
    assert [row["success"] for row in report["trials"]] == [False, True]
    assert all(row["cleanup_verified"] and row["task_unchanged"] for row in report["trials"])
    assert "physical_success=False" in completed.stdout
    assert "protocol matched: True" in completed.stdout
    record_property("subprocess_returncode", completed.returncode)
    record_property("subprocess_physical_successes", sum(row["success"] for row in report["trials"]))


def test_existing_output_is_untouched_and_missing_task_is_not_a_pass(tasks, tmp_path, record_property):
    directory = tmp_path / "existing"
    directory.mkdir()
    sentinel = directory / "results.json"
    sentinel.write_text("keep previous evidence", encoding="utf-8")
    assert protocol.main(["--task-a", str(tasks[0]), "--task-b", str(tasks[1]),
                          "--output-dir", str(directory), "--repeat", "1"]) == 1
    assert sentinel.read_text() == "keep previous evidence"
    missing_output = tmp_path / "missing-input-evidence"
    assert protocol.main(["--task-a", str(tmp_path / "missing.json"), "--task-b", str(tasks[1]),
                          "--output-dir", str(missing_output), "--repeat", "1"]) == 1
    report = json.loads((missing_output / "results.json").read_text(encoding="utf-8"))
    assert not report["completed"] and not report["expectations_met"]
    assert report["errors"] and report["trials"] == []
    record_property("missing_input_correctly_failed_protocol", not report["expectations_met"])


@pytest.mark.parametrize("missing_result", [False, True])
def test_native_exception_or_missing_result_cannot_count_as_expected_rejection(
        tasks, tmp_path, monkeypatch, record_property, missing_result):
    def fail(*args, **kwargs):
        if missing_result:
            return None
        raise RuntimeError("injected execution exception")

    monkeypatch.setattr(protocol, "run_trial", fail)
    directory = tmp_path / "injected-error-evidence"
    assert protocol.main(["--task-a", str(tasks[0]), "--task-b", str(tasks[1]),
                          "--output-dir", str(directory), "--repeat", "1"]) == 1
    report = json.loads((directory / "results.json").read_text(encoding="utf-8"))
    assert report["completed"] and not report["expectations_met"]
    assert len(report["trials"]) == 2
    assert all(row["observed_outcome"] == "runtime_error" and row["result"] is None
               and row["error_traceback"] and not row["expectation_met"] for row in report["trials"])
    record_property("fault_injection", "missing_result" if missing_result else "execution_exception")
    record_property("injected_error_correctly_failed_protocol", True)


def test_task_changed_after_its_attempt_is_caught_by_final_hash_check(
        tasks, tmp_path, monkeypatch, record_property):
    original_run = protocol.run_trial

    def mutate_after_b(world, task):
        result = original_run(world, task)
        if task.actions[1].zone_id == "zone_B":
            tasks[0].write_text("{}", encoding="utf-8")
        return result

    monkeypatch.setattr(protocol, "run_trial", mutate_after_b)
    report = protocol.verify_destination_failure(*tasks, tmp_path / "mutation-evidence", repeat=1)
    assert report["completed"] and not report["expectations_met"]
    assert [row["result"]["success"] for row in report["trials"]] == [False, True]
    assert not report["task_sources"]["zone_A"]["unchanged"]
    assert any("task changed" in error for error in report["errors"])
    record_property("fault_injection", "post_attempt_task_mutation")
    record_property("final_hash_change_correctly_failed_protocol", True)


def test_cleanup_exception_is_preserved_even_when_physics_succeeded(
        tasks, tmp_path, monkeypatch, record_property):
    original_scene = protocol.PyBulletScene

    class BrokenCleanupScene(original_scene):
        def close(self):
            was_open = self.client_id is not None
            super().close()
            if was_open:
                raise RuntimeError("injected cleanup exception after actual disconnect")

    monkeypatch.setattr(protocol, "PyBulletScene", BrokenCleanupScene)
    report = protocol.verify_destination_failure(*tasks, tmp_path / "cleanup-error-evidence", repeat=1)
    assert report["completed"] and not report["expectations_met"]
    assert report["trials"][1]["result"]["success"]
    assert report["errors"] and "cleanup exception" in report["cleanup_checks"][0]["error"]
    assert not any(row["expectation_met"] for row in report["trials"])
    record_property("fault_injection", "post_disconnect_cleanup_exception")
    record_property("cleanup_error_correctly_failed_protocol", True)
