# Phase 4A：动态起点语义回放

日期：2026-11-21。本轮范围仅 4A；不实施 4B 两种目的地、不准备 Phase 5 报名材料、不制作宣传视频/GIF，也没有 RDK 或实体机械臂测试。

## 1. 验证目标与方法

使用 Phase 2–3 真人教学产生并从日志原样恢复的 [Task v1](evidence/phase2_3/taught-task.json)：`PICK(red_cube) → PLACE(zone_B)`。这不是本轮新进行的真人教学。

每次评测从同一个任务文件加载，比较文件字节不变；通过现有 Runtime / 单一 PyBullet 所有者线程执行 reset → load/replay。起点由 `PyBulletScene.reset(cube_position=...)` 显式设置、沉降，再采当前 snapshot 重新生成几何计划。执行不读取相机，也不回放关节轨迹。

这里的“动态”指不同显式重置起点，**不代表执行中持续视觉跟踪移动目标**。坐标来自模拟器真值；没有训练策略。抓取仍为接近/姿态检查后的固定约束附着，详见 [物理简化](SIMULATION_DESIGN.md)。

## 2. 修改文件与行为

| 文件 | 修改 |
|---|---|
| `sim/scene.py` | `validate_cube_position()` 在破坏旧世界前验证完整桌面 footprint、Z、类型和有限数；非法 reset 保留原 bodies/revision |
| `sim/demo.py` | 同一次最新 snapshot 用于 start/target/ground_task；记录实际尝试的 motion_steps、scene_revision 和动态搬运门槛 |
| `sim/session.py` | Vec3 起点随结构化 RESET 命令传给物理线程；保留 request_id，错误消息先发布再清 busy |
| `interaction/runtime.py` | 构造/显式重置/重连保留起点配置；busy 拒绝不改配置，隐式 Teach reset 不解除 Stop 代际 |
| `cli.py` / `app.py` / `Start-Teaching.ps1` | `--cube-position X Y Z` / `-CubePosition`、人工 reset 事件的 `cube_position_m`，保持现有中文窗口布局 |
| `sim/evaluation.py` | `evaluate-starts`：同一保存任务的逐次真实 DIRECT 回放；JSON/CSV、失败原因、perf_counter 耗时、文件不变和相机隔离检查 |
| 新增测试与 examples | 不同起点、无执行期传送、短搬运、非法输入不破坏场景、Stop/Reset、单线程、PowerShell、评测负例与错误发布顺序 |

Task JSON schema v1 未改。现有教学目标仍仅 red_cube / zone_B；未实现 zone_A 教学。

## 3. 判据与坐标边界

- 起点中心 X 为 `0.125..0.975 m`，Y 为 `-0.315..0.315 m`，保证完整方块投影在桌面内；Z 为静止中心 `0.070..0.550 m`，高于桌面时先由重置沉降。
- 这些是几何合法性边界，**不保证 IK 可达**。TCP 仍有原工作区、关节、姿态、超时和接触检查。
- 原默认场景的附着 XY 搬运门槛仍为 `0.15 m`。近目标起点改用 `min(0.15, max(0, 起终点平面距离 - 0.018 - 0.006)) m`，扣除既有抓取/TCP容差。
- 短搬运仍须满足实际抬升至少 10 cm、完整执行、释放、AABB 在目标内、落点误差和稳定性检查。执行失败不能被物理落点重新标成成功。
- `motion_steps` 是实际尝试的步骤序列；失败时可能不足8步。它是本轮计划证据，不是保存任务或下次回放的输入。

## 4. 当前实际结果

环境：Windows `Windows-10-10.0.26200-SP0`、Python `3.11.18`、PyBullet Python distribution `3.2.5`，DIRECT、固定 `1/240 s` 仿真步长。本机继续使用此前准备的独立环境，未新增依赖；没有把这次运行当成另一台新机器的安装验证。

