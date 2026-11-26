"""Measure an unreachable destination, reset recovery, and native cleanup.

Run with existing, taught Task v1 files. No camera or UI is constructed. A's
table-valid goal is outside the bounded TCP workspace; this is not an IK-wide
reachability search. Expected rejection remains a failed physical execution.
"""

from __future__ import annotations

import argparse
import csv
from dataclasses import replace
import hashlib
from importlib.metadata import PackageNotFoundError, version
import json
from pathlib import Path
import platform
import sys
import tempfile
from threading import current_thread, main_thread
import time
import traceback


SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from mirrorbot.domain.models import Task, Vec3
from mirrorbot.domain.scene_definition import DEFAULT_SCENE, SceneDefinition
from mirrorbot.sim.demo import TrialResult, run_trial
from mirrorbot.sim.scene import PyBulletScene


CSV_FIELDS = (
    "case_id", "repetition", "expected_outcome", "observed_outcome", "expectation_met",
    "success", "actual_start_m", "target_zone_id", "target_m", "target_error_m",
    "elapsed_s", "execution_elapsed_s", "reset_elapsed_s", "failure_reason",
    "task_sha256", "task_sha256_after", "task_unchanged", "native_constraint_count",
    "reset_constraint_count", "scene_revision", "cleanup_verified", "checks",
    "error_traceback", "result",
)


def failure_scene() -> SceneDefinition:
    return SceneDefinition(tuple(
        replace(zone, center=Vec3(0.90, 0.0, 0.07), half_extent=0.055)
        if zone.zone_id == "zone_A" else zone for zone in DEFAULT_SCENE.destinations
    ))


def _write(report: dict, directory: Path) -> None:
    for suffix in ("json", "csv"):
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(
                "w", encoding="utf-8", newline="", delete=False,
                dir=directory, prefix=".destination-check-", suffix=".tmp",
            ) as stream:
                temporary = Path(stream.name)
                if suffix == "json":
                    stream.write(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n")
                else:
                    writer = csv.DictWriter(stream, fieldnames=CSV_FIELDS)
                    writer.writeheader()
                    for trial in report["trials"]:
                        row = {field: trial.get(field) for field in CSV_FIELDS}
                        for field in ("actual_start_m", "target_m", "checks", "result"):
                            row[field] = json.dumps(row[field], allow_nan=False) if row[field] is not None else ""
                        writer.writerow(row)
            temporary.replace(directory / f"results.{suffix}")
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)


def _new_row(repetition: int, case_id: str, expected: str, zone: str) -> dict:
    return {
        "case_id": case_id, "repetition": repetition,
        "expected_outcome": expected, "observed_outcome": "not_run",
        "success": False, "expectation_met": False, "result": None,
        "actual_start_m": None, "target_zone_id": zone, "target_m": None,
        "target_error_m": None, "elapsed_s": None, "execution_elapsed_s": None,
        "reset_elapsed_s": None, "failure_reason": None, "task_sha256": None,
        "task_sha256_after": None, "task_unchanged": False,
        "native_constraint_count": None, "reset_constraint_count": None,
        "scene_revision": None, "cleanup_verified": False, "checks": {},
        "error_traceback": None,
    }


def _error(row: dict, exc: Exception) -> None:
    row.update(observed_outcome="runtime_error", success=False,
               failure_reason=str(exc), error_traceback=traceback.format_exc())


def _measure(row: dict, world: PyBulletScene, path: Path, original: bytes) -> None:
    started = time.perf_counter()
    row["task_sha256"] = hashlib.sha256(original).hexdigest()
    try:
        if path.read_bytes() != original:
            raise RuntimeError("Saved task changed before this execution")
        task = Task.load(path)
        world.scene_definition.validate_task(task)
        if task.actions[1].zone_id != row["target_zone_id"]:
            raise RuntimeError("Saved task destination does not match its protocol role")
        execution_started = time.perf_counter()
        try:
            result = run_trial(world, task)
        finally:
            row["execution_elapsed_s"] = time.perf_counter() - execution_started
        if not isinstance(result, TrialResult):
            raise RuntimeError("Execution did not return a measured TrialResult")
        row.update(
            observed_outcome="success" if result.success else "execution_failure",
            success=result.success, result=result.as_dict(), actual_start_m=result.start_m,
            target_m=result.target_m, target_error_m=result.target_error_m,
            failure_reason=result.failure_reason, scene_revision=result.scene_revision,
        )
        row["native_constraint_count"] = world.p.getNumConstraints(physicsClientId=world.client_id)
    except Exception as exc:
        # Protocol boundary: preserve native failures and missing results as
        # errors, never reinterpret them as the expected workspace rejection.
        _error(row, exc)
    finally:
        try:
            after = path.read_bytes()
            row["task_sha256_after"] = hashlib.sha256(after).hexdigest()
            row["task_unchanged"] = after == original
        except OSError as exc:
            row["task_verification_error"] = str(exc)
        row["elapsed_s"] = time.perf_counter() - started


