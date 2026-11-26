# Phase 4C — 可靠性与系统评测

2026-11-24，本阶段只完成可靠性修复与可复现评测。保留一个红方块、A/B目的地、Task JSON v1、单一物理所有者和既有中文界面；Phase 5及硬件适配未开展。

本页的自动结果来自真实 PyBullet DIRECT、明确标记的合成关键点、人工事件和故障注入。**本阶段真人摄像头/GUI验收未运行**，记录为 `not_run_this_phase`，不能用自动结果代替。历史真人B任务见 [Phase 2–3](PHASE2_3_EVIDENCE.md)。

## 环境与版本

| 项目 | 本次实际环境 |
|---|---|
| OS | Windows-10-10.0.26200-SP0 |
| Python | 3.11.18，独立 Conda `work/mirrorbot-vision` |
| mirrorbot-rdk / PyBullet distribution | 0.1.0 / 3.2.5 |
| pytest / NumPy | 9.2.0 / 2.4.6 |
| MediaPipe / OpenCV contrib / Pillow | 0.10.35 / 4.14.0.94 / 13.0.0 |
| 仿真与物体定位 | PyBullet DIRECT、当前内部位姿；不使用摄像头估计方块 |
| 抓取模型 | 接近/姿态检查后的固定约束附着；不是摩擦接触抓取 |
| 相机与真实硬件 | 本阶段均未打开/测试 |

版本由统一脚本读取 distribution 元数据，完整记录见 [protocol.json](evidence/phase4c/final/protocol.json)。有依赖不代表本阶段运行过真实相机推理。Conda 包标识与 Python distribution 标识可能不同。

## 用例与判定程序

| 要求 | 可复现过程 | 判定与证据种类 |
|---|---|---|
| 不同起点 | 本轮教学生成同一A/B保存任务；每区运行 `dynamic_starts.json` 的10种输入，各3次；每次显式Reset并重新读Task，再按最新snapshot规划 | 6个可达起点需实际抓放成功；桌内超工作区起点需执行失败；3种非法坐标需在建仿真前拒绝。DIRECT逐次账本保留全部尝试 |
| 可达/不可达目的地 | 默认A/B可达；单独将A中心设为 `(0.90,0,0.07)m`，从默认可达方块起点执行，随后同一世界Reset执行B；重复3轮 | 不可达目的地应在抓取/抬升后第5步放置接近被TCP工作区检查拒绝；约束仍在。Reset移除约束，新revision下B成功。不声称穷尽IK可达域 |
| 执行成功/失败 | 核对每行原始 `result.success`、动作序列、抬升/附着/释放、目标位置及失败原因 | 预期拒绝可以满足测试协议，但**仍是一次失败的机器人执行**；无物理测量时距离等指标为null |
| Stop/Reset | 完整回归中执行期Stop、忙时拒绝、显式Reset恢复；注入初始READY、在途Reset及旧响应竞争 | 旧响应不得清除新Stop；只有匹配request_id与stop_generation的新Reset可恢复。DIRECT与显式竞争注入，不是硬件急停认证 |
| 保存任务重载/回放 | `verify_two_destinations.py` 启动teach-A、restart-A、teach-B、restart-B、legacy-B五个独立Python进程 | 人工事件经过教学状态机生成Task v1；新进程必须有task_restored记录并实际DIRECT执行；任务SHA不变、执行期相机增量0 |
| 捏合去抖 | 合成21点序列经过真实Runtime.read_input→解释器→教学状态机：阈值抖动、稳定捏合、保持/移动、重复时间戳 | 抖动不选卡；保持不重复选；相同时间戳不能推进；A/B最终分别实际教学并保存/回放。来源为synthetic_landmarks，不是模型准确率 |
| 短暂失联 | 上述序列插入2个无手包，保持捏合重入，短暂不稳定张手，再稳定张手重武装；另测确认阶段失联 | 清除指针/hover，不合成release，不以重入捏合选下一卡或执行，稳定张手后新捏合才能继续 |
| 退出/资源 | 正常及执行中退出真实Session，核对worker join与DIRECT native断连；分别注入采集、tracker、物理关闭、日志及窗口失败 | 独立资源仍尝试释放，原始错误与次级清理错误均保留；失败handle可再次关闭，不错误锁存成功。相机/SDK释放异常通过假的native对象注入 |

6个可达起点为 `(0.57,0)`, `(0.45,-0.14)`, `(0.65,-0.18)`, `(0.48,0.12)`, `(0.60,0.10)`, `(0.52,0.18)`，请求Z均为0.08m；实际起点在重置沉降后读取，Z不等于请求值。负向起点为 `(0.90,0,0.08)`；非法输入为离桌、低于桌面、非数值字符串。具体输入及预期见 [dynamic_starts.json](../examples/dynamic_starts.json)。

## 实际命令与复现

在仓库根目录、已安装项目及仿真/开发依赖的Python 3.11环境执行。Windows快速开始见 [README](../README.md)。本机本次命令如下，输出路径必须不存在：

