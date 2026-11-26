# Phase 0–1 历史运行证据

本页保存 2026-11-20 Phase 0–1 完成时的历史环境、测试和未验证项。真实摄像头教学、中文界面、校准和自主回放见 [PHASE2_3_EVIDENCE.md](PHASE2_3_EVIDENCE.md)；动态起点历史见 [PHASE4A_EVIDENCE.md](PHASE4A_EVIDENCE.md)，A/B配置历史见 [PHASE4B_EVIDENCE.md](PHASE4B_EVIDENCE.md)，当前八类可靠性评测见 [EVALUATION.md](EVALUATION.md)。本页的52项测试和“未实现摄像头”状态只属于当时，不能当作当前状态。

Phase 2–3历史完整测试为 [169项](evidence/phase2_3/pytest-phase23-acceptance.log)，4A为 [216项](evidence/phase4a/pytest-acceptance.log)，4B历史完整测试为 [272 passed in 241.52s，无跳过](evidence/phase4b/pytest-acceptance.log)。历史日志不替代当前结果。 4C历史为 **309 passed in 249.06s，无跳过**；六阶段、八类自动要求全部通过，源码摘要一致，见 [4C完整报告](PHASE4C_EVALUATION.md)及[原始协议](evidence/phase4c/final/protocol.json)。本阶段真人摄像头/GUI未运行，不替代历史真人证据。

本页区分原始基线、开发版本、DIRECT 物理仿真、GUI 原生窗口观察和未来硬件。这里的误差是模拟器中的位置差，不是实体机械臂精度；抓取是接近检查后的固定约束附着。

## 1. 实际环境

| 项目 | 本轮记录 |
|---|---|
| 平台 | Windows；JSON 报告为 `Windows-10-10.0.26200-SP0` |
| 仿真环境 Python | `3.11.18`，工作区独立 Conda 环境 |
| Conda PyBullet 包 | conda-forge `pybullet 3.25`，build `py311h3e17986_5` |
| Python distribution 元数据 | `pybullet 3.2.5` |
| PyBullet API | `202010061` |
| 模型/物理资产 | 已安装 PyBullet 的 `pybullet_data` Panda 与平面；桌面、方块、目标区由场景代码创建 |
| 摄像头依赖 | 本轮未安装/验证 MediaPipe、OpenCV，不影响仿真 |
| 真实硬件 | 无 RDK 或实体机械臂测试 |

Conda 包版本、Python 包版本和 API 版本是不同标识。本轮基于该环境运行完整测试后，将项目 PyBullet 依赖下限放宽至 `3.2.5`；不据此声明未测试版本的兼容性。

## 2. 历史记录与安装失败

| 时间/阶段 | 命令或场景 | 实际结果 | 解释 |
|---|---|---|---|
| 2026-11-17，原仓库历史记录 | `PYTHONPATH=src python -m pytest -q` | 原记录：14 passed, 1 skipped；Python 3.13.5，无 PyBullet/MediaPipe | 保留的历史记录，本轮未用该环境复现；该 Python 版本也不符合当前项目声明 |
| 2026-11-20，初始基线检查 | 在准备好的 Python 3.11.9 `.venv` 对原始代码运行 pytest | 14 passed, 1 skipped | PyBullet 缺失，跳过场景测试；不是物理抓放通过 |
| 2026-11-20，初始安装 | `python -m pip install -e ".[sim,dev]"` | 失败：PyBullet 3.2.7 走源码构建，缺 Microsoft Visual C++ 14 | 本机 pip 路线没有成功直接构建 |
| 2026-11-20，二进制替代尝试 | `python -m pip download --only-binary=:all: --no-deps pybullet==3.2.6 --dest <工作区>/work/wheels` | 未找到当前安装环境匹配的 wheel | 这是下载匹配检查；只说明本次环境/软件源结果，不能外推所有 Windows 配置 |
| 2026-11-20，依赖安装尚在进行时 | 提前调用 `.venv` 的 `python -m pytest` | `No module named pytest`，未执行测试 | 依赖装好后重新运行，取得上面的 14 passed / 1 skipped 和最终环境中的完整结果 |
| 2026-11-20，Conda 二进制替代 | 工作区独立环境安装 conda-forge PyBullet | 成功，环境版本见上表 | 后续基线、DIRECT、GUI 均使用这个环境 |
| 2026-11-20，Conda 环境项目安装 | `python -m pip install -e ".[sim,dev]" --no-build-isolation` | 成功，使用环境中已有 setuptools/wheel | [install-conda-project.log](evidence/install-conda-project.log) |

初始审计和原始实现缺口见 [PHASE0_AUDIT.md](PHASE0_AUDIT.md)。原始基线是 Git `e325806`，在独立 `work/mirrorbot-baseline` 工作树检查；工程实现提交为 `9e91803`。新增控制器和执行器不属于原始基线。本轮资产来源与许可核对见 [THIRD_PARTY.md](THIRD_PARTY.md)，Panda Apache 2.0 许可文本保存在 `licenses/PANDA_APACHE_2.0.txt`。