| 运行 | 实际结果 | 证据 |
|---|---|---|
| 实施前完整基线 | 169 passed in 20.41s，无跳过 | [baseline](evidence/phase4a/pytest-baseline.log) |
| 最终源码完整回归 | **216 passed in 165.80s，无跳过** | [acceptance](evidence/phase4a/pytest-acceptance.log) |
| 最终固定场景评测 | 30次全部记录：18成功、3次真实控制器失败、9次非法输入拒绝、0运行错误 | [JSON](evidence/phase4a/evaluation.json)、[CSV](evidence/phase4a/evaluation.csv)、[stdout](evidence/phase4a/evaluation.log) |
| PowerShell 启动脚本与人工事件 | 同一个历史保存任务依次从3个不同起点自主回放，3/3成功，相机读取0，正常关闭 | [session](evidence/phase4a/manual-session.json)、[stdout](evidence/phase4a/manual-launch.log) |

评测任务文件 SHA-256：`aa392f2847b917cbbe88c7dfdfecd22e7fc3f35cb02da3f45181a852dc3d9115`。30次都检查 `task_unchanged=true`。21次实际物理执行的首个接近点 X/Y 与测得起点完全一致，`camera_reads_during=0`；9次非法位置没有进入物理执行，不能捏造落点误差。

### 六个可执行起点

场景文件为 [dynamic_starts.json](../examples/dynamic_starts.json)。请求 Z 都是 `0.08 m`；沉降后的实际中心 Z 约为 `0.0699886 m`，计划使用后者。每个起点独立重置3次、每次重新加载同一 Task，结果均3/3成功。

| case | 请求起点 XYZ（m） | 最大目标误差（m） | 每次总 wall time 范围（s） |
|---|---|---:|---:|
| default | `[0.57, 0.00, 0.08]` | 0.000064634 | 0.793–1.061 |
| near_left | `[0.45, -0.14, 0.08]` | 0.000139198 | 1.633–4.616 |
| far_right | `[0.65, -0.18, 0.08]` | 0.000069128 | 0.975–1.888 |
| left_positive_y | `[0.48, 0.12, 0.08]` | 0.000061822 | 0.879–0.907 |
| right_positive_y | `[0.60, 0.10, 0.08]` | 0.000063650 | 0.816–0.850 |
| short_transfer | `[0.52, 0.18, 0.08]` | 0.000062380 | 0.862–0.890 |

总 wall time 由 `time.perf_counter()` 实测，包含创建、重置沉降、任务重载、执行和关闭；JSON另列 reset / execution 耗时。本机调度和负载会影响它，DIRECT没有按真实时间播放；这不是相机延迟或真机执行速度。上述极小落点误差属于确定性仿真，不能当作物理抓取精度。

### 失败与拒绝也保留

| case | 请求起点 | 次数及实际结果 | 原因 / 测量 |
|---|---|---|---|
| outside_tcp_workspace | `[0.90, 0, 0.08]` | 3次执行失败 | 桌内几何合法，实际第1步由 bounded TCP workspace 拒绝；最终目标误差约0.444164243m |
| off_table | `[1.20, 0, 0.08]` | 3次校验拒绝 | 完整方块投影无法位于桌面 |
| below_table | `[0.57, 0, 0.02]` | 3次校验拒绝 | 低于桌面静止中心 |
| not_numeric | `["nan", 0, 0.08]` | 3次校验拒绝 | 非数值；使用字符串以保持场景文件为合法标准JSON |

这些12条均为 `success=false` 且有原因；不是抓放成功。非法输入的误差和执行耗时为 null，校验总耗时仍有高分辨率数值，stdout格式化为三位小数时可能显示0.000。`expectations_met=true` 只表示30条结果均与协议预期相符。工作区外拒绝不等于对全机器人可达空间做过搜索。

另做了**唯一一次**边界探测 `[0.72, 0.30, 0.08]`，实际成功，误差 `0.000279413 m`；不能把它记成 IK 不可达。该试验与上面30次独立记账，见 [JSON](evidence/phase4a/edge-probe.json) 和 [stdout](evidence/phase4a/edge-probe.log)。未筛选掉失败位置以提高上述成功次数。

### 运行过的实际命令

下面是本机在仓库目录执行的命令形式；此前已把该环境及其 Library/bin、Scripts 加入 PATH：

