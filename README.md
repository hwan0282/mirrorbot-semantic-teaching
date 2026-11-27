# MirrorBot — Show Once, Robot Repeats

**用摄像头手势教一个桌面抓放任务，让机器人按当前场景自主重放。**

MirrorBot 把“选物体 → 选目的地 → 确认”保存为可读的 Task JSON，再用当前物体位姿生成抓放计划。当前在 Windows + PyBullet Panda 上运行，支持中文教学、A/B目的地和无相机回放，面向机器人教学、交互原型与桌面分拣流程验证。

**当前交付：PC原型与可审计仿真证据。RDK X5与实体机械臂是现场计划，尚未部署。**

[操作指南](docs/USER_GUIDE.md) · [实际评测](docs/EVALUATION.md) · [报名提案](docs/APPLICATION.md) · [RDK现场路线](docs/RDK_INTEGRATION.md)

## 一分钟了解价值

| 设计 | 对使用者的价值 | 已实现范围 |
|---|---|---|
| 手势选择语义卡片 | 无需编写关节角或机械臂代码即可示教 | 一个红方块，A/B两个可配置目的地 |
| 保存任务而非旧轨迹 | 方块换起点后复用同一份任务 | 读取PyBullet当前真值，重新规划八步抓放 |
| 回放阶段关闭相机 | 示教完成后，手可以移开 | 保存/加载、重启恢复，执行期读帧增量0 |
| 失败也是评测结果 | 可以核查何时停止、何时拒绝执行 | Stop/Reset、不可达目标、失联、去抖与异常清理 |
| 输入与控制接口分离 | 为现场替换感知和机器人后端留下边界 | HandObservation / RobotController接口，硬件实现待接入 |

## 教学界面与真实仿真画面

![已有中文教学界面离屏布局预览，人工设置选择状态，相机关闭](docs/evidence/phase4b/ui-zone-A-layout.png)

上图复用已有教学界面图：由实际界面代码离屏渲染、人工设置选择状态，**仅证明布局，不是真人摄像头验收或执行截图**。

| A区：真实执行后 | B区：真实执行后 |
|---|---|
| ![实际DIRECT执行完成，方块在蓝色A区](docs/screenshots/20261126-sim-A.png) | ![实际DIRECT执行完成，方块在绿色B区](docs/screenshots/20261126-sim-B.png) |

两图是2026-11-26实际完成A/B抓放后，由PyBullet TinyRenderer读取的原始场景帧；不是原生窗口截图、摄像头画面或实体机械臂。每图对应实际成功结果，未拼接、修图或添加生成内容。历史原生GUI图仍保留，全部来源与哈希见 [图像来源](docs/screenshots/README.md) 和 [本次执行记录](docs/evidence/targeted-20261126/simulation-stills.json)。

## 系统架构

```mermaid
flowchart LR
    Camera[摄像头与手部关键点] --> Gesture[去抖 / 失联重武装 / 2D校准]
    Manual[鼠标或人工事件] --> Teach[语义教学状态机]
    Gesture --> Teach
    Teach --> Task[Task JSON v1]
    Task --> Owner[单一物理所有者线程]
    Scene[当前场景位姿] --> Owner
    Owner --> Plan[几何规划与IK]
    Plan --> Arm[PyBullet Panda]
    Arm --> Result[实际结果 / Stop / Reset]
```

相机坐标只控制二维卡片指针；机器人Z由规划器决定。物体位置当前来自模拟器。模块和线程约束见 [ARCHITECTURE.md](ARCHITECTURE.md)。

## Windows 快速开始

准备 Python 3.11、Conda；摄像头不是无窗口演示的必需条件。

```powershell
conda env create --prefix .\.visionenv --file environment-vision.yml
conda run --prefix .\.visionenv python -m pip install -e ".[sim,vision,dev]" --no-build-isolation

# 无摄像头：实际仿真抓放
.\Start-Demo.ps1 -EnvironmentPrefix .\.visionenv -Headless -Repeat 1

# 摄像头教学：下载官方模型并校验SHA-256
conda run --prefix .\.visionenv python scripts/fetch_hand_model.py
.\Start-Teaching.ps1 -EnvironmentPrefix .\.visionenv -Task .\runs\my-task.json
```

本机使用Conda提供PyBullet二进制，避免Windows上无匹配wheel时进入MSVC源码构建。已测试环境见 [评测](docs/EVALUATION.md)，精确版本锁与复建步骤见 [DEPENDENCIES.md](docs/DEPENDENCIES.md)；新机器的安装、相机驱动与字体仍须验证。模型和环境不随源码分发。

显式相对路径按调用时PowerShell的当前位置解析，可先 `Set-Location` 再启动；本地配置文件中的相对环境路径按配置文件所在目录解析。两个Conda配置都声明 `setuptools>=68` 与 `wheel`，供上述不隔离构建使用。

