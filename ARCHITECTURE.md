# MirrorBot 架构

## 数据流

```text
主线程：OpenCV 中文控制窗口 / 事件循环
    │
    ├─ 摄像头或录制视频 → CaptureSource（显式打开/关闭，严格递增 ms）
    │                       ↓
    │                 MediaPipe Tasks VIDEO（CPU）
    │                       ↓
    │               HandObservation（21 个归一化点）
    │                       ↓
    │          PinchInterpreter + Calibration（2D UI XY）
    │                       ↓
    │          TeachingController：场景定义中的物体 / A或B目的地卡片
    │                       ↓
    │             Task schema v1 / JSON 保存与加载
    │                       ↓
    └─ 明确标记的鼠标/人工事件 ─┘
                            │ SessionCommand Queue
                            ↓
              唯一 PyBullet 所有者线程
      SceneState 当前真值 → ground_task() → 8 个 MotionStep
                            ↓
              execute_task() / RobotController
                            ↓
              Panda IK / 电机 / 简化固定约束
                            ↓
             TrialResult / SessionEvent Queue → 主线程
```

真实摄像头、录制视频、鼠标/人工事件保留独立输入标识。人工事件和空白帧测试不能算真实摄像头证据。

## 分层和依赖

| 模块 | 职责和边界 |
|---|---|
| `domain/models.py` | 纯 Python 的 `Task`、`TaskAction`、`SceneState`、`Vec3`、校验与任务 JSON v1 |
| `domain/scene_definition.py` | 纯Python的单方块/1–2目的地定义；ID、label、中心、尺寸、颜色和Task支持范围，供仿真与教学共同使用 |
| `domain/planning.py` | 根据当前物体及目标中心生成八步几何计划；不求全局碰撞无障碍路径 |
| `perception/capture.py` | 独立拥有 OpenCV capture；Windows 相机按 DSHOW/MSMF/ANY 尝试；视频 EOF、读帧失败和资源释放分别处理 |
| `perception/mediapipe_tracker.py` | 官方 Tasks Hand Landmarker 的同步 VIDEO CPU 适配器；BGR→RGB、严格时间戳、21 点结构；不自己打开相机 |
| `interaction/gestures.py` | 相机无关的捏合迟滞、连续帧确认、失联后稳定张手重新武装 |
| `interaction/teaching.py` | 纯 Python 校准矩形、目标卡、类型化指针/捏合事件及教学状态机 |
| `interaction/runtime.py` | 主线程编排输入、校准、状态、保存/加载、队列与日志；可注入输入适配器以测试隔离 |
| `interaction/ui_text.py` | 中文界面消息与排版映射，内部命令及任务 JSON 保持稳定 |
| `robotics/ports.py` / `execution.py` | 机器人协议与逐步执行；失败停止、保留原异常；不解释相机帧 |
| `sim/scene.py` / `controller.py` / `demo.py` | 世界与 revision、Panda 运动和附着、独立物理结果判定 |
| `sim/session.py` | 一个线程独占 PyBullet 世界，通过结构化队列收命令/发结果；Stop 使用独立事件 |
| `app.py` | 中文 OpenCV/Pillow 控制窗口、按钮与快捷键、人工事件入口；主线程持续处理界面 |
| `cli.py` / PowerShell 脚本 | 保留旧命令，并组合 `teach` / `hand-preview` 及输入参数 |

领域层不导入 PyBullet、MediaPipe 或 OpenCV。仿真不需要相机，机器人控制器不接收原始图像。可选视觉模块延迟加载；桌面路径在启动物理线程前于主线程预加载 cv2/NumPy，避免本机曾出现的并发部分初始化失败。

## 教学状态与文件生命周期

```text
IDLE → SELECT_OBJECT → SELECT_DESTINATION → CONFIRM → EXECUTING
                                                       │
                                      成功 → RECORDED │ 失败 → ERROR
```

只有当前有效指针下的对应虚拟卡能完成前两次选择。确认按钮或第三次有效捏合提交任务；长时间保持捏合不会持续生成选择事件。每次启动输入首先要求稳定张手，丢手不生成 `pinch_end`，并清除旧指针；重新入镜同样需稳定松手才能再次捏合。执行期间忽略手势输入，改变任务、加载及重置须等待机器人空闲。

