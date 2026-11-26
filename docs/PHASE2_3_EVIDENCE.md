# Phase 2–3：摄像头教学与自主回放证据

记录日期：2026-11-20。本轮完成 Windows PC 的手部输入、中文交互、语义教学和仿真任务回放；未进行 RDK 或实体机器人测试。本页把用户观察、程序日志、人工事件、自动测试和未验证内容分别记录。

## 1. 结果与证据来源

| 场景 | 真实结果 | 证据及边界 |
|---|---|---|
| 相机/手势预览 | 用户亲自确认骨架、指针、捏合显示正常 | [live-preview-initial.json](evidence/phase2_3/live-preview-initial.json)，1606帧、718帧有手；初次退出有窗口关闭异常，修复见下文 |
| 真人手势教学 | red_cube → zone_B → 确认，PyBullet GUI 实际抓放成功 | [live-teach.json](evidence/phase2_3/live-teach.json)，4569帧、1841帧有手，执行成功；用户观察窗口，agent 未取得本轮真人手势截图 |
| 保存/加载与回放 | 用户 Reset Scene → Load → Replay，机械臂正常操作 | [live-replay.json](evidence/phase2_3/live-replay.json)，回放成功，读帧前后2733、执行增量0；首轮保存恢复过程单独说明 |
| 中文窗口自动校准 | 5秒采样37帧、随后91帧成功；另一次71帧因范围不足失败 | [live-chinese.json](evidence/phase2_3/live-chinese.json)、[calibration.json](evidence/phase2_3/calibration.json)；失败保留上一次有效范围 |
| 真人失联/重入操作 | 用户按保持捏合出入镜、最后张手的要求操作并回复“ok” | [occlusion-observation.json](evidence/phase2_3/occlusion-observation.json)，60次约1Hz状态读取；不是视频或严格时长遮挡实验 |
| 人工事件集成 | CLI 事件入口实际教学→保存→重置→加载→回放，真实 DIRECT 两次成功、回放读帧0 | [manual-acceptance.log](evidence/phase2_3/manual-acceptance.log)、[JSON](evidence/phase2_3/manual-acceptance.json)，另有 `tests/test_app.py`；输入明确为 manual，不算真人手势 |

GUI 自动截图曾受工具配额/审批限制而失败。后续本轮界面通过**用户亲眼观察和实际应用日志**验收，不能声称 agent 已视觉看到真人手势。README 中已有的 Panda 抬升图片来自 Phase 1。

## 2. 实际环境与官方模型

在工作区新建独立 `mirrorbot-vision` 环境，保留原纯仿真环境。新环境实际创建、安装并运行成功；尚未在另一台未知电脑上复测。

| 项目 | 实际版本/结果 |
|---|---|
| Python | 3.11.18 |
| MediaPipe | 0.10.35，Tasks Hand Landmarker VIDEO，CPU |
| OpenCV | opencv-contrib-python 4.14.0.94；不与 opencv-python 同装 |
| NumPy / Pillow | 2.4.6 / 13.0.0 |
| PyBullet Python distribution | 3.2.5；Conda 二进制来自既定3.25包 |
| 相机 | 索引0、Windows DSHOW；实际读出640×480。初始受限环境打开失败，获授权的本机探测读取10帧后释放 |
| 相机1 | 探测未能打开；没有把它当成可用设备 |
| 中文渲染 | Pillow 使用系统微软雅黑字体，项目不分发字体 |
| 依赖检查 | `pip check` 实际输出 `No broken requirements found.` |

官方固定版本模型：[Hand Landmarker v1](https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/1/hand_landmarker.task)。本地资产7,819,105字节，SHA-256：

```text
fbc2a30080c3c557093b5ddfc334698132eb341044ccee322ccf8bcf3607cde1
```

`scripts/fetch_hand_model.py` 校验固定摘要、临时下载及原子替换，不提交模型二进制。模型来源、许可及包版本记录见 [vision-model-metadata.json](evidence/phase2_3/vision-model-metadata.json)、[vision-environment-report.txt](evidence/phase2_3/vision-environment-report.txt) 与 [THIRD_PARTY.md](THIRD_PARTY.md)。空白帧模型探测成功只验证 API/模型加载，不能充当真人手部证据。

另对工作区全新目标 `fresh-hand-model.task` 实际运行下载脚本，输出 `Downloaded and verified`，SHA-256 与上面一致，见 [fresh-model-download.log](evidence/phase2_3/fresh-model-download.log)。这验证了真正下载分支，不只是检查已有文件；仍不代表在另一台新机器上安装验收。

## 3. 真人教学与保存过程

`live-teach.json` 记录输入为 `webcam`，具有 `teach_started`、三个相应教学状态中的有效 `pinch_start`、`execution_started` 和 `execution_finished`。此前一些错误位置捏合没有完成目标选择，保留在同一日志中；不是把任意捏合都计为有效教学。

已执行任务：

