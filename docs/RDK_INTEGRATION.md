# RDK X5 现场接入路线（尚未实现、未做硬件部署）

核实日期：2026-11-24。当前可运行成果是PC端语义教学与PyBullet执行；本页区分**官方已公开支持的能力**与**MirrorBot拟实施的工作**。没有板卡或机械臂实测，不承诺帧率、延迟、设备兼容或现场成功。

## 1. 现场最小硬软件

| 项目 | 准备与核对 |
|---|---|
| RDK X5开发板 | 确认实际型号、可使用权限和已有系统；Module的存储/调试方式须另核对 |
| 电源与存储 | X5开发板按官方要求使用5V/5A供电；至少16GB microSD、读卡器；不以PC USB口供电 |
| 相机与连接 | 先选受当前镜像支持的USB摄像头；有线网络连接PC，必要时HDMI/串口用于排障；MIPI作为已兼容时的备选 |
| 板端软件 | 优先Ubuntu22.04 ARM64与匹配TROS-Humble、BSP/runtime、摄像头驱动和X5模型制品；记录具体版本与SHA |
| PC | 继续运行现有Python3.11中文界面、Task/手势逻辑和仿真；不把Windows环境目录复制到板上 |
| 可选机械臂 | 型号、SDK/协议、夹爪、负载、控制许可、反馈能力、硬件急停及负责人；均未预先确认 |

