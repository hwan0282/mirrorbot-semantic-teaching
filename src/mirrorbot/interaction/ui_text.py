"""Chinese presentation text; internal commands and task JSON stay stable."""

import re


STATES = {
    "IDLE": "准备就绪", "SELECT_OBJECT": "选择物体", "SELECT_DESTINATION": "选择目标区域",
    "CONFIRM": "确认任务", "EXECUTING": "机械臂执行中", "RECORDED": "任务已记录", "ERROR": "执行未完成",
}
GESTURES = {
    "OPEN": "请张开手", "OPEN / READY": "已张开，可以捏合", "PINCH HELD": "正在捏合",
    "NO HAND - open hand to re-arm": "未检测到手，请张开手重新进入",
    "OPEN HAND TO RE-ARM": "请先张开手，再进行捏合", "INPUT CLOSED": "相机已关闭",
}
MESSAGES = {
    "Starting simulation...": "正在启动仿真……",
    "Simulation ready": "仿真已就绪。可开始教学，或回放已保存任务。",
    "Scene reset": "场景已重置，可以执行任务。",
    "Placement complete": "放置完成。",
    "Placement complete. Task saved; Reset Scene, then Replay.": "放置成功，任务已自动保存。重置场景后可自主回放。",
    "Saved task restored. Replay works with the camera closed.": "已恢复上次保存的任务。可直接回放，无需相机。",
    "Show an open hand. Press T to teach, C to calibrate.": "张开手进入画面。点击“开始教学”后选择目标。",
    "Software stop requested. Wait, then Reset Scene to recover.": "已请求停止。等待停止后，点击“重置场景”。",
    "Reset Scene to clear the software stop before Replay": "已停止。请先点击“重置场景”，再点击“自主回放”。",
    "Reset Scene to clear the software stop before executing": "已停止。请先重置场景，再执行任务。",
    "Reset Scene before executing again (also clears a stopped attachment)": "请先重置场景，再执行任务。",
    "Select both targets before confirming a task": "请先选择物体，再选择目的地区域。",
    "Select both targets first; use Replay for a saved task": "新教学需先选择两个目标；已有任务请点“自主回放”。",
    "Press Teach to select the virtual red cube.": "点击“开始教学”，再选择画面中的红色方块卡片。",
    "Point at red_cube and pinch to select it.": "把光标移到红色方块卡片，拇指与食指捏合一次。",
    "Select the red_cube card first.": "请先指向红色方块卡片，再捏合一次。",
    "red_cube selected. Release, point at zone_B, then pinch.": "红色方块已选中。先松开，再指向 B 区并捏合。",
    "Select the zone_B destination card.": "请指向 B 区卡片，再捏合一次。",
    "No current pointer. Show an open hand before pinching again.": "未检测到指针，请先张开手进入画面。",
    "PICK(red_cube) -> PLACE(zone_B). Confirm or pinch once more to run.": "两个目标已选好。点击“确认执行”，或松开后再捏合一次。",
    "Executing semantic task; camera selection input is ignored.": "机械臂正在执行。相机已关闭，可以移开双手。",
    "Task recorded. Save or replay it without a camera.": "任务已记录。重置场景后，可以不依赖相机自主回放。",
    "Task loaded. Replay uses current simulator state, not the camera.": "任务已加载。自主回放使用当前仿真状态，无需相机。",
    "Teaching cancelled. Press Teach to start again.": "已取消教学。点击“开始教学”可重新选择。",
    "No complete task is available": "尚未记录完整任务，请先开始教学。",
    "Select both targets before saving a task": "请先选择物体与目的地区域，再保存任务。",
    "Wait for the simulation to become ready": "请等待仿真启动完成。",
    "Robot is busy. Stop and wait before changing the scene/task.": "机械臂正在执行。请等待完成，或先点击停止。",
    "Stop the current execution and wait before Reset Scene": "请先停止机械臂，待停止后再重置场景。",
    "Wait until execution finishes before calibration": "请等待动作完成后再校准。",
    "Hand tracking preview": "手势预览：张开手进入画面。",
    "Hand preview only: use the teach command for task controls": "当前仅预览手势。执行任务请启动教学模式。",
    "Preview has no robot. Start the teach command for task execution.": "当前为手势预览模式，没有机械臂执行。",
    "Calibration applies to webcam/video pointers, not manual target clicks": "手动输入模式无需摄像头校准。",
    "Keep moving your OPEN hand; calibration finishes automatically.": "继续移动张开的手，校准会自动完成。",
    "Move an OPEN hand left/right/up/down for 5 seconds. No more clicks needed.": "张开手，像擦玻璃一样左右上下移动 5 秒。无需再次点击。",
    "Calibration saved. Show an open hand, then Teach.": "校准已保存。张开手，点击“开始教学”即可。",
    "Calibration cancelled; previous bounds kept.": "已取消校准，保留原有范围。",
    "Not enough hand frames. Click Calibrate and keep your OPEN hand visible.": "手部画面不足。点击校准后，让张开的手保持在画面内。",
    "Move your hand farther left/right AND up/down, then click Calibrate again.": "活动范围太小。再次点击校准后，将手左右、上下移动大一些。",
    "Simulation error. Reset to reconnect.": "仿真连接出错，请重置场景重新连接。",
    "Stopped by application": "已通过控制窗口停止。",
    "Stopped by GUI keyboard (Q/Escape)": "已通过仿真窗口按键停止。",
    "Video ended. Load a task or start a new input session.": "视频已结束。可加载任务，或重新开始输入。",
    "MANUAL INPUT: target clicks/events; not webcam evidence": "手动输入模式：使用鼠标选择卡片，不属于摄像头示教证据。",
}


