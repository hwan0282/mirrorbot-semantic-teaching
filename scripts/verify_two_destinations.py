"""Actual manual-event teaching and fresh-process replay for A/B (no webcam).

Run with the prepared simulation interpreter. Every child invocation is a new
application process, with its own owner thread and simulator connection.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def verify_session(path: Path, destination: str, modes: list[str]) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    require(data["input_mode"] == "manual_events_or_mouse", "Input must be explicitly manual")
    require(data["camera_reads"] == 0 and not data["input_active"], "Camera must remain closed")
    require(data["events"][-1]["event"] == "application_closed", "Application must close normally")
    require([e["mode"] for e in data["executions"]] == modes, "Unexpected execution modes/count")
    for execution in data["executions"]:
        result = execution["result"]
        require(result["success"], str(result["failure_reason"]))
        require(result["target_zone_id"] == destination, "Wrong physical destination")
        require(execution["camera_reads_during"] == 0, "Replay read camera frames")
        require(result["motion_steps"][5]["xyz_m"] == result["target_m"], "Plan and measurement target differ")
    require(data["task"]["schema_version"] == 1, "Task format changed")
    require(data["task"]["actions"] == [
        {"action": "pick", "object_id": "red_cube"}, {"action": "place", "zone_id": destination}
    ], "Wrong taught semantic task")
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True, help="New directory; existing results are not overwritten")
    parser.add_argument("--scene-config", type=Path, default=ROOT / "examples/two_zone_scene.json")
    args = parser.parse_args()
    output = args.output_dir.resolve()
    output.mkdir(parents=True, exist_ok=False)
    config = args.scene_config.resolve()
    env = os.environ.copy()
    prefix = Path(sys.executable).parent
    env["PATH"] = os.pathsep.join(map(str, [prefix, prefix / "Library/bin", prefix / "Scripts"])) + os.pathsep + env.get("PATH", "")
    env["PYTHONPATH"] = str(ROOT / "src")
    manifest = {"input_kind": "manual_events_not_webcam", "planned_processes": 5,
                "completed": False, "processes": [], "tasks": {}, "error": None}

    def flush():
        (output / "processes.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

    def run(name, events, task):
        log = output / f"{name}-session.json"
        command = [sys.executable, "-m", "mirrorbot", "teach", "--headless",
                   "--events", str(ROOT / "examples" / events), "--task", str(task),
                   "--scene-config", str(config), "--calibration", str(output / "unused-calibration.json"),
                   "--log", str(log)]
        started = time.perf_counter()
        entry = {"name": name, "command": command, "returncode": None, "elapsed_s": None}
        manifest["processes"].append(entry)
        flush()
        try:
            with (output / f"{name}.log").open("w", encoding="utf-8") as stream:
                process = subprocess.run(command, cwd=ROOT, env=env, stdout=stream,
                                         stderr=subprocess.STDOUT, timeout=60)
            entry["returncode"] = process.returncode
        finally:
            entry["elapsed_s"] = time.perf_counter() - started
            flush()
        flush()
        require(process.returncode == 0, f"{name} failed; see {name}.log")
        print(f"{name}: child exited 0 in {entry['elapsed_s']:.3f}s", flush=True)
        return log

    flush()
    try:
        for suffix in ("A", "B"):
            destination = "zone_" + suffix
            task = output / f"taught-{suffix}.json"
            events = "teaching_zone_A_events.json" if suffix == "A" else "teaching_events.json"
            verify_session(run(f"teach-{suffix}", events, task), destination, ["teach", "replay"])
            before = task.read_bytes()
            replay = verify_session(run(f"restart-{suffix}", "replay_saved_events.json", task),
                                    destination, ["replay", "replay"])
            require(any(e["event"] == "task_restored" for e in replay["events"]), "Task was not restored on startup")
            require(task.read_bytes() == before, "Replay changed the saved task")
            manifest["tasks"][destination] = {"path": task.name, "sha256": hashlib.sha256(before).hexdigest()}
            flush()
        legacy = ROOT / "docs/evidence/phase2_3/taught-task.json"
        before = legacy.read_bytes()
        verify_session(run("legacy-B", "replay_saved_events.json", legacy), "zone_B", ["replay", "replay"])
        require(legacy.read_bytes() == before, "Replay changed the original schema-v1 task")
        manifest.update(completed=True, successful_executions=10,
                        legacy_task_sha256=hashlib.sha256(before).hexdigest())
        print("Verified 5 fresh processes, 10 successful DIRECT executions; camera reads=0. Not webcam evidence.", flush=True)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        manifest["error"] = str(exc)
        raise
    finally:
        flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
