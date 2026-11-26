"""Pure-Python scene configuration shared by teaching and simulation.

Task schema v1 still stores only object/zone IDs. This separate scene document
describes the single supported cube and one or two tabletop destinations; its
geometry checks do not guarantee that the robot can reach a configured pose.
Destination interiors may not overlap. Edge/corner contact is allowed within
the same 1e-9 m floating-point tolerance used for tabletop geometry.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
import math
from pathlib import Path

from .models import Task, Vec3


TABLE_CENTER = Vec3(0.55, 0.0, 0.01)
TABLE_HALF_EXTENTS = (0.45, 0.34, 0.035)
TABLE_TOP_Z = TABLE_CENTER.z + TABLE_HALF_EXTENTS[2]
CUBE_HALF_EXTENT = 0.025
DEFAULT_CUBE_POSITION = Vec3(0.57, 0.0, 0.08)
# Backward-compatible aliases for the original B destination.
ZONE_CENTER = Vec3(0.52, 0.23, TABLE_TOP_Z + CUBE_HALF_EXTENT)
ZONE_HALF_EXTENT = 0.055


def _number(value: object) -> bool:
    return type(value) in (int, float) and math.isfinite(value)


def _text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


@dataclass(frozen=True)
class DestinationDefinition:
    zone_id: str
    label: str
    center: Vec3
    half_extent: float = ZONE_HALF_EXTENT
    color: tuple[float, float, float, float] = (0.13, 0.78, 0.4, 0.9)

    def __post_init__(self) -> None:
        if not _text(self.zone_id) or not _text(self.label):
            raise ValueError("Destination ID and label must be nonempty strings")
        if (not isinstance(self.center, Vec3)
                or not all(_number(v) for v in (self.center.x, self.center.y, self.center.z))):
            raise ValueError("Destination center must contain finite numeric coordinates")
        if not _number(self.half_extent) or self.half_extent < CUBE_HALF_EXTENT:
            raise ValueError("Destination half extent must be finite and fit the cube")
        if (not isinstance(self.color, tuple) or len(self.color) != 4
                or not all(_number(v) and 0 <= v <= 1 for v in self.color)):
            raise ValueError("Destination color must be four finite RGBA numbers in 0..1")
        epsilon = 1e-9
        for axis, center, half_extent in (
            ("x", TABLE_CENTER.x, TABLE_HALF_EXTENTS[0]),
            ("y", TABLE_CENTER.y, TABLE_HALF_EXTENTS[1]),
        ):
            coordinate = getattr(self.center, axis)
            if (coordinate - self.half_extent < center - half_extent - epsilon
                    or coordinate + self.half_extent > center + half_extent + epsilon):
                raise ValueError("The complete destination footprint must remain on the table")
        if abs(self.center.z - (TABLE_TOP_Z + CUBE_HALF_EXTENT)) > epsilon:
            raise ValueError("Destination center Z must equal the cube's resting tabletop height")

    def as_dict(self) -> dict:
        return {"id": self.zone_id, "label": self.label,
                "center_m": self.center.as_list(), "half_extent_m": self.half_extent,
                "color_rgba": list(self.color)}

    @classmethod
    def from_dict(cls, raw: object) -> DestinationDefinition:
        if (not isinstance(raw, dict)
                or set(raw) != {"id", "label", "center_m", "half_extent_m", "color_rgba"}
                or not isinstance(raw["color_rgba"], list)):
            raise ValueError("Invalid destination document fields")
        return cls(raw["id"], raw["label"], Vec3.from_json(raw["center_m"]),
                   raw["half_extent_m"], tuple(raw["color_rgba"]))


@dataclass(frozen=True)
class SceneDefinition:
    destinations: tuple[DestinationDefinition, ...]
    object_id: str = "red_cube"
    object_label: str = "红色方块"

    def __post_init__(self) -> None:
        if self.object_id != "red_cube":
            raise ValueError("Scene supports only the single red_cube object")
        if not _text(self.object_label):
            raise ValueError("Object label must be a nonempty string")
        if (not isinstance(self.destinations, tuple) or not 1 <= len(self.destinations) <= 2
                or not all(isinstance(zone, DestinationDefinition) for zone in self.destinations)):
            raise ValueError("Scene requires a tuple of one or two destination definitions")
        if (len(set(self.zone_ids)) != len(self.zone_ids)
                or self.object_id in self.zone_ids):
            raise ValueError("Scene object and destination IDs must be unique")
        if len(self.destinations) == 2:
            first, second = self.destinations
            overlaps = []
            for axis in ("x", "y"):
                first_center, second_center = getattr(first.center, axis), getattr(second.center, axis)
                overlaps.append(
                    min(first_center + first.half_extent, second_center + second.half_extent)
                    - max(first_center - first.half_extent, second_center - second.half_extent)
                )
            # The real tabletop regions are square AABBs, not pointer cards or
            # circles. Both axes need positive interior overlap; touching an
            # edge/corner alone does not create an ambiguous destination area.
            if all(overlap > 1e-9 for overlap in overlaps):
                raise ValueError(f"Destination regions overlap: {first.zone_id} and {second.zone_id}; "
                                 "their XY interiors must not overlap")

    @property
    def zone_ids(self) -> tuple[str, ...]:
        return tuple(destination.zone_id for destination in self.destinations)

    @property
    def object_ids(self) -> tuple[str, ...]:
        return (self.object_id,)

    def destination(self, zone_id: str) -> DestinationDefinition:
        for destination in self.destinations:
            if destination.zone_id == zone_id:
                return destination
        raise ValueError(f"Unknown zone: {zone_id}")

    def validate_task(self, task: Task) -> None:
        prefix = "Only one schema-v1 PICK(red_cube) / PLACE(configured zone) pair is supported"
        if (not isinstance(task, Task) or type(task.schema_version) is not int
                or task.schema_version != 1 or len(task.actions) != 2
                or task.actions[0].action != "pick" or task.actions[1].action != "place"):
            raise ValueError(prefix)
        if task.actions[0].object_id != self.object_id:
            raise ValueError(f"{prefix}; Unknown object: {task.actions[0].object_id}")
        if task.actions[1].zone_id not in self.zone_ids:
            raise ValueError(f"{prefix}; Unknown zone: {task.actions[1].zone_id}")

    def as_dict(self) -> dict:
        return {"schema_version": 1,
                "object": {"id": self.object_id, "label": self.object_label},
                "destinations": [zone.as_dict() for zone in self.destinations]}

    @classmethod
    def from_dict(cls, raw: object) -> SceneDefinition:
        if (not isinstance(raw, dict)
                or set(raw) != {"schema_version", "object", "destinations"}
                or type(raw["schema_version"]) is not int or raw["schema_version"] != 1
                or not isinstance(raw["object"], dict)
                or set(raw["object"]) != {"id", "label"}
                or not isinstance(raw["destinations"], list)):
            raise ValueError("Invalid scene definition document; expected schema_version=1")
        return cls(tuple(DestinationDefinition.from_dict(zone) for zone in raw["destinations"]),
                   object_id=raw["object"]["id"], object_label=raw["object"]["label"])

    @classmethod
    def load(cls, path: Path) -> SceneDefinition:
        return cls.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))


DEFAULT_SCENE = SceneDefinition((
    DestinationDefinition("zone_B", "B 区", ZONE_CENTER),
    DestinationDefinition("zone_A", "A 区", Vec3(0.52, -0.23, TABLE_TOP_Z + CUBE_HALF_EXTENT),
                          color=(0.18, 0.48, 0.95, 0.9)),
))
