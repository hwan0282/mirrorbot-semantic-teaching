"""Camera-free teaching state machine for scene-defined virtual target cards.

The UI loop owns this controller. Camera/robot workers deliver typed events or
completion messages to that loop; this module opens no camera or simulator.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import math

from mirrorbot.domain.models import Task, TaskAction
from mirrorbot.domain.scene_definition import DEFAULT_SCENE, SceneDefinition


class TeachingState(str, Enum):
    IDLE = "IDLE"
    SELECT_OBJECT = "SELECT_OBJECT"
    SELECT_DESTINATION = "SELECT_DESTINATION"
    CONFIRM = "CONFIRM"
    EXECUTING = "EXECUTING"
    RECORDED = "RECORDED"
    ERROR = "ERROR"


class TargetKind(str, Enum):
    OBJECT = "object"
    DESTINATION = "destination"


def _finite_number(value: object) -> bool:
    return type(value) in (float, int) and math.isfinite(value)


@dataclass(frozen=True)
class Calibration:
    """Normalized camera rectangle mapped to normalized virtual-card UI XY.

    Calibration bounds must lie inside the image. Finite pointer coordinates
    outside that rectangle are clamped to the UI edge, never to robot joints.
    `mirror_x` is applied after calibration; avoid mirroring twice in the UI.
    """

    x_min: float = 0.1
    y_min: float = 0.1
    x_max: float = 0.9
    y_max: float = 0.9
    mirror_x: bool = False

    def __post_init__(self) -> None:
        values = (self.x_min, self.y_min, self.x_max, self.y_max)
        if (not all(_finite_number(value) for value in values)
                or not 0 <= self.x_min < self.x_max <= 1
                or not 0 <= self.y_min < self.y_max <= 1):
            raise ValueError("Calibration requires finite normalized rectangle bounds")
        if type(self.mirror_x) is not bool:
            raise ValueError("mirror_x must be a boolean")

    def map_xy(self, image_x: float, image_y: float) -> tuple[float, float]:
        if not _finite_number(image_x) or not _finite_number(image_y):
            raise ValueError("Pointer coordinates must be finite numbers")
        x = min(1.0, max(0.0, (image_x - self.x_min) / (self.x_max - self.x_min)))
        y = min(1.0, max(0.0, (image_y - self.y_min) / (self.y_max - self.y_min)))
        return (1.0 - x if self.mirror_x else x, y)

    def as_dict(self) -> dict:
        return {"x_min": self.x_min, "y_min": self.y_min,
                "x_max": self.x_max, "y_max": self.y_max, "mirror_x": self.mirror_x}

    def to_dict(self) -> dict:
        return self.as_dict()

    @classmethod
    def from_dict(cls, raw: object) -> Calibration:
        required = {"x_min", "y_min", "x_max", "y_max"}
        if (not isinstance(raw, dict) or not required <= set(raw)
                or set(raw) - required - {"mirror_x"}):
            raise ValueError("Invalid calibration document fields")
        return cls(**raw)


@dataclass(frozen=True)
class VirtualTarget:
    target_id: str
    kind: TargetKind
    bounds: tuple[float, float, float, float]  # x0, y0, x1, y1 in UI [0, 1]
    label: str | None = None
    color: tuple[float, float, float, float] | None = None

    @property
    def center(self) -> tuple[float, float]:
        x0, y0, x1, y1 = self.bounds
        return ((x0 + x1) / 2, (y0 + y1) / 2)

    def contains(self, x: float, y: float) -> bool:
        x0, y0, x1, y1 = self.bounds
        return x0 <= x <= x1 and y0 <= y <= y1


OBJECT_TARGET = VirtualTarget("red_cube", TargetKind.OBJECT, (0.12, 0.30, 0.44, 0.70))
DESTINATION_TARGET = VirtualTarget("zone_B", TargetKind.DESTINATION, (0.56, 0.30, 0.88, 0.70))
TARGETS = (OBJECT_TARGET, DESTINATION_TARGET)


def scene_targets(scene_definition: SceneDefinition) -> tuple[VirtualTarget, ...]:
    """Keep legacy object/B hitboxes, adding a separate upper destination card."""
    targets = [VirtualTarget(scene_definition.object_id, TargetKind.OBJECT,
                             OBJECT_TARGET.bounds, scene_definition.object_label,
                             (0.95, 0.18, 0.18, 1.0))]
    upper = (0.56, 0.05, 0.88, 0.27)
    other_bounds = [upper, DESTINATION_TARGET.bounds]
    if "zone_B" in scene_definition.zone_ids:
        other_bounds = [upper]
    for destination in scene_definition.destinations:
        bounds = DESTINATION_TARGET.bounds if destination.zone_id == "zone_B" else other_bounds.pop(0)
        targets.append(VirtualTarget(destination.zone_id, TargetKind.DESTINATION,
                                     bounds, destination.label, destination.color))
    return tuple(targets)


@dataclass(frozen=True)
class PointerEvent:
    """A current UI pointer, or two None values for tracking loss."""

    x: float | None
    y: float | None

    def __post_init__(self) -> None:
        if self.x is None and self.y is None:
            return
        if (not _finite_number(self.x) or not _finite_number(self.y)
                or not 0 <= self.x <= 1 or not 0 <= self.y <= 1):
            raise ValueError("UI pointer must be normalized XY or a tracking-loss event")


@dataclass(frozen=True)
class PinchEvent:
    """One debounced pinch_start; the interpreter filters held/duplicate frames."""


class TeachingController:
    """Selection/confirmation state; does not itself move a robot.

    `confirm()` returns a v1 Task and marks EXECUTING. The application must send
    it to its robot worker and later call `execution_finished()` on the UI loop.
    One pick/place pair is supported, using the supplied scene definition.
    """

    def __init__(self, *, task_name: str = "webcam_taught_task",
                 scene_definition: SceneDefinition | None = None):
        if not isinstance(task_name, str) or not task_name.strip():
            raise ValueError("Task name must not be empty")
        self.task_name = task_name
        self.scene_definition = DEFAULT_SCENE if scene_definition is None else scene_definition
        if not isinstance(self.scene_definition, SceneDefinition):
            raise ValueError("scene_definition must be a SceneDefinition")
        self._targets = scene_targets(self.scene_definition)
        self._state = TeachingState.IDLE
        self._task: Task | None = None
        self._status = f"点击开始教学，选择{self.scene_definition.object_label}卡片。"
        self._pointer: tuple[float, float] | None = None
        self._hover_id: str | None = None
        self._selected_object: str | None = None
        self._selected_zone: str | None = None

    @property
    def state(self) -> TeachingState:
        return self._state

    @property
    def task(self) -> Task | None:
        return self._task

    @property
    def status(self) -> str:
        return self._status

    @property
    def hover_id(self) -> str | None:
        return self._hover_id

    @property
    def selected_object(self) -> str | None:
        return self._selected_object

    @property
    def selected_zone(self) -> str | None:
        return self._selected_zone

    @property
    def targets(self) -> tuple[VirtualTarget, ...]:
        return self._targets

    def label_for(self, target_id: str | None) -> str:
        if target_id is None:
            return "尚未选择"
        return next((target.label or target.target_id for target in self.targets
                     if target.target_id == target_id), target_id)

    @property
    def task_description(self) -> str:
        if self.task is None:
            return "通过左侧卡片选择要执行的任务"
        return (f"抓取{self.label_for(self.task.actions[0].object_id)} → "
                f"放到{self.label_for(self.task.actions[1].zone_id)}")

    def _clear_pointer(self) -> None:
        self._pointer = None
        self._hover_id = None

    def _require_not_executing(self) -> None:
        if self.state == TeachingState.EXECUTING:
            raise ValueError("Stop the robot and report completion before changing the teaching session")

    def begin(self) -> None:
        self._require_not_executing()
        self._task = None
        self._selected_object = None
        self._selected_zone = None
        self._clear_pointer()
        self._state = TeachingState.SELECT_OBJECT
        self._status = f"把光标移到{self.scene_definition.object_label}卡片，再捏合一次。"

    def pointer(self, x: float | None, y: float | None = None) -> None:
        if self.state == TeachingState.EXECUTING:
            return
        # Malformed input must not leave a previously valid pointer selectable.
        self._clear_pointer()
        self.handle(PointerEvent(x, y))

    def handle(self, event: PointerEvent | PinchEvent) -> Task | None:
        if not isinstance(event, (PointerEvent, PinchEvent)):
            raise TypeError("Unsupported teaching event")
        if self.state == TeachingState.EXECUTING:
            return None
        if isinstance(event, PointerEvent):
            self._clear_pointer()
            if event.x is not None:
                self._pointer = (event.x, event.y)
                self._hover_id = next((target.target_id for target in self.targets
                                       if target.contains(event.x, event.y)), None)
            return None
        return self._select_from_pinch()

    def pinch(self) -> Task | None:
        return self.handle(PinchEvent())

    def _select_from_pinch(self) -> Task | None:
        if self._pointer is None:
            if self.state in (TeachingState.SELECT_OBJECT, TeachingState.SELECT_DESTINATION,
                              TeachingState.CONFIRM):
                self._status = "No current pointer. Show an open hand before pinching again."
            return None
        if self.state == TeachingState.SELECT_OBJECT:
            if self.hover_id != self.scene_definition.object_id:
                self._status = f"请先选择{self.scene_definition.object_label}卡片。"
                return None
            self._selected_object = self.scene_definition.object_id
            self._state = TeachingState.SELECT_DESTINATION
            self._status = f"{self.scene_definition.object_label}已选中。先松开，再选择目的地区域卡片。"
        elif self.state == TeachingState.SELECT_DESTINATION:
            if self.hover_id not in self.scene_definition.zone_ids:
                self._status = "请选择当前场景中的目的地区域卡片，再捏合一次。"
                return None
            self._selected_zone = self.hover_id
            self._task = Task(self.task_name, (
                TaskAction("pick", object_id=self.selected_object),
                TaskAction("place", zone_id=self.selected_zone),
            ))
            self._state = TeachingState.CONFIRM
            self._status = self.task_description + "。点击确认执行，或松开后再捏合一次。"
        elif self.state == TeachingState.CONFIRM:
            return self.confirm()
        return None

    def confirm(self) -> Task:
        if self.state not in (TeachingState.CONFIRM, TeachingState.RECORDED, TeachingState.ERROR):
            raise ValueError("Select both targets before confirming a task")
        if self.task is None:
            raise ValueError("No complete task is available")
        self._validate_supported_task(self.task, self.scene_definition)
        self._state = TeachingState.EXECUTING
        self._clear_pointer()
        self._status = "Executing semantic task; camera selection input is ignored."
        return self.task

    def execution_finished(self, success: bool, error: str | None = None) -> None:
        if self.state != TeachingState.EXECUTING:
            raise ValueError("No execution is active")
        if type(success) is not bool:
            raise ValueError("Execution success must be a boolean")
        self._clear_pointer()
        if success:
            self._state = TeachingState.RECORDED
            self._status = "Task recorded. Save or replay it without a camera."
        else:
            self._state = TeachingState.ERROR
            self._status = error or "Execution failed. Reset the simulation before retrying."

    def cancel(self) -> None:
        self._require_not_executing()
        self._task = None
        self._selected_object = None
        self._selected_zone = None
        self._clear_pointer()
        self._state = TeachingState.IDLE
        self._status = "Teaching cancelled. Press Teach to start again."

    @staticmethod
    def _validate_supported_task(task: Task, scene_definition: SceneDefinition | None = None) -> None:
        definition = DEFAULT_SCENE if scene_definition is None else scene_definition
        if not isinstance(definition, SceneDefinition):
            raise ValueError("scene_definition must be a SceneDefinition")
        definition.validate_task(task)

    def loaded(self, task: Task) -> None:
        self._require_not_executing()
        self._validate_supported_task(task, self.scene_definition)
        self._task = task
        self._selected_object = task.actions[0].object_id
        self._selected_zone = task.actions[1].zone_id
        self._clear_pointer()
        self._state = TeachingState.RECORDED
        self._status = "Task loaded. Replay uses current simulator state, not the camera."
