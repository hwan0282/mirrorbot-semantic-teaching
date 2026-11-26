# Phase 5F — 最终发布源码评测

日期：2026-11-25。当前评测使用**同机按哈希锁离线新建的独立Windows环境**，通过PYTHONPATH指向当前仓库源码。没有复用旧测试总数作为新成绩；源码、测试、脚本、示例、启动脚本、环境定义和repro锁/验证记录已纳入摘要，运行前后保持一致。

## 最终实测

| 验证组 | 本轮结果 | 来源 |
|---|---|---|
| 完整回归 | **353 passed in 302.38s；0 failed / 0 skipped** | [stdout](evidence/phase5/final/regression.log) / [JUnit](evidence/phase5/final/pytest.xml) |
| 保留旧覆盖 | Phase 4C全部309个节点均仍执行并通过 | [当前节点](evidence/phase5/final/collected-nodes.json) / [发布门禁](evidence/phase5/release-validation.json) |
| 新增工程用例 | 保存保护19项、区域重叠20项、公开导出5项，全部通过 | [逐项属性](evidence/phase5/final/testcases.json) |
| 新进程持久化 | 5个进程、10次DIRECT执行成功；人工事件输入、相机读数0 | [进程记录](evidence/phase5/final/persistence/processes.json) |
| A区矩阵 | 30条：18成功、3执行失败、9非法输入；成功最大误差0.000049139m | [JSON](evidence/phase5/final/matrix-A.json) / [CSV](evidence/phase5/final/matrix-A.csv) |
| B区矩阵 | 30条：18成功、3执行失败、9非法输入；成功最大误差0.000139198m | [JSON](evidence/phase5/final/matrix-B.json) / [CSV](evidence/phase5/final/matrix-B.csv) |
| 不可达目的地/Reset | 3次抓取后第5步工作区拒绝，保留success=false；Reset后3/3成功，约束清除，3次native连接断开 | [JSON](evidence/phase5/final/destination-failure/results.json) / [CSV](evidence/phase5/final/destination-failure/results.csv) |
| Stop/Reset、去抖、失联、退出 | 指定测试节点与八类自动覆盖全部通过；包含合成21点与故障注入 | [coverage](evidence/phase5/final/coverage.csv) |

六阶段均退出0，总wall time **482.64s**，`automated_expectations_met=true`，errors为空。36/36仅指所列6个可达起点×A/B×3次；完整60条账本另有6次执行失败和18次非法输入，不能把预期失败改成执行成功。误差为模拟器位置差，不是真实机械精度。

本轮源码摘要：`679c5cf657bc9571b360c45e14b2f4c8799cc1312cd5ac9cc97a6938637d5fb6`。完整环境、阶段命令、PID、耗时、输入来源、源码逐文件摘要见 [protocol.json](evidence/phase5/final/protocol.json)。

## 环境与复现

Windows-10-10.0.26200-SP0；Python3.11.18；PyBullet distribution3.2.5（Conda3.25）；pytest9.2.0；NumPy2.4.6；MediaPipe0.10.35；OpenCV contrib4.14.0.94；Pillow13.0.0。详细锁、44个Conda与17个Pip制品哈希、8条成功命令及同机离线重建边界见 [DEPENDENCIES.md](DEPENDENCIES.md)。这不是新电脑冷缓存验收。

实际执行使用工作区 `work/phase5f-clean-env` 解释器。下面以等价相对路径重现本轮调用，逐字子命令保存在protocol；公开副本中的绝对位置是角色占位符，应使用README/依赖文档重新准备环境。

```powershell
$EnvDir=(Resolve-Path ..\..\work\phase5f-clean-env).Path
$env:PATH="$EnvDir;$EnvDir\Library\bin;$EnvDir\Scripts;$env:PATH"
$env:PYTHONPATH=(Join-Path (Get-Location) 'src')
& "$EnvDir\python.exe" scripts/run_evaluation.py --output-dir ..\..\work\phase5f-final-20261125 --repeat 3
```

重跑必须换新目录。普通使用者可在仓库根运行：

