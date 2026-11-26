"""Reproducible saved-task replay trials through the desktop's owner thread.

This runner supplies no camera input. Expected negative cases remain failures
in the measured ledger, even when their rejection satisfies the test protocol.
"""

from __future__ import annotations

import csv
import hashlib
from importlib.metadata import version
import json
from pathlib import Path
import platform
import tempfile
import time
import traceback

from mirrorbot.domain.models import Task, Vec3
from mirrorbot.domain.scene_definition import DEFAULT_SCENE, SceneDefinition
from mirrorbot.interaction.runtime import TeachingRuntime
from .scene import validate_cube_position


OUTCOMES = {"success", "execution_failure", "invalid_position"}
CSV_FIELDS = (
    "case_id", "repetition", "expected_outcome", "observed_outcome", "expectation_met",
    "success", "requested_start_m", "actual_start_m", "final_m", "target_error_m",
    "attempt_elapsed_s", "reset_elapsed_s", "execution_elapsed_s", "failure_reason",
    "camera_reads_during", "task_unchanged", "scene_revision", "object_id", "target_zone_id",
)


def load_scenarios(path: Path) -> list[dict]:
    def nonstandard_number(value):
        raise ValueError(f"Nonstandard JSON number: {value}; use a string for an invalid-coordinate case")

    document = json.loads(path.read_text(encoding="utf-8"), parse_constant=nonstandard_number)
    if (not isinstance(document, dict) or set(document) != {"schema_version", "cases"}
            or type(document["schema_version"]) is not int or document["schema_version"] != 1
            or not isinstance(document["cases"], list) or not document["cases"]):
        raise ValueError("Scenario document requires schema_version=1 and a nonempty cases list")
    seen = set()
    for case in document["cases"]:
        if (not isinstance(case, dict)
                or set(case) - {"id", "cube_position_m", "expected_outcome", "note"}
                or not {"id", "cube_position_m", "expected_outcome"} <= set(case)
                or not isinstance(case["id"], str) or not case["id"].strip()
                or case["id"] in seen
                or not isinstance(case["expected_outcome"], str)
                or case["expected_outcome"] not in OUTCOMES):
            raise ValueError("Each scenario requires a unique id, cube_position_m and known expected_outcome")
        seen.add(case["id"])
    # Coordinates are validated per attempt, so invalid cases receive their
    # own elapsed time and reason rather than disappearing during file loading.
    return document["cases"]