def _failure_checks(row: dict, definition: SceneDefinition) -> None:
    result = row["result"]
    if result is None:
        row["checks"] = {"measured_result_present": False}
        return
    steps = result["motion_steps"]
    last = steps[-1] if steps else {}
    row["checks"] = {
        "actual_execution_failed": result["success"] is False,
        "selected_goal_measured": result["target_zone_id"] == "zone_A"
        and result["target_m"] == definition.destination("zone_A").center.as_list(),
        "place_approach_attempted": len(steps) == 5 and last.get("action") == "move"
        and last.get("xyz_m", [])[:2] == [0.90, 0.0],
        "bounded_workspace_reason": "Step 5" in (result["failure_reason"] or "")
        and "bounded" in (result["failure_reason"] or "").lower()
        and "workspace" in (result["failure_reason"] or "").lower(),
        "cube_was_lifted": result["max_lift_m"] >= 0.10,
        "attachment_measured_and_retained": row["native_constraint_count"] == 1
        and result["released"] is False and any(sample["attached"] for sample in result["trace"]),
    }


def _recovery_checks(row: dict, definition: SceneDefinition, previous_revision: int,
                     reset_revision: int) -> None:
    result = row["result"]
    if result is None:
        row["checks"] = {"measured_result_present": False}
        return
    row["checks"] = {
        "actual_execution_succeeded": result["success"] is True,
        "reset_removed_attachment": row["reset_constraint_count"] == 0,
        "fresh_controller_revision": result["scene_revision"] == reset_revision > previous_revision,
        "selected_goal_measured": result["target_zone_id"] == "zone_B"
        and result["target_m"] == definition.destination("zone_B").center.as_list(),
        "physically_released": result["released"] is True and row["native_constraint_count"] == 0,
    }