```powershell
conda run --prefix .\.visionenv python scripts/run_evaluation.py --output-dir .\runs\release-evaluation-new --repeat 3
```

脚本依次收集节点、完整pytest、新进程持久化、A矩阵、B矩阵、不可达目的地/重置恢复。清理继承的PYTEST过滤/插件变量并精确核对收集与执行节点；缺失、重复、失败或跳过均不能全绿。每个矩阵逐行核对原始输入、Task SHA、实际result及CSV，保存全部负向结果，未执行的测量为null。

八类用例的具体输入、过程与成功判据沿用 [4C完整协议](PHASE4C_EVALUATION.md)。本轮在新源码上重跑，而不是修改旧4C结果；Task JSON v1、单一物理线程、每tick停止和回放输入隔离继续保留。

## 观察到的变化与错误

- 5A修复不同Task覆盖：相同Task只读幂等；冲突递增另存且成功后才切活动路径。Task/log/calibration别名、日志误用合法Task、固定日志临时名覆盖已拒绝或修复。额外 [三进程六次真实DIRECT](evidence/phase5/engineering/process-proof/results.json) 保留旧B SHA并分别重载旧B/新A。
- 场景拒绝两轴内部重叠超过1e-9m的真实目的地footprint；边/角数值接触允许，默认A/B与合法配置仍通过。
- 初次依赖复建在默认工具沙箱无进度后取消，随后从同一已验证缓存原生离线重建成功；前后尝试及raw/published日志SHA均保留，未隐藏失败历史。
- 新窗口截图未可靠取得目标，未将其他应用画面纳入项目或交付或用离屏图冒充真实运行图；选用的Phase 1原生截图只做字节复制。原7个.png路径中有3个实际JPEG，本轮展示副本改用.jpg扩展名，像素/字节不变。
- 早期Task在Git中曾LF规范化，与测量时工作区CRLF不同。已设证据-text规则并使存储对应原工作字节，164份原文件SHA始终未变；没有重算历史Task SHA掩盖差异。

## 自动证据与真人验收

本阶段真人摄像头状态为 **not_run_this_phase，观测0**。合成关键点、人工事件、故障注入和DIRECT结果不能证明MediaPipe真实推理准确率。历史真人B只属于Phase 2–3；回放执行区间2733→2733，整个会话后来重开教学累计12863。来源、失败与历史表见 [EVIDENCE_REVIEW.md](EVIDENCE_REVIEW.md)。

后续真人A/B按 [USER_GUIDE.md](USER_GUIDE.md) 操作：看清指针/捏合，保持捏合移出再重入，稳定张手后重新选择；保存冲突时确认新文件名，关闭后分别重启旧/新任务，测试执行期输入关闭、Stop后须Reset、退出后相机能重新占用。每次保留日志与人的观察，未做即不记通过。

## 公开副本与限制

原始164份证据保持原字节；公开导出只角色化身份/路径字符串，保留数值、状态、失败及来源。Task和图像不改字节；源码、示例和锁若需改身份内容则导出拒绝。副本manifest另列原件/导出SHA，原件SHA不能当作脱敏副本SHA。原始依赖安装日志在私有工作目录，其公开派生SHA另有记录。

当前为一个红方块、A/B目的地、有限确定性场景，固定约束抓取与仿真真值；没有策略训练、跨任务泛化、真实抓取精度、全局避障、多照度多用户或长期运行指标。软件Stop不是硬件急停。相机驱动/新机器/RDK/实体机械臂仍需人和设备验证。发布审计与所有者需决定事项见 [RELEASE_CHECKLIST.md](../RELEASE_CHECKLIST.md)。

公开导出预演已逐文件核验：13份Task、9张图像字节不变，JSON数值/状态、CSV测量及XML失败节点保留，解包后5进程10次实际执行成功、另1次不可达目的地拒绝后Reset恢复成功。见 [公开导出审计](evidence/phase5/public-export-audit.json)。最终交付包另有独立SHA/CRC核验，不公开推送。