```powershell
& "..\..\work\mirrorbot-vision\python.exe" -m pytest -q
& "..\..\work\mirrorbot-vision\python.exe" -m mirrorbot evaluate-starts --task docs/evidence/phase2_3/taught-task.json --scenarios examples/dynamic_starts.json --repeat 3 --output ..\..\work\phase4a-evaluation-final.json --csv ..\..\work\phase4a-evaluation-final.csv
.\Start-Teaching.ps1 -EnvironmentPrefix ..\..\work\mirrorbot-vision -Headless -Events .\examples\dynamic_replay_events.json -Task .\docs\evidence\phase2_3\taught-task.json -CubePosition @(0.45,-0.14,0.08) -Calibration ..\..\work\phase4a-manual-calibration.json -Log ..\..\work\phase4a-manual-session.json
```

全套保留原169项，新增47项；包含真实 DIRECT、线程门控、人工事件、CLI/PowerShell与故障注入。故障注入的错误不是自然故障频率。最终通过后源码未再修改。

### 开发中发现的失败与修复

- 先行评测的30条已完整保留为 [evaluation-first.json](evidence/phase4a/evaluation-first.json)、[CSV](evidence/phase4a/evaluation-first.csv)、[stdout](evidence/phase4a/evaluation-first.log)，不替代最终验收。
- [首次评测测试](evidence/phase4a/pytest-evaluation-initial.log) 为1 failed / 3 passed：Windows较粗的 monotonic 计时让极快非法校验出现0。改用高分辨率 perf_counter，保留真实耗时。
- [首轮完整测试](evidence/phase4a/pytest-initial-full.log) 为211 passed / 2 failed：测试直接比较内存元组和JSON数组，以及后台错误发布顺序。
- [中间复验](evidence/phase4a/pytest-evaluation-intermediate.log) 仍为5 passed / 1 failed：只在poll后检查错误不够，Session内层finally先清busy、后发布ERROR，评测会过早结束。最终改为先发布原始ERROR/traceback，再清busy，并以execute/reset两项发布门控回归证明。
- 静态审查还发现固定`.tmp`可能覆盖同名任务输入，改为唯一同目录临时文件；已有评测输出默认拒绝覆盖。任务核验失败、清理异常及关闭阶段后台错误均作为运行错误入账，而不是保留成功标记。这些均有最终回归覆盖。

最终216项通过覆盖以上修复，前面的失败日志原样保留。

## 5. 复现与手动验收

在项目目录、已准备好的 Python 3.11 仿真环境运行：

```powershell
conda run --prefix .\.visionenv python -m pytest -q
conda run --prefix .\.visionenv python -m mirrorbot evaluate-starts --task .\docs\evidence\phase2_3\taught-task.json --scenarios .\examples\dynamic_starts.json --repeat 3 --output .\runs\phase4a-results.json --csv .\runs\phase4a-results.csv
.\Start-Teaching.ps1 -Headless -Events .\examples\dynamic_replay_events.json -Task .\docs\evidence\phase2_3\taught-task.json -CubePosition @(0.45,-0.14,0.08) -Log .\runs\dynamic-session.json
```

`evaluate-starts` 拒绝覆盖已有 JSON/CSV；重跑须换新输出名称。每次完成后更新检查点；若手动中断进程，`completed=false` 的报告仅保证已完成尝试被保留。正常结束时记录全部计划次数。已预期的物理失败仍是 `success=false`；协议退出码0只表示实际结果符合声明预期。

建议的 GUI 手动检查（本轮没有声称已执行）：

1. 用上述 `-Task` 和 `-CubePosition` 打开桌面窗口，确认已恢复任务。
2. 点击「自主回放」，观察从新起点完成抓放，摄像头关闭。
3. 点击「重置场景」，再回放一次；起点配置应保持。
4. 执行中点「停止」，等待停止完成，再点「重置场景」恢复。
5. 退出后更换 `-CubePosition @(0.52,0.18,0.08)` 重开，加载同一个文件回放，不重新教学。

## 6. 限制与下一步

本轮没有重新执行真人摄像头或真实 GUI 验收；历史手势证据仍仅属于 [Phase 2–3](PHASE2_3_EVIDENCE.md)。新测试中的人工事件与错误注入分别标明，不作为真人手势或自然故障发生率。

多次相同起点的结果是确定性仿真重复，不是随机采样准确率或真实机械臂精度。有限位置试验不证明任意起点可达，也没有任意障碍物规划、摩擦抓取、相机物体识别或现场硬件验证。

4A 完成后停下；获用户批准后才进入 4B。多照度/多使用者量化、系统性目的地/手势评测与报名展示材料留在后续阶段。