保存的任务只包含 `PICK(red_cube)`、`PLACE(已配置区域ID)`，不保存历史关节角。默认提供zone_A和zone_B，一次教学仍是一对pick/place。教学成功后自动调用现有 `Task.save()`；保存失败单独显示错误，不能把机器人成功当成文件保存成功。新进程可恢复A/B或旧B任务；Replay重新从保存文件 `Task.load()`，即使新的教学尚未选完目标，也能回放旧任务。 Phase 5A起，Task.save使用独占创建；同一Task按值幂等保存不改旧字节，不同/坏文件冲突时由Runtime安全递增另存，并在成功后切换活动路径。任务、日志、校准路径别名在启动前拒绝，日志不得误用已有合法Task；日志临时文件也独占创建。

回放提交前关闭 capture 和 MediaPipe tracker，记下读取计数；完成时检查读取计数增量为零。主线程仍处理按钮、状态及仿真事件，不再读取摄像头。实际对象位置来自物理线程的当前 `SceneState`，再调用原有 `ground_task()`。

## 校准和坐标

- 相机关键点 X/Y 是图像归一化坐标；模型 Z 是相对深度，不是米。
- 校准只把图像矩形映射为归一化的虚拟 UI 指针，并进行限界；不直接生成关节角或机器人 Z。
- 当前校准点击一次后采样 5 秒，使用食指位置 X/Y 的约 5%–95% 分位范围；至少 15 个有效样本，两个轴跨度均须达到 0.12。
- 样本不足、范围过小或写盘失败，不替换原校准；成功范围保存到校准 JSON。
- 手部朝向分类分数不当作每帧跟踪置信度。界面显示跟踪有无及配置阈值；没有编造准确率或逐帧概率。
- TCP/方块的世界坐标单位为米，机器人抓取高度和朝向由规划与控制器定义，见 [仿真实现说明](docs/SIMULATION_DESIGN.md)。

## 线程与停止

所有 PyBullet 场景、运动和重置操作由单一所有者线程执行。主线程不跨线程直接控制电机；只提交 `SessionCommand`，并轮询类型化 `SessionEvent`。物理循环每个 tick 检查 Stop 事件，而不是等待运动结束才读队列。

停止锁存并保持当前关节、手指及已附着物体，不强制丢物。恢复必须先重置场景、创建新控制器；revision 检查拒绝重置后的旧控制器。窗口退出请求停止、释放输入并等待物理线程结束。控制窗口的 X/空格与仿真窗口 Q/Escape 都是软件停止，不是实体机器人安全认证急停。

Runtime 为显式重置记录 `request_id` 和当时的 `stop_generation`。只有重置响应与这两者都匹配，才能清除软件停止锁。初始 READY、停止前已在途的 Reset、旧响应延迟入队，都不能解除较新的 Stop。该竞争条件有3项独立回归测试；输入启动需张手也有新增测试。历史完整结果为Phase 2–3的 [169项](docs/evidence/phase2_3/pytest-phase23-acceptance.log)、4A的 [216项](docs/evidence/phase4a/pytest-acceptance.log)、4B的 [272项](docs/evidence/phase4b/pytest-acceptance.log)；当前完整结果见 [Phase 5最终评测](docs/EVALUATION.md)。

## 仿真和证据边界

抓取采用接近/姿态检查后的固定约束，附着期间关闭 robot-cube 碰撞，释放恢复；不是摩擦抓取。成功由实际位姿、AABB、抬升、附着搬运、释放与稳定性判定。机器人位置路径仍是预设桌面几何路径与 IK，不是任意障碍物下的全局规划。

项目默认不保存相机图像或录像；任务、校准、事件和状态日志会写盘。MediaPipe 的输入处理与 SDK 遥测不同：官方称输入在设备上处理，但 SDK 可能向 Google 发送性能/使用指标，未提供公开关闭 API。详见 [本轮证据与来源](docs/PHASE2_3_EVIDENCE.md)。

