"""Run the reproducible Phase 4C automated protocol; never opens a webcam.

The full pytest stage includes explicitly synthetic inputs/fault injection.
Manual webcam verification is a separate, unexecuted section of the report.
"""

from __future__ import annotations

import argparse
import csv
from datetime import datetime, timezone
import hashlib
from importlib.metadata import PackageNotFoundError, version
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import time
import traceback
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
STAGES = ("collection", "regression", "persistence", "matrix_A", "matrix_B", "destination_failure")


def controlled_environment() -> tuple[dict, list[str]]:
    env = os.environ.copy()
    removed = sorted(key for key in env if key.startswith("PYTEST_"))
    for key in removed:
        env.pop(key)
    prefix = Path(sys.executable).parent
    env["PATH"] = os.pathsep.join(map(str, [prefix, prefix / "Library/bin", prefix / "Scripts"])) + os.pathsep + env.get("PATH", "")
    env["PYTHONPATH"], env["PY_COLORS"] = str(ROOT / "src"), "0"
    env["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
    return env, removed


def canonical_test_file(file: str) -> str:
    path = Path(file.replace("\\", "/"))
    if path.is_absolute():
        path = path.relative_to(ROOT)
    return path.as_posix()


def read_collection(path: Path) -> list[str]:
    nodes = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip().replace("\\", "/")
        if line.startswith("tests/") and "::" in line:
            file, name = line.split("::", 1)
            nodes.append(canonical_test_file(file) + "::" + name)
    if not nodes or len(nodes) != len(set(nodes)):
        raise ValueError("Collection has no nodes or duplicate node IDs")
    return nodes


def source_fingerprint(root: Path = ROOT) -> dict:
    paths = set()
    for pattern in ("src/**/*.py", "tests/**/*.py", "scripts/**/*.py", "examples/**/*.json",
                    "*.ps1", "environment*.yml", "pyproject.toml", "repro/**/*"):
        paths.update(root.glob(pattern))
    files = {path.relative_to(root).as_posix(): hashlib.sha256(
        path.read_text(encoding="utf-8-sig").replace("\r\n", "\n").encode("utf-8")).hexdigest()
             for path in sorted(paths) if path.is_file()}
    digest = hashlib.sha256(json.dumps(files, sort_keys=True).encode("utf-8")).hexdigest()
    return {"sha256": digest, "normalization": "UTF-8 text, LF newlines", "files": files}


def environment() -> dict:
    packages = {}
    for package in ("mirrorbot-rdk", "pybullet", "pytest", "numpy", "mediapipe",
                    "opencv-contrib-python", "Pillow"):
        try:
            packages[package] = version(package)
        except PackageNotFoundError:
            packages[package] = None
    return {"python": platform.python_version(), "executable": sys.executable,
            "platform": platform.platform(), "packages": packages,
            "physics": "PyBullet DIRECT; simplified fixed attachment",
            "webcam_inference": "not_run_this_phase"}


def read_junit(path: Path) -> list[dict]:
    tree = ET.parse(path)
    rows = []
    for case in tree.findall(".//testcase"):
        status = next((name for name in ("failure", "error", "skipped") if case.find(name) is not None), "passed")
        file = canonical_test_file(case.get("file") or case.get("classname", "").replace(".", "/") + ".py")
        classname = case.get("classname", "")
        module_name = file.removesuffix(".py").replace("/", ".")
        class_suffix = classname[len(module_name) + 1:] if classname.startswith(module_name + ".") else ""
        nodeid = file + "::" + (class_suffix.replace(".", "::") + "::" if class_suffix else "") + case.get("name", "")
        rows.append({"file": file, "name": case.get("name", ""), "nodeid": nodeid,
                     "status": status, "elapsed_s": float(case.get("time", "0")),
                     "properties": {p.get("name"): p.get("value") for p in case.findall("./properties/property")}})
    if not rows:
        raise ValueError("JUnit contains no executed testcase records")
    return rows


def require_matching_nodes(rows: list[dict], expected: list[str]) -> None:
    actual = [row["nodeid"] for row in rows]
    if len(actual) != len(set(actual)) or set(actual) != set(expected):
        missing, extra = sorted(set(expected) - set(actual)), sorted(set(actual) - set(expected))
        raise ValueError(f"Collected/executed test nodes differ: missing={missing}, extra={extra}")


def test_requirement(rows: list[dict], file: str, function: str | None = None,
                     minimum: int = 1) -> dict:
    matched = [r for r in rows if Path(r["file"]).name == file
               and (function is None or r["name"] == function or r["name"].startswith(function + "["))]
    return {"file": file, "function": function, "minimum_cases": minimum,
            "matched_cases": len(matched), "passed": len(matched) >= minimum
            and all(r["status"] == "passed" for r in matched),
            "cases": [r["file"] + "::" + r["name"] for r in matched]}


def run_command(command: list[str], log: Path, env: dict, *, cwd: Path = ROOT,
                timeout: float = 900, heartbeat=None) -> dict:
    started = time.perf_counter()
    row = {"command": command, "cwd": str(cwd), "log": log.name,
           "status": "running", "returncode": None, "elapsed_s": 0.0, "error": None}
    process = None
    with log.open("w", encoding="utf-8") as stream:
        try:
            process = subprocess.Popen(command, cwd=cwd, env=env, stdout=stream, stderr=subprocess.STDOUT)
            row["pid"] = process.pid
            if heartbeat:
                heartbeat(row)
            while True:
                remaining = timeout - (time.perf_counter() - started)
                if remaining <= 0:
                    process.kill()
                    process.wait(timeout=15)
                    row.update(status="timed_out", error=f"Command exceeded {timeout}s")
                    break
                try:
                    row["returncode"] = process.wait(timeout=min(30, remaining))
                    row["status"] = "passed" if row["returncode"] == 0 else "failed"
                    break
                except subprocess.TimeoutExpired:
                    row["elapsed_s"] = time.perf_counter() - started
                    print(f"Running: {log.stem} ({row['elapsed_s']:.1f}s)", flush=True)
                    if heartbeat:
                        heartbeat(row)
        except OSError as exc:
            row.update(status="launch_error", error=str(exc))
        finally:
            if process is not None and process.poll() is None:
                process.kill()
                process.wait(timeout=15)
    row["elapsed_s"] = time.perf_counter() - started
    return row


def validate_matrix(path: Path, csv_path: Path, task_path: Path, zone: str, repeat: int,
                    scenarios_path: Path = ROOT / "examples/dynamic_starts.json") -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    trials = data["trials"]
    if not data["completed"] or not data["expectations_met"] or data["repeat"] != repeat:
        raise ValueError(f"{zone}: incomplete or failed trial protocol")
    input_scenarios = json.loads(scenarios_path.read_text(encoding="utf-8"))["cases"]
    if data["scenarios"] != input_scenarios:
        raise ValueError(f"{zone}: reported scenarios do not match the protocol input")
    if len(trials) != len(data["scenarios"]) * repeat or data["attempts"] != len(trials):
        raise ValueError(f"{zone}: missing trial results")
    expected_keys = {(case["id"], repetition) for case in data["scenarios"] for repetition in range(1, repeat + 1)}
    actual_keys = [(trial["case_id"], trial["repetition"]) for trial in trials]
    if set(actual_keys) != expected_keys or len(actual_keys) != len(set(actual_keys)):
        raise ValueError(f"{zone}: duplicate or missing scenario repetitions")
    if data["task_sha256"] != hashlib.sha256(task_path.read_bytes()).hexdigest():
        raise ValueError(f"{zone}: saved task bytes changed")
    scenarios_by_id = {case["id"]: case for case in input_scenarios}
    for trial in trials:
        scenario = scenarios_by_id[trial["case_id"]]
        if (trial["expected_outcome"] != scenario["expected_outcome"]
                or trial["requested_start_m"] != scenario["cube_position_m"]):
            raise ValueError(f"{zone}: a trial changed its scenario input or expectation")
        if (not trial["expectation_met"] or trial["expected_outcome"] != trial["observed_outcome"]
                or not trial["task_unchanged"]
                or trial["target_zone_id"] != zone or trial["attempt_elapsed_s"] < 0):
            raise ValueError(f"{zone}: a trial invariant failed")
        result = trial["result"]
        if result is not None:
            if trial["camera_reads_during"] != 0 or result["target_zone_id"] != zone:
                raise ValueError(f"{zone}: input isolation or target identity failed")
            observed = "success" if result["success"] else "execution_failure"
            if bool(result["success"]) != bool(trial["success"]) or trial["observed_outcome"] != observed:
                raise ValueError(f"{zone}: physical failure was relabelled")
            if (trial["actual_start_m"] != result["start_m"]
                    or trial["target_error_m"] != result["target_error_m"]
                    or any(abs(result["start_m"][axis] - scenario["cube_position_m"][axis]) > .001
                           for axis in (0, 1))
                    or result["motion_steps"][0]["xyz_m"][:2] != result["start_m"][:2]):
                raise ValueError(f"{zone}: measured start or planning snapshot differs from its scenario")
        elif trial["observed_outcome"] != "invalid_position" or trial["target_error_m"] is not None:
            raise ValueError(f"{zone}: missing physics result or fabricated error measurement")
        if not trial["success"] and not trial["failure_reason"]:
            raise ValueError(f"{zone}: failure has no reason")
    with csv_path.open(newline="", encoding="utf-8") as stream:
        csv_rows = list(csv.DictReader(stream))
    if [(r["case_id"], int(r["repetition"]), r["observed_outcome"]) for r in csv_rows] != [
            (r["case_id"], r["repetition"], r["observed_outcome"]) for r in trials]:
        raise ValueError(f"{zone}: CSV and JSON trial ledgers differ")
    good = [t for t in trials if t["success"]]
    if len({tuple(t["requested_start_m"]) for t in good}) < 6:
        raise ValueError(f"{zone}: fewer than six distinct measured successful starts")
    return {"attempts": len(trials), "successes": len(good),
            "execution_failures": sum(t["observed_outcome"] == "execution_failure" for t in trials),
            "invalid_positions": sum(t["observed_outcome"] == "invalid_position" for t in trials),
            "max_successful_error_m": max(t["target_error_m"] for t in good),
            "task_sha256": data["task_sha256"]}


def validate_persistence(folder: Path) -> dict:
    data = json.loads((folder / "processes.json").read_text(encoding="utf-8"))
    names = ("teach-A", "restart-A", "teach-B", "restart-B", "legacy-B")
    if (not data["completed"] or [p["name"] for p in data["processes"]] != list(names)
            or any(p["returncode"] != 0 for p in data["processes"])):
        raise ValueError("Fresh-process persistence did not complete")
    executions = 0
    for name in names:
        session = json.loads((folder / f"{name}-session.json").read_text(encoding="utf-8"))
        zone = "zone_A" if name.endswith("-A") else "zone_B"
        modes = ["teach", "replay"] if name.startswith("teach-") else ["replay", "replay"]
        if (session["input_mode"] != "manual_events_or_mouse" or session["camera_reads"] != 0
                or session["input_active"] or session["events"][-1]["event"] != "application_closed"
                or [e["mode"] for e in session["executions"]] != modes):
            raise ValueError(f"{name}: startup, modes, input isolation or shutdown failed")
        for execution in session["executions"]:
            if (not execution["result"]["success"] or execution["result"]["target_zone_id"] != zone
                    or execution["camera_reads_during"] != 0):
                raise ValueError(f"{name}: physical replay failed")
            executions += 1
        if name.startswith("restart-") and not any(e["event"] == "task_restored" for e in session["events"]):
            raise ValueError(f"{name}: no startup task restore")
    for suffix in ("A", "B"):
        path = folder / f"taught-{suffix}.json"
        task = json.loads(path.read_text(encoding="utf-8"))
        if (set(task) != {"schema_version", "name", "actions"} or task["schema_version"] != 1
                or task["actions"] != [{"action": "pick", "object_id": "red_cube"},
                                       {"action": "place", "zone_id": "zone_" + suffix}]
                or hashlib.sha256(path.read_bytes()).hexdigest() != data["tasks"]["zone_" + suffix]["sha256"]):
            raise ValueError("Saved Task format, identity or hash changed")
    if executions != 10 or data["successful_executions"] != executions:
        raise ValueError("Fresh-process execution count is incomplete")
    return {"fresh_processes": len(names), "successful_executions": executions,
            "source": "manual_events_not_webcam"}


def validate_destination(path: Path, repeat: int) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    trials = data["trials"]
    if not data["completed"] or not data["expectations_met"] or len(trials) != repeat * 2:
        raise ValueError("Destination rejection/recovery protocol incomplete")
    actual_keys = [(t["repetition"], t["case_id"]) for t in trials]
    expected_keys = {(r, case) for r in range(1, repeat + 1) for case in ("unreachable_destination", "reset_recovery")}
    if set(actual_keys) != expected_keys or len(actual_keys) != len(set(actual_keys)):
        raise ValueError("Destination repetitions are missing or duplicated")
    for t in trials:
        if (not t["expectation_met"] or t["expected_outcome"] != t["observed_outcome"]
                or not t["task_unchanged"] or not t["cleanup_verified"]):
            raise ValueError("Destination trial invariants or native cleanup failed")
        result = t["result"]
        if result is None or bool(t["success"]) != bool(result["success"]):
            raise ValueError("Missing or relabelled physical destination result")
        if t["case_id"] == "unreachable_destination":
            if (result["success"] or "workspace" not in (result["failure_reason"] or "").lower()
                    or result["target_m"][0] != 0.90 or len(result["motion_steps"]) != 5
                    or result["motion_steps"][-1]["xyz_m"][0] != 0.90
                    or result["released"] or t["native_constraint_count"] < 1):
                raise ValueError("Destination case did not fail at placement after grasping")
        elif t["case_id"] == "reset_recovery":
            if not result["success"] or not result["released"] or t["native_constraint_count"] != 0:
                raise ValueError("Reset did not recover the physical task")
        else:
            raise ValueError("Unexpected destination case")
    return {"attempts": len(trials), "expected_execution_failures": repeat,
            "successful_reset_recoveries": repeat, "native_cleanup_verified": True}


def coverage(rows: list[dict], stages: dict, summaries: dict) -> list[dict]:
    def requirements(*items):
        return [test_requirement(rows, *item) for item in items]
    nodes = {
        "release_launcher_paths": requirements(
            ("test_launcher_paths.py", "test_teaching_file_paths_use_powershell_location_before_project_push", 4),
            ("test_launcher_paths.py", "test_local_config_prefix_uses_config_directory", 8),
            ("test_launcher_paths.py", "test_real_headless_demo_uses_relative_environment_after_set_location", 2),
            ("test_launcher_paths.py", "test_real_events_teaching_resolves_all_relative_paths_after_set_location", 2)),
        "release_input_close_recovery": requirements(
            ("test_runtime_release_fixes.py", "test_input_close_failure_submits_nothing_and_reset_recovers_real_execution", 4),
            ("test_runtime_release_fixes.py", "test_direct_reset_after_close_failure_never_reads_retained_input"),
            ("test_runtime_release_fixes.py", "test_direct_reset_keeps_stop_and_rejects_submit_if_input_close_fails_again_then_recovers")),
        "release_calibration_files": requirements(
            ("test_runtime_release_fixes.py", "test_invalid_calibration_starts_direct_with_defaults_warning_and_unchanged_file", 3),
            ("test_runtime_release_fixes.py", "test_calibration_replace_failure_preserves_previous_file_and_bounds_and_cleans_temp"),
            ("test_runtime_release_fixes.py", "test_successful_calibration_atomically_replaces_and_never_touches_old_fixed_temp_name"),
            ("test_runtime_release_fixes.py", "test_interrupted_calibration_temp_write_keeps_original_and_removes_partial_temp"),
            ("test_runtime_release_fixes.py", "test_valid_task_misused_as_calibration_is_still_rejected_before_physics")),
        "release_export_paths": requirements(
            ("test_release_export.py", "test_nested_execution_account_and_fixture_roots_are_redacted", 3),
            ("test_release_export.py", "test_temporary_fixture_owner_does_not_depend_on_current_identity", 6),
            ("test_release_export.py", "test_temporary_path_rules_preserve_public_urls_and_deployment_commands"),
            ("test_release_export.py", "test_temporary_path_export_preserves_failures_status_hashes_and_original_bytes")),
        "stop_reset": requirements(
            ("test_runtime.py", "test_runtime_busy_rejection_stop_then_reset_recovers"),
            ("test_runtime_stop_epoch.py", "test_stop_before_initial_ready_stays_latched_until_a_new_explicit_reset"),
            ("test_runtime_stop_epoch.py", "test_stop_during_reset_survives_the_old_response_and_new_reset_clears_it"),
            ("test_runtime_stop_epoch.py", "test_queued_old_reset_cannot_acknowledge_a_new_explicit_reset"),
            ("test_scene_runtime.py", "test_a_replay_busy_stop_and_dynamic_reset_preserve_camera_and_task")),
        "pinch_debouncing": requirements(
            ("test_gestures.py", "test_pinch_hysteresis_and_debounce"),
            ("test_teaching.py", "test_held_pinch_and_repeated_frame_do_not_advance_next_card"),
            ("test_interaction_reliability.py", "test_synthetic_jitter_hold_loss_rearm_teach_and_saved_replay", 2),
            ("test_interaction_reliability.py", "test_duplicate_synthetic_timestamp_cannot_select_destination")),
        "temporary_tracking_loss": requirements(
            ("test_gestures.py", "test_occluded_pinch_requires_stable_open_hand_before_new_start"),
            ("test_teaching.py", "test_tracking_loss_clears_hover_and_cannot_select_previous_pointer"),
            ("test_teaching.py", "test_occluded_hand_cannot_select_destination_until_open_hand_rearms"),
            ("test_interaction_reliability.py", "test_synthetic_jitter_hold_loss_rearm_teach_and_saved_replay", 2),
            ("test_interaction_reliability.py", "test_loss_during_confirmation_cannot_auto_execute_a_returning_held_pinch")),
        "shutdown_resources": requirements(
            ("test_session.py", "test_session_ready_reset_real_execution_and_close_cleanup"),
            ("test_session.py", "test_session_close_interrupts_a_real_execution_and_joins"),
            ("test_cleanup_reliability.py", "test_hand_input_close_attempts_both_resources_and_preserves_errors"),
            ("test_cleanup_reliability.py", "test_partial_input_close_is_inactive_and_reopen_retries_before_recovery"),
            ("test_cleanup_reliability.py", "test_capture_adapter_preserves_failed_native_handle_for_real_retry"),
            ("test_cleanup_reliability.py", "test_tracker_adapter_preserves_failed_native_handle_for_real_retry"),
            ("test_cleanup_reliability.py", "test_open_failure_keeps_original_error_and_releases_partial_resources"),
            ("test_cleanup_reliability.py", "test_input_close_failure_still_stops_and_joins_real_owner_then_retries"),
            ("test_cleanup_reliability.py", "test_failed_physics_close_does_not_latch_closed_or_block_retry"),
            ("test_cleanup_reliability.py", "test_failed_final_log_write_is_not_reported_as_successful_close"),
            ("test_cleanup_reliability.py", "test_app_preserves_business_error_and_attempts_window_after_real_shutdown_failure"),
            ("test_cleanup_reliability.py", "test_app_normal_return_still_exposes_primary_cleanup_error_and_closes_window"),
            ("test_cleanup_reliability.py", "test_desktop_read_error_remains_primary_when_input_cleanup_also_fails"),
            ("test_evaluation_protocol.py", "test_cli_log_retains_primary_error_and_secondary_cleanup_notes")),
    }
    output = []
    for topic, names, kind in (
        ("different_initial_positions", ("matrix_A", "matrix_B"), "DIRECT"),
        ("reachable_unreachable_destinations", ("matrix_A", "matrix_B", "destination_failure"), "DIRECT"),
        ("execution_success_failure", ("matrix_A", "matrix_B", "destination_failure"), "DIRECT"),
        ("saved_reload_replay", ("persistence",), "manual_events_and_DIRECT_fresh_processes"),
    ):
        output.append({"topic": topic, "passed": all(stages[n]["status"] == "passed" and n in summaries for n in names),
                       "evidence_kind": kind, "stages": list(names), "required_tests": []})
    for topic, requirements_list in nodes.items():
        output.append({"topic": topic, "passed": stages["regression"]["status"] == "passed"
                       and all(r["passed"] for r in requirements_list),
                       "evidence_kind": "synthetic_landmarks_and_DIRECT" if topic in (
                           "pinch_debouncing", "temporary_tracking_loss") else "DIRECT_and_explicit_fault_injection",
                       "stages": ["regression"], "required_tests": requirements_list})
    return output


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True, help="New output directory; never overwrites a previous run")
    parser.add_argument("--repeat", type=int, default=3)
    args = parser.parse_args(argv)
    if args.repeat < 1:
        parser.error("repeat must be positive")
    output = args.output_dir.resolve()
    if output.exists():
        parser.error("output directory exists; choose a new directory to retain all previous results")
    output.mkdir(parents=True)
    env, removed_pytest_environment = controlled_environment()
    source = source_fingerprint()
    report = {"protocol_version": 1, "started_utc": datetime.now(timezone.utc).isoformat(),
              "environment": environment(), "source": source, "repeat": args.repeat,
              "pytest_environment": {"removed_variable_names": removed_pytest_environment,
                                     "plugin_autoload": "disabled; built-in plugins only", "project_addopts": "overridden empty"},
              "planned_stages": list(STAGES), "stages": {}, "summaries": {}, "coverage": [],
              "manual_webcam": {"status": "not_run_this_phase", "observations": 0,
                                "procedure": "docs/EVALUATION.md", "historical_only": "docs/PHASE2_3_EVIDENCE.md"},
              "completed": False, "automated_expectations_met": False, "errors": []}

    def save():
        temporary = output / "protocol.json.tmp"
        temporary.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8")
        temporary.replace(output / "protocol.json")

    saved = output / "persistence"
    matrices = {s: output / f"matrix-{s}.json" for s in ("A", "B")}
    commands = {
        "collection": [sys.executable, "-m", "pytest", "--collect-only", "-q", "-o", "addopts=", "tests"],
        "regression": [sys.executable, "-m", "pytest", "-q", "-o", "addopts=", "-o", "junit_family=xunit1", "--junitxml", str(output / "pytest.xml"), "tests"],
        "persistence": [sys.executable, str(ROOT / "scripts/verify_two_destinations.py"), "--output-dir", str(saved)],
        "destination_failure": [sys.executable, str(ROOT / "scripts/verify_destination_failure.py"),
                                "--task-a", str(saved / "taught-A.json"), "--task-b", str(saved / "taught-B.json"),
                                "--output-dir", str(output / "destination-failure"), "--repeat", str(args.repeat)],
    }
    for suffix in ("A", "B"):
        commands[f"matrix_{suffix}"] = [sys.executable, "-m", "mirrorbot", "evaluate-starts",
            "--task", str(saved / f"taught-{suffix}.json"), "--scene-config", str(ROOT / "examples/two_zone_scene.json"),
            "--scenarios", str(ROOT / "examples/dynamic_starts.json"), "--repeat", str(args.repeat),
            "--output", str(matrices[suffix]), "--csv", str(output / f"matrix-{suffix}.csv")]
    save()
    rows = []
    expected_nodes = []
    for name in STAGES:
        if name == "regression" and report["stages"]["collection"]["status"] != "passed":
            report["stages"][name] = {"status": "dependency_not_run", "error": "Collection did not pass"}
            save()
            continue
        if name not in ("collection", "regression", "persistence") and report["stages"]["persistence"]["status"] != "passed":
            report["stages"][name] = {"status": "dependency_not_run", "error": "Persistence stage did not pass"}
            save()
            continue
        print(f"Starting stage: {name}", flush=True)

        def heartbeat(row):
            report["stages"][name] = row.copy()
            save()

        stage = run_command(commands[name], output / f"{name}.log", env, heartbeat=heartbeat)
        report["stages"][name] = stage
        try:
            if stage["status"] != "passed":
                raise ValueError(f"Command status: {stage['status']}, exit={stage['returncode']}")
            if name == "collection":
                expected_nodes = read_collection(output / "collection.log")
                if len(expected_nodes) < 272:
                    raise ValueError("Collected fewer tests than the retained baseline")
                report["summaries"][name] = {"collected_tests": len(expected_nodes)}
                (output / "collected-nodes.json").write_text(json.dumps(expected_nodes, indent=2) + "\n", encoding="utf-8")
            elif name == "regression":
                rows = read_junit(output / "pytest.xml")
                if len(rows) < 272 or any(r["status"] != "passed" for r in rows):
                    raise ValueError("Regression suite failed, skipped cases, or lost baseline coverage")
                require_matching_nodes(rows, expected_nodes)
                report["summaries"][name] = {"tests": len(rows), "passed": len(rows), "skipped": 0}
                (output / "testcases.json").write_text(json.dumps(rows, indent=2) + "\n", encoding="utf-8")
            elif name == "persistence":
                report["summaries"][name] = validate_persistence(saved)
            elif name.startswith("matrix_"):
                suffix = name[-1]
                report["summaries"][name] = validate_matrix(matrices[suffix], output / f"matrix-{suffix}.csv",
                                                            saved / f"taught-{suffix}.json", "zone_" + suffix, args.repeat)
            else:
                report["summaries"][name] = validate_destination(output / "destination-failure/results.json", args.repeat)
        except (OSError, ValueError, KeyError, TypeError, ET.ParseError) as exc:
            stage.update(status="failed", validation_error=str(exc), validation_traceback=traceback.format_exc())
            report["errors"].append({"stage": name, "error": str(exc)})
        save()
        print(f"Finished stage: {name}: {stage['status']}", flush=True)
    report["source_unchanged"] = source_fingerprint()["sha256"] == source["sha256"]
    report["coverage"] = coverage(rows, report["stages"], report["summaries"])
    report["completed"] = all(s["status"] in ("passed", "failed") for s in report["stages"].values())
    report["automated_expectations_met"] = (report["completed"] and report["source_unchanged"]
        and all(s["status"] == "passed" for s in report["stages"].values()) and all(c["passed"] for c in report["coverage"]))
    report["finished_utc"] = datetime.now(timezone.utc).isoformat()
    save()
    with (output / "coverage.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=["topic", "passed", "evidence_kind", "stages"])
        writer.writeheader()
        for row in report["coverage"]:
            writer.writerow({key: json.dumps(row[key]) if key == "stages" else row[key] for key in writer.fieldnames})
    print(f"Automated protocol matched: {report['automated_expectations_met']}; manual webcam: not_run_this_phase", flush=True)
    return 0 if report["automated_expectations_met"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
