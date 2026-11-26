"""The protocol must reject missing/skipped cases and retain command failures."""

import importlib.util
import csv
import hashlib
import json
import os
from pathlib import Path
import sys

import pytest


@pytest.fixture
def protocol():
    path = Path(__file__).resolve().parents[1] / "scripts/run_evaluation.py"
    spec = importlib.util.spec_from_file_location("mirrorbot_protocol_under_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_junit_parser_preserves_failures_skips_and_measured_properties(tmp_path, protocol):
    path = tmp_path / "results.xml"
    path.write_text('''<testsuites><testsuite>
      <testcase file="tests/test_input.py" name="test_input[A]" time="0.125">
        <properties><property name="input_kind" value="synthetic_landmarks"/></properties>
      </testcase>
      <testcase file="tests/test_input.py" name="test_input[B]" time="0.1"><skipped/></testcase>
      <testcase classname="tests.test_other" name="test_failed"><failure message="bad"/></testcase>
      <testcase classname="tests.test_other" name="test_error"><error/></testcase>
    </testsuite></testsuites>''', encoding="utf-8")
    rows = protocol.read_junit(path)
    assert [r["status"] for r in rows] == ["passed", "skipped", "failure", "error"]
    assert rows[0]["elapsed_s"] == .125
    assert rows[0]["properties"]["input_kind"] == "synthetic_landmarks"
    assert rows[2]["file"] == "tests/test_other.py"
    assert not protocol.test_requirement(rows, "test_input.py", "test_input", 2)["passed"]
    assert not protocol.test_requirement(rows, "test_missing.py")["passed"]
    assert not protocol.test_requirement(rows, "test_input.py", "test_inpu")["passed"]
    assert protocol.test_requirement(rows, "test_input.py", "test_input[A]")["passed"]


def test_empty_junit_cannot_count_as_a_successful_protocol(tmp_path, protocol):
    path = tmp_path / "empty.xml"
    path.write_text('<testsuites><testsuite tests="999"/></testsuites>', encoding="utf-8")
    with pytest.raises(ValueError, match="no executed"):
        protocol.read_junit(path)


def test_failed_child_command_is_recorded_with_exit_and_output(tmp_path, protocol):
    log = tmp_path / "failed.log"
    result = protocol.run_command([sys.executable, "-c", "print('measured failure'); raise SystemExit(3)"],
                                  log, os.environ.copy(), cwd=tmp_path, timeout=15)
    assert result["status"] == "failed" and result["returncode"] == 3
    assert result["elapsed_s"] > 0 and result["pid"] > 0
    assert "measured failure" in log.read_text(encoding="utf-8")


def test_timed_out_child_is_terminated_and_never_passes(tmp_path, protocol):
    result = protocol.run_command([sys.executable, "-c", "import time; time.sleep(2)"],
                                  tmp_path / "timeout.log", os.environ.copy(), cwd=tmp_path, timeout=.05)
    assert result["status"] == "timed_out"
    assert result["returncode"] is None
    assert result["error"] and result["elapsed_s"] > 0


def test_source_fingerprint_tracks_code_not_reports_and_normalizes_newlines(tmp_path, protocol):
    (tmp_path / "src").mkdir()
    code = tmp_path / "src/module.py"
    code.write_bytes(b"answer = 1\r\n")
    first = protocol.source_fingerprint(tmp_path)
    code.write_bytes(b"answer = 1\n")
    assert protocol.source_fingerprint(tmp_path) == first
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs/report.md").write_text("Documentation only", encoding="utf-8")
    assert protocol.source_fingerprint(tmp_path) == first
    code.write_text("answer = 2\n", encoding="utf-8")
    assert protocol.source_fingerprint(tmp_path)["sha256"] != first["sha256"]
    (tmp_path / "repro").mkdir()
    lock = tmp_path / "repro/versions.txt"
    lock.write_text("package==1\n", encoding="utf-8")
    locked = protocol.source_fingerprint(tmp_path)
    assert "repro/versions.txt" in locked["files"]
    lock.write_text("package==2\n", encoding="utf-8")
    assert protocol.source_fingerprint(tmp_path)["sha256"] != locked["sha256"]


def test_existing_results_and_invalid_repeat_are_rejected_before_any_run(tmp_path, protocol):
    sentinel = tmp_path / "prior-result.json"
    sentinel.write_text('{"failed_trial":true}', encoding="utf-8")
    with pytest.raises(SystemExit) as exc:
        protocol.main(["--output-dir", str(tmp_path)])
    assert exc.value.code == 2
    assert sentinel.read_text(encoding="utf-8") == '{"failed_trial":true}'
    with pytest.raises(SystemExit) as exc:
        protocol.main(["--output-dir", str(tmp_path / "new"), "--repeat", "0"])
    assert exc.value.code == 2 and not (tmp_path / "new").exists()


def test_duplicate_destination_results_cannot_hide_missing_recovery(tmp_path, protocol):
    path = tmp_path / "results.json"
    duplicate = {"repetition": 1, "case_id": "unreachable_destination"}
    path.write_text(json.dumps({"completed": True, "expectations_met": True,
                                "trials": [duplicate, duplicate]}), encoding="utf-8")
    with pytest.raises(ValueError, match="missing or duplicated"):
        protocol.validate_destination(path, 1)


def test_cli_log_retains_primary_error_and_secondary_cleanup_notes(monkeypatch, capsys):
    from mirrorbot import cli

    original = RuntimeError("original operation failed")
    original.add_note("tracker release also failed")

    def fail(args):
        raise original

    monkeypatch.setattr(cli, "doctor", fail)
    with pytest.raises(SystemExit) as caught:
        cli.main(["doctor"])
    assert caught.value.code == 1
    error = capsys.readouterr().err
    assert "original operation failed" in error and "tracker release also failed" in error


def test_protocol_removes_inherited_pytest_filters_and_plugins(monkeypatch, protocol):
    monkeypatch.setenv("PYTEST_ADDOPTS", "-k not_perception")
    monkeypatch.setenv("PYTEST_PLUGINS", "unrelated_plugin")
    monkeypatch.setenv("PYTEST_DISABLE_PLUGIN_AUTOLOAD", "0")
    env, removed = protocol.controlled_environment()
    assert {"PYTEST_ADDOPTS", "PYTEST_PLUGINS", "PYTEST_DISABLE_PLUGIN_AUTOLOAD"} <= set(removed)
    assert "PYTEST_ADDOPTS" not in env and "PYTEST_PLUGINS" not in env
    assert env["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] == "1"
    assert env["PYTHONPATH"] == str(protocol.ROOT / "src")


def test_collection_must_match_exact_executed_nodes_with_windows_paths(tmp_path, protocol):
    collected = tmp_path / "collection.log"
    collected.write_text("tests/test_input.py::test_input[A]\n"
                         "tests/test_other.py::TestGroup::test_ready\n2 tests collected\n", encoding="utf-8")
    expected = protocol.read_collection(collected)
    junit = tmp_path / "results.xml"
    junit.write_text('''<testsuites><testsuite>
      <testcase file="tests\\\\test_input.py" classname="tests.test_input" name="test_input[A]"/>
      <testcase file="tests\\\\test_other.py" classname="tests.test_other.TestGroup" name="test_ready"/>
    </testsuite></testsuites>''', encoding="utf-8")
    rows = protocol.read_junit(junit)
    protocol.require_matching_nodes(rows, expected)
    with pytest.raises(ValueError, match="differ"):
        protocol.require_matching_nodes(rows[:1], expected)
    with pytest.raises(ValueError, match="differ"):
        protocol.require_matching_nodes(rows + [rows[0]], expected)
    collected.write_text("tests/test_input.py::test_input[A]\n" * 2, encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate"):
        protocol.read_collection(collected)


def test_matrix_cannot_drop_an_entire_negative_scenario(tmp_path, protocol):
    # Fabricated validator input only: no physical observations are asserted here.
    cases = [{"id": "reachable", "position_m": [.5, 0, .08]},
             {"id": "invalid", "position_m": [0, 0, -1]}]
    source = tmp_path / "scenarios.json"
    source.write_text(json.dumps({"cases": cases}), encoding="utf-8")
    result = tmp_path / "matrix.json"
    result.write_text(json.dumps({"completed": True, "expectations_met": True,
                                 "repeat": 1, "scenarios": cases[:1], "trials": [],
                                 "attempts": 0}), encoding="utf-8")
    with pytest.raises(ValueError, match="protocol input"):
        protocol.validate_matrix(result, tmp_path / "unused.csv", tmp_path / "unused-task.json",
                                 "zone_A", 1, source)


@pytest.mark.parametrize("corruption", ["outcome", "expected", "requested", "actual"])
def test_matrix_binds_each_observation_to_its_input_and_physical_result(tmp_path, protocol, corruption):
    # Synthetic ledger fixture tests the validator; it is not execution evidence.
    cases = [{"id": str(i), "cube_position_m": [.45 + i * .01, 0, .08],
              "expected_outcome": "success"} for i in range(7)]
    source, task = tmp_path / "scenarios.json", tmp_path / "task.json"
    source.write_text(json.dumps({"cases": cases}), encoding="utf-8")
    task.write_text("{}", encoding="utf-8")
    trials = []
    for case in cases:
        start = [*case["cube_position_m"][:2], .07]
        trials.append({"case_id": case["id"], "repetition": 1, "expected_outcome": "success",
                       "observed_outcome": "success", "expectation_met": True, "task_unchanged": True,
                       "target_zone_id": "zone_A", "attempt_elapsed_s": 1, "success": True,
                       "requested_start_m": case["cube_position_m"].copy(), "actual_start_m": start.copy(),
                       "target_error_m": .001, "camera_reads_during": 0, "failure_reason": None,
                       "result": {"success": True, "start_m": start.copy(), "target_zone_id": "zone_A",
                                  "target_error_m": .001, "motion_steps": [{"xyz_m": start.copy()}]}})
    data = {"completed": True, "expectations_met": True, "repeat": 1, "scenarios": cases,
            "attempts": 7, "trials": trials, "task_sha256": hashlib.sha256(task.read_bytes()).hexdigest()}
    output, ledger = tmp_path / "matrix.json", tmp_path / "matrix.csv"
    with ledger.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=["case_id", "repetition", "observed_outcome"])
        writer.writeheader()
        writer.writerows({key: row[key] for key in writer.fieldnames} for row in trials)
    output.write_text(json.dumps(data), encoding="utf-8")
    assert protocol.validate_matrix(output, ledger, task, "zone_A", 1, source)["successes"] == 7
    row = trials[0]
    if corruption == "outcome":
        row["success"] = row["result"]["success"] = False
        row["failure_reason"] = "fabricated relabelling"
    elif corruption == "expected":
        row["expected_outcome"] = "execution_failure"
    elif corruption == "requested":
        row["requested_start_m"][0] += .02
    else:
        row["actual_start_m"][0] += .02
    output.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError):
        protocol.validate_matrix(output, ledger, task, "zone_A", 1, source)
