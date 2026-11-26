"""Small OpenCV control window + independent PyBullet preview, no web stack."""

from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
from functools import lru_cache
import os
import sys
import time

from mirrorbot.domain.models import Vec3
from mirrorbot.interaction.runtime import (
    TeachingRuntime, _add_cleanup_note, _cleanup_details, _raise_cleanup_errors,
)
from mirrorbot.interaction.teaching import TeachingState
from mirrorbot.interaction.ui_text import STATES, GESTURES, chinese, wrap_chinese


HAND_CONNECTIONS = (
    (0, 1), (1, 2), (2, 3), (3, 4), (0, 5), (5, 6), (6, 7), (7, 8),
    (5, 9), (9, 10), (10, 11), (11, 12), (9, 13), (13, 14), (14, 15),
    (15, 16), (13, 17), (17, 18), (18, 19), (19, 20), (0, 17),
)


@dataclass(frozen=True)
class Button:
    label: str
    action: str
    x: int
    y: int
    width: int = 220
    height: int = 52

    def contains(self, x, y):
        return self.x <= x <= self.x + self.width and self.y <= y <= self.y + self.height


BUTTONS = tuple(Button(label, action, 700 + column * 236, 282 + row * 68)
                for row, pairs in enumerate((
                    (("开始教学 [T]", "teach"), ("校准 [C]", "calibrate")),
                    (("确认执行 [Enter]", "confirm"), ("取消 [Esc]", "cancel")),
                    (("保存任务 [S]", "save"), ("加载任务 [L]", "load")),
                    (("重置场景 [R]", "reset"), ("自主回放 [P]", "replay")),
                    (("停止 [X/空格]", "stop"), ("退出 [Q]", "quit")),
                )) for column, (label, action) in enumerate(pairs))