```powershell
$visionPrefix='WORKSPACE_ROOT\work\mirrorbot-vision'
$env:PATH="$visionPrefix;$visionPrefix\Library\bin;$visionPrefix\Scripts;$env:PATH"
& "$visionPrefix\python.exe" scripts/run_evaluation.py --output-dir ..\..\work\phase4c-final2-20261124 --repeat 3
```

其他机器可用已准备环境的解释器运行同一入口：

```powershell
conda run --prefix .\.visionenv python scripts/run_evaluation.py --output-dir .\runs\phase4c-new --repeat 3
```

脚本按顺序执行收集、完整回归、新进程持久化、A矩阵、B矩阵、不可达目的地/重置恢复六阶段。每个子命令的解释器、参数、cwd、PID、退出码及wall time都在protocol的stages中，stdout/stderr在对应log中。JSON/CSV保留所有失败；不覆盖旧目录；每阶段原子写检查点，超时终止并等待子进程退出。

回归命令明确为 `python -m pytest -q -o addopts= -o junit_family=xunit1 --junitxml <本轮目录>/pytest.xml tests`。脚本清除继承的 `PYTEST_*` 过滤/插件变量，禁用外部插件自动加载，先用同一环境 `--collect-only` 收集，再精确核对实际JUnit节点；缺失、重复、失败或跳过均不能报全通过。每个要求还需满足指定用例，不能只看测试数量。矩阵逐行与原始输入、实际物理结果及CSV核对。

源码、测试、脚本、示例JSON、环境文件和启动脚本的UTF-8/LF摘要在运行前后核对；文档不纳入源码摘要，以允许保存本轮测量结果。归档解包后再次核对同一源码摘要，并逐文件核对4C原始证据字节；`.gitattributes`为本阶段证据关闭Git换行转换，保留保存任务的原始SHA。报告的绝对路径保留原运行环境，迁移机器后请按上述相对入口重新运行。

## 实际结果

最终统一运行：北京时间2026-11-24 16:08:05–16:15:06，总wall time 420.58s。六阶段全部通过，源码前后摘要一致；收集与实际执行均为309项，**309 passed in 249.06s，0 skipped**。八类要求均满足指定自动判定；真人摄像头状态仍为 `not_run_this_phase`。

| 组别 | 实际结果 |
|---|---|
| 完整回归 | 309 passed / 0 failed / 0 skipped；[原始日志](evidence/phase4c/final/regression.log) / [JUnit](evidence/phase4c/final/pytest.xml) |
| 保存重载 | 5个独立应用进程，10次DIRECT执行全部成功，相机读取0；A/B Task v1与旧B任务兼容 |
| A区起点矩阵 | 30次：18次实际成功、3次执行失败、9次非法输入拒绝；6个可达起点各3次，成功误差最大 0.000049139m |
| B区起点矩阵 | 30次：18次实际成功、3次执行失败、9次非法输入拒绝；6个可达起点各3次，成功误差最大 0.000139198m |
| 不可达目的地→Reset恢复 | 3次抓取/抬升后第5步工作区拒绝，原始success=false且约束数1；Reset后B任务3/3成功、约束数0；3次native连接关闭后均断开 |
| Stop/Reset、去抖、失联、退出 | 完整回归中指定节点全部通过；合成序列及故障注入的证据类型见coverage与JUnit属性 |

本轮源码摘要（UTF-8/LF）：`8be2a7c7175883849bce738b8d3eefb6c41df1963ab1ea6e2a1f5aa993bc1ec5`。所有阶段退出码0；`automated_expectations_met=true`、`source_unchanged=true`、errors为空。DIRECT误差是仿真位置差，不是真机精度。

每个区域的核心合成序列均为56包、54包带合成手部、3次pinch_start、1次pinch_end、1次失联事件；教学和回放实际成功，执行期读取增量0、worker已join。这些是预定序列的状态计数，不是相机帧率、识别准确率或误触发率；观测值保存在JUnit `record_property` 及 [testcases.json](evidence/phase4c/final/testcases.json)。

自动覆盖汇总见 [coverage.csv](evidence/phase4c/final/coverage.csv)，完整节点清单见 [collected-nodes.json](evidence/phase4c/final/collected-nodes.json)。逐次原始数据见 [A矩阵JSON](evidence/phase4c/final/matrix-A.json) / [CSV](evidence/phase4c/final/matrix-A.csv)、[B矩阵JSON](evidence/phase4c/final/matrix-B.json) / [CSV](evidence/phase4c/final/matrix-B.csv)、[目的地/恢复JSON](evidence/phase4c/final/destination-failure/results.json) / [CSV](evidence/phase4c/final/destination-failure/results.csv)、[新进程记录](evidence/phase4c/final/persistence/processes.json)。不要把不同测试组相加当成独立样本的总体准确率。

## 观察到的问题及修复

