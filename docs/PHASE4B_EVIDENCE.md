# Phase 4B：可配置语义教学

> 历史阶段记录。Phase 5A已将不同任务覆盖默认文件改为安全另存；当前保存行为见 [操作指南](USER_GUIDE.md)。本页当时结果保留原意。

日期：2026-11-23。范围为唯一 `red_cube` 的 `PLACE(zone_A)` / `PLACE(zone_B)` 两种教学与独立回放，不新增第二个方块，不进行 Phase 4C 系统性评测、Phase 5 报名发布或硬件集成，不制作宣传视频/GIF。

## 目标与实现

Task JSON schema v1 保持原样，仅保存物体和区域 ID。独立的场景定义提供物体标签、目的地 ID、标签、中心、尺寸和颜色；教学校验、卡片、仿真区域和成功判定共用这份定义。旧 B 区和红方块卡片位置保留，新增 A 区卡片；按钮、捏合消抖、确认方式和相机生命周期保持原流程。

默认目标中心为 B `[0.52, 0.23, 0.07]`、A `[0.52, -0.23, 0.07]`（仿真米）。任务执行使用当前 PyBullet 快照规划，按所选目的地的中心和尺寸判定，不能把 A 的结果按 B 计算。

## 验收状态

环境为Windows `Windows-10-10.0.26200-SP0`、Python `3.11.18`、PyBullet Python distribution `3.2.5`，继续使用此前的独立环境，无新增依赖。仿真为DIRECT，抓取为已披露的固定约束简化。

| 运行 | 实际结果 | 证据 |
|---|---|---|
| 实施前完整基线 | 216 passed in 171.02s，0 skipped | [基线](evidence/phase4b/pytest-baseline.log) |
| 最终源码完整回归 | **272 passed in 241.52s，0 skipped**，保留原216项并新增56项 | [验收日志](evidence/phase4b/pytest-acceptance.log) |
| 新进程教学/持久化兼容 | **5个独立Python应用进程、10次执行全部成功，相机读取0** | [进程与命令清单](evidence/phase4b/processes/processes.json)、[stdout](evidence/phase4b/process-verification.log) |
| A任务不同起点回放 | 6个不同可执行起点，6/6成功；另1次工作区失败、3次非法输入拒绝，全部入账 | [JSON](evidence/phase4b/processes/evaluation-A.json)、[CSV](evidence/phase4b/processes/evaluation-A.csv)、[stdout](evidence/phase4b/processes/evaluation-A.log) |
| B任务不同起点回放 | 相同6个起点，6/6成功；另1次工作区失败、3次非法输入拒绝，全部入账 | [JSON](evidence/phase4b/processes/evaluation-B.json)、[CSV](evidence/phase4b/processes/evaluation-B.csv)、[stdout](evidence/phase4b/processes/evaluation-B.log) |

两个评测各10条、共20条，包含12次成功、2次实际控制器失败和6次执行前拒绝，0运行错误。`expectations_met=true`只说明结果符合各案例预期，不把失败改成抓放成功。非法起点的误差/执行耗时为null，每条仍记录总耗时和原因；CSV中的任务目标ID也保留。

### 真正的新进程恢复

以下任务由**人工事件通过教学状态机选择生成并保存**，不是把手写示例当作教学成功：

| 子进程 | 输入与结果 |
|---|---|
| [teach-A](evidence/phase4b/processes/teach-A-session.json) | 红方块卡→A卡→确认；教学成功自动保存，再加载回放成功 |
| [restart-A](evidence/phase4b/processes/restart-A-session.json) | 新Python进程在启动时恢复同一A任务；默认起点和新起点各回放成功，不重新教学 |
| [teach-B](evidence/phase4b/processes/teach-B-session.json) | 原B区事件坐标不变；教学、保存、加载和回放成功 |
| [restart-B](evidence/phase4b/processes/restart-B-session.json) | 新Python进程恢复同一B任务，两个起点回放成功 |
| [legacy-B](evidence/phase4b/processes/legacy-B-session.json) | 加载Phase 2–3历史Task v1，在新程序中两个起点回放成功，原文件字节不变 |