## 3. 原始基线复核

以下命令在原始工作树运行，使用最终 Conda 环境的 Python；日志已收集到本页同级 `evidence/` 目录。`$Python` 表示该环境的 `python.exe`，执行时已提供对应 Conda DLL 搜索路径和原始工作树 `src` 路径。

```powershell
& $Python -m pytest -q
& $Python -m mirrorbot doctor
& $Python -m mirrorbot plan
& $Python -m mirrorbot sim --steps 240
```

| 命令 | 实际结果 | 证据日志 |
|---|---|---|
| 原始 `pytest -q` | `15 passed in 0.39s`，无跳过 | [baseline-pytest.log](evidence/baseline-pytest.log) |
| 原始 `doctor` | PyBullet、pybullet_data、pytest 已安装；MediaPipe/cv2 为可选未安装 | [baseline-doctor.log](evidence/baseline-doctor.log) |
| 原始 `plan` | 产生 8 个几何动作，注明 `geometric plan only; not executed` | [baseline-plan.log](evidence/baseline-plan.log) |
| 原始 `sim --steps 240` | 成功加载并步进；输出 `no arm control yet` | [baseline-sim.log](evidence/baseline-sim.log) |

该复核证明原始场景可以运行，也确认原始代码没有机械臂控制；不能把开发版本的抓放成功记成原始功能。

## 4. Phase 1 开发版本测试（历史里程碑）

在开发目录、同一仿真环境运行：

```powershell
& $Python -m pytest -q
```

最终已取得并核对的实际输出：

```text
....................................................                     [100%]
52 passed in 7.75s
```

最终日志：[pytest-phase1-final.log](evidence/pytest-phase1-final.log)。没有跳过项，PyBullet DIRECT 测试实际执行。内容包括任务与 CLI 回归、FakeRobot 执行顺序/失败/异常测试，以及真实 DIRECT 抓放、越界/抓取距离/超时/停止/重置检查。中间一次 `47 passed in 18.27s` 的日志保留为 [pytest-phase1.log](evidence/pytest-phase1.log)，不把它当作最后一次运行。

其中真实 DIRECT 抓放重复五次，执行期间保护检查禁止通过重设物体位姿或重设关节状态伪造搬运；显式初始化与场景重置单独处理。FakeRobot 测试只证明执行协议逻辑，不能算物理仿真或硬件证据。

最终新增覆盖包括 3 项 DIRECT + 注入按键事件测试、1 项重置后旧控制器拒绝动作，以及 1 项真实 IK 不可达目标拒绝。位于目标工作空间边界内的 `(0.72, 0.32, 0.55) m` 被实际控制器拒绝，说明目标边界检查不等同于可达性保证。注入按键测试不是 GUI 观察证据。

安装后的回归还实际完成：无 `PYTHONPATH` 环境下 `doctor`、`plan`、`pip check` 均退出 0，后者输出 `No broken requirements found.`；`sim --gui --steps 1200` 正常退出，日志见 [sim-gui-regression.log](evidence/sim-gui-regression.log)。启动脚本 `Start-Demo.ps1 -Headless -Repeat 1` 实测 `1/1 PASS`，见 [launcher-headless.log](evidence/launcher-headless.log)。独立视觉抓放验收仍以下面的 run-demo 截图和数据为证。

## 5. 五次 DIRECT 命令演示

实际运行命令（`$Python` 为本轮环境解释器）：

```powershell
& $Python -m mirrorbot run-demo --repeat 5 --output docs/evidence/direct-five-trials.json
```

结果：**5/5 PASS**。每次均显式重置并读取当前物体位置；释放后继续步进，检查实际 AABB、中心高度、残留约束及静置速度。完整证据：[运行日志](evidence/direct-five-trials.log)、[含环境与采样轨迹的 JSON](evidence/direct-five-trials.json)。

| 次数 | 成功 | 中心到目标误差（m） | 最大抬升（m） | 附着期间最大 XY 位移（m） |
|---|---|---|---|---|
| 1 | PASS | 0.0000646337 | 0.2491866 | 0.2353874 |
| 2 | PASS | 0.0000646337 | 0.2491866 | 0.2353874 |
| 3 | PASS | 0.0000646337 | 0.2491866 | 0.2353874 |
| 4 | PASS | 0.0000646337 | 0.2491866 | 0.2353874 |
| 5 | PASS | 0.0000646337 | 0.2491866 | 0.2353874 |

五次使用完全相同默认场景，因而数值一致；这是**确定性重复性结果**，没有改变起点、物体、光照或机器人。约 `0.065 mm` 的中心误差只是这次模拟器输出，不能宣传为机器人实际精度或统计成功率。

