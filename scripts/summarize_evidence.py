"""Generate historical tables from saved evidence; never reruns an experiment."""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
TEST_LOGS = {
    "0": "baseline-pytest.log",
    "1": "pytest-phase1-final.log",
    "2-3": "phase2_3/pytest-phase23-acceptance.log",
    "4A": "phase4a/pytest-acceptance.log",
    "4B": "phase4b/pytest-acceptance.log",
    "4C": "phase4c/final/regression.log",
}


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def summarize(root: Path = ROOT) -> dict:
    evidence = root / "docs/evidence"
    tests = []
    for phase, name in TEST_LOGS.items():
        lines = re.findall(r"[^\r\n]*\b(\d+) passed[^\r\n]*?in ([0-9.]+)s[^\r\n]*",
                           (evidence / name).read_text(encoding="utf-8-sig"))
        if not lines:
            raise ValueError(f"No pytest result in {name}")
        passed, seconds = lines[-1]
        tests.append({"phase": phase, "passed": int(passed), "elapsed_s": float(seconds),
                      "source": "docs/evidence/" + name, "kind": "historical_automated_suite"})
    matrices = []
    for phase, name in (("4A-B", "phase4a/evaluation.json"),
                        ("4B-A", "phase4b/processes/evaluation-A.json"),
                        ("4B-B", "phase4b/processes/evaluation-B.json"),
                        ("4C-A", "phase4c/final/matrix-A.json"),
                        ("4C-B", "phase4c/final/matrix-B.json")):
        data = read_json(evidence / name)
        rows = data["trials"]
        if not data["completed"] or len(rows) != data["attempts"]:
            raise ValueError(f"Incomplete historical matrix {name}")
        matrices.append({"phase": phase, "attempts": len(rows),
                         "successes": sum(row["success"] is True for row in rows),
                         "execution_failures": sum(row["observed_outcome"] == "execution_failure" for row in rows),
                         "invalid_positions": sum(row["observed_outcome"] == "invalid_position" for row in rows),
                         "runtime_errors": sum(row["observed_outcome"] == "runtime_error" for row in rows),
                         "source": "docs/evidence/" + name, "kind": "historical_DIRECT"})
    live = read_json(evidence / "phase2_3/live-replay.json")
    replay = [item for item in live["executions"] if item["mode"] == "replay"]
    return {"note": "Historical measurements, not new runs or a combined accuracy estimate. "
                    "Earlier source revisions differ from the current release.",
            "test_suites": tests, "matrices": matrices,
            "historical_webcam_replay": [{"success": item["result"]["success"],
                "reads_before": item["camera_reads_before"], "reads_after": item["camera_reads_after"],
                "reads_during": item["camera_reads_during"]} for item in replay],
            "current_phase_webcam": "not_run_this_phase"}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.output_dir.exists():
        parser.error("Output directory exists; choose a new directory")
    report = summarize()
    args.output_dir.mkdir(parents=True, exist_ok=False)
    (args.output_dir / "historical-summary.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8")
    for key in ("test_suites", "matrices"):
        with (args.output_dir / f"{key}.csv").open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=report[key][0].keys())
            writer.writeheader()
            writer.writerows(report[key])
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