- 实施前完整基线：272 passed in239.62s，0跳过，见 [baseline.log](evidence/phase4c/baseline.log)。它复核4B，不能冒充4C最终结果。
- 原输入释放一旦抛错会跳过其他资源和物理线程；现先发Stop、分别尝试采集/tracker/物理close/join/事件/日志及窗口清理，保留主错误和全部次级错误。失败handle保留以便重试；成功日志写盘失败也不会锁存为成功关闭。CLI显示清理异常notes，结构化日志保存清理阶段。
- 相关测试开发期间出现1次fixture缺少 `FakeRuntime.preview_only` 的错误（66 passed/1 failed），修复测试fixture后单项通过，相关组51 passed。保留 [失败XML](evidence/phase4c/development/cleanup-regression.xml)、[单项重测](evidence/phase4c/development/read-cleanup-retest.xml)及[相关组通过XML](evidence/phase4c/development/cleanup-final.xml)，不删掉失败历史。
- 最后复查发现capture关闭失败、tracker关闭成功时会把半关闭输入误判为active；已改为必须两个组件均存在，并增加“关闭失败→安全读空→open重试残留释放→恢复读取”回归。含旧适配器的相关组 [31 passed in0.91s](evidence/phase4c/development/partial-input-recovery.xml)，全程是假的输入资源。
- 首轮统一协议启动后加入上述修复，因此首轮完整回归308 passed in278.42s只对应当时收集的节点；源码前后摘要变化，它不作为最终通过记录。完整日志/结果保留在 [superseded目录的protocol](evidence/phase4c/superseded/protocol.json)，最终以本页final目录的新一轮统一运行及源码摘要为准。
- 协议审查发现继承pytest过滤可能漏跑，以及仅信任结果内的场景清单/标签可能造成假通过；已加入受控环境、收集/执行精确匹配、场景输入/物理结果逐行核对及拒绝回归。人为构造的账本只验证评测器，不算机器人执行证据。
- TCP工作区的起点/目的地负向执行及非法坐标拒绝属于预先指定用例；原始 `success=false` 与原因仍完整保留，不计入成功分子。

功能修改提交为 `e482b3b`（资源清理、错误链、合成输入/清理测试）、`36b2a46`（统一协议、目的地失败恢复及评测器测试）及 `4429f36`（半关闭输入重开恢复）。涉及 `app.py`、`cli.py`、`interaction/runtime.py`、两个perception适配器、两个新scripts和四个新tests文件。文档与原始测量独立归档，不修改历史阶段日志。

## 真人摄像头手动程序（本阶段未执行）

本阶段状态始终为 `not_run_this_phase`，观测次数0。以下是下次真人验收步骤，没有打勾即不算通过；可分次运行，保存各自日志，失败尝试同样保留。

1. 用 `Start-Teaching.ps1 -SceneConfig .\examples\two_zone_scene.json -Task .\runs\webcam-A.json -Log .\runs\webcam-A-session.json` 打开真实相机教学；确认能看到骨架、指针和捏合状态。分别用A/B两份任务、独立日志执行。
2. 点击“开始教学”。张开手后把指针移到红方块，捏合一次并保持；移动到目的地卡片，确认保持捏合不会再次选中。
3. 仍保持捏合，把手移出摄像头约2秒，再移回来；确认没有选中新卡、没有自动执行。张开手稳定片刻后重新捏合，才选择目的地。
4. 张手后再次捏合确认，或点“确认执行”；手移开，确认机械臂实际搬运至所选区域，执行期间相机读取增量0。
5. 关闭窗口后重新启动，确认恢复保存任务；点“重置场景”再“自主回放”，不再示教也能成功。
6. 另一次回放搬运中点“停止”；确认停止后不会继续放置，直接再执行被拒绝；点“重置场景”等待就绪后重放成功。
7. 在教学中和执行中分别关闭窗口，确认窗口消失、进程退出；重新打开预览确认相机可重新占用。保存日志及真人观察；如要报告照度/不同使用者，必须另行记录实验条件。

## 已知限制与下一步

- 只覆盖所列环境、坐标、输入序列和故障；有限确定性仿真重复不能证明任意位置可达、总体成功率或现实可靠性。
- 合成输入从关键点接口进入，不运行真实MediaPipe推理；释放异常通过假的native SDK对象注入。真实相机卡死、驱动故障和GUI窗口释放仍需真人验证。
- 无真实机器人、RDK X5、摩擦接触抓取或全局障碍规划；软件Stop不是硬件急停。物体真值来自PyBullet。
- wall time是DIRECT本机执行耗时，含初始化/沉降/轮询等，不是摄像头延迟、实时机器人速度或硬件安全指标。
- 多照度、多使用者、长期运行、系统性误触发率和精度统计未做；未在全新联网环境重装全部依赖。
- 下一阶段最小目标由用户另行授权：Phase 5展示/报名材料。真人A/B手动验收可另行补充，不能追认本轮已经完成。
