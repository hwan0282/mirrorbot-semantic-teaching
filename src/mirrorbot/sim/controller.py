"""Bounded Panda control and proximity-checked, simplified simulated attachment.

No robot policy or frictional grasp is implemented here. Joint resets and cube
repositioning belong exclusively to scene initialization/reset, never execution.
"""

from __future__ import annotations

from dataclasses import dataclass
from collections.abc import Callable
import math
import time

from mirrorbot.domain.models import Vec3
from .scene import PyBulletScene, TIME_STEP


@dataclass(frozen=True)
class MotionSample:
    simulation_s: float
    tcp_m: tuple[float, ...]
    cube_m: tuple[float, ...]
    attached: bool


class PyBulletRobotController:
    """Position control of the URDF's grasp-target frame, in world meters.

    The TCP is panda_grasptarget, not panda_hand/the wrist. With its local Z
    pointing down it addresses the cube center used by the existing planner.
    The URDF already supplies the hand-to-grasp-target offset (no guessed joint
    index or extra wrist offset). The gripper remains above the table surface.
    """

    position_tolerance = 0.006
    grasp_tolerance = 0.018
    orientation_tolerance = 0.08
    cartesian_speed = 0.15

    def __init__(self, scene: PyBulletScene, *, stop_requested: Callable[[], bool] | None = None):
        self.scene = scene
        self.p = scene.p
        self.client = scene.client_id
        self.robot = scene.robot_id
        self.arm = scene.arm_joints
        self.fingers = scene.finger_joints
        self.tcp_link = scene.tcp_link
        self._scene_revision = scene.revision
        self._stop_requested = stop_requested
        if len(self.arm) != 7 or len(self.fingers) != 2:
            raise RuntimeError("This simulation controller requires the inspected Panda URDF")
        self.orientation = self.p.getQuaternionFromEuler([math.pi, 0, 0])
        self.constraint_id: int | None = None
        self.held_object: str | None = None
        self.stopped = False
        self.last_error: str | None = None
        self.trace: list[MotionSample] = []
        self._steps = 0
        self.minimum_cube_center_z = scene.cube_position().z
        self._sample()

    def tcp_pose(self):
        state = self.p.getLinkState(self.robot, self.tcp_link,
                                   computeForwardKinematics=True, physicsClientId=self.client)
        return state[4], state[5]  # URDF link frame, not link center of mass

    def _sample(self):
        tcp, _ = self.tcp_pose()
        self.trace.append(MotionSample(self._steps * TIME_STEP, tuple(tcp),
                                       tuple(self.scene.cube_position().as_list()),
                                       self.constraint_id is not None))

    def _tick(self):
        if not self._active():
            return False
        if self.scene.gui:
            keys = self.p.getKeyboardEvents(physicsClientId=self.client)
            # A short injected/physical key press may already be RELEASED when
            # polled. Every nonzero state of a stop key requests the same stop.
            if any(keys.get(key, 0) for key in (27, ord('q'), ord('Q'))):
                return self._fail("Stopped by GUI keyboard (Q/Escape)")
        self.scene.step(1)
        self._steps += 1
        self.minimum_cube_center_z = min(self.minimum_cube_center_z, self.scene.cube_position().z)
        # Any table penetration by the arm/gripper is an execution failure.
        contacts = self.p.getContactPoints(self.robot, self.scene.table_id,
                                          physicsClientId=self.client)
        if any(contact[8] < -0.002 for contact in contacts):
            return self._fail("Robot/table collision: penetration exceeds 2 mm")
        if any(not j.lower - 0.01 <= self.p.getJointState(
                self.robot, j.index, physicsClientId=self.client)[0] <= j.upper + 0.01
               for j in self.arm):
            return self._fail("Actual arm joint exceeded limit tolerance")
        if self._steps % 12 == 0:
            self._sample()
        return True

    def _fail(self, message: str):
        self.last_error = message
        self.stop()
        return False

    def _active(self):
        if not self.stopped and self._stop_requested and self._stop_requested():
            return self._fail("Stopped by application")
        if self._scene_revision != self.scene.revision or self.scene.client_id != self.client:
            self.stopped = True
            self.last_error = "Scene reset or closed; create a fresh controller"
        return not self.stopped

    def _command_arm(self, targets):
        for joint, target in zip(self.arm, targets):
            self.p.setJointMotorControl2(
                self.robot, joint.index, self.p.POSITION_CONTROL,
                targetPosition=target, force=min(joint.max_force, 100),
                maxVelocity=min(joint.max_velocity, 1.2),
                positionGain=0.3, velocityGain=1,
                physicsClientId=self.client)

    def _command_fingers(self, opening: float):
        for joint in self.fingers:
            self.p.setJointMotorControl2(
                self.robot, joint.index, self.p.POSITION_CONTROL,
                targetPosition=opening, force=20, maxVelocity=0.1,
                physicsClientId=self.client)

    def _ik(self, target):
        movable = sorted((*self.arm, *self.fingers), key=lambda j: j.q_index)
        current = [self.p.getJointState(self.robot, j.index, physicsClientId=self.client)[0]
                   for j in movable]
        solution = self.p.calculateInverseKinematics(
            self.robot, self.tcp_link, targetPosition=target,
            targetOrientation=self.orientation,
            lowerLimits=[j.lower for j in movable],
            upperLimits=[j.upper for j in movable],
            jointRanges=[j.upper - j.lower for j in movable],
            restPoses=current, maxNumIterations=150, residualThreshold=1e-5,
            physicsClientId=self.client)
        if len(solution) != len(movable) or not all(math.isfinite(v) for v in solution):
            return None
        by_index = {j.index: value for j, value in zip(movable, solution)}
        targets = [by_index[j.index] for j in self.arm]
        if any(not math.isfinite(v) or v < j.lower - 1e-4 or v > j.upper + 1e-4
               for j, v in zip(self.arm, targets)):
            return None
        return [min(j.upper, max(j.lower, v)) for j, v in zip(self.arm, targets)]

    def move_tcp(self, pose_m: Vec3, *, timeout_s: float = 8.0) -> bool:
        if not self._active():
            return False
        if not math.isfinite(timeout_s) or timeout_s <= 0:
            return self._fail("Motion timeout must be positive and finite")
        if not (0.30 <= pose_m.x <= 0.72 and -0.32 <= pose_m.y <= 0.32
                and self.scene.table_top_z + 0.02 <= pose_m.z <= 0.55):
            return self._fail("TCP target outside bounded simulation workspace")
        start, _ = self.tcp_pose()
        target = pose_m.as_list()
        distance = math.dist(start, target)
        segments = max(1, math.ceil(distance / (self.cartesian_speed * TIME_STEP * 4)))
        step_budget = max(1, int(timeout_s / TIME_STEP))
        start_step = self._steps
        deadline = time.monotonic() + timeout_s
        for part in range(1, segments + 1):
            waypoint = [a + (b - a) * part / segments for a, b in zip(start, target)]
            joints = self._ik(waypoint)
            if joints is None:
                return self._fail("IK solution exceeds joint limits")
            self._command_arm(joints)
            for _ in range(4):
                if self._steps - start_step >= step_budget or time.monotonic() > deadline:
                    return self._fail("Motion timeout before waypoint completion")
                if not self._tick():
                    return False
        # Re-solve from the actual robot pose while settling; numerical IK
        # returning a vector alone does not prove the end effector arrived.
        while self._steps - start_step < step_budget and time.monotonic() <= deadline:
            actual, orientation = self.tcp_pose()
            angle = 2 * math.acos(min(1, abs(sum(a * b for a, b in zip(orientation, self.orientation)))))
            if math.dist(actual, target) <= self.position_tolerance and angle <= self.orientation_tolerance:
                self._sample()
                return True
            joints = self._ik(target)
            if joints is None:
                return self._fail("IK solution exceeds joint limits")
            self._command_arm(joints)
            if not self._tick():
                return False
        return self._fail("Motion timeout / unreachable target (TCP residual too large)")

    def _cube_collisions(self, enabled: bool):
        for link in range(-1, len(self.scene.joints)):
            self.p.setCollisionFilterPair(self.robot, self.scene.cube_id, link, -1,
                                          int(enabled), physicsClientId=self.client)

    def grasp(self, object_id: str) -> bool:
        if not self._active():
            return False
        if object_id != "red_cube" or self.constraint_id is not None:
            return self._fail("Unsupported object or gripper already occupied")
        tcp, orientation = self.tcp_pose()
        cube = self.scene.cube_position().as_list()
        if math.dist(tcp, cube) > self.grasp_tolerance:
            return self._fail("Grasp rejected: TCP is outside proximity tolerance")
        angle = 2 * math.acos(min(1, abs(sum(a * b for a, b in zip(orientation, self.orientation)))))
        if angle > self.orientation_tolerance:
            return self._fail("Grasp rejected: gripper orientation is not downward")
        # Constraint frames use the link COM frame; IK above uses its URDF frame.
        link = self.p.getLinkState(self.robot, self.tcp_link, physicsClientId=self.client)
        cube_pose = self.p.getBasePositionAndOrientation(self.scene.cube_id, physicsClientId=self.client)
        inverse = self.p.invertTransform(link[0], link[1])
        relative = self.p.multiplyTransforms(*inverse, *cube_pose)
        self._cube_collisions(False)
        self.constraint_id = self.p.createConstraint(
            self.robot, self.tcp_link, self.scene.cube_id, -1, self.p.JOINT_FIXED,
            [0, 0, 0], relative[0], [0, 0, 0],
            parentFrameOrientation=relative[1], childFrameOrientation=[0, 0, 0, 1],
            physicsClientId=self.client)
        self.p.changeConstraint(self.constraint_id, maxForce=100, physicsClientId=self.client)
        self.held_object = object_id
        self._command_fingers(0.025)
        for _ in range(48):
            if not self._tick():
                return False
        if math.dist(cube, self.scene.cube_position().as_list()) > 0.012:
            return self._fail("Attachment caused an unexpected object jump")
        self._sample()
        return True

    def release(self) -> bool:
        if not self._active():
            return False
        if self.constraint_id is None:
            return self._fail("Release requested without an attached object")
        # Open before restoring collision; a closed finger must not eject cube.
        self._command_fingers(0.04)
        for _ in range(48):
            if not self._tick():
                return False
        self.p.removeConstraint(self.constraint_id, physicsClientId=self.client)
        self.constraint_id = None
        self.held_object = None
        self._cube_collisions(True)
        for _ in range(120):
            if not self._tick():
                return False
        self._sample()
        return True

    def stop(self) -> None:
        """Latch a software stop and hold current joints; keep held cube attached.

        This is not a safety-rated physical emergency stop. Reset the scene and
        create a fresh controller to recover; do not drop an object on failure.
        """
        self.stopped = True
        if (self.scene.client_id is None or self.scene.revision != self._scene_revision
                or not self.p.isConnected(self.client)):
            return
        targets = [self.p.getJointState(self.robot, j.index, physicsClientId=self.client)[0]
                   for j in self.arm]
        self._command_arm(targets)
        for joint in self.fingers:
            position = self.p.getJointState(self.robot, joint.index, physicsClientId=self.client)[0]
            self.p.setJointMotorControl2(self.robot, joint.index, self.p.POSITION_CONTROL,
                                        targetPosition=position, force=20, maxVelocity=0.1,
                                        physicsClientId=self.client)
