# 图像来源与验证范围

所有图像保持原始像素；不使用生成式图像，不制作视频/GIF。图像仅支持所标明的观察，成功率与失败原因以执行账本为准。

## 现有教学界面图

[中文A区教学界面](../evidence/phase4b/ui-zone-A-layout.png)与[B区界面](../evidence/phase4b/ui-zone-B-layout.png)来自此前实际界面代码的离屏渲染。人工设置了选中状态，相机关闭、没有执行机器人；它们展示布局，不能作为真人操作或执行成功截图。README复用原图链接，未更改原件。

## 本次实际A/B仿真画面（2026-11-26）

| 文件 | 实际来源与观测 |
|---|---|
| [20261126-sim-A.png](20261126-sim-A.png) | 独立DIRECT场景实际执行PICK→PLACE(A)成功后，方块位于蓝色A区 |
| [20261126-sim-B.png](20261126-sim-B.png) | 独立DIRECT场景实际执行PICK→PLACE(B)成功后，方块位于绿色B区 |

使用当前 `PyBulletScene(gui=False)` 和 `run_trial()` 实际运行，再直接读取 `getCameraImage(renderer=ER_TINY_RENDERER)` 的1280×800帧；仅RGBA转RGB并无损保存PNG，没有在执行后移动物体、拼接、叠加文字或修图。两次均检查成功与连接释放。它们是实际执行场景的离屏渲染，不是原生GUI窗口、真人摄像头、RDK或实体机器人图像。[执行记录](../evidence/targeted-20261126/simulation-stills.json)保存Task、完整测量、视角、原图SHA与清理结果；[manifest.json](manifest.json)汇总图像来源和摘要。

## 历史原生仿真窗口

| 文件 | 观察内容 | 原始来源 |
|---|---|---|
| [phase1-sim-lift.jpg](phase1-sim-lift.jpg) | 方块抬升，简化固定约束附着中 | [原图](../evidence/gui-lift.png) |
| [phase1-sim-placed.jpg](phase1-sim-placed.jpg) | 方块已释放在B区 | [原图](../evidence/gui-placed.png) |

这两张来自最初实际运行的原生PyBullet GUI窗口，未在本次重拍。原图扩展名.png但实际编码为JPEG；本目录副本仅改为正确.jpg扩展名，原始字节与SHA相同，原件保持不动。

真人B任务历史另见[证据综述](../EVIDENCE_REVIEW.md)。本次没有新增真人摄像头、RDK或实体机械臂验收图；此前校准错误局部截图也不会被当作成功证据。
