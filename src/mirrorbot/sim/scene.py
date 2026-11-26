"""Independent PyBullet world and measured scene state, in meters.

Robot motion and the explicitly simplified grasp model belong to the controller.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
import time

from mirrorbot.domain.models import SceneState, Vec3
from mirrorbot.domain.scene_definition import (
    CUBE_HALF_EXTENT, DEFAULT_CUBE_POSITION, DEFAULT_SCENE, SceneDefinition,
    TABLE_CENTER, TABLE_HALF_EXTENTS, TABLE_TOP_Z, ZONE_CENTER, ZONE_HALF_EXTENT,
)


TIME_STEP = 1 / 240


def validate_cube_position(position: Vec3 | None) -> Vec3:
    """Validate reset geometry without changing a world or claiming IK reach.

    The complete cube footprint must remain on the table. Initial Z may be
    above its resting center so an explicit reset can let it fall and settle.
    A geometrically valid start can still fail the controller's workspace or
    IK checks; those failures must be recorded by actual task execution.
    """
    if position is None:
        return DEFAULT_CUBE_POSITION
    if not isinstance(position, Vec3):
        raise TypeError("cube_position must be Vec3 or None")
    if any(type(value) not in (int, float) or not math.isfinite(value)
           for value in (position.x, position.y, position.z)):
        raise ValueError("Cube coordinates must be finite numbers, not booleans")
    epsilon = 1e-9
    for axis, center, half_extent in (
        ("x", TABLE_CENTER.x, TABLE_HALF_EXTENTS[0]),
        ("y", TABLE_CENTER.y, TABLE_HALF_EXTENTS[1]),
    ):
        lower = center - half_extent + CUBE_HALF_EXTENT
        upper = center + half_extent - CUBE_HALF_EXTENT
        if not lower - epsilon <= getattr(position, axis) <= upper + epsilon:
            raise ValueError(f"Cube {axis} must keep its complete footprint on the table "
                             f"({lower:.3f}..{upper:.3f} m)")
    minimum_z = TABLE_TOP_Z + CUBE_HALF_EXTENT
    if not minimum_z - epsilon <= position.z <= 0.55 + epsilon:
        raise ValueError(f"Cube z must be between resting center {minimum_z:.3f} and 0.550 m")
    return position


@dataclass(frozen=True)
class JointInfo:
    index: int
    name: str
    link_name: str
    joint_type: int
    q_index: int
    lower: float
    upper: float
    max_force: float
    max_velocity: float


class PyBulletScene:
    table_top_z = TABLE_TOP_Z
    cube_half_extent = CUBE_HALF_EXTENT
    time_step = TIME_STEP

    def __init__(self, *, gui: bool = False, scene_definition: SceneDefinition | None = None):
        if scene_definition is not None and not isinstance(scene_definition, SceneDefinition):
            raise ValueError("scene_definition must be a SceneDefinition or None")
        self.scene_definition = DEFAULT_SCENE if scene_definition is None else scene_definition
        self.gui = gui
        self.client_id: int | None = None
        self.robot_id: int | None = None
        self.cube_id: int | None = None
        self.table_id: int | None = None
        self.zone_id: int | None = None
        self.zone_ids: dict[str, int] = {}
        self.plane_id: int | None = None
        self.joints: tuple[JointInfo, ...] = ()
        self.arm_joints: tuple[JointInfo, ...] = ()
        self.finger_joints: tuple[JointInfo, ...] = ()
        self.tcp_link: int | None = None
        self._p = None
        self._data_path: str | None = None
        self.revision = 0

    @property
    def p(self):
        """Return PyBullet only while this scene's own client is connected."""
        if (self._p is None or self.client_id is None
                or not self._p.isConnected(physicsClientId=self.client_id)):
            raise RuntimeError("PyBullet scene is not open")
        return self._p

    def __enter__(self) -> PyBulletScene:
        if self.client_id is not None:
            raise RuntimeError("PyBullet scene is already open")
        try:
            import pybullet as p
            import pybullet_data
        except ImportError as exc:
            raise RuntimeError('PyBullet unavailable. Run: python -m pip install -e ".[sim,dev]"') from exc
        self._p = p
        self._data_path = pybullet_data.getDataPath()
        client = p.connect(p.GUI if self.gui else p.DIRECT)
        if client < 0:
            raise RuntimeError("Failed to connect to PyBullet")
        self.client_id = client
        try:
            self.reset()
        except Exception:
            # Cleanup only: initialization errors remain visible to the caller.
            self.close()
            raise
        return self

    def _discover_and_home_robot(self) -> None:
        p = self.p
        client = self.client_id
        records = []
        for index in range(p.getNumJoints(self.robot_id, physicsClientId=client)):
            raw = p.getJointInfo(self.robot_id, index, physicsClientId=client)
            records.append(JointInfo(
                index=raw[0], name=raw[1].decode("utf-8"),
                link_name=raw[12].decode("utf-8"), joint_type=raw[2],
                q_index=raw[3], lower=raw[8], upper=raw[9],
                max_force=raw[10], max_velocity=raw[11],
            ))
        self.joints = tuple(records)
        self.arm_joints = tuple(j for j in self.joints if j.joint_type == p.JOINT_REVOLUTE)
        self.finger_joints = tuple(j for j in self.joints if j.joint_type == p.JOINT_PRISMATIC)
        tcp_matches = [j.index for j in self.joints if j.link_name == "panda_grasptarget"]
        if len(tcp_matches) != 1:
            raise RuntimeError("Loaded Panda must have exactly one panda_grasptarget link")
        self.tcp_link = tcp_matches[0]
        home = dict(zip(
            (f"panda_joint{i}" for i in range(1, 8)),
            (0.0, -0.4, 0.0, -2.2, 0.0, 1.8, 0.785),
        ))
        if {j.name for j in self.arm_joints} != set(home):
            raise RuntimeError("Loaded Panda arm joint names do not match the supported model")
        if {j.name for j in self.finger_joints} != {"panda_finger_joint1", "panda_finger_joint2"}:
            raise RuntimeError("Loaded Panda finger joint names do not match the supported model")
        for joint in self.arm_joints + self.finger_joints:
            target = home[joint.name] if joint.name in home else 0.04
            if not joint.lower <= target <= joint.upper:
                raise RuntimeError(f"Home position exceeds limits for {joint.name}")
            p.resetJointState(self.robot_id, joint.index, target, physicsClientId=client)
            p.setJointMotorControl2(
                self.robot_id, joint.index, p.POSITION_CONTROL,
                targetPosition=target, force=joint.max_force, physicsClientId=client,
            )

    def reset(self, cube_position: Vec3 | None = None) -> None:
        """Rebuild, home the arm, then settle for 240 steps (1 simulated s).

        Repositioning is an explicit reset operation, never motion execution.
        Existing controllers must reset their own transient grasp/stop state.
        """
        p = self.p
        client = self.client_id
        # Reject invalid input before destroying bodies or invalidating the
        # controller revision, so a bad reset leaves the prior world intact.
        position = validate_cube_position(cube_position)
        p.resetSimulation(physicsClientId=client)
        self.revision += 1
        p.setAdditionalSearchPath(self._data_path, physicsClientId=client)
        p.setGravity(0, 0, -9.81, physicsClientId=client)
        p.setTimeStep(TIME_STEP, physicsClientId=client)
        p.setPhysicsEngineParameter(numSolverIterations=100, physicsClientId=client)
        self.plane_id = p.loadURDF("plane.urdf", physicsClientId=client)
        self.robot_id = p.loadURDF(
            "franka_panda/panda.urdf", [0, 0, 0], useFixedBase=True,
            physicsClientId=client,
        )
        self._discover_and_home_robot()
        table_collision = p.createCollisionShape(
            p.GEOM_BOX, halfExtents=TABLE_HALF_EXTENTS, physicsClientId=client,
        )
        table_visual = p.createVisualShape(
            p.GEOM_BOX, halfExtents=TABLE_HALF_EXTENTS,
            rgbaColor=[0.55, 0.6, 0.63, 1], physicsClientId=client,
        )
        self.table_id = p.createMultiBody(
            baseMass=0, baseCollisionShapeIndex=table_collision,
            baseVisualShapeIndex=table_visual, basePosition=TABLE_CENTER.as_list(),
            physicsClientId=client,
        )
        cube_collision = p.createCollisionShape(
            p.GEOM_BOX, halfExtents=[CUBE_HALF_EXTENT] * 3, physicsClientId=client,
        )
        cube_visual = p.createVisualShape(
            p.GEOM_BOX, halfExtents=[CUBE_HALF_EXTENT] * 3,
            rgbaColor=[0.95, 0.18, 0.18, 1], physicsClientId=client,
        )
        self.cube_id = p.createMultiBody(
            baseMass=0.1, baseCollisionShapeIndex=cube_collision,
            baseVisualShapeIndex=cube_visual, basePosition=position.as_list(),
            physicsClientId=client,
        )
        p.changeDynamics(
            self.cube_id, -1, lateralFriction=0.8,
            linearDamping=0.1, angularDamping=0.1, physicsClientId=client,
        )
        self.zone_ids = {}
        for destination in self.scene_definition.destinations:
            zone_visual = p.createVisualShape(
                p.GEOM_BOX, halfExtents=[destination.half_extent, destination.half_extent, 0.002],
                rgbaColor=destination.color, physicsClientId=client,
            )
            self.zone_ids[destination.zone_id] = p.createMultiBody(
                baseMass=0, baseVisualShapeIndex=zone_visual,
                basePosition=[destination.center.x, destination.center.y, TABLE_TOP_Z + 0.003],
                physicsClientId=client,
            )
        self.zone_id = self.zone_ids.get("zone_B")  # original B-only scene API
        if self.gui:
            p.configureDebugVisualizer(p.COV_ENABLE_GUI, 0, physicsClientId=client)
            p.resetDebugVisualizerCamera(
                cameraDistance=1.35, cameraYaw=50, cameraPitch=-36,
                cameraTargetPosition=[0.5, 0, 0.2], physicsClientId=client,
            )
        self.step(240)

    def cube_position(self) -> Vec3:
        p = self.p
        position, _ = p.getBasePositionAndOrientation(
            self.cube_id, physicsClientId=self.client_id,
        )
        return Vec3(*position)

    def snapshot(self) -> SceneState:
        """Read actual simulator state; this is not camera-based detection."""
        return SceneState(
            objects={self.scene_definition.object_id: self.cube_position()},
            zones={zone.zone_id: zone.center for zone in self.scene_definition.destinations},
        )

    def step(self, steps: int = 240) -> None:
        p = self.p
        if steps < 0:
            raise ValueError("steps must be nonnegative")
        for _ in range(steps):
            p.stepSimulation(physicsClientId=self.client_id)
            if self.gui:
                time.sleep(TIME_STEP)

    def close(self) -> None:
        if self.client_id is not None and self._p is not None:
            if self._p.isConnected(physicsClientId=self.client_id):
                self._p.disconnect(physicsClientId=self.client_id)
        self.client_id = None
        self.robot_id = self.cube_id = self.table_id = self.zone_id = self.plane_id = None
        self.zone_ids = {}
        self.joints = self.arm_joints = self.finger_joints = ()
        self.tcp_link = None

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()
