# Phase 0 初始审计与 Phase 1 实施计划

记录日期：2026-11-20。本文保存**原始工程基线**与初始计划，并补记本轮复核结果；开发工作区中后来新增的控制器、执行器和测试，不属于原始基线。完整环境、测试及演示结果见 [EVIDENCE.md](EVIDENCE.md)，不能用计划代替完成证据。

## 1. 基线与当前验证状态

- 原始压缩包已建立 Git 基线：`e325806`。
- 独立原始工作树保存在工作区的 `work/mirrorbot-baseline`，用于与开发版本分开复核。该目录不属于交付项目源代码。
- 初始原始项目测试为 **14 passed, 1 skipped**，当时缺少 PyBullet。这是历史安装阶段结果，不是抓放通过。
- 后续在成功准备的 Conda 环境对同一原始工作树复核：**15 passed in 0.39s，0 skipped**；`doctor`、`plan`、`sim --steps 240` 均成功。原始 `plan` 仍注明只生成几何计划；原始 `sim` 仍输出 `no arm control yet`。
- 因而 Phase 0 的依赖、纯 Python 与原场景运行已完成本机复核。Phase 1 后续另取得开发版本最终 52 项测试通过、DIRECT 5/5、GUI 独立复位 2/2（另有单次 1/1）的结果；这些不能归入原始基线能力。

## 2. 环境和安装阻碍

| 项目 | 已核验事实或当前状态 |
|---|---|
| 操作环境 | Windows，使用 PowerShell 命令 |
| 系统默认 Python | `3.13.2`；不满足项目 `requires-python = ">=3.11,<3.13"` |
| 项目测试用 Python | 通过工作区内的 uv 安装准备了 Python `3.11.9` 及 `.venv` |
| 标准仿真依赖安装 | `pip install -e ".[sim,dev]"` 选择下载 PyBullet `3.2.7` 源码，构建因缺少 Microsoft Visual C++ 14 工具链失败 |
| 二进制替代尝试 | 对 `pybullet==3.2.6` 的仅二进制安装尝试未找到与当前安装环境匹配的 wheel |
| 最终处理路径 | conda-forge 项目独立环境已成功：Python `3.11.18`；Conda PyBullet `3.25` build `py311h3e17986_5`，Python distribution 元数据 `3.2.5`，API `202010061`；项目 editable 安装、基线和开发版测试、DIRECT与GUI均实际运行 |

这些安装结果只描述本次实际安装环境与所使用的软件源，不证明其他 Windows 环境都无法安装 PyBullet。Python 支持范围仍为 `>=3.11,<3.13`。项目 PyBullet 下限已放宽至完整测试验证过的 `3.2.5`，提供 `environment.yml` 与 `Start-Demo.ps1`；直接 pip 构建失败记录仍保留。

## 3. 原始代码实际具备什么

| 文件/模块 | 原始实现与缺口 |
|---|---|
| `domain/models.py` | 已有 `Task`、`TaskAction`、`SceneState`、`Vec3`、数据校验及任务 JSON 保存/读取；任务格式版本为 1，动作交替为 PICK、PLACE |
| `domain/planning.py` | `ground_task()` 根据给定场景坐标生成几何动作；示例任务得到 8 步 move/grasp/release。没有 IK、执行、运动反馈或碰撞规划 |
| `robotics/ports.py` | 只有 `RobotController` 协议：`move_tcp`、`grasp`、`release`、`stop`；没有可用实现 |
| `sim/scene.py` | 加载 Panda、地面、桌面、红色方块及 B 区，并步进物理引擎；没有机械臂运动、抓取、释放、执行器连接和抓放结果测量 |
| `cli.py` | 提供 `doctor`、`plan`、`sim`；`plan` 只打印未执行几何计划，`sim` 只做场景预览 |
| `tests/test_sim_optional.py` | 只检查 DIRECT 场景能加载、获得 robot/cube ID、步进及关闭；没有抓放验收。依赖缺失时跳过 |
| `interaction` / `perception` | 有纯 Python 手势基础逻辑、映射和数据接口；没有真实摄像头输入，不属于本轮实施范围 |

核心控制缺口：**现有语义任务和几何动作没有连接到能够运动、确认抓取并反馈失败的实际 PyBullet 执行链路。** 文件和协议存在，不表示抓放功能已经完成。

## 4. 几何与接口约束

- 原始桌面中心高度为 `0.01 m`、半厚为 `0.035 m`，桌面上表面是 `z=0.045 m`。
- 方块半边长 `0.025 m`；在桌面自然静置时，中心应约为 `z=0.070 m`。原始场景以 `z=0.080 m` 创建方块，应该先步进沉降，再读取实际位姿。
- 原始示例计划用方块中心及目标方块中心作为 move 目标。不能把这个位置直接当作未定义的手腕位置；需要通过实际 Panda URDF 关节/链接元数据，明确 TCP、向下抓取姿态、夹爪偏移、接近高度和桌面净空。
- 保留任务 JSON `schema_version=1`，复用 `Task` 与 `TaskAction`，不引入另一套 PICK/PLACE 格式。
- 保留 `RobotController` 现有方法签名，以及 `doctor`、`plan`、`sim` 参数与既有测试的兼容性。原有默认 `ground_task()` 八步输出保持兼容；必要几何变化应采用明确、可解释的最小适配。
- `domain` 不导入 PyBullet、MediaPipe 或 OpenCV；仿真不读取摄像头，控制器不解释相机帧。