供电、存储与Ubuntu镜像依据 [官方新烧录指南](https://developer.d-robotics.cc/rdk_x_doc/en/Quick_start/system-burn/burn-sd-card)。摄像头先以 [官方X5 USB示例](https://developer.d-robotics.cc/rdk_x_doc/Basic_Application/pydev_demo_sample/RDK_X5/usb_camera_sample) 验证采集与退出，网络按 [远程登录指南](https://developer.d-robotics.cc/rdk_x_doc/Quick_start/remote_login) 核对。此处没有实际烧录或安装操作。

## 2. 已核实的软件路线与版本边界

官方TROS Humble 2.5.2发布记录列出X5的 `palm_detection_mediapipe` / `hand_landmarks_mediapipe`，配套RDK3.5.0。优先复用官方现成手掌检测与手部关键点节点，先跑图片回灌，再跑相机；首轮不把模型转换列为必需关键路径。[官方版本记录](https://developer.d-robotics.cc/tros_doc/en/Quick_start/changelog)

本次读取的官方代码固定为：

| 仓库 | 参考提交 | 与本计划有关的核实结果 |
|---|---|---|
| [hand_landmarks_mediapipe](https://github.com/D-Robotics/hand_landmarks_mediapipe/tree/a25ee5fd629fe42a78ae3f8eef0e4ee09a106501) | `a25ee5fd629fe42a78ae3f8eef0e4ee09a106501` | X5支持及Resizer修复；ROS2/TROS+BPU节点，不是可直接替换的PC Python tracker |
| [palm_detection_mediapipe](https://github.com/D-Robotics/palm_detection_mediapipe/tree/1e70dc0788301c4246c07c92bb0b8a778f5af864) | `1e70dc0788301c4246c07c92bb0b8a778f5af864` | 提供手掌检测前级，须与关键点节点一起核对 |
| [rdk_model_zoo](https://github.com/D-Robotics/rdk_model_zoo/tree/13d69a032eeaa88c7ba425a7056bbfc9e5b0ffc7) | `13d69a032eeaa88c7ba425a7056bbfc9e5b0ffc7` | 当前main为交付线，X5推荐RDK OS≥3.5.0；旧rdk_x5分支为历史线 |

关键点节点 [CHANGELOG](https://github.com/D-Robotics/hand_landmarks_mediapipe/blob/a25ee5fd629fe42a78ae3f8eef0e4ee09a106501/CHANGELOG.md) 中1.2.1修复X5 Resizer。现场以实际已安装包、匹配发布版本和参数为准；不要在借用设备上无许可升级或刷写系统。旧 `/rdk_doc/` 部分页面已归档，新文档与固定源码应交叉核对。

**两条官方运行时路线不可混写为已打通。** 上述手部例程使用TROS/C++节点及 `hobot_dnn` 依赖；新的X5 Python API描述 `hbm_runtime` / `libdnn` 配套，推荐Python3.10，并给出ARM64 wheel示例。本项目要求Python≥3.11且使用3.11异常接口；整应用上板需要另验解释器、原生库与依赖ABI。首轮采用“板端配套环境 → 观测桥接 → PC应用”。[X5 Python API](https://developer.d-robotics.cc/rdk_x_doc/Basic_Application/multi_media_sp_dev_api/RDK_X5/pydev_multimedia_api_x5/ai-python-api)

X5的模型制品为 `.bin`；S系列 `.hbm` 和输入内存布局不能直接套用。MediaPipe `.task` 也不是已转换的X5模型。[官方平台接口对照](https://github.com/D-Robotics/model_zoo_doc/blob/main/docs/infer_api_ref.md)

若确需自行转换，另准备配套Linux/Docker工具链，依次做支持算子检查、量化编译、精度和性能核验；不承诺Windows原生转换可直接运行。具体步骤以 [环境配置](https://developer.d-robotics.cc/rdk_x_doc/Advanced_development/toolchain_development/intermediate/environment_config) 和 [官方转换流程](https://developer.d-robotics.cc/rdk_x_doc/Advanced_development/toolchain_development/intermediate/ptq_process) 为准，转换阻塞时回到匹配的官方制品。

## 3. 手势感知适配设计（计划，未写入当前运行代码）

```mermaid
flowchart LR
    Cam[RDK相机] --> Palm[官方手掌节点]
    Palm --> Hand[官方21点节点]
    Cam --> Hand
    Hand --> Bridge[板端消息桥接]
    Bridge --> Input[PC RdkInput适配器]
    Input --> Gesture[现有PinchInterpreter / Calibration]
    Gesture --> Task[Task JSON v1]
    Task --> Sim[当前PC仿真]
    Task -.条件满足后.-> Robot[未来实体控制器]
```

TROS只作为板端可选官方感知依赖，不加入当前PC项目依赖，不重构核心为ROS系统。现场拟实现独立桥接与现有 `input_pipeline` 合约：`open/close/read/active/stats/kind`。`kind`需明确为RDK来源；UI也须区分RDK关键点、PC摄像头和人工事件。

固定源码发布21点，但仅有恢复到原图ROI的像素XY；4/8对应拇指尖/食指尖。第三个模型输出分量没有作为深度发布，重复填入的检测分数也不能当作每点跟踪置信度。[发布代码](https://github.com/D-Robotics/hand_landmarks_mediapipe/blob/a25ee5fd629fe42a78ae3f8eef0e4ee09a106501/src/mono2d_hand_lmk_node.cpp#L434-L447)、[ROI解析](https://github.com/D-Robotics/hand_landmarks_mediapipe/blob/a25ee5fd629fe42a78ae3f8eef0e4ee09a106501/src/post_process/hand_lmk_parser.cpp#L40-L67)、[拓扑代码](https://github.com/D-Robotics/hand_landmarks_mediapipe/blob/a25ee5fd629fe42a78ae3f8eef0e4ee09a106501/src/post_process/gesture.cpp#L74-L80)

拟采用的桥接规则：

1. 记录源图宽高、帧ID、图像时间戳和镜像约定；用实际原图W/H把XY归一化，避免把ROI坐标再次当全图坐标。
2. 验证21点、有限数、拓扑及输入顺序；无有效深度时以明确标记的占位Z=0适配现有结构，绝不描述为米制深度或真实3D。现有捏合只用XY。
3. 拒绝重复、乱序、陈旧帧；不得重喂最后一帧凑够连续帧。根据图像Header与本地时钟显式映射严格递增的ms，同时保留原时间戳。
4. 区分“暂无新帧”“明确无手”和“连接超时”。现有Runtime把read返回None当输入结束，适配器须有界等待新消息；确认失联后发空观测，清指针并要求稳定张手重武装，保证UI仍可响应。
5. 单手选择规则、镜像和指针校准需真人复测；不要假设handedness已在ROS消息中发布。
6. `close()`必须关闭本会话拥有的订阅/桥接与上游采集，记录板端确认和计数。仅停止PC读取不等于板上摄像头关闭；若上游未确认，单列这一限制，不能沿用PC阶段零读帧结论。

当前源码launch默认 `/hobot_hand_landmarks`，README却列不同话题；X5头文件与README泛写模型扩展名也有差别。现场先做 `ros2 topic list`、消息抽样和 `ros2 param get`，检查实际安装模型与配置，不把文档片段粘贴后视为已验证。[固定launch](https://github.com/D-Robotics/hand_landmarks_mediapipe/blob/a25ee5fd629fe42a78ae3f8eef0e4ee09a106501/launch/hand_landmarks.launch.py)

## 4. 实体机械臂接入与坐标

以下均为待实现，不承诺任意品牌兼容。保持Task语义ID，新增设备驱动实现 [RobotController](../src/mirrorbot/robotics/ports.py) 的 `move_tcp/grasp/release/stop`；驱动应以实际反馈判断到位/抓取，不能把“命令被接受”当执行成功。当前接口只传XYZ，固定工具朝向、TCP偏置、夹爪开度/反馈及厂家停止方法必须按具体设备配置。

先取得设备手册和许可，完成读状态、无负载受限运动、停止/超时、反馈与退出测试，再考虑抓放。PyBullet坐标、Panda IK与默认八步高度不能未经审核直接发给实体机械臂；物理作业空间、速度、负载、接触限制和路径必须按实际设备重新核定。

坐标链分开处理：

- **人手图像 → UI卡片**：沿用2D指针校准；不直接产生机器人关节角、机器人Z或物体3D位置。
- **物体/目标 → 机械臂基座**：首轮可用已标记、已测量的固定取物槽与A/B放置区，记录单位、原点、轴向、桌面高度、TCP/夹爪偏置及标定残差。不同起点可人工选择已标定槽位，并标记人工提供位姿。
- 若需视觉定位物体，须另做相机内外参、尺度/深度或平面映射、误差验证及SceneState适配；当前项目没有这项能力，不能用手部关键点代替。

安全门槛：设备负责人确认工作区与厂家建议的低速/小范围模式，人员与运动区域分离，硬件急停可用；先空载、再轻小物体。程序检查超时、状态反馈、越界、通信失联并停止；硬件停机独立于PC/网络。急停、断链和恢复行为未验证时不做实体抓放，只做板端感知与仿真。

## 5. 48小时实施预算与退出门槛

这是单开发者的条件性工作计划，不是已执行记录。优先保住RDK感知→PC仿真的完整路径；机械臂为有条件的后段扩展。

| 时段 | 工作与产物 | 继续/降级门槛 |
|---|---|---|
| 0–2h | 确认权限、板型、系统/TROS/runtime/相机/网络；记录版本、仓库提交、模型SHA与设备清单 | 无板或无使用许可：立即保留PC方案，记录缺失条件 |
| 2–6h | 官方图片回灌与USB采集；核对X5模型、Resizer修复、实际topic和点数 | 官方基线不通：只排配套环境，不先改业务层 |
| 6–10h | 板端桥接、原图XY归一化、帧ID/时间戳及消息有效性测试 | 输出或许可不明：保留原始诊断，不宣称已适配 |
| 10–14h | PC输入适配、镜像/指针校准、单手规则；标识RDK来源 | 连续新帧与loss逻辑未过：不允许手势触发执行 |
| 14–18h | 去抖、失联重入、确认、关闭上游采集/计数；教学→保存 | 只关闭PC订阅时必须单列板端采集仍在的限制 |
| 18–24h | RDK教学→PC仿真回放，跑不同起点、Stop/Reset与重启恢复；留真实账本 | **24h基线门槛**：此路径尚不稳定则放弃实体扩展，继续修复 |
| 24–28h | 有合适机械臂时读状态、SDK/驱动、固定TCP/夹爪配置与停止测试 | 无臂、无协议/反馈或急停条件：采用无臂降级，不临时换未知驱动 |
| 28–32h | 标记槽位/区域、坐标链与残差核验；空载受限路径 | 越界、标定/停止不可靠：只做仿真回放 |
| 32–36h | 条件满足才尝试低速实物抓放，逐次记录成功、失败、原因和观察 | 未实际验证的机械臂结果不写入成功数据 |
| 36–40h | 重复运行、短暂失联、停止/重置、重启/资源关闭；分别测设备与PC耗时 | 故障不恢复时冻结已稳定路径，不靠现场临时补丁掩盖 |
| 40–44h | 整理版本、任务、计数、耗时、失败账本与真实静态截图 | 不录视频/GIF；没有截图就注明缺失，不生成替代图 |
| 44–48h | 冻结版本、复演可用路径、打包与演示说明；保留已知问题 | 最终只宣称实际完成并可复现的层级 |

模型推理耗时、端到端延迟、有效帧率、持续运行及漏/误触发应按实际测量报告。跨设备时钟未同步时分开报告板端与PC耗时，不把不同epoch相减当延迟。官方单模型FPS或算力标称值不能代替MirrorBot全链路指标。

## 6. 降级与现场验收

| 条件 | 展示与交付 | 明确边界 |
|---|---|---|
| 无机械臂，RDK感知可用 | RDK手点→PC选卡/保存→PyBullet执行；板端版本、消息样本、PC执行账本 | 感知在RDK，搬运在仿真 |
| BPU路线阻塞 | 优先使用能核实的匹配官方例程；若改用CPU后端，另验证ARM64包与性能 | 不把CPU推理写成BPU加速，不假设PC MediaPipe wheel适用 |
| RDK不可用或适配失败 | 保留当前PC摄像头/鼠标教学与DIRECT协议，提供尝试和阻塞记录 | 不宣称任何RDK部署成功 |
| 实体驱动或安全门槛失败 | 保留板端感知与仿真，移除实体运动环节 | 不以固定约束或软件Stop代替真实抓取/急停验证 |

现场验收清单（本轮全部未执行）：官方基线、21点/坐标/时间戳、捏合去抖/失联重入、任务保留与重启、执行期间板/PC分别计数、Stop/Reset、资源再打开；实体部分另列厂家停止、坐标残差、真实落点和人工观察。每次尝试均保留，不只选择成功回合。

## 7. 许可、来源与尚待确认

官方代码仓库声明Apache-2.0，但权重的精确上游版本、转换配方及独立授权未核实完整，不能用代码许可证代替模型溯源结论。现场使用前核对制品来源与允许用途；本仓库没有复制或分发RDK模型/SDK。[hand LICENSE](https://github.com/D-Robotics/hand_landmarks_mediapipe/blob/a25ee5fd629fe42a78ae3f8eef0e4ee09a106501/LICENSE)、[palm来源说明](https://github.com/D-Robotics/palm_detection_mediapipe/blob/1e70dc0788301c4246c07c92bb0b8a778f5af864/README.md)

仍需真实设备确认：具体镜像/原生库ABI、已安装包名/版本、消息与相机配置、单手选择和手点质量、采集关闭行为、端到端性能、机械臂许可/反馈/急停/标定。以上均未因本次文档研究而变成已完成部署。