## 教学 → 保存 → 自主重放

1. 点击“开始教学”，张开手。
2. 指针移到红方块卡片，捏合一次。
3. 张手；移到A或B卡片，再捏合。
4. 点击“确认执行”（或张手后第三次捏合），观察仿真完成搬运并自动保存。
5. 移开手；点击“重置场景”，等待就绪，再点“自主回放”。

相同Task重复保存不改旧文件；不同Task遇到已有文件时自动另存为 `my-task-001.json` 等，并显示新文件名。本次加载/回放使用新文件；下次启动请把 `-Task` 指向该新路径。任务、日志与校准路径必须不同。

保持捏合不会连续选卡；丢手会清除指针，重新入镜需稳定张手后再捏合。需要中断时点“停止”；再次执行前必须重置。详见 [校准与故障处理](docs/USER_GUIDE.md)。

## 动态场景重规划

Task v1只存 `PICK(red_cube) → PLACE(zone_A或zone_B)`。改变起点后，回放重新读取当前位姿；任务文件不加入坐标或历史关节轨迹。

```powershell
.\Start-Teaching.ps1 -EnvironmentPrefix .\.visionenv -Task .\runs\my-task.json -CubePosition @(0.45,-0.14,0.08)
```

场景JSON可配置1–2个目的地的ID、标签、中心、尺寸和颜色；有内部面积重叠的区域会拒绝，边/角接触在1e-9m数值容差内允许。几何合法仍不保证机器人可达。

## 实测结果与复现

2026-11-26已验证候选的冻结源码完整回归：**395 passed in 315.88s (0:05:15)，0 skipped**，上一候选353个旧节点全部保留通过。当前GitHub发布准备仅更新许可证、许可元数据与相关文档，未重跑完整套件或新增机器人实验；上述成绩及源码摘要属于原受测候选。[完整报告](docs/EVALUATION.md)与[历史证据](docs/EVIDENCE_REVIEW.md)分别标明来源。

| 实验 | 实际结果 | 证据性质 |
|---|---|---|
| 完整回归 | 395 passed，0 skipped | 自动测试，含明确的合成输入与故障注入 |
| A/B不同起点 | 每区6个可达起点×3次，合计36/36成功 | PyBullet DIRECT，有限确定性样本 |
| 完整负向账本 | 6次执行失败、18次非法输入拒绝 | 与36次成功共同保留，不是总体准确率 |
| 不可达目的地 | 3次抓取后拒绝；Reset后3/3恢复 | 原始success=false不改为成功 |
| 新进程恢复 | 5个进程、10次实际执行成功，相机读取0 | 人工事件与DIRECT，不是真人摄像头 |
| 真人B任务 | 此前用户完成教学与回放，执行期2733→2733 | 历史记录，本次未重测 |

```powershell
conda run --prefix .\.visionenv python scripts/run_evaluation.py --output-dir .\runs\evaluation-new --repeat 3
```

每次使用新目录。结果包括环境、命令、源码摘要、全部尝试、失败原因和覆盖清单，详见 [EVALUATION.md](docs/EVALUATION.md)。

## 技术边界

- 语义任务示教与回放，没有策略训练、模仿学习成绩或跨任务泛化指标。
- 抓取采用接近/姿态检查后的固定约束；不是摩擦接触抓取。
- 当前用仿真真值定位方块；单摄像头手部关键点不是三维机器人标定。
- 运动有工作区、关节、超时与局部接触检查；任意障碍物的全局避障未实现。
- 软件Stop不等于硬件急停；多用户、多照度、长期运行及真实机械精度未评估。
- 默认不保存相机图像或视频；MediaPipe SDK可能发送性能/使用遥测，见 [第三方说明](docs/THIRD_PARTY.md)。

## RDK 与现场交付

计划在RDK X5验证手部感知适配，保持语义任务接口；在有合适机械臂、控制协议与安全条件时接入真实控制器。无机械臂时，降级为RDK感知驱动PC仿真，分别展示设备端感知与仿真执行证据。已核实官方资料，并给出硬软件前提、标定、安全门槛、48小时分段与降级计划，见 [RDK_INTEGRATION.md](docs/RDK_INTEGRATION.md)。

AI编程助手参与了实现、调试、测试与文档整理，实际执行证据和人工验收分别标注。

自有源码采用 [MIT许可证](LICENSE)，版权署名为 `Copyright (c) 2026 Wang Heng`；[许可决定与范围](docs/LICENSING_OPTIONS.md)及[第三方许可](docs/THIRD_PARTY.md)分别说明。项目所有者已授权创建公开GitHub仓库并推送；报名提交仍须另行授权。本次不制作视频/GIF。