## 5. Phase 1 初始实施计划

| 目标文件 | 接口/职责与预期验证 |
|---|---|
| `sim/scene.py` | 补充运行时关节/末端元数据、显式重置、当前方块位姿及 `SceneState` 快照；检查资源关闭、客户端隔离和重置后状态 |
| `sim/controller.py`（新增） | `PyBulletRobotController` 实现既有机器人协议；从实际 URDF 获取关节与 TCP，通过 IK 和增量电机控制移动，检查限位、末端残差、工作空间、碰撞、超时和停止 |
| `robotics/execution.py`（新增） | `execute_task(task, scene, robot, before_step=None)` 将 `ground_task()` 的结构化步骤分派到机器人端口；任一步失败停止，不继续释放；不依赖 PyBullet |
| `sim/demo.py`（新增） | 驱动示例任务并独立读取物理状态，记录起点、终点、搬运、释放、落点误差和静置结果，形成逐次试验结果 |
| `cli.py` | 新增 `run-demo`，支持 DIRECT/GUI 与重复次数；保留已有三项命令；失败返回清楚的错误和非零退出状态 |
| `tests/test_execution.py`（新增） | 通过 FakeRobot 验证八步顺序、立即停止、异常传播、成功路径及任务格式兼容；明确这不是物理仿真证据 |
| `tests/test_sim_optional.py` 及新增 DIRECT 测试 | 在真实 PyBullet 下验证实际搬运、近距离抓取条件、释放、稳定落点、停止/重置及失败情况；依赖缺失与实际执行分别记录 |
| `README.md`、`TASKS.md`、`docs/EVIDENCE.md` | 记录最终命令、真实测试输出、完成状态、固定约束简化、未验证项和手动 GUI 验收方法 |

抓取采用**距离检查后的简化固定约束附着**，仅在末端到达物体附近并满足条件后创建约束；释放时移除约束并继续物理步进。它不是摩擦接触抓取。初始化/显式重置可以设置方块和关节状态；任务执行期间禁止通过重设方块位姿或重设关节状态冒充搬运。

## 6. Phase 1 验收条件

1. 原有纯 Python 测试及旧 CLI 兼容检查通过，PyBullet DIRECT 集成测试实际执行；跳过不计为仿真通过。
2. 机械臂实际运动，方块经历抓取、离桌抬升、随臂搬运、移除约束释放和自然沉降；成功不能只由控制器布尔返回值决定。
3. 至少 **5 次独立重置后的命令驱动抓放，至少 4 次成功**。逐次保留真实起点、终点、目标误差和失败原因，不根据计划坐标生成成绩。
4. 释放并静置后，方块中心到目标中心误差 **不超过 `0.05 m`**；检查目标区边界、桌面高度、漂移/速度及明显穿透或抛飞，记录具体使用的数值阈值。
5. 远离物体的抓取失败，不创建无条件约束；不可达、越界、超时和控制错误停止执行，不继续后续放置。
6. 实际打开 GUI 并观察机械臂搬运，单列 GUI 证据；DIRECT 测试不能自动视为 GUI 已验收。如 GUI 不可用，应留下明确未验证项，不能标为完成。
7. 明确区分代码已编写、纯 Python 测试、真实 DIRECT 仿真、GUI 观察与未测试内容。本轮没有 RDK 或实体机械臂测试，也没有摄像头教学功能。

五次完全相同的确定性场景只能说明该场景的重复性，不据此声称真实硬件成功率或任意位置的泛化能力。

## 7. PowerShell 复核命令与本轮结果

下面是最终推荐的 PowerShell 复现方式，使用 conda-forge 二进制环境。原始基线与开发版分别执行的实际输出、使用的工作区环境与日志位置见 [EVIDENCE.md](EVIDENCE.md)。安装命令面向新环境，不是声称已在未知新电脑上验证。

```powershell
conda env create --prefix .\.simenv --file environment.yml
conda run --prefix .\.simenv python -m pip install -e ".[sim,dev]" --no-build-isolation
conda run --prefix .\.simenv python -m pytest
conda run --prefix .\.simenv python -m mirrorbot doctor
conda run --prefix .\.simenv python -m mirrorbot plan
conda run --prefix .\.simenv python -m mirrorbot sim --steps 240
conda run --prefix .\.simenv python -m mirrorbot run-demo --repeat 5 --output docs/evidence/my-direct-trials.json
.\Start-Demo.ps1
```

当前结果：开发版最终 `52 passed in 7.75s`、无跳过；DIRECT CLI `5/5 PASS`，每次中心误差约 `0.0000646337 m`、抬升 `0.2491866 m`、附着期间最大 XY 位移 `0.2353874 m`；已核验 GUI 两次独立复位 `2/2 PASS`，另有单次 `1/1` 记录及 approach/lift/placed 实际截图。真实 GUI 主动停止负向验收按预期在第 2 轮 Step 4 中断；首次未中断尝试也保留。五次 DIRECT 是同场景确定性重复，不是不同起点泛化或真实机械精度。原始基线日志已汇总到 `docs/evidence/`；开发版 `sim --gui --steps 1200`、无 PYTHONPATH 的 doctor/plan/pip check 以及启动脚本 headless `1/1` 也实际成功。Phase 2 及后续阶段不在本轮范围内。