RDK 感知后端与实体机械臂适配器仍是未来接口，不共享 Panda 的仿真 IK 假设。未执行真实摩擦抓取或硬件测试；按更新任务不制作宣传视频/GIF。

## Phase 4A：动态起点回放

`teach` / `run-demo --cube-position X Y Z` 及 PowerShell `-CubePosition` 只配置显式重置时的方块中心，单位为仿真世界米。Runtime 将 `Vec3` 随 RESET 命令传给唯一物理线程；省略后续 reset 参数时保持当前配置。教学的隐式 reset 保留配置，但不产生可解除 Stop 的显式请求确认。

`validate_cube_position()` 在重建世界前验证有限数值、整个方块的桌面投影和初始高度。非法输入不改变 bodies/revision，也不清 Stop。桌内合法坐标仍可能超出控制器工作区或 IK 可达范围；最终执行结果决定成功与失败。

每次 `run_trial()` 采一次最新 snapshot，用同一份坐标生成几何计划并作为测量起点。`TrialResult.motion_steps` 记录实际尝试的动作序列，`scene_revision` 标识所属世界。Task v1 中仍只有物体/区域标识，不加入起点或关节轨迹；执行期不用 reset API 移动物体。

新 `sim/evaluation.py` 通过现有 Runtime 的 reset → `confirm(replay=True)` 路径逐次重新读取同一个保存文件，使用 DIRECT，不创建相机或桌面窗口。它输出逐次 JSON/CSV、任务摘要、实际计划、失败原因及高分辨率 wall time。每次完成后写入检查点，已存在的输出默认拒绝覆盖；物理失败不会因“预期拒绝”而改成成功。无测量的指标用 null 表示。实现及当前实际评测见 [Phase 4A 证据](docs/PHASE4A_EVIDENCE.md)。

## Phase 4B：共享场景定义

`SceneDefinition` 在启动时创建，Runtime、TeachingController、SimulationSession及PyBulletScene共享同一不可变定义。默认一个red_cube与zone_A/zone_B；`--scene-config` / `-SceneConfig`可读取单独JSON。几何配置校验不保证IK可达。定义随显式Reset和Session重连保留，不在执行中热改。

Controller的`.targets`从定义生成，命中区和app绘制读取同一集合；保留原red/B边界，增加上方A卡。标签、选中目标、任务序列来自实际ID。旧模块常量TARGETS、DESTINATION_TARGET保留兼容，但运行中的绘制不再读取旧固定集合。

Session在提交前按该定义校验Task；`run_trial`在控制器创建前再次校验，从任务提取实际object/zone ID，并用当前snapshot和对应区域half_extent判定结果。未知ID不替换已有有效Task、不清Stop、不自动回退B。Task v1本身未加配置或坐标字段；重启需提供含相同语义ID的兼容定义。当前实现及真正新进程验证见 [Phase 4B 证据](docs/PHASE4B_EVIDENCE.md)。

## Phase 4C：清理与统一评测

Runtime.close先请求Stop，再独立尝试输入释放、物理close/join、事件读取与日志写盘；run_app最后仍尝试关闭窗口。错误使用原始异常与notes组成可见错误链，事件日志包含cleanup_errors。成功关闭才锁存_closed；失败的native输入handle保留供close/open重试，不能把半关闭管线当作可用输入。日志失败不会伪装为application_closed。

scripts/run_evaluation.py以标准库编排收集、完整pytest、独立进程保存重载、A/B多起点和不可达目的地恢复；每阶段子进程记录PID/退出码/日志，受控pytest环境与精确节点核对防止漏跑。矩阵逐行核对输入、原始result、任务SHA和CSV；源码摘要在运行前后以及交付解包后核对。八类覆盖要求由明确测试节点和物理阶段共同判定，预期失败不改写为执行成功。

合成21点序列通过真实read_input/解释器/教学状态机，并在DIRECT实际执行，来源始终是synthetic_landmarks；人工事件的新进程教学是另一类输入。二者都不能证明MediaPipe相机检测准确率。物理资源断连和线程join实测，原生相机/模型关闭失败使用假的SDK对象注入。手动摄像头验收单列not_run_this_phase，完整协议、实际命令和限制见 [EVALUATION.md](docs/EVALUATION.md)。
