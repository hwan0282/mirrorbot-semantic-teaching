"""Real DIRECT evaluation, failure retention, and portable JSON/CSV evidence."""

import csv
import hashlib
import json
from pathlib import Path
from threading import current_thread, main_thread

import pytest

pytest.importorskip("pybullet")
pytest.importorskip("pybullet_data")

from mirrorbot.cli import main
from mirrorbot.interaction.runtime import HandInput
from mirrorbot.sim.evaluation import evaluate_starts, load_scenarios
from mirrorbot.sim.scene import PyBulletScene

ROOT = Path(__file__).resolve().parents[1]


def setup_files(tmp_path, cases):
    task = tmp_path / "saved-task.json"
    task.write_bytes((ROOT / "docs/evidence/phase2_3/taught-task.json").read_bytes())
    scenarios = tmp_path / "scenarios.json"
    scenarios.write_text(json.dumps({"schema_version": 1, "cases": cases}), encoding="utf-8")
    return task, scenarios, tmp_path / "results.json", tmp_path / "results.csv"


def case(name, pose, outcome):
    return {"id": name, "cube_position_m": pose, "expected_outcome": outcome}


def test_real_saved_task_replans_and_logs_all_positive_and_negative_attempts(tmp_path, monkeypatch):
    def forbidden_input(*args, **kwargs):
        raise AssertionError("Evaluation must never even create a camera pipeline")

    monkeypatch.setattr(HandInput, "__init__", forbidden_input)
    original_reset = PyBulletScene.reset
    reset_threads = []

    def reset(world, *args, **kwargs):
        reset_threads.append(current_thread())
        assert current_thread() is not main_thread()
        return original_reset(world, *args, **kwargs)

    monkeypatch.setattr(PyBulletScene, "reset", reset)
    paths = setup_files(tmp_path, [
        case("left", [0.45, -0.14, 0.08], "success"),
        case("short", [0.52, 0.18, 0.08], "success"),
        case("unreachable", [0.90, 0, 0.08], "execution_failure"),
        case("bad", [0.57, 0, 0.02], "invalid_position"),
    ])
    before = paths[0].read_bytes()
    report = evaluate_starts(*paths)
    assert report["completed"] and report["expectations_met"]
    assert report["attempts"] == report["attempts_planned"] == 4
    assert report["successes"] == 2 and report["execution_failures"] == 1
    assert report["invalid_positions"] == 1 and report["runtime_errors"] == 0
    assert paths[0].read_bytes() == before
    assert report["task_sha256"] == hashlib.sha256(before).hexdigest()
    assert len(reset_threads) == 6  # each physical attempt: initial world then selected reset
    for trial in report["trials"][:3]:
        assert trial["camera_reads_during"] == 0
        assert trial["actual_start_m"][:2] == pytest.approx(trial["requested_start_m"][:2], abs=1e-3)
        approach = trial["result"]["motion_steps"][0]["xyz_m"]
        assert approach[:2] == trial["actual_start_m"][:2]
        assert trial["scene_revision"] == 2
        assert trial["execution_elapsed_s"] > 0
    assert "workspace" in report["trials"][2]["failure_reason"]
    invalid = report["trials"][3]
    assert invalid["target_error_m"] is None and invalid["execution_elapsed_s"] is None
    assert all(t["task_unchanged"] and t["attempt_elapsed_s"] > 0 for t in report["trials"])
    assert json.loads(paths[2].read_text()) == json.loads(json.dumps(report, allow_nan=False))
    with paths[3].open(newline="", encoding="utf-8") as stream:
        rows = list(csv.DictReader(stream))
    assert len(rows) == 4
    assert rows[2]["success"] == "False" and rows[2]["failure_reason"]
    assert rows[3]["target_error_m"] == ""  # no invented zero error for rejected cases
    existing = paths[2].read_bytes()
    with pytest.raises(ValueError, match="already exists"):
        evaluate_starts(*paths)
    assert paths[2].read_bytes() == existing


def test_cli_retains_unexpected_failure_continues_and_returns_nonzero(tmp_path):
    task, scenarios, output, csv_path = setup_files(tmp_path, [
        case("unexpected_failure", [0.90, 0, 0.08], "success"),
        case("after_failure", [0.57, 0, 0.08], "success"),
    ])
    assert main(["evaluate-starts", "--task", str(task), "--scenarios", str(scenarios),
                 "--output", str(output), "--csv", str(csv_path), "--repeat", "2"]) == 1
    report = json.loads(output.read_text())
    assert report["completed"] and not report["expectations_met"]
    assert report["attempts"] == 4 and report["successes"] == 2
    assert [t["case_id"] for t in report["trials"]] == [
        "unexpected_failure", "unexpected_failure", "after_failure", "after_failure"]
    assert all(t["failure_reason"] for t in report["trials"][:2])
    assert all(t["success"] for t in report["trials"][2:])