```json
{
  "schema_version": 1,
  "name": "gesture_taught_red_cube_to_B",
  "actions": [
    {"action": "pick", "object_id": "red_cube"},
    {"action": "place", "zone_id": "zone_B"}
  ]
}
```

该轮物理结果 `success=true`，中心到目标误差 `0.0000645699626937053 m`。执行开始前关闭输入，读帧前后均为4569，执行增量0。误差仅是模拟器结果，不是实体抓取精度。

**首次窗口关闭前，用户没有点击 Save。** 随后从这次真实 `live-teach.json` 中的 Task v1 原样恢复保存到 `runs/taught-task.json`，用于后续加载回放。不能把这一步写成用户在首次窗口点过保存，也不能声称首次旧版本已经自动保存。

当前版本后来补上成功教学自动 `Task.save()`、保存失败单独反馈及新进程恢复任务；相关自动化测试与那次真人历史流程是不同证据。[保存任务副本](evidence/phase2_3/taught-task.json) 保留原语义格式。

## 4. 真人保存任务回放与输入隔离

在后续 `live-replay.json` 中，用户重置场景、加载上述保存任务并回放，确认“机械臂正常操作”。记录：

| 字段 | 值 |
|---|---|
| mode | replay |
| input_source | webcam（该应用会话的来源标识） |
| camera_reads_before / after | 2733 / 2733 |
| camera_reads_during | 0 |
| result.success | true |
| target_error_m | 0.00006462829844195022 |

来源标识 `webcam` 不表示回放期间仍读相机。提交机器人任务前，capture 和 tracker 已关闭；日志读帧差为0。该会话后来重新开启了教学，因此整段会话最终总读帧数超过2733，不能用会话最终累计数代替执行区间差值。

早期用户在新教学未完成时按 Replay，出现“Select both targets before confirming a task”；该错误保留。当前 Replay 已改为从保存的 `Task.load()` 恢复，再执行；不是要求重新用手势选一遍。此修复及成功后自动保存有独立测试覆盖。

PyBullet 仅在单一所有者线程运行，主线程持续响应中文窗口。Stop 事件在物理控制 tick 检查；停止后需重置，新控制器才可再次执行。显式重置必须同时匹配 `request_id` 与 `stop_generation` 才能清锁；初始 READY、在途 Reset 或已入队旧响应不能解除新的 Stop。该竞争问题已修复并由独立代码审查和3项回归测试复核。相机不参与仿真控制线程，也不读取旧关节角轨迹。

## 5. 校准：真实成功和失败都保留

旧版要求两次定位角点，用户遇到 `too small/reversed` 且难以理解操作。日志 [live-replay.json](evidence/phase2_3/live-replay.json) 与用户提供的 [calibration-first-error.png](evidence/phase2_3/calibration-first-error.png) 保留该问题。

当前交互改为点一次「校准」，张开手左右/上下移动5秒。代码按食指样本的约5%–95%分位形成矩形；至少15样本，X/Y跨度均至少0.12。采样或写盘失败保持旧范围。

`live-chinese.json` 的实际记录：

| 采样轮次 | 样本数 | 结果 |
|---|---|---|
| 第一次 | 37 | calibration_saved |
| 第二次 | 91 | calibration_saved，成为最终有效配置 |
| 第三次 | 71 | 范围不足，calibration_failed；不覆盖第二次 |

当前保存文件：`x_min=0.4555099308490753`、`y_min=0.330341100692749`、`x_max=0.8444265127182007`、`y_max=0.8935104608535767`、`mirror_x=false`。这些数值属于本机用户活动范围，不是通用相机标定或真实机器人坐标。

## 6. 失联与重新入镜观察

`occlusion-observation.json` 是60次约1Hz读取应用状态的记录，不包含图像或视频。可见关键变化：

- 开始累计 pinch_starts=4、pinch_ends=4。
- 约10.8秒时检测到一次捏合，starts变5、ends仍4。
- 约36.1秒时跟踪丢失，计数仍5/4。
- 约57.5秒时跟踪恢复，状态为张手，计数仍5/4。

这支持该次失联没有合成 release，恢复时没有新增重复 pinch。用户按保持捏合出入镜、最后张手的要求操作并回复“ok”。采样粒度及实际失联窗口不支持声称严格2秒遮挡；实际不可用窗口更长。没有测现场照度，也没有据此推导帧率、准确率或误触发率。

逻辑测试另外验证迟滞、连续帧、重复时间戳拒绝、失联清除指针及稳定松手后重新武装；测试产生的合成事件不算真人证据。

## 7. 测试状态与命令

最终实际运行 `python -m pytest -q`，已读回并核对 [pytest-phase23-acceptance.log](evidence/phase2_3/pytest-phase23-acceptance.log)：

```text
........................................................................ [ 42%]
........................................................................ [ 85%]
.........................                                                [100%]
169 passed in 18.62s
```

没有跳过项。阶段中间版本的 `159 passed in 40.25s` 保留为历史，不能替代最终源码结果。最终覆盖新增自动校准、主线程依赖预加载、3项停止代际/重置响应回归，以及输入启动先稳定张手的检查。

