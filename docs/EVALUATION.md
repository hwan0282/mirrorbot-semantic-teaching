# 发布修复最终评测

日期：2026-11-26。评测对象为本次定向修复后冻结的源码，使用此前按哈希锁重建的同机独立Windows环境，通过PYTHONPATH明确指向当前仓库。源码、测试、脚本、示例、PowerShell、Conda配置和repro文件均纳入摘要，最终运行前后保持一致。本次没有重新创建环境，也没有重新进行真人摄像头或硬件测试。

发布许可更新说明（2026-11-27）：以下395 passed及源码摘要对应2026-11-26原受测候选；当前GitHub发布准备仅更新许可证、许可元数据和相关文档，未重跑完整套件或新增机器人实验，原始评测JSON与SHA不改。

## 实际结果

| 验证组 | 本次结果 | 证据 |
|---|---|---|
| 完整回归 | **395 passed in 315.88s (0:05:15)；0 failed / 0 skipped** | [stdout](evidence/targeted-20261126/final/regression.log) / [JUnit](evidence/targeted-20261126/final/pytest.xml) |
| 保留旧覆盖 | 上一候选全部353个节点继续执行并通过；新增42个节点 | [收集清单](evidence/targeted-20261126/final/collected-nodes.json) / [发布门禁](evidence/targeted-20261126/release-validation.json) |
| 新进程持久化 | 5个进程、10次DIRECT执行成功；人工事件输入、相机读取0 | [进程记录](evidence/targeted-20261126/final/persistence/processes.json) |
| A区矩阵 | 30条：18成功、3执行失败、9非法输入；成功最大误差0.000049139m | [JSON](evidence/targeted-20261126/final/matrix-A.json) / [CSV](evidence/targeted-20261126/final/matrix-A.csv) |
| B区矩阵 | 30条：18成功、3执行失败、9非法输入；成功最大误差0.000139198m | [JSON](evidence/targeted-20261126/final/matrix-B.json) / [CSV](evidence/targeted-20261126/final/matrix-B.csv) |
| 不可达目的地/Reset | 3次抓取后第5步工作区拒绝；Reset后3/3成功；约束与native连接清理已验证 | [JSON](evidence/targeted-20261126/final/destination-failure/results.json) |
| 自动覆盖 | 原八类协议加四类发布修复，共12类全部通过 | [coverage](evidence/targeted-20261126/final/coverage.csv) |

六阶段全部退出0，阶段耗时合计 **457.07s**，`automated_expectations_met=true`，errors为空。源码摘要：`d22127f103a633f49699b367c0b02fb31988a688430290bbc7eda08b521e0ce5`；测试源码提交：`4500842b7950ac42e6bf5e11a0a82b88801904ff`。完整命令、环境、进程和逐文件摘要见 [protocol.json](evidence/targeted-20261126/final/protocol.json)。

36/36仅指所列六个可达起点×两个目的地×三次重复；完整60条输入还保留6次执行失败和18次非法输入，不能当作任意场景成功率。误差是模拟器位置差，不是真实机械精度。自动测试包含合成输入与故障注入，不能当作真人摄像头识别成绩。

## 已核实并修复的缺陷

- PowerShell `Set-Location`与.NET进程目录不同步时，两个启动器确实错误解析相对路径。现按调用者PowerShell位置解析显式参数，按配置目录解析本地配置中的相对环境路径。Windows PowerShell 5.1与pwsh均执行实际子进程测试，包含真正DIRECT demo和人工事件教学；Preview只验证参数转发。
- `close_input()`异常发生在提交之前却留下EXECUTING。现退出到ERROR、锁存Stop、不提交执行并保留原异常；验证直接Reset、Stop后Reset及再次关闭失败后重试恢复。Reset确认严格匹配请求与Stop代际，恢复前重试释放残留输入。
- 损坏JSON、错误结构和非法UTF-8校准均曾阻止启动。现默认范围启动、警告并保留原文件；合法Task误作校准仍拒绝。校准写入同目录独占临时文件再原子替换，部分写入/替换失败保留旧文件及内存。
- 两个Conda配置补充`setuptools>=68`与`wheel`；评测环境实际为setuptools 84.2.1、wheel 0.48.0，`pip check`通过。精确旧环境锁未更换，见[依赖](DEPENDENCIES.md)。
- 旧公开候选已核实16处沙箱/pytest账户路径残留。仅公开派生副本补充临时根规则；旧候选及私有原件保持不变，数值/状态/Task SHA不变。真实重导出记录见[专项核验](evidence/targeted-20261126/proofs/targeted-20261126-public-reexport-verification.json)。

