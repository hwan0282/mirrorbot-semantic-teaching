# TASKS — 按顺序推进，不要一次性让 Agent 全部实现

## Phase 0 — 工程骨架与基线（本机已复核）
- [x] Python `src` 项目、`pyproject.toml`、CLI 和版本控制忽略规则
- [x] 结构化任务、场景 JSON、纯 Python planning 示例
- [x] 输入边界验证与纯 Python 单元测试
- [x] PyBullet 场景实际加载：原始基线 `sim --steps 240` 成功，仍无机械臂控制
- [x] 本机依赖环境与基线测试记录：Conda Python 3.11.18 + PyBullet；原始基线 15 passed、无跳过，doctor/plan 成功。直接 pip 构建因缺 MSVC 失败，改用 Conda 二进制环境；开发版 `sim --gui --steps 1200` 亦实际运行并正常退出

## Phase 1 — PyBullet 中真正的 Pick-and-Place（最优先）
- [x] 运行时读取 Panda URDF 关节与链接元数据，按名称识别 grasp-target TCP、机械臂和夹爪
- [x] 实现兼容 `robotics/ports.py` 的 PyBullet controller：IK、电机增量运动、关节限制及实际 TCP 残差检查
- [x] 通过 `execute_task()` 执行既有 8 步计划，读取当前仿真位姿，不回放历史关节轨迹
- [x] 接近/姿态检查后固定约束附着，抬升、搬运、释放并恢复 robot-cube 碰撞；明确不是摩擦接触抓取
- [x] 对越界、关节限制、桌面穿透、超时、失败抓取和软件停止进行检查与失败反馈；停止后重置并新建控制器
- [x] 开发版本最终 pytest：52 passed、0 skipped，7.75 s；含真实 DIRECT 抓放、执行期防 reset 传送、旧控制器失效及实际 IK 不可达目标拒绝检查
- [x] DIRECT 命令独立重置重复：5/5 成功，每次误差约 0.0000646337 m；同一默认场景的确定性重复，非起点泛化或真机精度
- [x] GUI 实际运行：两次独立复位 2/2 成功，另有单次 1/1 记录；原生窗口观察抬升/搬运及绿色目标区落点，保存 approach/lift/placed 三张截图
- [x] 真实 GUI 主动停止负向验收：聚焦视图后按键，在第 2 轮 Step 4 停止，不执行后续放置/释放/第 3 轮；CLI 退出码 1 为预期。首次未中断尝试和无法唯一确定原因一并保留
- [x] 增加 `run-demo`、JSON 结果、Windows 启动脚本与 Conda 环境文件；Conda 项目安装、无 PYTHONPATH 的 doctor/plan/pip check 与启动脚本 headless 1/1 均成功，更新 README、审计、设计和运行证据

## Phase 2 — Webcam 手势感知
- [x] MediaPipe Tasks Hand Landmarker VIDEO CPU 适配器、严格递增时间戳、官方固定版本模型及 SHA-256 校验
- [x] OpenCV 相机/视频资源管理、关键点与指针叠加、缺模型与采集错误处理；本机相机 0 DSHOW 640×480 实际运行，用户确认骨架/指针/捏合正常
- [x] `PinchInterpreter` 迟滞/连续帧；失联不生成 release，清除旧指针，重新入镜需稳定张手重新武装
- [x] 校准改为点击一次后挥动张开手 5 秒，5%–95% 分位范围、至少15样本及双轴跨度检查；真实37/91样本保存，后一次范围不足保留旧配置
- [x] 相机 XY 只映射到二维虚拟卡片，机器人 Z 仍由规划器决定；中文按钮/状态通过系统字体渲染
- [x] 无相机的鼠标/人工事件及录制视频入口分别标识；真实 DIRECT 人工事件教学/保存/重置/加载/回放通过，不计为相机证据
- [x] 真人保持捏合移出/再入镜后张手操作确认，1Hz状态采样记录跟踪丢失/恢复，计数未合成 release 或重复 pinch；不是严格2秒遮挡实验
- [ ] 后续稳健性扩展：不同照度、不同使用者及系统性误触发/准确率量化；本轮未测照度或给出这些指标

## Phase 3 — 示教、任务保存与自主重放
- [x] 指针/捏合选择 red_cube 与 zone_B，再确认，生成现有 `TaskAction` / Task JSON v1；真人教学日志记录完整选择和成功执行
- [x] 中文教学窗口显示候选、已选物体/区域、语义序列和执行/错误状态；界面由用户观察验收，未伪称 agent 看到本轮真人画面
- [x] JSON 保存/加载与自主 replay；首轮 Task 由真实教学日志原样恢复保存后完成真人 Load/Replay，当前新增成功自动保存与新进程恢复
- [x] Replay 重新读取保存任务，未完成的新教学不阻止旧任务回放；单一物理线程、每 tick Stop、执行中输入隔离；Stop 后先 Reset
- [x] Stop 代际/重置请求匹配修复：旧 READY/在途 Reset/旧响应不清除新 Stop，只有 request_id 和 stop_generation 双匹配可恢复；3项回归测试及输入启动稳定张手测试通过
- [x] 物体移动起点后重新定位并执行相同语义任务（后续 Phase 4A 实现与评测）
- [x] 真人回放成功：相机读数执行前/后均2733、增量0；任务结合当前仿真真值执行，不回放旧关节轨迹

Phase 2–3 最终完整测试：**169 passed in 18.62s，0 skipped**，见 [验收日志](docs/evidence/phase2_3/pytest-phase23-acceptance.log)。实际真人日志、失败修复及未验证项见 [PHASE2_3_EVIDENCE.md](docs/PHASE2_3_EVIDENCE.md)。Phase 0–1 的52项测试保留为历史里程碑，不作为当前完整测试总数。