所有进程退出码0、记录`application_closed`；所有执行区间`camera_reads_during=0`，整个会话相机总读数0。A实际目标`[0.52,-0.23,0.07]`，重启回放的最终Y约`-0.2300`；B目标`[0.52,0.23,0.07]`，最终Y约`+0.2300`，不是同一落点换个标签。

可查看实际保存的 [A任务](evidence/phase4b/processes/taught-A.json) / [B任务](evidence/phase4b/processes/taught-B.json)。二者均为原Task v1三字段文档，没有起点、配置副本或历史关节角。任务摘要在每次回放和评测前后均检查不变：

```text
A SHA256 caa966d8d02dbd21b99cf7ce17dbfdccf20d0d4a0a27ef4ad34ec01de86ea8f0
B SHA256 21135c87fa08d4d3203dbec79cd69e63c55b95e27d9c07e8158a5e45bbfe20f2
```

### 不同起点结果

每一组合在每个起点各执行一次；以下请求Z都是0.08m，计划使用沉降后的当前实际位姿。不是随机试验准确率或真实机械臂精度。

| 请求起点XY（m） | A实际目标误差（m） | B实际目标误差（m） |
|---|---:|---:|
| `[0.57,0.00]` | 0.000045568 | 0.000064634 |
| `[0.45,-0.14]` | 0.000048901 | 0.000139198 |
| `[0.65,-0.18]` | 0.000049139 | 0.000069128 |
| `[0.48,0.12]` | 0.000042315 | 0.000061822 |
| `[0.60,0.10]` | 0.000042600 | 0.000063650 |
| `[0.52,0.18]` | 0.000040114 | 0.000062380 |

两组合均保留`[0.90,0,0.08]`超出bounded TCP workspace的真实失败，以及桌外、桌下、非数值三种拒绝。工作区拒绝不是对全机器人IK可达空间的搜索结论。JSON记录每次请求/实际/最终位置、所选目标ID、实际尝试计划、耗时与失败原因。

耗时用`time.perf_counter()`实测；DIRECT没有按真实时间播放，本机调度负载会影响wall time，不能当成相机延迟或真机速度。极小落点误差属于确定性简化仿真。

### 文件修改与回归范围

| 文件 | 作用 |
|---|---|
| `domain/scene_definition.py` | 新增共享、不可变场景定义及独立JSON校验/加载；纯Python，不导入PyBullet或视觉SDK |
| `sim/scene.py`、`sim/demo.py` | 创建全部配置区；保留旧B别名；按真实任务ID、快照、对应尺寸计算目标和AABB结果 |
| `interaction/teaching.py`、`ui_text.py`、`app.py` | 同源卡片与命中区，A/B真实标签与序列；保留旧B坐标、按钮和确认方式 |
| `interaction/runtime.py`、`sim/session.py` | 共享定义贯穿启动/重连/恢复；提交前拒绝未知ID，保留Stop/Reset和相机关闭 |
| `cli.py`、`Start-Teaching.ps1`、`sim/evaluation.py` | 可选场景配置路径；独立回放、旧命令和评测兼容，报告实际任务/目标ID |
| `examples/`、`scripts/verify_two_destinations.py` | 可编辑双区配置、A事件/任务示例、跨进程恢复事件和可复现验收入口 |
| 5个新增测试文件 | 配置、真实双目标/自定义尺寸、教学、恢复/Stop、CLI/PowerShell；原有测试未删除 |

新增测试为`test_scene_definition.py`、`test_multi_destination_sim.py`、`test_scene_teaching.py`、`test_scene_runtime.py`、`test_scene_config_cli.py`。自定义单区域ID/label、中心和尺寸也有覆盖；极紧`half_extent=0.025m`的实际AABB包含失败正确保留，证明没有继续用旧B尺寸判定。

未知物体、未知区域及当前B-only配置中的A任务都在更改已记录任务或提交前拒绝，原任务/文件、Stop和worker存活保留。合法Task的后台错误仍由既有ERROR/traceback路径发布，4A代际/重置竞争和错误顺序回归继续通过。

### 执行命令与开发中修复

本机在仓库目录，用已准备的`..\..\work\mirrorbot-vision`环境执行；PATH包含该环境、Library/bin和Scripts：

