"""One owner thread for PyBullet; UI commands never touch physics directly."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from queue import Empty, Queue
from threading import Event, Lock, Thread
import traceback

from mirrorbot.domain.models import SceneState, Task, Vec3
from mirrorbot.domain.scene_definition import DEFAULT_SCENE, SceneDefinition
from .demo import TrialResult, run_trial
from .scene import PyBulletScene


class SessionEventKind(str, Enum):
    READY = "ready"
    RESET = "reset"
    PROGRESS = "progress"
    FINISHED = "finished"
    ERROR = "error"
    CLOSED = "closed"


@dataclass(frozen=True)
class SessionEvent:
    kind: SessionEventKind
    message: str = ""
    scene: SceneState | None = None
    result: TrialResult | None = None
    traceback_text: str | None = None
    request_id: int | None = None


class CommandKind(str, Enum):
    RESET = "reset"
    EXECUTE = "execute"
    CLOSE = "close"


@dataclass(frozen=True)
class SessionCommand:
    kind: CommandKind
    task: Task | None = None
    request_id: int | None = None
    cube_position: Vec3 | None = None


class SimulationSession:
    def __init__(self, *, gui: bool = True, ready_request_id: int | None = None,
                 cube_position: Vec3 | None = None,
                 scene_definition: SceneDefinition | None = None):
        if cube_position is not None:
            from .scene import validate_cube_position
            validate_cube_position(cube_position)
        self.gui = gui
        self.cube_position = cube_position
        self.scene_definition = DEFAULT_SCENE if scene_definition is None else scene_definition
        if not isinstance(self.scene_definition, SceneDefinition):
            raise ValueError("scene_definition must be a SceneDefinition")
        self._ready_request_id = ready_request_id
        self.events: Queue[SessionEvent] = Queue()
        self._commands: Queue[SessionCommand] = Queue()
        self._stop = Event()
        self._closing = Event()
        self._ready = Event()
        self._lock = Lock()
        self._busy = False
        self._thread: Thread | None = None

    @property
    def busy(self) -> bool:
        with self._lock:
            return self._busy

    def start(self):
        if self._thread is not None:
            raise RuntimeError("Simulation session has already started")
        self._thread = Thread(target=self._run, name="mirrorbot-physics", daemon=True)
        self._thread.start()

    def _submit(self, command: SessionCommand):
        with self._lock:
            if not self._ready.is_set() or self._closing.is_set() or not self._thread.is_alive():
                raise RuntimeError("Simulation is not ready")
            if self._busy:
                raise RuntimeError("Simulation is busy; stop and wait before resetting or loading")
            if command.kind == CommandKind.RESET:
                self.cube_position = command.cube_position
            self._stop.clear()  # clear before publishing, so a later stop cannot be lost
            self._busy = True
            self._commands.put(command)

    def execute(self, task: Task):
        self.scene_definition.validate_task(task)
        self._submit(SessionCommand(CommandKind.EXECUTE, task))

    def reset(self, *, request_id: int | None = None, cube_position: Vec3 | None = None):
        """Reset on the owner thread; omitted position retains configured start."""
        position = self.cube_position if cube_position is None else cube_position
        if position is not None:
            from .scene import validate_cube_position
            validate_cube_position(position)
        self._submit(SessionCommand(CommandKind.RESET, request_id=request_id,
                                    cube_position=position))

    def stop(self):
        self._stop.set()  # checked inside each motor/physics step, not queue polling

    def _run(self):
        try:
            with PyBulletScene(gui=self.gui, scene_definition=self.scene_definition) as world:
                if self.cube_position is not None:
                    world.reset(self.cube_position)
                self._ready.set()
                self.events.put(SessionEvent(SessionEventKind.READY, "Simulation ready", world.snapshot(),
                                             request_id=self._ready_request_id))
                while not self._closing.is_set():
                    try:
                        command = self._commands.get(timeout=0.005)
                    except Empty:
                        world.step(1)
                        continue
                    if command.kind == CommandKind.CLOSE:
                        break
                    if command.kind == CommandKind.RESET:
                        world.reset(command.cube_position)
                        event = SessionEvent(SessionEventKind.RESET, "Scene reset", world.snapshot(),
                                             request_id=command.request_id)
                    else:
                        def progress(index, step):
                            self.events.put(SessionEvent(SessionEventKind.PROGRESS,
                                                         f"Step {index + 1}/8: {step.action}"))
                        result = run_trial(world, command.task, stop_requested=self._stop.is_set,
                                           on_step=progress)
                        event = SessionEvent(SessionEventKind.FINISHED,
                                             "Placement complete" if result.success else result.failure_reason,
                                             world.snapshot(), result)
                    # Idle is an acknowledgement that a completion/error can
                    # already be drained. On failure leave busy latched until
                    # the outer boundary has published the original ERROR.
                    self.events.put(event)
                    with self._lock:
                        self._busy = False
        except Exception as exc:
            # This thread boundary transfers the full error to the UI, rather
            # than losing a background traceback or falsely reporting success.
            details = traceback.format_exc()
            self.events.put(SessionEvent(SessionEventKind.ERROR, str(exc), traceback_text=details))
            print(details, flush=True)
        finally:
            self._ready.clear()
            with self._lock:
                self._busy = False
            self.events.put(SessionEvent(SessionEventKind.CLOSED, "Simulation closed"))

    def close(self):
        self._closing.set()
        self._stop.set()
        self._commands.put(SessionCommand(CommandKind.CLOSE))
        if self._thread is not None:
            self._thread.join(timeout=15)
            if self._thread.is_alive():
                raise RuntimeError("Simulation shutdown timed out")

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()