## Phase 4A — 动态起点语义重规划（已完成）
- [x] 实施前重跑原基线：169 passed in 20.41s，无跳过
- [x] CLI / PowerShell 起点选项，Session 所有者线程执行显式 reset(cube_position)
- [x] 同一保存 Task v1 从当前 snapshot 重新规划；任务文件不改写，执行期不传送方块
- [x] reset 前验证桌面 footprint、初始高度和有限坐标，非法输入不破坏旧场景或清除 Stop
- [x] 至少五个不同可达起点；另含近目标短搬运、不可执行和非法起点，逐次保留失败
- [x] 新增 JSON/CSV 评测入口，记录请求/实际起点、误差、耗时、原因、计划与相机读取
- [x] 保持原固定约束抓取、Stop/Reset 代际、单一物理线程和回放关闭相机
- [x] 该阶段源码完整回归：216 passed in 165.80s，无跳过；最终30次评测、3次启动脚本回放及失败历史已归档

Phase 4A 结果：6个不同可达起点各3次，18/18成功；另3次超工作区执行失败和9次非法输入拒绝均保留，详见 [PHASE4A_EVIDENCE.md](docs/PHASE4A_EVIDENCE.md)。本轮未重新执行真人摄像头/GUI验收；人工事件和DIRECT不算真人手势证据。

## Phase 4B — 可配置语义教学（2026-11-23 用户授权，已完成）
- [x] 实施前重跑基线：216 passed in 171.02s，无跳过
- [x] red_cube → zone_A 与 red_cube → zone_B 两种组合，实际目标/误差/区域包含按所选区域判定
- [x] 场景驱动目标定义、可选JSON配置、保留现有手势/UI及Task v1，A/B新进程恢复与旧任务兼容
- [x] 未知物体/区域提交前拒绝、Stop/Reset/相机隔离回归及手动验收说明
- [x] 最终完整测试272 passed in241.52s，无跳过；5新进程10执行成功，A/B各6个起点成功，负向结果完整保留
- [ ] 第二个方块（可选扩展，未开展，非4B必需验收）

详见 [PHASE4B_EVIDENCE.md](docs/PHASE4B_EVIDENCE.md)。新A/B教学验收为明确标记的人工事件与实际DIRECT，不声称本轮真人摄像头/GUI已经通过。

## Phase 4C — 可靠性与系统评测（2026-11-24 用户授权，已完成）
- [x] 实施前完整基线：272 passed in 239.62s，无跳过
- [x] 统一覆盖位置、目的地、失败、Stop/Reset、任务重载、手势去抖、失联和清理
- [x] 实际验证已抓取后的不可达目的地拒绝、Reset恢复和native连接清理，保留原始失败结果
- [x] 运行统一协议及当前源码完整回归，核对全部预期案例、失败、缺失结果和实际证据；最终309 passed in 249.06s，0 skipped，六阶段/八类自动要求通过
- [x] docs/EVALUATION.md：环境、步骤、实际命令、观测结果和限制
- [x] 自动测试和真正执行过的摄像头验收分开记录

详见 [PHASE4C_EVALUATION.md](docs/PHASE4C_EVALUATION.md)。本阶段真人摄像头未运行；保留首次源码变更导致未通过的统一记录与fixture失败历史。

## Phase 5 — Hackathon submission readiness（用户授权5A–5F，已完成）
- [x] 5A：防止保存任务意外覆盖、拒绝目的地几何重叠，必要回归通过（区域相关78passed；最终保存/清理30passed；三进程六次DIRECT成功，旧文件SHA不变）
- [x] 5B：一分钟评审README、真实截图、Mermaid、流程/重规划/启动/结果/边界/路线图
- [x] 5C：核对Phase 0–4C证据，真实截图来源、实际数据汇总、自动/仿真/真人分开，保留原件
- [x] 5D：docs/APPLICATION.md，中英介绍、问题价值、创新、完成能力、证据、差异化、硬件用途及现场交付
- [x] 5E：核实官方RDK资料，更新硬软件/感知/控制/标定/安全/48小时计划与无机械臂降级
- [x] 5F：结构/依赖/许可/隐私审计，完整测试、更新评测、TASKS、RELEASE_CHECKLIST及干净交付包；新环境353passed/0skip、六阶段/八类通过，公开副本保留13Task/9图像与失败记录，归档预演smoke通过

本轮不要求或制作视频/GIF，不公开push或发布，不声明RDK/实体机械臂已部署。

## 每轮 Agent 交付格式
- 本轮完成（真实 commit / 文件列表）
- 已运行的命令和输出（未运行须写未运行）
- 如何手动验收
- 当前已知问题
- 下一轮最小目标

## 2026-11-26 定向发布修复（本地候选）

- [x] 两个PowerShell调用者相对路径及Set-Location回归。
- [x] 输入关闭异常状态恢复、Stop、直接Reset与重试执行；保留交叉复核新增红灯。
- [x] 损坏校准警告回退、原子写入和失败保全。
- [x] Conda构建依赖、公开导出沙箱路径专项修复。
- [x] 真实图像来源、评审提案、AI披露与未选择的许可证选项。
- [x] 冻结源码395passed、0skip；六阶段/12类统一检查通过，353旧节点保留，原件221份与旧ZIP不变。
- [x] 36个外链实时可达；发布manifest与归档的实际核验另附独立报告。

本次不发布、push、提交报名，不声称新增真人摄像头/RDK/实体机械臂验证；人工剩余事项见[发布清单](RELEASE_CHECKLIST.md)。
