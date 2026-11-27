# MirrorBot — Show Once, Robot Repeats

**用一次语义示教，保存“把什么放到哪里”，再按当前场景执行。**

面向黑客松评审的项目说明。当前成果为可运行的 Windows PC 原型与 PyBullet 仿真证据；RDK X5 和实体机械臂接入属于拟议现场工作，尚未部署或验证。本文不代表已经报名、公开发布或获得硬件资源。

## 项目解决什么问题

机器人初学者和交互原型开发者需要容易表达、能够保存并检查的任务入口。MirrorBot 让使用者通过普通摄像头手势依次选择红方块、目的地 A 或 B 并确认。系统保存人可读的 `PICK(red_cube) → PLACE(zone_A 或 zone_B)`；再次执行时读取物体当前位置，重新生成八步抓放计划。回放前关闭输入，使用者可以移开双手。

项目适用于机器人教学、桌面分拣流程试验和人机交互原型。设计目标是减少原型操作与排查问题的门槛；尚未测量学习时间、生产效率或商业收益。

## 已完成的原型

| 环节 | 当前实现 |
|---|---|
| 交互 | PC 端 MediaPipe 手部 21 点、中文教学窗口、二维指针校准、捏合去抖、失联后张手重新武装；另有明确标识的鼠标/人工事件入口 |
| 任务 | 一个红方块、两个可配置目的地；Task JSON v1 保存/加载、冲突安全另存、新进程恢复 |
| 执行 | PyBullet Panda、当前场景重规划、单一物理所有者线程、执行期输入隔离、软件 Stop 与显式 Reset |
| 可靠性 | 工作区/关节/超时/局部接触检查、异常与清理记录、原始失败保留、逐次 JSON/CSV 与源码摘要 |

核心工程贡献是把“如何教、保存了什么、怎样执行、何时拒绝、怎样恢复”连接为可检查的闭环。相机坐标只用于二维选卡，不直接驱动关节；任务保存物体与区域标识，不保存旧轨迹。当前没有训练机器人策略，也不申报模仿学习成绩、跨任务泛化指标或全球首创。

## 评审可以核对的证据

最新完整回归、统一评测及发布修复结果见 [实际评测报告](EVALUATION.md)，逐次结果保留成功和失败。这里的 **36/36** 仅指 A/B 各六个预定义可达起点、每个重复三次的确定性仿真样本。完整矩阵共有 **60 条输入：36 次成功、6 次执行失败、18 次非法输入在执行前拒绝**，不能当作任意场景成功率。

独立目的地实验保留三次抓取后的不可达目标失败，并验证 Reset 后三次恢复成功。新进程恢复程序使用明确标识的人工事件，在五个进程中完成十次 DIRECT 执行，相机读取为零。截图的来源与类别见 [图像来源](screenshots/README.md)：现有教学界面离屏布局图、历史原生仿真窗口和本次真实 A/B 仿真渲染分别标注。

历史真人记录包括用户完成 B 任务教学与回放，该次回放执行区间相机读数 **2733 → 2733**；会话后来重开教学，结束累计 **12863**。初次任务因未点击保存，从实际会话日志原样恢复后由用户加载回放；成功自动保存是后来加入的功能。本次发布修复没有新增真人摄像头或 A 任务真人验收。历史原件与说明见 [证据综述](EVIDENCE_REVIEW.md) 和 [真人记录](PHASE2_3_EVIDENCE.md)。

## 技术边界

- 物体定位使用 PyBullet 真值；单摄像头手部关键点不等于三维机器人标定。
- 抓取采用接近/姿态检查后的固定约束，附着期间临时禁用机器人与方块碰撞；不是摩擦接触抓取。
- 规划使用几何路径与 IK、局部检查，没有任意障碍物的全局避障能力。
- 软件 Stop 不是安全认证硬件急停；多用户、不同照度、长期运行和真实机械精度尚未评估。
- 默认不保存相机图像或视频；MediaPipe SDK 可能发送性能或使用遥测，见 [第三方说明](THIRD_PARTY.md)。

## RDK 用途与现场交付计划

拟使用 RDK X5、兼容摄像头、电源和连接条件，验证设备端手部感知，并适配现有 `HandObservation` 接口。优先交付 **RDK 感知 → 语义示教/保存 → PC 仿真回放**。需要实际核对模型/运行时、输出坐标、时间戳、帧率、延迟、持续运行和设备端采集状态；PC MediaPipe 运行不能作为 RDK 部署证据。

若现场有获准使用且兼容的实体机械臂，再实现控制适配、物体/目标定位与坐标标定，先验证受限低速运动和停止，再尝试抓放。硬件急停、工作区隔离、明确控制协议及现场监督是前提。没有机械臂时保留 RDK 到 PC 仿真的路线；若 RDK 兼容性受阻，展示现有 PC 原型并交付探测、尝试和未解决问题记录。硬件成果以实际验收为准，详见 [条件性集成计划](RDK_INTEGRATION.md)。

## 开发披露与发布状态

项目采用 AI 编程助手参与实现、调试、测试和文档整理，人工操作与自动实验分别记录。本发布版自有源码采用 [MIT许可证](../LICENSE)，版权署名为 `Copyright (c) 2026 Wang Heng`；[许可决定与范围](LICENSING_OPTIONS.md)记录所有者的确认，第三方内容继续按其条款处理。所有者已授权创建公开GitHub仓库并推送，报名提交仍须另行授权。

## English reviewer summary

MirrorBot is a gesture-based semantic teaching prototype for desktop pick-and-place. A user selects a red cube, chooses destination A or B, and confirms. A readable Task JSON v1 stores intent rather than a recorded joint trajectory. Replay reads the current simulated pose, generates an eight-step plan, and closes input before execution.

The working Windows prototype includes a Chinese interface, PC hand landmarks, debouncing, tracking-loss recovery, safe task persistence, fresh-process recovery, and explicit Stop/Reset behavior. Its contribution is an inspectable engineering workflow connecting teaching, saved intent, current-scene execution, rejection, and recovery. It performs no policy training.

The [evaluation report](EVALUATION.md) records the latest regression and unified protocol. The reachable-start result of 36/36 covers six predefined starts per destination repeated three times. The full matrix preserves 60 inputs: 36 successes, six execution failures, and 18 invalid inputs rejected before execution. Separate experiments retain unreachable-destination failures and verify reset recovery. Automated tests, injected faults, manual events, DIRECT simulation, and historical human-camera observations are labeled separately; no new live-camera or hardware validation is claimed for this release.

Object localization currently uses simulator truth. Grasping uses a checked fixed attachment rather than frictional contact; planning has local checks rather than general obstacle avoidance. Software Stop is not a certified hardware emergency stop. User diversity, illumination robustness, long-duration reliability, and physical accuracy remain unmeasured.

The proposed on-site path is RDK X5 perception feeding the existing semantic interface and PC simulation. Physical control requires a compatible authorized arm, localization, calibration, and hardware safety checks. Neither RDK deployment nor physical pick-and-place has been validated. AI coding assistants contributed to implementation, debugging, testing, and documentation. The owner approved the MIT license for the project's own source, with Copyright (c) 2026 Wang Heng, and authorized public GitHub publication. Third-party terms remain applicable; hackathon submission requires separate authorization.