def verify_destination_failure(task_a: Path, task_b: Path, output_dir: Path, repeat: int = 3) -> dict:
    if type(repeat) is not int or repeat < 1:
        raise ValueError("repeat must be a positive integer")
    directory = Path(output_dir).resolve()
    if directory.exists():
        raise ValueError("Output directory already exists; choose a new directory to retain prior evidence")
    directory.mkdir(parents=True, exist_ok=False)
    definition = failure_scene()
    try:
        pybullet_version = version("pybullet")
    except PackageNotFoundError:
        pybullet_version = None
    report = {
        "schema_version": 1, "protocol": "unreachable_destination_and_reset_recovery",
        "repeat": repeat, "attempts_planned": 2 * repeat, "attempts": 0,
        "completed": False, "expectations_met": False, "trials": [], "errors": [],
        "environment": {"python": platform.python_version(), "platform": platform.platform(),
                        "pybullet": pybullet_version, "mode": "DIRECT", "camera": "not created",
                        "owner_thread": current_thread().name},
        "scene_definition": definition.as_dict(), "task_sources": {}, "cleanup_checks": [],
        "failure_model": "table-valid destination outside bounded TCP workspace; not an IK-wide search",
        "grasp_model": "proximity-checked fixed constraint, not frictional grasp",
        "timing": "perf_counter wall seconds in DIRECT; not camera or real-time robot latency",
    }
    started = time.perf_counter()
    _write(report, directory)
    try:
        if current_thread() is not main_thread():
            raise RuntimeError("This protocol requires the main thread to own its DIRECT world")
        paths = {"zone_A": Path(task_a).resolve(), "zone_B": Path(task_b).resolve()}
        if paths["zone_A"] == paths["zone_B"]:
            raise ValueError("task-a and task-b must be distinct saved task files")
        originals = {}
        for zone, path in paths.items():
            original = path.read_bytes()
            task = Task.load(path)
            definition.validate_task(task)
            if task.actions[1].zone_id != zone:
                raise ValueError(f"Saved {zone} task file contains a different destination")
            originals[zone] = original
            report["task_sources"][zone] = {
                "path": str(path), "sha256": hashlib.sha256(original).hexdigest(), "task": task.as_dict(),
            }
        _write(report, directory)
        for repetition in range(1, repeat + 1):
            failed = _new_row(repetition, "unreachable_destination", "execution_failure", "zone_A")
            recovery = _new_row(repetition, "reset_recovery", "success", "zone_B")
            rows = (failed, recovery)
            report["trials"].extend(rows)
            world, native, client = None, None, None
            current_row = failed
            try:
                world = PyBulletScene(gui=False, scene_definition=definition)
                world.__enter__()
                native, client = world.p, world.client_id
                _measure(failed, world, paths["zone_A"], originals["zone_A"])
                _failure_checks(failed, definition)
                _write(report, directory)
                current_row = recovery
                before_reset = world.revision
                reset_started = time.perf_counter()
                try:
                    world.reset()
                finally:
                    recovery["reset_elapsed_s"] = time.perf_counter() - reset_started
                reset_revision = world.revision
                recovery["reset_constraint_count"] = native.getNumConstraints(physicsClientId=client)
                _measure(recovery, world, paths["zone_B"], originals["zone_B"])
                recovery["elapsed_s"] += recovery["reset_elapsed_s"]
                _recovery_checks(recovery, definition, before_reset, reset_revision)
            except Exception as exc:
                _error(current_row, exc)
            finally:
                cleanup = {"repetition": repetition, "client_id": client,
                           "native_connected_after_close": None, "verified": False, "error": None}
                try:
                    if world is not None:
                        world.close()
                    if native is not None and client is not None:
                        cleanup["native_connected_after_close"] = bool(native.isConnected(physicsClientId=client))
                        cleanup["verified"] = not cleanup["native_connected_after_close"]
                except Exception as exc:
                    cleanup.update(error=str(exc), error_traceback=traceback.format_exc())
                    report["errors"].append(f"Cleanup #{repetition}: {exc}")
                report["cleanup_checks"].append(cleanup)
                for row in rows:
                    row["cleanup_verified"] = cleanup["verified"]
                    row["expectation_met"] = (
                        row["observed_outcome"] == row["expected_outcome"] and row["result"] is not None
                        and bool(row["checks"]) and all(row["checks"].values())
                        and row["task_unchanged"] and row["cleanup_verified"]
                    )
                    print(f"{row['case_id']} #{repetition}: {row['observed_outcome']}; "
                          f"physical_success={row['success']}; expected_match={row['expectation_met']}; "
                          f"reason={row['failure_reason']}", flush=True)
                report["attempts"] = len(report["trials"])
                _write(report, directory)
        for zone, path in paths.items():
            try:
                final_bytes = path.read_bytes()
                unchanged = final_bytes == originals[zone]
                report["task_sources"][zone].update(
                    final_sha256=hashlib.sha256(final_bytes).hexdigest(), unchanged=unchanged,
                )
                if not unchanged:
                    report["errors"].append(f"Saved {zone} task changed during the protocol")
            except OSError as exc:
                report["task_sources"][zone].update(unchanged=False, verification_error=str(exc))
                report["errors"].append(f"Cannot verify saved {zone} task after the protocol: {exc}")
        report["completed"] = (len(report["trials"]) == 2 * repeat
                               and all(row["observed_outcome"] != "not_run" for row in report["trials"]))
        report["expectations_met"] = (report["completed"] and not report["errors"]
                                      and all(row["expectation_met"] for row in report["trials"]))
    except Exception as exc:
        # Preserve setup/output failures as protocol errors, not successful
        # negative robot cases. The CLI returns nonzero for this report.
        report["errors"].append(str(exc))
        report["error_traceback"] = traceback.format_exc()
        print(f"Protocol error: {exc}", file=sys.stderr, flush=True)
    finally:
        report["elapsed_s"] = time.perf_counter() - started
        _write(report, directory)
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--task-a", type=Path, required=True)
    parser.add_argument("--task-b", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--repeat", type=int, default=3)
    args = parser.parse_args(argv)
    try:
        report = verify_destination_failure(args.task_a, args.task_b, args.output_dir, args.repeat)
    except (OSError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    print(f"Recorded {report['attempts']} attempts; protocol matched: {report['expectations_met']}", flush=True)
    return 0 if report["completed"] and report["expectations_met"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
