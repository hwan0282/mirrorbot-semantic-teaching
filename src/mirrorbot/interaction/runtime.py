"""Desktop orchestration: input on the UI thread, physics on its single owner.

Camera/video evidence and injected manual events are always labelled separately.
Replay closes capture and the tracker before any robot command is submitted.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
import math
from pathlib import Path
from queue import Empty
import sys
from tempfile import NamedTemporaryFile
import time

from mirrorbot.domain.models import Task, TaskSaveConflictError, Vec3
from mirrorbot.domain.scene_definition import DEFAULT_SCENE, SceneDefinition
from .gestures import PinchInterpreter
from .teaching import Calibration, TeachingController, TeachingState


def _add_cleanup_note(primary: BaseException, label: str, error: BaseException) -> None:
    """Keep the primary exception object while exposing every cleanup error."""
    notes = tuple(getattr(error, "__notes__", ()))
    primary.add_note(f"{label}: {error!r}")
    for note in notes:
        primary.add_note(f"{label}: {note}")


def _raise_cleanup_errors(errors: list[tuple[str, BaseException]]) -> None:
    if errors:
        label, first = errors[0]
        first.add_note(f"Cleanup stage: {label}")
        for other_label, error in errors[1:]:
            _add_cleanup_note(first, other_label, error)
        raise first


def _cleanup_details(errors: list[tuple[str, BaseException]]) -> list[dict]:
    return [{"stage": label, "error_type": type(error).__name__, "message": str(error),
             "notes": list(getattr(error, "__notes__", ()))} for label, error in errors]


@dataclass
class InputStatistics:
    frames_read: int = 0
    frames_with_hand: int = 0
    tracking_losses: int = 0
    pinch_starts: int = 0
    pinch_ends: int = 0


class HandInput:
    def __init__(self, source: int | Path, model: Path):
        self.source = source
        self.model = model
        self.capture = None
        self.tracker = None
        self.stats = InputStatistics()

    @property
    def active(self):
        return self.capture is not None and self.tracker is not None and self.capture.is_open

    @property
    def kind(self):
        return "webcam" if type(self.source) is int else "recorded_video"

    def open(self):
        from mirrorbot.perception.capture import CaptureSource
        from mirrorbot.perception.mediapipe_tracker import MediaPipeHandTracker
        if self.active:
            return
        self.close()
        try:
            self.tracker = MediaPipeHandTracker(self.model)
            # Retain the source before open(), so a partially opened capture
            # remains owned and can be released even when acquisition fails.
            self.capture = CaptureSource(self.source, mirror=True)
            self.capture.open()
        except BaseException as primary:
            try:
                self.close()
            except BaseException as cleanup_error:
                _add_cleanup_note(primary, "Input cleanup after open failure", cleanup_error)
            raise

    def read(self):
        if not self.active:
            return None
        captured = self.capture.read()
        if captured is None:
            self.close()
            return None
        frame, timestamp = captured
        self.stats.frames_read += 1
        observations = self.tracker.detect(frame, timestamp)
        return frame, observations

    def close(self):
        errors = []
        for name in ("capture", "tracker"):
            resource = getattr(self, name)
            if resource is not None:
                try:
                    resource.close()
                except BaseException as error:
                    # Keep failed resources reachable for an explicit retry;
                    # their error must not prevent the other resource closing.
                    errors.append((f"{name} release", error))
                else:
                    setattr(self, name, None)
        _raise_cleanup_errors(errors)


class TeachingRuntime:
    def __init__(self, *, source: int | Path = 0, model: Path | None = None,
                 task_path: Path = Path("runs/taught-task.json"),
                 calibration_path: Path = Path("runs/calibration.json"),
                 log_path: Path | None = Path("runs/last-session.json"),
                 manual: bool = False, gui: bool = True, preview_only: bool = False,
                 input_pipeline=None, clock=None, cube_position: Vec3 | None = None,
                 scene_definition: SceneDefinition | None = None):
        output_paths = [task_path.resolve(), calibration_path.resolve()]
        if log_path is not None:
            output_paths.append(log_path.resolve())
        if len(set(output_paths)) != len(output_paths):
            raise ValueError("Task, calibration and log paths must be distinct")
        if log_path is not None and log_path.is_file():
            try:
                Task.load(log_path)
            except ValueError:
                pass  # Ordinary log text/JSON retains the existing log lifecycle.
            else:
                raise ValueError("Log path contains a saved Task; choose a different log path")
        self._reserved_task_paths = {calibration_path.resolve()}
        if log_path is not None:
            self._reserved_task_paths.add(log_path.resolve())
        if cube_position is not None:
            from mirrorbot.sim.scene import validate_cube_position
            validate_cube_position(cube_position)
        self.cube_position = cube_position
        self.scene_definition = DEFAULT_SCENE if scene_definition is None else scene_definition
        if not isinstance(self.scene_definition, SceneDefinition):
            raise ValueError("scene_definition must be a SceneDefinition")
        self._clock = clock or time.monotonic
        self.controller = TeachingController(task_name="gesture_taught_task",
                                             scene_definition=self.scene_definition)
        self.interpreter = PinchInterpreter()
        self.calibration_path = calibration_path
        self.calibration = Calibration()
        self.calibration_warning = None
        calibration_load_error = None
        if calibration_path.is_file():
            try:
                document = json.loads(calibration_path.read_text(encoding="utf-8"))
            except ValueError as error:
                calibration_load_error = error
            else:
                try:
                    Task.from_dict(document)
                except ValueError:
                    pass
                else:
                    raise ValueError("Calibration path contains a saved Task; choose a different calibration path")
                try:
                    self.calibration = Calibration.from_dict(document)
                except ValueError as error:
                    calibration_load_error = error
        if calibration_load_error is not None:
            self.calibration_warning = "Could not load saved calibration; using defaults. Recalibrate before teaching."
            print(f"WARNING: {self.calibration_warning} {calibration_load_error}", file=sys.stderr)
        self.task_path = task_path
        self._task_save_base_path = task_path
        self.log_path = log_path
        self.manual = manual
        self.preview_only = preview_only
        self.input = input_pipeline if input_pipeline is not None else (
            None if manual else HandInput(source, model))
        self.session = None
        if not preview_only:
            from mirrorbot.sim.session import SimulationSession
            self.session = SimulationSession(gui=gui, cube_position=self.cube_position,
                                             scene_definition=self.scene_definition)
            self.session.start()
        self.ready = preview_only
        self.scene_clean = False
        self.software_stopped = False
        self._stop_generation = 0
        self._reset_request_serial = 0
        self._pending_reset_request: tuple[int, int] | None = None
        self.message = "Starting simulation..." if not preview_only else "Hand tracking preview"
        self.error = None
        self.pointer_xy: tuple[float, float] | None = None
        self.raw_pointer: tuple[float, float] | None = None
        self.last_observation = None
        self.frame = None
        self.tracking = False
        self.gesture = "OPEN"
        self.pinch_distance = None
        self.calibration_stage: str | None = None
        self._calibration_points: list[tuple[float, float]] = []
        self._calibration_deadline = 0.0
        self._start_time = self._clock()
        self._executing_mode = None
        self._reads_before_execution = 0
        self.events: list[dict] = []
        self.executions: list[dict] = []
        self._closed = False
        if not preview_only and self.task_path.is_file():
            try:
                self.controller.loaded(Task.load(self.task_path))
                self.message = "Saved task restored. Replay works with the camera closed."
                self.record("task_restored", path=str(self.task_path), task=self.controller.task.as_dict())
            except (OSError, ValueError) as exc:
                self.error = f"Cannot restore saved task: {exc}"
        if calibration_load_error is not None:
            self.message = self.calibration_warning
            self.record("calibration_load_warning", path=str(self.calibration_path),
                        message=str(calibration_load_error), error_type=type(calibration_load_error).__name__,
                        fallback_bounds=self.calibration.as_dict())

    @property
    def camera_reads(self):
        return self.input.stats.frames_read if self.input is not None else 0

    def record(self, kind, **details):
        self.events.append({"elapsed_s": round(self._clock() - self._start_time, 4),
                            "event": kind, **details})

    def start_input(self):
        if self.input is None:
            self.message = "MANUAL INPUT: target clicks/events; not webcam evidence"
            return
        self.input.open()
        self.interpreter = PinchInterpreter()
        self.interpreter.update(None)  # a held pinch at session start is not a new command
        self.raw_pointer = self.pointer_xy = None
        self.last_observation = None
        self.tracking = False
        self.record("input_opened", source=self.input.kind)
        self.message = "Show an open hand. Press T to teach, C to calibrate."

    def close_input(self):
        errors = []
        if self.input is not None:
            was_active = False
            try:
                was_active = self.input.active
            except BaseException as error:
                errors.append(("input active state", error))
            try:
                self.input.close()
            except BaseException as error:
                errors.append(("input release", error))
            if errors:
                self.record("input_close_failed", message=str(errors[0][1]),
                            cleanup_errors=_cleanup_details(errors))
            elif was_active:
                self.record("input_closed", frames_read=self.camera_reads)
        self.interpreter.update(None)
        self.last_observation = None
        self.raw_pointer = self.pointer_xy = None
        self.tracking = False
        self.gesture = "INPUT CLOSED"
        self.controller.pointer(None)
        _raise_cleanup_errors(errors)

    def read_input(self):
        if self.controller.state == TeachingState.EXECUTING or self.software_stopped:
            return
        if self.input is None or not self.input.active:
            return
        received = self.input.read()
        if received is None:
            self.close_input()
            self.message = "Video ended. Load a task or start a new input session."
            return
        self.frame, observations = received
        if not observations:
            if self.tracking:
                self.input.stats.tracking_losses += 1
                self.record("tracking_lost", state=self.controller.state.value)
            self.tracking = False
            self.last_observation = None
            self.raw_pointer = self.pointer_xy = None
            self.pinch_distance = None
            self.gesture = "NO HAND - open hand to re-arm"
            self.controller.pointer(None)
            self.interpreter.update(None)
            return
        self.input.stats.frames_with_hand += 1
        self.tracking = True
        observation = observations[0]
        self.last_observation = observation
        index = observation.landmarks[8]
        thumb = observation.landmarks[4]
        self.raw_pointer = (index.x, index.y)
        if (self.calibration_stage == "sampling" and 0 <= index.x <= 1 and 0 <= index.y <= 1):
            self._calibration_points.append(self.raw_pointer)
        self.pointer_xy = self.calibration.map_xy(*self.raw_pointer)
        self.controller.pointer(*self.pointer_xy)
        self.pinch_distance = math.hypot(index.x - thumb.x, index.y - thumb.y)
        event = self.interpreter.update(observation)
        self.gesture = ("PINCH HELD" if self.interpreter.is_pinching else
                        ("OPEN / READY" if self.interpreter.armed else "OPEN HAND TO RE-ARM"))
        if event == "pinch_start":
            self.input.stats.pinch_starts += 1
            self.record("pinch_start", source=self.input.kind,
                        pointer=list(self.pointer_xy), state=self.controller.state.value)
            if not self.calibration_stage:
                task = self.controller.pinch()
                if task is not None:
                    self._execute(task, mode="teach")
        elif event == "pinch_end":
            self.input.stats.pinch_ends += 1
            self.record("pinch_end", source=self.input.kind)

    def begin(self):
        self._require_idle_simulation()
        self.start_input()
        self.controller.begin()
        if self.session:
            # Teaching's implicit scene rebuild must not acknowledge a Stop.
            self.session.reset(cube_position=self.cube_position)
        self.error = None
        self.record("teach_started", source="manual" if self.manual else self.input.kind)

    def manual_pointer(self, x, y):
        if not self.manual:
            raise ValueError("Mouse/manual target input is enabled only in MANUAL mode")
        if self.controller.state == TeachingState.EXECUTING:
            return
        self.controller.pointer(x, y)
        self.pointer_xy = (x, y)

    def manual_pinch(self):
        if not self.manual:
            raise ValueError("Manual pinch injection is disabled for webcam/video input")
        self.record("manual_pinch", pointer=self.pointer_xy, state=self.controller.state.value)
        task = self.controller.pinch()
        if task is not None:
            self._execute(task, mode="teach")

    def confirm(self, *, replay=False):
        self._require_idle_simulation()
        if self.preview_only:
            raise ValueError("Preview has no robot. Start the teach command for task execution.")
        if self.software_stopped:
            raise ValueError("Reset Scene to clear the software stop before Replay")
        if replay and self.task_path.is_file():
            # Replay means the saved semantic task, even if an unfinished new
            # teaching session has cleared its current selections.
            self.load()
        task = self.controller.confirm()
        self._execute(task, mode="replay" if replay else "teach")

    def _execute(self, task, *, mode):
        if self.preview_only:
            self.controller.execution_finished(False, "Hand preview does not execute robot tasks")
            return
        try:
            self._require_idle_simulation()
            if not self.scene_clean:
                raise ValueError("Reset Scene before executing again (also clears a stopped attachment)")
            if self.software_stopped:
                raise ValueError("Reset Scene to clear the software stop before executing")
        except (ValueError, RuntimeError) as exc:
            self.controller.execution_finished(False, str(exc))
            raise
        try:
            self.close_input()  # mandatory before submit: Replay performs zero camera reads
        except BaseException as error:
            # Confirmation has entered EXECUTING, but no command was sent.
            # Leave that state and latch a new Stop generation even if the
            # input or Stop notification cannot finish its cleanup.
            self._stop_generation += 1
            self.software_stopped = True
            self.calibration_stage = None
            self.error = f"Input cleanup failed before execution: {error}"
            self.message = "Input cleanup failed; no task submitted. Reset Scene before retrying."
            self.controller.execution_finished(False, self.error)
            try:
                self.session.stop()
            except BaseException as stop_error:
                _add_cleanup_note(error, "Stop after input cleanup failure", stop_error)
            self.record("execution_rejected", reason="input_close_failed", message=str(error),
                        error_type=type(error).__name__, error_notes=list(getattr(error, "__notes__", ())))
            raise
        self.calibration_stage = None
        self._executing_mode = mode
        self._reads_before_execution = self.camera_reads
        try:
            self.session.execute(task)
            self.scene_clean = False
        except Exception as exc:
            self.controller.execution_finished(False, str(exc))
            raise
        self.message = f"{mode.upper()}: camera CLOSED; executing semantic task"
        self.record("execution_started", mode=mode, task=task.as_dict(),
                    camera_reads_before=self.camera_reads, input_active=False)

    def poll(self):
        self._update_calibration()
        if self.session is None:
            return
        from mirrorbot.sim.session import SessionEventKind
        while True:
            try:
                event = self.session.events.get_nowait()
            except Empty:
                break
            if event.kind in (SessionEventKind.READY, SessionEventKind.RESET):
                self.ready = True
                self.scene_clean = True
                pending = self._pending_reset_request
                if pending is not None and event.request_id == pending[0]:
                    if pending[1] == self._stop_generation:
                        self.software_stopped = False
                        if self.error and self.error.startswith("Input cleanup failed"):
                            self.error = None
                    self._pending_reset_request = None
                self.message = self.calibration_warning or event.message
                self.record(event.kind.value)
            elif event.kind == SessionEventKind.PROGRESS:
                self.message = event.message + " | camera CLOSED"
                self.record("robot_progress", message=event.message)
            elif event.kind == SessionEventKind.FINISHED:
                reads_during = self.camera_reads - self._reads_before_execution
                if reads_during:
                    raise RuntimeError("Camera isolation invariant failed during robot execution")
                self.controller.execution_finished(event.result.success, event.result.failure_reason)
                self.message = event.message
                self.error = None if event.result.success else event.message
                report = {"mode": self._executing_mode, "input_source": "manual" if self.manual else self.input.kind,
                          "camera_reads_before": self._reads_before_execution,
                          "camera_reads_after": self.camera_reads, "camera_reads_during": reads_during,
                          "result": event.result.as_dict()}
                self.executions.append(report)
                if event.result.success and self._executing_mode == "teach":
                    try:
                        self._save_task(automatic=True)
                    except OSError as exc:
                        self.error = f"Placement succeeded, but task save failed: {exc}"
                        self.record("save_error", message=str(exc), path=str(self.task_path), automatic=True)
                self.record("execution_finished", mode=self._executing_mode,
                            success=event.result.success, camera_reads_during=reads_during,
                            target_error_m=event.result.target_error_m)
                self.flush_log()
            elif event.kind == SessionEventKind.ERROR:
                self.ready = False
                self.error = event.message
                self.message = "Simulation error. Reset to reconnect."
                self.record("simulation_error", message=event.message, traceback=event.traceback_text)
                if self.controller.state == TeachingState.EXECUTING:
                    self.controller.execution_finished(False, event.message)
            elif event.kind == SessionEventKind.CLOSED:
                self.ready = False

    def _require_idle_simulation(self):
        self.poll()  # consume old completion events before publishing a new command
        if not self.ready:
            raise ValueError("Wait for the simulation to become ready")
        if self.session is not None and self.session.busy:
            raise ValueError("Robot is busy. Stop and wait before changing the scene/task.")

    def reset(self, *, cube_position: Vec3 | None = None):
        if self.session is None:
            self.message = "Preview has no simulation to reset"
            return
        self.poll()
        if self.session.busy:
            raise ValueError("Stop the current execution and wait before Reset Scene")
        position = self.cube_position if cube_position is None else cube_position
        if position is not None:
            from mirrorbot.sim.scene import validate_cube_position
            validate_cube_position(position)
        if self.software_stopped:
            # A failed input release must be retried before publishing a Reset
            # whose acknowledgement could unlock reads of the retained input.
            try:
                self.close_input()
            except BaseException as error:
                self.error = f"Input cleanup failed before reset: {error}"
                self.message = "Input cleanup failed; Reset not submitted. Retry after input cleanup."
                self.record("reset_rejected", reason="input_close_failed", message=str(error),
                            error_type=type(error).__name__, error_notes=list(getattr(error, "__notes__", ())))
                raise
        generation_at_request = self._stop_generation
        self._reset_request_serial += 1
        request_id = self._reset_request_serial
        self._pending_reset_request = (request_id, generation_at_request)
        try:
            if not self.ready:
                self.session.close()
                from mirrorbot.sim.session import SimulationSession
                self.session = SimulationSession(gui=self.session.gui, ready_request_id=request_id,
                                                 cube_position=position,
                                                 scene_definition=self.scene_definition)
                self.session.start()
            else:
                self.session.reset(request_id=request_id, cube_position=position)
        except Exception:
            self._pending_reset_request = None
            raise
        self.cube_position = position
        self.record("reset_requested", cube_position_m=position.as_list() if position else None)

    def stop(self):
        if self.session is not None:
            self.session.stop()
        self._stop_generation += 1
        self.software_stopped = True
        self.calibration_stage = None
        self.close_input()
        self.message = "Software stop requested. Wait, then Reset Scene to recover."
        self.record("stop_requested")

    def cancel(self):
        if self.calibration_stage is not None:
            self.calibration_stage = None
            self._calibration_points.clear()
            self.interpreter.update(None)
            self.controller.pointer(None)
            self.message = "Calibration cancelled; previous bounds kept."
            self.record("calibration_cancelled")
            return
        self.calibration_stage = None
        if self.controller.state == TeachingState.EXECUTING:
            self.stop()
            return
        self.controller.cancel()
        self.interpreter.update(None)
        self.pointer_xy = None
        self.record("teaching_cancelled")

    def save(self):
        self._require_idle_simulation()
        try:
            self._save_task()
        except OSError as error:
            self.error = f"Task save failed: {error}"
            self.record("save_error", message=str(error), path=str(self.task_path), automatic=False)
            raise
        self.flush_log()

    def _save_task(self, *, automatic=False):
        if self.controller.task is None:
            raise ValueError("Select both targets before saving a task")
        previous_path = self.task_path
        candidate = previous_path
        serial = 0
        while True:
            if candidate.resolve() not in self._reserved_task_paths:
                try:
                    self.controller.task.save(candidate)
                except TaskSaveConflictError:
                    pass
                else:
                    break
            serial += 1
            base = self._task_save_base_path
            candidate = base.with_name(f"{base.stem}-{serial:03d}{base.suffix}")
        # A failed write must not change where Load/Replay reads its task.
        self.task_path = candidate
        self.error = None
        saved_as = candidate != previous_path
        if saved_as:
            self.message = f"Saved new task as: {candidate.name}. Existing task kept."
        elif automatic:
            self.message = f"Placement complete. Task saved: {candidate.name}. Reset Scene, then Replay."
        else:
            self.message = f"Saved: {candidate.name}"
        self.record("task_saved", path=str(candidate), previous_path=str(previous_path),
                    saved_as=saved_as, automatic=automatic, task=self.controller.task.as_dict())

    def load(self):
        self._require_idle_simulation()
        task = Task.load(self.task_path)
        self.controller.loaded(task)
        self.calibration_stage = None
        self.close_input()
        self.message = f"Loaded: {self.task_path.name}. Reset Scene, then Replay."
        self.record("task_loaded", path=str(self.task_path), task=task.as_dict())

    def calibrate(self):
        if self.controller.state == TeachingState.EXECUTING:
            raise ValueError("Wait until execution finishes before calibration")
        if self.manual:
            raise ValueError("Calibration applies to webcam/video pointers, not manual target clicks")
        if self.input is None or not self.input.active:
            self.start_input()
        if self.calibration_stage == "sampling":
            self.message = "Keep moving your OPEN hand; calibration finishes automatically."
            return
        self.error = None
        self.calibration_stage = "sampling"
        self._calibration_points = []
        self._calibration_deadline = self._clock() + 5.0
        self.interpreter.update(None)
        self.message = "Move an OPEN hand left/right/up/down for 5 seconds. No more clicks needed."
        self.record("calibration_started", duration_s=5.0)

    def _update_calibration(self):
        if self.calibration_stage != "sampling":
            return
        remaining = self._calibration_deadline - self._clock()
        if remaining > 0:
            self.message = f"Calibration: sweep OPEN hand left/right/up/down ({remaining:.1f}s left)"
            return
        self.calibration_stage = None
        self.interpreter.update(None)
        self.controller.pointer(None)
        try:
            points = self._calibration_points
            if len(points) < 15:
                raise ValueError("Not enough hand frames. Click Calibrate and keep your OPEN hand visible.")
            xs = sorted(point[0] for point in points)
            ys = sorted(point[1] for point in points)
            lo, hi = int(0.05 * (len(points) - 1)), math.ceil(0.95 * (len(points) - 1))
            x0, x1, y0, y1 = xs[lo], xs[hi], ys[lo], ys[hi]
            if x1 - x0 < 0.12 or y1 - y0 < 0.12:
                raise ValueError("Move your hand farther left/right AND up/down, then click Calibrate again.")
            calibrated = Calibration(x0, y0, x1, y1)
            self._save_calibration(calibrated)
            self.calibration = calibrated
            self.calibration_warning = None
            self.error = None
            self.message = "Calibration saved. Show an open hand, then Teach."
            self.record("calibration_saved", bounds=self.calibration.as_dict(), samples=len(points))
        except (ValueError, OSError) as exc:
            self.error = str(exc)
            self.record("calibration_failed", message=str(exc), samples=len(self._calibration_points),
                        error_notes=list(getattr(exc, "__notes__", ())))

    def _save_calibration(self, calibrated: Calibration):
        self.calibration_path.parent.mkdir(parents=True, exist_ok=True)
        temporary = None
        try:
            with NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.calibration_path.parent,
                                    prefix=f".{self.calibration_path.name}.", suffix=".tmp", delete=False) as output:
                temporary = Path(output.name)
                output.write(json.dumps(calibrated.as_dict(), indent=2) + "\n")
            temporary.replace(self.calibration_path)
        finally:
            if temporary is not None:
                primary = sys.exception()
                try:
                    temporary.unlink(missing_ok=True)
                except OSError as error:
                    if primary is None:
                        raise
                    _add_cleanup_note(primary, "Calibration temporary file cleanup", error)

    def report(self):
        from dataclasses import asdict
        return {"input_mode": "manual_events_or_mouse" if self.manual else self.input.kind,
                "scene_definition": self.scene_definition.as_dict(),
                "cube_reset_position_m": self.cube_position.as_list() if self.cube_position else None,
                "input_active": self.input.active if self.input is not None else False,
                "camera_reads": self.camera_reads, "tracking": self.tracking,
                "gesture": self.gesture, "pointer": self.pointer_xy,
                "selected_object": self.controller.selected_object,
                "selected_zone": self.controller.selected_zone,
                "message": self.message, "error": self.error,
                "task_path": str(self.task_path),
                "calibration_stage": self.calibration_stage,
                "calibration_samples": len(self._calibration_points),
                "calibration": self.calibration.as_dict(),
                "calibration_warning": self.calibration_warning,
                "statistics": asdict(self.input.stats) if self.input is not None else {},
                "task": self.controller.task.as_dict() if self.controller.task else None,
                "state": self.controller.state.value, "events": self.events,
                "executions": self.executions,
                "grasp_model": "proximity-checked fixed constraint, not frictional grasp",
                "object_pose_source": "PyBullet internal state"}

    def flush_log(self):
        if self.log_path:
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            temporary = None
            try:
                with NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.log_path.parent,
                                        prefix=f".{self.log_path.name}.", suffix=".tmp", delete=False) as output:
                    temporary = Path(output.name)
                    output.write(json.dumps(self.report(), indent=2) + "\n")
                temporary.replace(self.log_path)
            finally:
                if temporary is not None:
                    primary = sys.exception()
                    try:
                        temporary.unlink(missing_ok=True)
                    except OSError as error:
                        if primary is None:
                            raise
                        _add_cleanup_note(primary, "Log temporary file cleanup", error)

    def close(self):
        if self._closed:
            return
        errors = []
        # Stop first: releasing an input device must not delay the request to
        # halt a robot action. Every independent cleanup is still attempted.
        if self.session:
            try:
                self.session.stop()
            except BaseException as error:
                errors.append(("physics stop request", error))
        try:
            self.close_input()
        except BaseException as error:
            errors.append(("input cleanup", error))
        if self.session:
            try:
                self.session.close()
            except BaseException as error:
                errors.append(("physics close/join", error))
            try:
                self.poll()
            except BaseException as error:
                errors.append(("final physics event drain", error))
        final_event = None
        try:
            self.record("application_close_failed" if errors else "application_closed",
                        **({"message": str(errors[0][1]), "cleanup_errors": _cleanup_details(errors)}
                           if errors else {}))
            final_event = self.events[-1]
        except BaseException as error:
            errors.append(("shutdown event record", error))
        try:
            self.flush_log()
        except BaseException as error:
            errors.append(("shutdown log write", error))
            # A failed final log write is a failed close, not a successful
            # application_closed marker. Preserve failure in memory for retry.
            if final_event is not None and final_event.get("event") == "application_closed":
                final_event["event"] = "application_close_failed"
                final_event["message"] = str(error)
            if final_event is not None:
                final_event["cleanup_errors"] = _cleanup_details(errors)
        self._closed = not errors
        _raise_cleanup_errors(errors)