```powershell
& "..\..\work\mirrorbot-vision\python.exe" -m pytest -q
& "..\..\work\mirrorbot-vision\python.exe" scripts/verify_two_destinations.py --output-dir ..\..\work\phase4b-process-final
& "..\..\work\mirrorbot-vision\python.exe" -m mirrorbot evaluate-starts --task ..\..\work\phase4b-process-final\taught-A.json --scene-config examples/two_zone_scene.json --scenarios examples/dynamic_starts.json --repeat 1 --output ..\..\work\phase4b-process-final\evaluation-A.json --csv ..\..\work\phase4b-process-final\evaluation-A.csv
# B用同一命令，将taught-A/evaluation-A分别换成taught-B/evaluation-B。
```

首次CLI专项为 [3 passed / 1 failed](evidence/phase4b/pytest-cli-initial.log)：新增A人工事件漏了begin后的wait，被busy保护正确拒绝。补上明确等待重置完成后，专项 [4 passed in4.89s](evidence/phase4b/pytest-cli-fixed.log)；之后完整272项通过，失败日志未删除。仿真相关专项 [70 passed](evidence/phase4b/pytest-sim-targeted.log) 作为中间证据保留，不替代最终全套结果。

最终完整测试之后源码未再修改；后续过程和不同起点评测使用同一版本。没有把人工事件、错误注入或静态审查冒充真人摄像头验收。

## 界面排版预览

![A任务确认排版](evidence/phase4b/ui-zone-A-layout.png)

上图由实际`DesktopWindow.render()`离屏生成，未打开摄像头、原生窗口或执行机器人，只证明当前卡片/中文/选中目标排版。另有 [B任务排版](evidence/phase4b/ui-zone-B-layout.png)。不是本轮真人相机截图。

## 可复现操作

在已准备好的环境、项目目录中运行：

```powershell
.\Start-Teaching.ps1
.\Start-Teaching.ps1 -SceneConfig .\examples\two_zone_scene.json
```

手动摄像头验收步骤（本轮若未实际配合执行，不计为已通过）：

1. 点击「开始教学」，张开手进入画面。
2. 指向红色方块卡片并捏合一次；松开。
3. 指向 A 区卡片并捏合一次；确认界面目标及任务序列显示 A。
4. 点击「确认执行」，观察红方块放入仿真 A 区并自动保存。
5. 重置场景后自主回放；执行期间相机关闭，可移开手。
6. 退出再启动，直接加载/恢复同一任务回放，不重新教学。
7. 新开教学改选 B 区，重复以上流程，确认显示和实际落点均为 B。

两种任务当前使用相同默认保存位置；教新的任务会覆盖这个路径。要同时保留两份，请分别用 `-Task .\runs\task-A.json` / `-Task .\runs\task-B.json` 启动。

无需摄像头的人工事件及真正新进程验收：

```powershell
conda run --prefix .\.visionenv python scripts/verify_two_destinations.py --output-dir .\runs\phase4b-process-check
```

输出目录必须是新目录；脚本不覆盖旧验收。输入明确是人工事件，不能当作真人手势证据。脚本分别通过教学状态机生成/保存 A/B，再启动新的 Python 应用进程加载回放，并验证旧 Phase 2–3 任务仍可加载。

## 配置、边界和限制

`--scene-config`（PowerShell `-SceneConfig`）接受独立场景文档 [two_zone_scene.json](../examples/two_zone_scene.json)。只支持一个 `red_cube` 和1–2个目的地；当前不能配置第二个物体。目标中心、标签、尺寸、颜色及ID可调整，几何合法性不保证 IK 可达。

重新启动时须提供包含任务 ID 的兼容配置；未知物体或区域必须明确拒绝，不能回退 B，也不能替换内存中已有有效任务。配置用于启动，改变目的地中心后，相同语义 ID 会按新的当前场景重新规划；Task v1 不存旧坐标或关节轨迹。

实际抓取仍是距离/姿态检查后的固定约束，机器人位置来自模拟器真值。DIRECT、人工事件及故障注入不等于真机、真人相机或随机准确率。历史真人摄像头证据仅见 [Phase 2–3](PHASE2_3_EVIDENCE.md)，动态起点历史见 [Phase 4A](PHASE4A_EVIDENCE.md)。

本轮结束后停在4B，系统性多照度/多用户评测与报名材料仍属后续工作。
