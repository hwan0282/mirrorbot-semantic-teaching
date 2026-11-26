"""CLI entrypoint for the starter; no camera or physical robot is required."""

from __future__ import annotations

import argparse
import importlib.util
import json
import math
import platform
from importlib.metadata import version
from pathlib import Path

from .domain.models import SceneState, Task, Vec3
from .domain.planning import ground_task

ROOT = Path(__file__).resolve().parents[2]


def _scene_definition(args: argparse.Namespace):
    from .domain.scene_definition import DEFAULT_SCENE, SceneDefinition
    path = getattr(args, "scene_config", None)
    return SceneDefinition.load(path) if path is not None else DEFAULT_SCENE


def _add_scene_config(command: argparse.ArgumentParser) -> None:
    command.add_argument("--scene-config", type=Path,
                         help="Scene definition JSON; target IDs, labels, centers and sizes (Task v1 unchanged)")


def _cube_position(args: argparse.Namespace) -> Vec3 | None:
    raw = getattr(args, "cube_position", None)
    if raw is None:
        return None
    position = raw if isinstance(raw, Vec3) else Vec3.from_json(list(raw))
    from .sim.scene import validate_cube_position
    validate_cube_position(position)
    return position


def _add_cube_position(command: argparse.ArgumentParser) -> None:
    command.add_argument("--cube-position", nargs=3, type=float, metavar=("X", "Y", "Z"),
                         help="Explicit reset-time cube center in simulator world meters")


def doctor(_args: argparse.Namespace) -> int:
    for package in ("pybullet", "pybullet_data", "mediapipe", "cv2", "pytest"):
        available = importlib.util.find_spec(package) is not None
        print(f"{package}: {'installed' if available else 'not installed (optional)'}")
    return 0


def plan(args: argparse.Namespace) -> int:
    task = Task.load(args.task)
    scene = SceneState.load(args.scene)
    steps = ground_task(task, scene)
    print(json.dumps({"task": task.name, "note": "geometric plan only; not executed", "steps": [s.as_dict() for s in steps]}, indent=2))
    return 0


def sim(args: argparse.Namespace) -> int:
    from .sim.scene import PyBulletScene

    with PyBulletScene(gui=args.gui, scene_definition=_scene_definition(args)) as world:
        print(f"Loaded Panda={world.robot_id}, red cube={world.cube_id}; scene preview only.")
        world.step(args.steps)
    return 0


def run_demo(args: argparse.Namespace) -> int:
    from .sim.scene import PyBulletScene
    from .sim.demo import run_trial

    cube_position = _cube_position(args)
    if args.repeat < 1:
        raise ValueError("repeat must be at least 1")
    if args.hold_seconds < 0 or args.hold_seconds > 300:
        raise ValueError("hold-seconds must be between 0 and 300")
    task = Task.load(args.task)
    definition = _scene_definition(args)
    definition.validate_task(task)
    trials = []
    with PyBulletScene(gui=args.gui, scene_definition=definition) as world:
        if cube_position is not None:
            world.reset(cube_position)
        print("SIMULATION: proximity-checked fixed attachment; positions from PyBullet state.", flush=True)
        print("GUI software stop: Q or Escape. Reset starts a fresh trial.", flush=True)
        for trial in range(args.repeat):
            if trial:
                world.reset(cube_position)
            result = run_trial(world, task, verbose=args.gui)
            trials.append(result.as_dict())
            print(f"Trial {trial + 1}: {'PASS' if result.success else 'FAIL'}; "
                  f"error={result.target_error_m:.6f} m; lift={result.max_lift_m:.3f} m; "
                  f"reason={result.failure_reason}", flush=True)
            if result.failure_reason and "Stopped" in result.failure_reason:
                break
        if args.gui and args.hold_seconds:
            world.step(round(args.hold_seconds * 240))
    successes = sum(trial["success"] for trial in trials)
    report = {
        "environment": {"python": platform.python_version(), "platform": platform.platform(),
                        "pybullet": version("pybullet"), "gui": args.gui},
        "grasp_model": "proximity-checked fixed constraint, not frictional grasp",
        "object_pose_source": "PyBullet internal state, not camera vision",
        "task": task.as_dict(), "successes": successes,
        "scene_definition": definition.as_dict(),
        "configured_cube_position_m": cube_position.as_list() if cube_position else None,
        "attempts": len(trials), "trials": trials,
    }
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"Result: {successes}/{len(trials)} successful trials.", flush=True)
    return 0 if successes == len(trials) else 1


def run_teaching(args: argparse.Namespace) -> int:
    """Validate the input source before importing optional vision/UI modules."""
    if args.camera is None:
        args.camera = 0
    if args.camera < 0:
        raise ValueError("camera index must be nonnegative")
    if not math.isfinite(args.max_seconds) or args.max_seconds < 0:
        raise ValueError("max-seconds must be finite and nonnegative")
    if args.events is not None:
        args.manual = True
    if args.headless and args.events is None and not (args.preview_only and args.max_seconds > 0):
        raise ValueError("headless requires --events, or hand-preview with positive --max-seconds")
    args.cube_position = _cube_position(args)
    args.scene_definition = _scene_definition(args)
    from .app import run_app

    return run_app(args)