修复前失败与写中断证据保留在[专项记录目录](evidence/targeted-20261126/proofs/)。首次统一运行虽然389项pytest通过，但新增反斜杠参数ID的收集/执行名称不一致，且运行期间进行了必要补修，统一门禁未通过；[该次协议](evidence/targeted-20261126/intermediate/protocol.json)完整保留，不能作为最终通过记录。新增用例现使用稳定ID；最终结果仅采用上述冻结源码运行。

## 复现

环境：Python3.11.18、PyBullet distribution3.2.5（Conda3.25）、pytest9.2.0、NumPy2.4.6、MediaPipe0.10.35、OpenCV contrib4.14.0.94、Pillow13.0.0；详细锁与复建边界见[DEPENDENCIES.md](DEPENDENCIES.md)。新机器冷缓存安装、字体、摄像头驱动尚未验证。

```powershell
conda run --prefix .\.visionenv python scripts/run_evaluation.py --output-dir .\runs\evaluation-new --repeat 3
```

每次换新输出目录。程序依次收集节点、完整pytest、新进程持久化、A矩阵、B矩阵和不可达目的地/重置恢复；精确核对全部收集与执行节点、原始输入、实际结果、CSV和Task摘要。缺失、重复、失败或跳过均不能全绿。详细物理判据与原八类程序沿用[完整协议](PHASE4C_EVALUATION.md)。

## 图像、链接与证据保全

README复用已有实际界面代码的离屏布局图，并新增两次真实DIRECT执行后的原始TinyRenderer场景帧；不是原生GUI或真人摄像头截图。[来源与验证状态](screenshots/README.md)逐项标明，历史原生仿真窗口图继续保留。没有生成式图像、视频或GIF。

本次全部36个外部Markdown链接实时HTTPS HEAD可达，浏览工具首轮的不确定结果及后续HTTP记录均保留：[逐URL HTTP核验](evidence/targeted-20261126/proofs/targeted-20261126-external-head-all.json)。本地Markdown链接、导出文件SHA、归档CRC/解包字节与解包运行结果由候选包旁附独立核验报告列出。

221份既有证据和上一候选ZIP保持原SHA。脱敏只生成公开副本，保留数值、失败、状态与来源；Task和图像保持字节，manifest分别列原件与导出SHA。有限凭据/身份规则扫描不能证明不存在任何未知形式的秘密。此前完整报告按原字节保留为[上一候选评测](PREVIOUS_RELEASE_EVALUATION.md)。

## 尚需人工或设备验证

本次真人摄像头观测0，RDK与实体机械臂测试0。历史真人B记录属于此前会话，执行区间2733→2733，之后会话重开教学并累计12863；见[证据综述](EVIDENCE_REVIEW.md)。如需新真人A/B展示，按[用户指南](USER_GUIDE.md)验证选卡、遮挡重入、保存/重启、执行期输入关闭、Stop/Reset及退出后资源释放，保留每次尝试。

固定约束抓取、仿真真值定位、有限确定性样本、无全局避障等边界继续成立；软件Stop不是硬件急停。真实RDK/机械臂接入、不同用户/照度、长期运行与机械精度尚未验证。AI编程助手参与开发、调试、测试与文档，实际执行和人工观察分别标注。本报告记录2026-11-26的评测，当时未选择许可证、未公开推送或报名；该历史状态及原始证据保持不变。2026-11-27所有者已确认MIT与 `Copyright (c) 2026 Wang Heng` 并授权公开GitHub发布，现行许可见[LICENSE](../LICENSE)和[许可决定](LICENSING_OPTIONS.md)，发布复查见[发布清单](../RELEASE_CHECKLIST.md)。许可文档与元数据更新不代表新增实验或重新执行395项回归。