JSON 中每次起点约为 `[0.569998225, 0.000011582, 0.069988607] m`，终点约为 `[0.520058929, 0.229976018, 0.069988606] m`，目标为 `[0.52, 0.23, 0.07] m`。静置观察间漂移约 `0.0000123447 m`，最终线速度约 `0.0000123441 m/s`、角速度约 `0.000119247 rad/s`，约束已释放。具体阈值和计算方法见 [SIMULATION_DESIGN.md](SIMULATION_DESIGN.md)。

## 6. GUI 运行与实际观察

完成了单次 GUI `1/1 PASS`，以及另一次两轮独立复位的 GUI `2/2 PASS`。原生窗口实际观察到方块附着抬起、搬运，并最终位于绿色目标区。运行方式：

```powershell
& $Python -m mirrorbot run-demo --gui --hold-seconds 45 --output docs/evidence/gui-trial.json
& $Python -m mirrorbot run-demo --gui --repeat 2 --hold-seconds 45 --output docs/evidence/gui-two-trials.json
```

证据：[单次日志](evidence/gui-trial.log)、[单次数据](evidence/gui-trial.json)、[两次日志](evidence/gui-two-trials.log)、[两次数据](evidence/gui-two-trials.json)。

原生窗口截图仅包含 PyBullet 窗口：[接近](evidence/gui-approach.png)、[抬升](evidence/gui-lift.png)、[放置](evidence/gui-placed.png)。

![实际 GUI 中红色方块离桌抬升](evidence/gui-lift.png)

静态截图只展示相应时刻，不能代替完整过程日志或未来教学视频。

## 7. GUI 主动停止负向验收

该场景有意中断任务，不能与正常抓放试验合并计算成功率。

| 尝试 | 操作及结果 | 证据与解释 |
|---|---|---|
| 首次自动 Q 尝试 | 未中断，任务继续完成，报告 1/1 | [日志](evidence/gui-stop-first-attempt.log)、[JSON](evidence/gui-stop-first-attempt.json)。当时仅检查 `KEY_WAS_TRIGGERED`，仿真视图也未聚焦；两个因素同时存在，无法唯一确定原因 |
| 修正后的实际 GUI 停止 | 控制器接受 Q/q/Escape 的所有非零按键状态；先用鼠标聚焦仿真视图，再按键。第 1 轮正常 PASS；第 2 轮 Step 4 主动停止，报告 `Stopped by GUI keyboard (Q/Escape)`，CLI 退出码 1、`Result: 1/2` | [日志](evidence/gui-stop-expected.log)、[JSON](evidence/gui-stop-expected.json)。停止后没有继续 place/release，也没有执行第 3 轮；这是负向验收预期结果 |

软件停止锁存并保持当前关节与已附着物体。恢复需重置并新建控制器，不把停止描述为物理安全认证急停。3 项注入事件的 DIRECT 测试与这次实际 GUI 按键观察是不同证据。

修正后停止验收的启动命令如下；运行中通过原生窗口点击聚焦，再按 Q，程序按预期退出 1：

```powershell
& $Python -m mirrorbot run-demo --gui --repeat 3 --hold-seconds 5 --output docs/evidence/gui-stop-expected.json
```

## 8. 新机器复现与已知边界

推荐的 Windows 安装/运行方式：

```powershell
conda env create --prefix .\.simenv --file environment.yml
conda run --prefix .\.simenv python -m pip install -e ".[sim,dev]" --no-build-isolation
.\Start-Demo.ps1
.\Start-Demo.ps1 -Headless -Repeat 5
conda run --prefix .\.simenv python -m pytest
```

这是基于已验证依赖给出的安装路径，不是声称已经在未知新电脑上验收。启动脚本支持 `-EnvironmentPrefix`，也可以读取本机 `runtime.local.json`；未配置时使用 `.simenv`。本机实际环境在工作区中，不把整个依赖环境当成源码提交。源码构建与 Conda 二进制安装的成败分别记录。

Phase 0–1 结束时的未验证项（历史；当前状态见本页顶部链接）：

- 摄像头、MediaPipe 模型、真人手势、遮挡或误触发。
- 通过摄像头教任务、完整 Teach/Save/Reset/Replay 交互或真人视频。
- 不同方块起点下的任务泛化、任意障碍物和全局碰撞无障碍规划。
- 摩擦接触抓取、RDK 推理、实体机器人、物理急停或真实安全测试。
- 60–90 秒完整报名演示视频、GIF及公开 GitHub 发布。

附着期间关闭机器人与方块碰撞，释放时恢复；物体坐标来自 PyBullet 内部真值；GUI 的 Q/Escape 仅为软件停止。所有这些限制均保留在报告和 README 中，不能把它们隐去后当作实体机器人结果。

当前发布源码Phase 5最终回归：**353 passed in 302.38s，0 skipped**，新环境六阶段全部通过，见 [EVALUATION.md](EVALUATION.md)。