def _wait(runtime: TeachingRuntime, predicate, *, timeout: float = 30.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        runtime.poll()
        if runtime.error and not runtime.ready:
            raise RuntimeError(runtime.error)
        if predicate():
            runtime.poll()
            # busy may have changed after the first poll. ERROR is published
            # before busy clears, so inspect the final drain as well.
            if runtime.error and not runtime.ready:
                raise RuntimeError(runtime.error)
            return
        time.sleep(0.005)
    runtime.stop()
    raise RuntimeError("Timed out waiting for the real simulation worker")


def _attempt(case: dict, repetition: int, task_path: Path, task_bytes: bytes,
             calibration_path: Path, scene_definition: SceneDefinition = DEFAULT_SCENE) -> dict:
    started = time.perf_counter()
    intended_task = Task.from_dict(json.loads(task_bytes))
    row = {
        "case_id": case["id"], "repetition": repetition,
        "expected_outcome": case["expected_outcome"],
        "requested_start_m": case["cube_position_m"],
        "observed_outcome": "runtime_error", "success": False,
        "failure_reason": None, "actual_start_m": None, "final_m": None,
        "target_error_m": None, "reset_elapsed_s": None, "execution_elapsed_s": None,
        "camera_reads_during": None, "scene_revision": None, "result": None,
        "error_traceback": None,
        "object_id": intended_task.actions[0].object_id,
        "target_zone_id": intended_task.actions[1].zone_id,
    }
    runtime = None
    try:
        try:
            position = validate_cube_position(Vec3.from_json(case["cube_position_m"]))
        except (TypeError, ValueError) as exc:
            row.update(observed_outcome="invalid_position", failure_reason=str(exc))
        else:
            runtime = TeachingRuntime(manual=True, gui=False, task_path=task_path,
                                      calibration_path=calibration_path, log_path=None,
                                      scene_definition=scene_definition)
            _wait(runtime, lambda: runtime.ready and not runtime.session.busy)
            reset_started = time.perf_counter()
            runtime.reset(cube_position=position)
            _wait(runtime, lambda: not runtime.session.busy)
            row["reset_elapsed_s"] = time.perf_counter() - reset_started
            execution_started = time.perf_counter()
            runtime.confirm(replay=True)  # loads the same v1 file on every attempt
            _wait(runtime, lambda: not runtime.session.busy)
            row["execution_elapsed_s"] = time.perf_counter() - execution_started
            if len(runtime.executions) != 1:
                raise RuntimeError("Replay did not publish exactly one measured result")
            execution = runtime.executions[0]
            result = execution["result"]
            row.update(
                result=result, success=result["success"],
                observed_outcome="success" if result["success"] else "execution_failure",
                failure_reason=result["failure_reason"], actual_start_m=result["start_m"],
                final_m=result["final_m"], target_error_m=result["target_error_m"],
                camera_reads_during=execution["camera_reads_during"],
                scene_revision=result["scene_revision"],
                object_id=result["object_id"], target_zone_id=result["target_zone_id"],
            )
            approach = result["motion_steps"][0]["xyz_m"]
            if (result["object_id"] != intended_task.actions[0].object_id
                    or result["target_zone_id"] != intended_task.actions[1].zone_id
                    or approach[:2] != result["start_m"][:2]
                    or execution["camera_reads_before"] != execution["camera_reads_after"]
                    or execution["camera_reads_during"] != 0
                    or runtime.camera_reads != 0 or runtime.input is not None):
                raise RuntimeError("Fresh-start planning or camera isolation invariant failed")
    except Exception as exc:
        # Evaluation boundary: retain unexpected failures with their complete
        # traceback and a failing protocol result, never as successful trials.
        row.update(observed_outcome="runtime_error", success=False, failure_reason=str(exc))
        row["error_traceback"] = traceback.format_exc()
        if runtime is not None:
            worker_trace = next((e.get("traceback") for e in reversed(runtime.events)
                                 if e["event"] == "simulation_error"), None)
            if worker_trace:
                row["error_traceback"] += "\nPhysics owner traceback:\n" + worker_trace
    finally:
        if runtime is not None:
            try:
                runtime.close()
            except Exception as exc:
                row.update(observed_outcome="runtime_error", success=False,
                           failure_reason=f"{row['failure_reason'] or ''}; cleanup failed: {exc}")
                row["error_traceback"] = (row["error_traceback"] or "") + traceback.format_exc()
            # close() drains final owner events without throwing their errors.
            # A late idle/shutdown failure must also be visible in this ledger.
            worker_error = next((e for e in reversed(runtime.events)
                                 if e["event"] == "simulation_error"), None)
            if worker_error is not None:
                row.update(observed_outcome="runtime_error", success=False)
                if worker_error["message"] not in (row["failure_reason"] or ""):
                    row["failure_reason"] = f"{row['failure_reason'] or ''}; {worker_error['message']}"
                owner_trace = worker_error.get("traceback")
                if owner_trace and owner_trace not in (row["error_traceback"] or ""):
                    row["error_traceback"] = (row["error_traceback"] or "") + owner_trace
        try:
            row["task_unchanged"] = task_path.read_bytes() == task_bytes
        except OSError as exc:
            row["task_unchanged"] = False
            row["task_verification_error"] = str(exc)
        if not row["task_unchanged"]:
            row.update(observed_outcome="runtime_error", success=False,
                       failure_reason=f"{row['failure_reason'] or ''}; saved task changed or became unreadable")
        row["attempt_elapsed_s"] = time.perf_counter() - started
        row["expectation_met"] = row["observed_outcome"] == row["expected_outcome"]
    return row


def _write_report(report: dict, json_path: Path, csv_path: Path) -> None:
    for path in (json_path, csv_path):
        path.parent.mkdir(parents=True, exist_ok=True)
    # Unique siblings avoid clobbering an unrelated existing *.tmp file (or
    # the task itself when it happens to have that name).
    for path in (json_path, csv_path):
        temporary = None
        try:
            with tempfile.NamedTemporaryFile("w", encoding="utf-8", newline="", delete=False,
                                             dir=path.parent, prefix=f".{path.name}.", suffix=".tmp") as stream:
                temporary = Path(stream.name)
                if path == json_path:
                    stream.write(json.dumps(report, indent=2, allow_nan=False) + "\n")
                else:
                    writer = csv.DictWriter(stream, fieldnames=CSV_FIELDS)
                    writer.writeheader()
                    for trial in report["trials"]:
                        row = {field: trial.get(field) for field in CSV_FIELDS}
                        for field in ("requested_start_m", "actual_start_m", "final_m"):
                            row[field] = (json.dumps(row[field], allow_nan=False)
                                          if row[field] is not None else "")
                        writer.writerow(row)
            temporary.replace(path)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)