def test_invalid_protocol_and_output_collisions_cannot_modify_saved_task(tmp_path):
    paths = setup_files(tmp_path, [case("bad", [True, 0, 0.08], "invalid_position")])
    before = paths[0].read_bytes()
    with pytest.raises(ValueError, match="distinct"):
        evaluate_starts(paths[0], paths[1], paths[0], paths[3])
    with pytest.raises(ValueError, match="positive integer"):
        evaluate_starts(*paths, repeat=True)
    assert paths[0].read_bytes() == before
    paths[1].write_text('{"schema_version":1,"cases":[{"id":"x","cube_position_m":[NaN,0,0.08],"expected_outcome":"invalid_position"}]}')
    with pytest.raises(ValueError, match="Nonstandard JSON"):
        load_scenarios(paths[1])
    paths[1].write_text(json.dumps({"schema_version": 1, "cases": [case("x", [], [])]}))
    with pytest.raises(ValueError, match="known expected_outcome"):
        load_scenarios(paths[1])


def test_checkpoint_temporary_files_cannot_clobber_a_task_named_like_old_temp(tmp_path):
    task, scenarios, output, csv_path = setup_files(
        tmp_path, [case("invalid", [False, 0, 0.08], "invalid_position")])
    prior_temp_task = output.with_suffix(output.suffix + ".tmp")
    task.rename(prior_temp_task)
    before = prior_temp_task.read_bytes()
    report = evaluate_starts(prior_temp_task, scenarios, output, csv_path)
    assert report["completed"] and report["expectations_met"]
    assert report["invalid_positions"] == 1
    assert prior_temp_task.read_bytes() == before
    assert list(tmp_path.glob(".results.*.tmp")) == []


def test_worker_failure_preserves_original_reason_instead_of_treating_idle_as_success(tmp_path, monkeypatch):
    from mirrorbot.sim import session

    def fail(*args, **kwargs):
        raise RuntimeError("injected physics worker failure")

    monkeypatch.setattr(session, "run_trial", fail)
    paths = setup_files(tmp_path, [case("worker_error", [0.57, 0, 0.08], "success")])
    report = evaluate_starts(*paths)
    assert report["completed"] and not report["expectations_met"]
    assert report["runtime_errors"] == 1 and report["successes"] == 0
    trial = report["trials"][0]
    assert "injected physics worker failure" in trial["failure_reason"]
    assert "RuntimeError: injected physics worker failure" in trial["error_traceback"]
    assert trial["result"] is None


def test_task_disappearing_during_attempt_still_produces_a_failed_ledger_row(tmp_path, monkeypatch):
    from mirrorbot.sim import evaluation

    paths = setup_files(tmp_path, [case("invalid", [0.57, 0, 0.02], "invalid_position")])
    original = evaluation.validate_cube_position

    def disappear(position):
        paths[0].unlink()
        return original(position)

    monkeypatch.setattr(evaluation, "validate_cube_position", disappear)
    report = evaluation.evaluate_starts(*paths)
    assert report["completed"] and report["attempts"] == 1
    assert not report["expectations_met"] and report["runtime_errors"] == 1
    assert not report["trials"][0]["task_unchanged"]
    assert report["trials"][0]["task_verification_error"]


def test_late_shutdown_error_cannot_leave_a_successful_trial_in_the_ledger(tmp_path, monkeypatch):
    from mirrorbot.sim import evaluation

    original_close = evaluation.TeachingRuntime.close

    def close(runtime):
        original_close(runtime)  # actual successful DIRECT execution and cleanup
        runtime.record("simulation_error", message="injected late owner error",
                       traceback="injected shutdown traceback")

    monkeypatch.setattr(evaluation.TeachingRuntime, "close", close)
    paths = setup_files(tmp_path, [case("late_error", [0.57, 0, 0.08], "success")])
    report = evaluation.evaluate_starts(*paths)
    assert not report["expectations_met"] and report["runtime_errors"] == 1
    trial = report["trials"][0]
    assert trial["result"]["success"]  # the physics result is retained unchanged
    assert not trial["success"]
    assert "injected late owner error" in trial["failure_reason"]
    assert "injected shutdown traceback" in trial["error_traceback"]