def chinese(text: object) -> str:
    text = str(text or "")
    if text in MESSAGES:
        return MESSAGES[text]
    if text.startswith("Calibration: sweep OPEN hand"):
        seconds = re.search(r"\(([\d.]+)s left\)", text)
        return "校准中：张开手左右上下移动" + (f"，剩余 {seconds[1]} 秒" if seconds else "")
    step = re.match(r"Step (\d+)/8: (\w+)", text)
    if step:
        action = {"move": "移动", "grasp": "抓取", "release": "松开"}.get(step[2], step[2])
        return f"第 {step[1]}/8 步：{action}；相机已关闭"
    if text.startswith("Saved: "):
        return "已保存任务：" + text[7:]
    if text.startswith("Saved new task as: "):
        filename = text[len("Saved new task as: "):].removesuffix(". Existing task kept.")
        return f"原任务已保留，新任务另存为：{filename}。本次加载与回放使用新文件。"
    if text.startswith("Placement complete. Task saved: "):
        filename = text[len("Placement complete. Task saved: "):].removesuffix(". Reset Scene, then Replay.")
        return f"放置成功，任务已自动保存：{filename}。重置场景后可自主回放。"
    if text.startswith("Loaded: "):
        return "任务已加载。重置场景后，点击“自主回放”。"
    if text.startswith(("TEACH:", "REPLAY:")):
        return "正在执行任务。相机已关闭，可以移开双手。"
    if text.startswith("Hand landmark model file not found:"):
        return "找不到手部模型，请先运行模型下载脚本。"
    if text.startswith("Cannot open camera"):
        return "无法打开摄像头，请确认相机可用且未被其他程序占用，再重新开始教学。"
    if text.startswith("Camera stopped returning frames"):
        return "摄像头没有返回画面，请检查连接后重新开始教学。"
    if text.startswith("Cannot restore saved task"):
        return "无法恢复上次任务。请重新教学，或加载有效的任务文件。"
    if text.startswith("Placement succeeded, but task save failed"):
        return "放置成功，但任务保存失败。请检查保存位置，再点击“保存任务”。"
    if text.startswith("Task save failed"):
        return "任务保存失败，原任务已保留。请检查保存位置后重试。"
    if text.startswith("Could not load saved calibration"):
        return "原校准文件无法读取，已使用默认范围并保留原文件。教学前请重新校准。"
    if text.startswith(("Input cleanup failed; Reset not submitted", "Input cleanup failed before reset")):
        return "输入资源仍未关闭，重置尚未提交。请检查输入设备后重试重置。"
    if text.startswith("Input cleanup failed"):
        return "输入资源关闭失败，任务未提交。请先重置场景再重试。"
    if text.startswith("Step ") and "failed:" in text:
        return "动作未完成。请重置场景后重试，详细原因已写入运行日志。"
    if text and not any(ord(character) > 127 for character in text):
        return "操作未完成，请查看运行日志中的详细原因。"
    return text


def wrap_chinese(text: str, width: int = 54) -> list[str]:
    """Wrap CJK at full-width cells; ASCII uses half-width cells."""
    lines, line, used = [], "", 0
    for character in text:
        units = 2 if ord(character) > 127 else 1
        if character == "\n" or used + units > width:
            lines.append(line)
            line, used = "", 0
            if character == "\n":
                continue
        line += character
        used += units
    if line:
        lines.append(line)
    return lines