def evaluate_starts(task_path: Path, scenarios_path: Path, json_path: Path,
                    csv_path: Path, repeat: int = 1, *, scene_definition: SceneDefinition | None = None) -> dict:
    """Load one existing task and retain every attempt, including rejections.

    DIRECT wall times include simulated settling and local machine overhead;
    they are not camera latency or real-time robot execution measurements.
    """
    if type(repeat) is not int or repeat < 1:
        raise ValueError("repeat must be a positive integer")
    paths = [Path(path).resolve() for path in (task_path, scenarios_path, json_path, csv_path)]
    if len(set(paths)) != 4:
        raise ValueError("Task, scenarios, JSON and CSV paths must all be distinct")
    task_path, scenarios_path, json_path, csv_path = paths
    if json_path.exists() or csv_path.exists():
        raise ValueError("Evaluation output already exists; choose new JSON and CSV paths to retain prior attempts")
    task_bytes = task_path.read_bytes()
    task = Task.load(task_path)
    definition = DEFAULT_SCENE if scene_definition is None else scene_definition
    if not isinstance(definition, SceneDefinition):
        raise ValueError("scene_definition must be a SceneDefinition")
    definition.validate_task(task)
    cases = load_scenarios(scenarios_path)
    report = {
        "schema_version": 1, "evaluation": "dynamic_start_saved_task_replay",
        "environment": {"python": platform.python_version(), "platform": platform.platform(),
                        "pybullet": version("pybullet"), "mode": "DIRECT", "camera": "not created"},
        "task": task.as_dict(), "task_sha256": hashlib.sha256(task_bytes).hexdigest(),
        "scene_definition": definition.as_dict(),
        "scenarios": cases, "repeat": repeat, "attempts_planned": len(cases) * repeat,
        "grasp_model": "proximity-checked fixed constraint; not frictional grasp",
        "object_pose_source": "current PyBullet snapshot; not camera recognition",
        "timing": "time.perf_counter wall seconds; DIRECT, not real-time",
        "null_metrics": "not measured when position validation rejects before physics",
        "completed": False, "expectations_met": False, "trials": [],
    }
    _write_report(report, json_path, csv_path)
    with tempfile.TemporaryDirectory(prefix="mirrorbot-evaluation-") as scratch:
        for case in cases:
            for repetition in range(1, repeat + 1):
                row = _attempt(case, repetition, task_path, task_bytes,
                               Path(scratch) / "calibration.json", definition)
                report["trials"].append(row)
                print(f"{case['id']} #{repetition}: {row['observed_outcome']}; "
                      f"expected={row['expectation_met']}; error_m={row['target_error_m']}; "
                      f"elapsed_s={row['attempt_elapsed_s']:.3f}; reason={row['failure_reason']}", flush=True)
                _write_report(report, json_path, csv_path)
    trials = report["trials"]
    report.update(completed=True, attempts=len(trials),
                  successes=sum(row["success"] for row in trials),
                  execution_failures=sum(row["observed_outcome"] == "execution_failure" for row in trials),
                  invalid_positions=sum(row["observed_outcome"] == "invalid_position" for row in trials),
                  runtime_errors=sum(row["observed_outcome"] == "runtime_error" for row in trials),
                  expectations_met=all(row["expectation_met"] for row in trials))
    _write_report(report, json_path, csv_path)
    print(f"Recorded {len(trials)} attempts: {report['successes']} successful, "
          f"{report['execution_failures']} execution failures, {report['invalid_positions']} invalid, "
          f"{report['runtime_errors']} runtime errors. Protocol matched: {report['expectations_met']}", flush=True)
    return report