pytest 涵盖纯交互、适配器协议与采集错误、人工事件输入、真实 DIRECT 抓放、界面/物理线程队列、Stop、JSON往返以及回放关闭输入。真实官方模型加载和空白帧 CPU 推理由单独的 [SDK探测日志](evidence/phase2_3/vision-sdk-probe.log) 证明；适配器单元测试使用 fake SDK，不能将它们混为真实推理。人工事件集成将 `HandInput.open/read` 和 GUI 构造设为失败哨兵，同时真实运行两次 DIRECT，证明该入口不触碰相机；它仍不是相机教学。

此外，实际运行 CLI `teach --events examples/teaching_events.json --headless`，任务和日志输出到独立工作区文件。输出为 `MANUAL EVENTS (not webcam): 2 successful semantic executions; replay camera reads=0`，见 [运行日志](evidence/phase2_3/manual-acceptance.log) 及 [完整JSON](evidence/phase2_3/manual-acceptance.json)。两个执行分别标记 teach/replay、input_source=manual、success=true，回放执行区间读帧0；这是额外的真实DIRECT入口验收，与真人相机证据分开。

以下是仓库相对路径的复现命令形式，不声称已经在未知新电脑执行：

```powershell
conda env create --prefix .\.visionenv --file environment-vision.yml
conda run --prefix .\.visionenv python -m pip install -e ".[sim,vision,dev]" --no-build-isolation
conda run --prefix .\.visionenv python scripts/fetch_hand_model.py
conda run --prefix .\.visionenv python -m pytest -q
.\Start-Teaching.ps1 -EnvironmentPrefix .\.visionenv -Preview
.\Start-Teaching.ps1 -EnvironmentPrefix .\.visionenv
.\Start-Teaching.ps1 -EnvironmentPrefix .\.visionenv -Headless -Events .\examples\teaching_events.json -Task .\runs\manual-task.json -Log .\runs\manual-session.json
```

本机实际使用工作区独立环境，启动脚本通过 `runtime.vision.local.json` 定位。UI操作验收结合会话JSON和用户确认，不伪造一条终端命令就能自动完成真人教学。

## 8. 错误、修复与运行限制

| 问题 | 实际处理与验证 |
|---|---|
| 首次预览窗口已关闭后重复 destroyWindow | 出现 cv2 NULL window 异常；关闭逻辑改为安全释放。最新中文窗口通过按钮/按键退出，真实退出码0；[live-chinese.json](evidence/phase2_3/live-chinese.json) 末尾记录 quit_button_or_key、input_closed（8759帧）、application_closed，[退出日志](evidence/phase2_3/live-chinese-retry.log) 保留 |
| 首次中文窗口 NumPy/cv2/PyBullet 并发加载失败 | 出现部分初始化/`numpy._core.multiarray failed to import`；桌面启动先在主线程预加载视觉依赖，再启动物理线程。重启中文UI及真实校准成功 |
| 两点校准 too small/reversed | 保留用户截图和错误记录，改为一次点击5秒采样；实际成功与失败见第5节 |
| 新教学未选完时 Replay 被旧状态阻止 | 当前 Replay 从保存文件重载；此前错误和后续真实 Load/Replay 成功分别保留 |
| 旧 READY / 在途 Reset 响应可能解除后来的 Stop | Runtime/Session 增加 request_id 与 stop_generation 双匹配，3项回归测试均包含在最终169项通过中；独立审查复核。Stop后仍需明确重置 |
| 更新 Pillow 依赖时 editable 构建失败 | 沙箱临时路径格式触发 setuptools `invalid variable`，[失败日志](evidence/phase2_3/vision-final-install.log) 保留。在原生系统临时路径以同一 `--no-index --no-build-isolation` editable 安装重试成功，[成功日志](evidence/phase2_3/vision-final-install-native.log) 保留，随后 pip check 无依赖问题。这是安装路径故障，不记作pytest失败 |
| SDK Clearcut 上传失败日志 | CPU推理仍工作；不把上传失败当作相机故障或声称没有SDK联网行为 |

相机图像/录像默认不保存；应用会写任务、校准、状态和手势事件日志。MediaPipe [官方条款](https://developers.google.com/edge/mediapipe/legal/tos) 说明输入数据在设备上处理，同时收集性能和使用指标；[维护者在 issue 6291 的说明](https://github.com/google-ai-edge/mediapipe/issues/6291) 表示没有公开关闭采集的API。本机实际出现 Clearcut 上传失败，未影响CPU推理；不承诺SDK完全离线。

仍未完成：多照度/不同使用者的量化鲁棒性评测、换起点泛化、真实摩擦抓取、任意障碍物全局规划、RDK和实体机器人、硬件安全测试、60–90秒完整视频/GIF、报名材料及GitHub发布。机器人位置来自模拟器真值，固定约束及临时关闭robot-cube碰撞的简化仍按 [SIMULATION_DESIGN.md](SIMULATION_DESIGN.md) 披露。