def evaluate_starts(args: argparse.Namespace) -> int:
    if args.repeat < 1:
        raise ValueError("repeat must be at least 1")
    from .sim.evaluation import evaluate_starts as evaluate
    kwargs = {"repeat": args.repeat}
    if getattr(args, "scene_config", None) is not None:
        kwargs["scene_definition"] = _scene_definition(args)
    report = evaluate(args.task, args.scenarios, args.output, args.csv, **kwargs)
    return 0 if report["expectations_met"] else 1


def _add_vision_arguments(command: argparse.ArgumentParser, *, preview_only: bool) -> None:
    # A deterministic event stream must never be presented as camera evidence.
    source = command.add_mutually_exclusive_group()
    # None lets argparse reject an explicitly supplied --camera 0 together with
    # --events; a concrete default of 0 can be treated as an unselected action.
    source.add_argument("--camera", type=int, default=None, help="Windows camera index (default: 0)")
    source.add_argument("--video", type=Path, help="Recorded video input, not live webcam evidence")
    source.add_argument("--manual", action="store_true", help="Manual controls without camera acquisition")
    source.add_argument("--events", type=Path, help="Deterministic event JSON; implies manual input")
    command.add_argument("--headless", action="store_true", help="No windows; bounded preview or events only")
    command.add_argument("--model", type=Path, default=ROOT / "models" / "hand_landmarker.task")
    command.add_argument("--task", type=Path, default=ROOT / "runs" / "taught-task.json")
    command.add_argument("--calibration", type=Path, default=ROOT / "runs" / "calibration.json")
    command.add_argument("--log", type=Path, default=ROOT / "runs" / "last-session.json")
    command.add_argument("--max-seconds", type=float, default=0,
                         help="Session duration bound; 0 means interactive until closed")
    if not preview_only:
        _add_cube_position(command)
        _add_scene_config(command)
    command.set_defaults(handler=run_teaching, preview_only=preview_only)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="MirrorBot: semantic tasks and simulated Panda pick-and-place")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("doctor", help="Report optional dependency availability").set_defaults(handler=doctor)
    planning = commands.add_parser("plan", help="Ground a semantic task to an unexecuted geometric plan")
    planning.add_argument("--task", type=Path, default=ROOT / "examples" / "demo_task.json")
    planning.add_argument("--scene", type=Path, default=ROOT / "examples" / "demo_scene.json")
    planning.set_defaults(handler=plan)
    simulation = commands.add_parser("sim", help="Load Panda/cube/zone, without robotic motion")
    simulation.add_argument("--gui", action="store_true", help="Use graphical PyBullet preview")
    simulation.add_argument("--steps", type=int, default=240, help="Simulation time steps")
    _add_scene_config(simulation)
    simulation.set_defaults(handler=sim)
    demo = commands.add_parser("run-demo", help="Execute and measure simulated pick-and-place")
    demo.add_argument("--gui", action="store_true", help="Show the real PyBullet simulation")
    demo.add_argument("--repeat", type=int, default=1, help="Independent reset trials")
    demo.add_argument("--task", type=Path, default=ROOT / "examples" / "demo_task.json")
    demo.add_argument("--output", type=Path, help="Write measured results and sampled trajectories as JSON")
    demo.add_argument("--hold-seconds", type=float, default=0, help="Keep GUI open after the last trial (0..300)")
    _add_cube_position(demo)
    _add_scene_config(demo)
    demo.set_defaults(handler=run_demo)
    evaluation = commands.add_parser("evaluate-starts", help="Replay one saved task from explicit simulator starts")
    evaluation.add_argument("--task", type=Path, required=True, help="Existing saved Task v1; never rewritten")
    evaluation.add_argument("--scenarios", type=Path, default=ROOT / "examples" / "dynamic_starts.json")
    evaluation.add_argument("--output", type=Path, required=True, help="Measured evaluation JSON")
    evaluation.add_argument("--csv", type=Path, required=True, help="Measured trial CSV")
    evaluation.add_argument("--repeat", type=int, default=1)
    _add_scene_config(evaluation)
    evaluation.set_defaults(handler=evaluate_starts)
    teaching = commands.add_parser("teach", help="Teach, save, reset and autonomously replay a semantic task")
    _add_vision_arguments(teaching, preview_only=False)
    preview = commands.add_parser("hand-preview", help="Preview camera/video landmarks, gestures and calibration")
    _add_vision_arguments(preview, preview_only=True)
    args = parser.parse_args(argv)
    try:
        return args.handler(args)
    except (OSError, ValueError, RuntimeError, json.JSONDecodeError) as exc:
        # Cleanup keeps secondary failures as exception notes. Preserve them
        # in CLI logs instead of reducing the diagnostic to the primary text.
        notes = "".join(f"  {note}\n" for note in (getattr(exc, "__notes__", ()) or ()))
        parser.exit(1, f"Error: {exc}\n{notes}")