class DesktopWindow:
    name = "MirrorBot | 手势教学与自主回放"
    camera_rect = (24, 140, 640, 480)

    def __init__(self, runtime: TeachingRuntime):
        try:
            import cv2
            import numpy as np
        except ImportError as exc:
            raise RuntimeError("The desktop window requires the optional vision dependencies") from exc
        self.cv = cv2
        self.np = np
        self.runtime = runtime
        self._prepare_fonts()
        self.quit = False
        self._last_action = None
        self._last_action_at = 0.0
        self._started = time.monotonic()
        self._last_log_at = 0.0
        self.cv.namedWindow(self.name, self.cv.WINDOW_NORMAL)
        self.cv.resizeWindow(self.name, 1200, 800)
        self.cv.setMouseCallback(self.name, self._mouse)

    def _text(self, image, text, x, y, scale=0.52, color=(214, 222, 235), thickness=1):
        if any(ord(character) > 127 for character in str(text)):
            glyph = self._glyph(str(text), max(12, round(scale * 30)), tuple(color))
            top = y - glyph.shape[0] + 2
            left, upper = max(0, x), max(0, top)
            right, lower = min(image.shape[1], x + glyph.shape[1]), min(image.shape[0], top + glyph.shape[0])
            if left >= right or upper >= lower:
                return
            pixels = glyph[upper - top:lower - top, left - x:right - x]
            alpha = pixels[:, :, 3:4].astype(self.np.float32) / 255
            roi = image[upper:lower, left:right]
            roi[:] = (pixels[:, :, :3][:, :, ::-1] * alpha + roi * (1 - alpha)).astype(self.np.uint8)
            return
        self.cv.putText(image, str(text), (x, y), self.cv.FONT_HERSHEY_SIMPLEX,
                        scale, color, thickness, self.cv.LINE_AA)

    def _prepare_fonts(self):
        try:
            from PIL import Image, ImageDraw, ImageFont
        except ImportError as exc:
            raise RuntimeError("中文界面需要 Pillow，请安装项目的 vision 依赖") from exc
        fonts = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
        candidates = [Path(os.environ["MIRRORBOT_FONT"])] if os.environ.get("MIRRORBOT_FONT") else []
        candidates += [fonts / "msyh.ttc", fonts / "simhei.ttf",
                       Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc")]
        font_path = next((path for path in candidates if path.is_file()), None)
        if font_path is None:
            raise RuntimeError("未找到中文字体，请通过 MIRRORBOT_FONT 指定中文字体文件")

        @lru_cache(maxsize=20)
        def font(size):
            return ImageFont.truetype(str(font_path), size)

        @lru_cache(maxsize=384)
        def glyph(text, size, color):
            selected = font(size)
            bounds = selected.getbbox(text)
            tile = Image.new("RGBA", (max(1, bounds[2] - bounds[0] + 4), max(1, bounds[3] - bounds[1] + 4)))
            ImageDraw.Draw(tile).text((2 - bounds[0], 2 - bounds[1]), text,
                                      font=selected, fill=(*color[::-1], 255))
            return self.np.asarray(tile)
        self._glyph = glyph

    def action(self, name):
        now = time.monotonic()
        if name not in ("stop", "quit") and self._last_action == name and now - self._last_action_at < 0.35:
            return
        self._last_action, self._last_action_at = name, now
        runtime = self.runtime
        try:
            runtime.error = None
            if runtime.preview_only and name not in ("calibrate", "cancel", "stop", "quit"):
                raise ValueError("Hand preview only: use the teach command for task controls")
            if name == "teach":
                runtime.begin()
            elif name == "calibrate":
                runtime.calibrate()
            elif name == "confirm":
                if runtime.controller.state != TeachingState.CONFIRM:
                    raise ValueError("Select both targets first; use Replay for a saved task")
                runtime.confirm()
            elif name == "replay":
                runtime.confirm(replay=True)
            elif name == "save":
                runtime.save()
            elif name == "load":
                runtime.load()
            elif name == "reset":
                runtime.reset()
            elif name == "stop":
                runtime.stop()
            elif name == "cancel":
                runtime.cancel()
            elif name == "quit":
                runtime.record("window_exit_requested", reason="quit_button_or_key")
                self.quit = True
        except (ValueError, RuntimeError, OSError) as exc:
            runtime.error = str(exc)
            runtime.record("ui_error", action=name, message=str(exc))

    def _mouse(self, event, x, y, flags, param):
        if event == self.cv.EVENT_LBUTTONDOWN:
            for button in BUTTONS:
                if button.contains(x, y):
                    self.action(button.action)
                    return
        x0, y0, width, height = self.camera_rect
        if self.runtime.manual and x0 <= x <= x0 + width and y0 <= y <= y0 + height:
            self.runtime.manual_pointer((x - x0) / width, (y - y0) / height)
            if event == self.cv.EVENT_LBUTTONDOWN:
                try:
                    self.runtime.manual_pinch()
                except (ValueError, RuntimeError) as exc:
                    self.runtime.error = str(exc)

    def render(self):
        cv, np, runtime = self.cv, self.np, self.runtime
        canvas = np.full((800, 1200, 3), (24, 20, 17), dtype=np.uint8)
        self._text(canvas, "MirrorBot", 24, 45, 1.0, (245, 245, 245), 2)
        self._text(canvas, "教一次任务，机器人自主重复", 247, 44, 0.65, (117, 218, 169))
        self._text(canvas, "仿真演示 | 简化夹持 | 物体位置来自仿真器", 24, 78, 0.49)
        source = "手动输入（鼠标/事件）" if runtime.manual else ("摄像头" if runtime.input.kind == "webcam" else "预录视频")
        active = runtime.input is not None and runtime.input.active
        source_state = "开启" if active else "已关闭"
        self._text(canvas, f"{source}：{source_state} | 已读取 {runtime.camera_reads} 帧", 24, 118, 0.52)
        x0, y0, width, height = self.camera_rect
        if active and runtime.frame is not None:
            camera = cv.resize(runtime.frame, (width, height))
        else:
            camera = np.full((height, width, 3), (48, 43, 38), dtype=np.uint8)
        if active:
            c = runtime.calibration
            cv.rectangle(camera, (int(c.x_min * width), int(c.y_min * height)),
                         (int(c.x_max * width), int(c.y_max * height)), (219, 187, 85), 1)
            if runtime.last_observation is not None:
                points = [(int(p.x * width), int(p.y * height)) for p in runtime.last_observation.landmarks]
                for a, b in HAND_CONNECTIONS:
                    cv.line(camera, points[a], points[b], (95, 230, 180), 2, cv.LINE_AA)
                for point in points:
                    cv.circle(camera, point, 4, (245, 245, 245), -1, cv.LINE_AA)
        show_targets = not runtime.preview_only and runtime.controller.state in (
            TeachingState.SELECT_OBJECT, TeachingState.SELECT_DESTINATION, TeachingState.CONFIRM)
        if show_targets or runtime.manual:
            overlay = camera.copy()
            for target in runtime.controller.targets:
                a, b, c, d = target.bounds
                rgba = target.color or (0.5, 0.5, 0.5, 1.0)
                color = tuple(round(255 * value) for value in (rgba[2], rgba[1], rgba[0]))
                cv.rectangle(overlay, (int(a * width), int(b * height)),
                             (int(c * width), int(d * height)), color, -1)
            camera = cv.addWeighted(overlay, 0.30, camera, 0.70, 0)
            for target in runtime.controller.targets:
                a, b, c, d = target.bounds
                selected = target.target_id in (runtime.controller.selected_object, runtime.controller.selected_zone)
                hover = runtime.controller.hover_id == target.target_id
                color = (90, 225, 250) if selected else ((255, 255, 255) if hover else (160, 160, 160))
                cv.rectangle(camera, (int(a * width), int(b * height)),
                             (int(c * width), int(d * height)), color, 3 if hover or selected else 1)
                self._text(camera, target.label or target.target_id, int(a * width) + 10, int(b * height) + 32,
                           0.65, (255, 255, 255), 2)
                self._text(camera, "已选中" if selected else "指向这里，再捏合", int(a * width) + 10,
                           int(d * height) - 16, 0.45)
        if runtime.pointer_xy is not None:
            px, py = runtime.pointer_xy
            point = (int(px * width), int(py * height))
            cv.circle(camera, point, 13, (255, 220, 80), 2, cv.LINE_AA)
            cv.drawMarker(camera, point, (255, 255, 255), cv.MARKER_CROSS, 18, 1)
        if not active and not runtime.manual:
            lines = ("摄像头已关闭", "使用已保存任务自主回放", "回放期间不读取相机画面")
            for i, line in enumerate(lines):
                self._text(camera, line, 90, 200 + i * 35, 0.65, (213, 229, 210), 2 if i == 0 else 1)
        canvas[y0:y0 + height, x0:x0 + width] = camera
        cv.rectangle(canvas, (x0, y0), (x0 + width, y0 + height), (93, 91, 82), 1)
        self._text(canvas, "手势只选择目标，机械臂高度和抓取位置由规划器设定。", 24, 649, 0.48)
        self._text(canvas, f"手部：{'已跟踪' if runtime.tracking else '未跟踪'} | {GESTURES.get(runtime.gesture, runtime.gesture)}", 24, 682, 0.49)
        if runtime.pinch_distance is not None:
            self._text(canvas, f"拇指与食指距离：{runtime.pinch_distance:.3f}（图像归一化）", 24, 710, 0.46)
        self._text(canvas, "校准：点一次按钮，张开手左右上下移动 5 秒，自动完成。", 24, 744, 0.43)
        self._text(canvas, "相机画面在本机处理，程序不默认保存画面。", 24, 774, 0.43)
        state = "手势预览" if runtime.preview_only else STATES[runtime.controller.state.value]
        self._text(canvas, state, 700, 146, 0.75, (117, 218, 169), 2)
        if runtime.preview_only:
            stats = runtime.input.stats
            self._text(canvas, f"检测到手的帧数：{stats.frames_with_hand}", 700, 188)
            self._text(canvas, f"捏合：{stats.pinch_starts} 次 | 松开：{stats.pinch_ends} 次", 700, 217)
        else:
            self._text(canvas, f"物体：{runtime.controller.label_for(runtime.controller.selected_object)}", 700, 188)
            self._text(canvas, f"目标：{runtime.controller.label_for(runtime.controller.selected_zone)}", 700, 217)
        sequence = ("检测/跟踪的最低阈值：0.50 / 0.50" if runtime.preview_only else
                    runtime.controller.task_description)
        self._text(canvas, sequence, 700, 250, 0.48, (245, 245, 245))
        for button in BUTTONS:
            color = (55, 54, 48)
            if button.action == "stop":
                color = (58, 57, 151)
            elif button.action in ("teach", "replay"):
                color = (77, 94, 48)
            cv.rectangle(canvas, (button.x, button.y),
                         (button.x + button.width, button.y + button.height), color, -1)
            self._text(canvas, button.label, button.x + 12, button.y + 33, 0.51, (245, 245, 245))
        lines = wrap_chinese(chinese(runtime.error or runtime.message), width=54)
        for i, line in enumerate(lines[:3]):
            self._text(canvas, line, 700, 662 + i * 23, 0.44,
                       (115, 140, 255) if runtime.error else (205, 222, 216))
        if runtime.input is not None:
            stats = runtime.input.stats
            self._text(canvas, f"捏合 {stats.pinch_starts} 次 / 松开 {stats.pinch_ends} 次 / 丢失跟踪 {stats.tracking_losses} 次",
                       700, 724, 0.42, (173, 190, 180))
        instructions = chinese(runtime.controller.status) if not runtime.calibration_stage else "正在自动校准：请张开手左右上下移动"
        for i, line in enumerate(wrap_chinese(instructions, width=54)[:2]):
            self._text(canvas, line, 700, 747 + i * 23, 0.43, (130, 208, 240))
        return canvas

    def loop(self, max_seconds=0):
        runtime = self.runtime
        try:
            if runtime.preview_only or runtime.controller.task is None:
                runtime.start_input()
        except (RuntimeError, ValueError, OSError) as exc:
            runtime.error = str(exc)
            runtime.record("input_error", message=str(exc))
        while not self.quit:
            runtime.poll()
            try:
                runtime.read_input()
            except (RuntimeError, ValueError, OSError) as exc:
                cleanup_error = None
                try:
                    runtime.close_input()
                except BaseException as error:
                    cleanup_error = error
                runtime.error = str(exc)
                if cleanup_error is not None:
                    _add_cleanup_note(exc, "Input cleanup after read failure", cleanup_error)
                runtime.record("input_error", message=str(exc),
                               **({"cleanup_errors": _cleanup_details([("input cleanup", cleanup_error)])}
                                  if cleanup_error is not None else {}))
                if cleanup_error is not None:
                    raise exc
            self.cv.imshow(self.name, self.render())
            key = self.cv.waitKey(10) & 0xFF
            if 65 <= key <= 90:
                key += 32
            keys = {ord('t'): "teach", ord('c'): "calibrate", 13: "confirm", 10: "confirm",
                    ord('s'): "save", ord('l'): "load", ord('r'): "reset", ord('p'): "replay",
                    ord('x'): "stop", 32: "stop", 27: "cancel", ord('q'): "quit"}
            if key in keys:
                self.action(keys[key])
            if self.cv.getWindowProperty(self.name, self.cv.WND_PROP_VISIBLE) < 1:
                runtime.record("window_exit_requested", reason="native_window_close")
                break
            if max_seconds and time.monotonic() - self._started >= max_seconds:
                runtime.record("window_exit_requested", reason="duration_limit")
                break
            if time.monotonic() - self._last_log_at >= 1.0:
                runtime.flush_log()
                self._last_log_at = time.monotonic()
        return 0

    def close(self):
        try:
            if self.cv.getWindowProperty(self.name, self.cv.WND_PROP_VISIBLE) >= 1:
                self.cv.destroyWindow(self.name)
        except self.cv.error as exc:
            # Clicking the native X can destroy the window before this cleanup.
            if "NULL window" not in str(exc):
                raise


def wait_until(runtime, predicate, timeout=30.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        runtime.poll()
        if predicate():
            runtime.poll()  # drain completion published before the worker clears busy
            return
        if runtime.error and not runtime.ready:
            raise RuntimeError(runtime.error)
        time.sleep(0.005)
    raise RuntimeError("Timed out waiting for simulation state")


def run_events(runtime, path: Path):
    document = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(document, dict) or document.get("input_kind") != "manual_events":
        raise ValueError("Event file must declare input_kind=manual_events; it is not webcam evidence")
    events = document.get("events")
    if not isinstance(events, list):
        raise ValueError("Manual events must be a list")
    wait_until(runtime, lambda: runtime.ready)
    for event in events:
        if not isinstance(event, dict) or "action" not in event:
            raise ValueError("Each manual event requires an action")
        action = event["action"]
        if action == "begin":
            runtime.begin()
        elif action == "pointer":
            if "x" not in event or "y" not in event:
                raise ValueError("Manual pointer events require normalized x and y")
            runtime.manual_pointer(event["x"], event["y"])
        elif action == "pinch":
            runtime.manual_pinch()
        elif action == "confirm":
            runtime.confirm()
        elif action == "wait":
            wait_until(runtime, lambda: not runtime.session.busy)
        elif action == "save":
            runtime.save()
        elif action == "load":
            runtime.load()
        elif action == "reset":
            if "cube_position_m" in event:
                runtime.reset(cube_position=Vec3.from_json(event["cube_position_m"]))
            else:
                runtime.reset()
        elif action == "replay":
            runtime.confirm(replay=True)
        elif action == "stop":
            runtime.stop()
        elif action == "cancel":
            runtime.cancel()
        else:
            raise ValueError(f"Unsupported manual action: {action}")
        runtime.record("manual_event", action=action)
    wait_until(runtime, lambda: not runtime.session.busy)
    runtime.flush_log()
    if not runtime.executions or any(not item["result"]["success"] for item in runtime.executions):
        raise RuntimeError("Manual scenario did not complete its requested executions successfully")
    print(f"MANUAL EVENTS (not webcam): {len(runtime.executions)} successful semantic executions; "
          f"replay camera reads={sum(item['camera_reads_during'] for item in runtime.executions if item['mode'] == 'replay')}")
    print(f"Active saved task: {runtime.task_path}")
    return 0


def _prepare_desktop_dependencies():
    # PyBullet imports NumPy's C API. Loading it concurrently with cv2 on a
    # fresh process can observe a partially initialized NumPy extension.
    # Complete both vision imports on this thread before starting physics.
    try:
        import cv2
        import numpy
    except ImportError as exc:
        raise RuntimeError("无法加载视觉依赖，请检查项目的 vision 环境") from exc


def run_app(args):
    if not args.headless and args.events is None:
        _prepare_desktop_dependencies()
    source = args.video if args.video is not None else args.camera
    cube_position = getattr(args, "cube_position", None)
    if cube_position is not None and not isinstance(cube_position, Vec3):
        cube_position = Vec3.from_json(list(cube_position))
    runtime = TeachingRuntime(source=source, model=args.model, task_path=args.task,
                              calibration_path=args.calibration, log_path=args.log,
                              manual=args.manual or args.events is not None,
                              gui=not args.headless, preview_only=args.preview_only,
                              cube_position=cube_position,
                              scene_definition=getattr(args, "scene_definition", None))
    window = None
    try:
        if args.events is not None:
            return run_events(runtime, args.events)
        if args.headless:
            if not args.preview_only or args.max_seconds <= 0:
                raise ValueError("Headless input requires bounded hand-preview or an explicit manual event file")
            runtime.start_input()
            deadline = time.monotonic() + args.max_seconds
            while time.monotonic() < deadline:
                runtime.read_input()
            print(f"{runtime.input.kind}: {runtime.camera_reads} frames; "
                  f"{runtime.input.stats.frames_with_hand} frames with a hand")
            return 0
        window = DesktopWindow(runtime)
        return window.loop(args.max_seconds)
    finally:
        primary = sys.exception()
        cleanup_errors = []
        try:
            runtime.close()
        except BaseException as error:
            cleanup_errors.append(("Runtime shutdown", error))
        if window is not None:
            try:
                window.close()
            except BaseException as error:
                cleanup_errors.append(("Desktop window release", error))
        if cleanup_errors:
            # Runtime may already have written its own close record before a
            # window release fails. Keep the complete application-level error
            # chain in the log as well as in exception notes.
            record, flush = getattr(runtime, "record", None), getattr(runtime, "flush_log", None)
            if callable(record) and callable(flush):
                try:
                    record("application_cleanup_error",
                           message=str(primary if primary is not None else cleanup_errors[0][1]),
                           cleanup_errors=_cleanup_details(cleanup_errors))
                    flush()
                except BaseException as error:
                    cleanup_errors.append(("Application cleanup error log", error))
        if primary is not None:
            for label, error in cleanup_errors:
                _add_cleanup_note(primary, label, error)
        else:
            _raise_cleanup_errors(cleanup_errors)
