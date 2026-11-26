"""Pure-Python semantic task schema and current-scene coordinates (meters)."""

from __future__ import annotations

from dataclasses import dataclass
import json
import math
from pathlib import Path
from typing import Literal

ActionKind = Literal["pick", "place"]


class TaskSaveConflictError(FileExistsError):
    """An existing file must be preserved because it is not this task."""


@dataclass(frozen=True)
class Vec3:
    x: float
    y: float
    z: float

    def __post_init__(self) -> None:
        if not all(math.isfinite(value) for value in (self.x, self.y, self.z)):
            raise ValueError("Coordinates must be finite numbers")

    @classmethod
    def from_json(cls, raw: object) -> Vec3:
        if not isinstance(raw, list) or len(raw) != 3:
            raise ValueError("Coordinates must be a list of three numbers in meters")
        if any(type(value) not in (float, int) for value in raw):
            raise ValueError("Coordinates must be numeric")
        return cls(*(float(v) for v in raw))

    def as_list(self) -> list[float]:
        return [self.x, self.y, self.z]


@dataclass(frozen=True)
class TaskAction:
    action: ActionKind
    object_id: str | None = None
    zone_id: str | None = None

    def __post_init__(self) -> None:
        if self.action == "pick" and (
            not isinstance(self.object_id, str) or not self.object_id.strip() or self.zone_id is not None
        ):
            raise ValueError("pick requires only a nonempty object_id")
        if self.action == "place" and (
            not isinstance(self.zone_id, str) or not self.zone_id.strip() or self.object_id is not None
        ):
            raise ValueError("place requires only a nonempty zone_id")
        if self.action not in ("pick", "place"):
            raise ValueError(f"Unsupported action: {self.action!r}")

    @classmethod
    def from_dict(cls, raw: object) -> TaskAction:
        if not isinstance(raw, dict):
            raise ValueError("Each action must be an object")
        if set(raw) - {"action", "object_id", "zone_id"}:
            raise ValueError("Unexpected action fields")
        return cls(raw.get("action"), raw.get("object_id"), raw.get("zone_id"))

    def as_dict(self) -> dict[str, str]:
        return {"action": self.action, "object_id" if self.action == "pick" else "zone_id": (
            self.object_id if self.action == "pick" else self.zone_id
        )}


@dataclass(frozen=True)
class Task:
    name: str
    actions: tuple[TaskAction, ...]
    schema_version: int = 1

    def __post_init__(self) -> None:
        if self.schema_version != 1:
            raise ValueError("Unsupported task schema version")
        if not isinstance(self.name, str) or not self.name.strip():
            raise ValueError("Task name must not be empty")
        if not self.actions or len(self.actions) % 2:
            raise ValueError("Task requires complete pick/place pairs")
        for index, action in enumerate(self.actions):
            expected = "pick" if index % 2 == 0 else "place"
            if action.action != expected:
                raise ValueError("Actions must alternate pick then place")

    @classmethod
    def from_dict(cls, raw: object) -> Task:
        if not isinstance(raw, dict) or set(raw) != {"schema_version", "name", "actions"}:
            raise ValueError("Invalid task document fields")
        if not isinstance(raw["actions"], list):
            raise ValueError("actions must be a list")
        return cls(raw["name"], tuple(TaskAction.from_dict(a) for a in raw["actions"]), raw["schema_version"])

    @classmethod
    def load(cls, path: Path) -> Task:
        return cls.from_dict(json.loads(path.read_text(encoding="utf-8")))

    def as_dict(self) -> dict:
        return {"schema_version": 1, "name": self.name, "actions": [a.as_dict() for a in self.actions]}

    def save(self, path: Path) -> None:
        """Create a task without replacing an existing, different document.

        Re-saving the same Task is read-only, preserving even its original
        formatting. Exclusive creation also protects against another writer
        claiming the path between a caller choosing a name and this write.
        """
        path.parent.mkdir(parents=True, exist_ok=True)
        document = json.dumps(self.as_dict(), indent=2) + "\n"
        try:
            output = path.open("x", encoding="utf-8")
        except FileExistsError:
            try:
                existing = self.load(path)
            except (ValueError, UnicodeError) as error:
                raise TaskSaveConflictError(f"Existing task file is invalid; preserved: {path}") from error
            if existing != self:
                raise TaskSaveConflictError(f"Existing task file is different; preserved: {path}")
            return
        with output:
            output.write(document)


@dataclass(frozen=True)
class SceneState:
    objects: dict[str, Vec3]
    zones: dict[str, Vec3]

    @classmethod
    def from_dict(cls, raw: object) -> SceneState:
        if not isinstance(raw, dict) or set(raw) != {"objects", "zones"}:
            raise ValueError("Scene requires objects and zones")
        data: dict[str, dict[str, Vec3]] = {}
        for key in ("objects", "zones"):
            if not isinstance(raw[key], dict):
                raise ValueError(f"{key} must be an object")
            if any(not isinstance(name, str) or not name.strip() for name in raw[key]):
                raise ValueError(f"{key} must have nonempty string IDs")
            data[key] = {name: Vec3.from_json(value) for name, value in raw[key].items()}
        return cls(**data)

    @classmethod
    def load(cls, path: Path) -> SceneState:
        return cls.from_dict(json.loads(path.read_text(encoding="utf-8")))
