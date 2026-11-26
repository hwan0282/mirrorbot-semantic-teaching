# MirrorBot 操作指南

环境安装与最短演示命令见 [README](../README.md)。以下是Windows中文教学窗口的操作；真实摄像头、鼠标及事件文件是不同输入模式。

## 校准

打开 `.\Start-Teaching.ps1 -EnvironmentPrefix .\.visionenv -Preview`。点击一次“校准”，张开手，在摄像头中较大的矩形范围缓慢移动5秒，等待自动结束。至少15个有效样本且两个轴跨度足够才能保存；失败保留旧配置。它只校准二维卡片指针范围，不标定相机到机器人的世界坐标。

校准文件损坏时，程序保留原文件并使用默认范围，显示警告；教学前请重新校准。新配置写入同目录独占临时文件后原子替换，写入或替换失败会保留旧文件和内存配置。若校准路径指向合法Task文件，程序拒绝启动，避免误覆盖任务。

## 选卡与确认

点击“开始教学”。张手 → 指针移到红方块 → 捏合一次 → 张手 → 移到A/B → 捏合一次。张手后第三次捏合或点击“确认执行”。保持捏合不应重复选卡。若丢手，先稳定张手重新武装，再捏合。

## 保存与重启

成功教学自动保存，按钮也可保存。已有不同Task或坏文件不会被Task.save覆盖；程序选择递增后缀，成功后显示新文件名。相同Task按完整schema/name/actions比较，重复保存不改原字节。

本次Load/Replay读取活动文件。若另存为 `my-task-001.json`，下次用：

```powershell
.\Start-Teaching.ps1 -EnvironmentPrefix .\.visionenv -Task .\runs\my-task-001.json
```

原 `my-task.json` 仍保留旧任务。日志不能指向一个已有合法Task；任务、校准、日志路径也不能相同。保存失败与物理执行成功分开显示，检查写入权限后可重试保存。

## 回放与Stop

点击“重置场景”，等待就绪，再点“自主回放”。回放会重新读保存文件并关闭相机/模型；手可移开。重启时自动恢复已有任务，未选完的新教学也不妨碍旧任务回放。

点“停止”或控制窗口按X/空格可中断。停止后不能直接继续执行，必须显式重置；旧READY/Reset响应不能解除新的Stop。它是软件停止，不是实体机器人的安全认证急停。

执行前输入关闭异常时，任务不会提交，界面进入错误并锁存停止。先点击“重置场景”，等待就绪，再重试；仍有关闭异常时检查日志及相机占用。自动回归使用故障注入和实际仿真验证此恢复流程，本轮没有重新打开真人摄像头。

## A/B与起点配置

```powershell
.\Start-Teaching.ps1 -EnvironmentPrefix .\.visionenv -SceneConfig .\examples\two_zone_scene.json -Task .\runs\task-A.json
.\Start-Teaching.ps1 -EnvironmentPrefix .\.visionenv -Task .\runs\task-A.json -CubePosition @(0.45,-0.14,0.08)
```

坐标是仿真世界米，只在初始化/重置时设置；执行中不传送方块。场景定义必须保留Task使用的ID，未知ID拒绝而不回退B。几何重叠区域拒绝；合法坐标也可能超出TCP工作区或IK可达范围。

## 无摄像头入口

```powershell
.\Start-Teaching.ps1 -EnvironmentPrefix .\.visionenv -Manual -Task .\runs\mouse-task.json
.\Start-Teaching.ps1 -EnvironmentPrefix .\.visionenv -Headless -Events .\examples\teaching_zone_A_events.json -Task .\runs\event-task-A.json -Log .\runs\event-session.json
```

鼠标/事件明确标记MANUAL，不代表摄像头识别效果。不要拿这些结果报告手势识别准确率。

## 常见问题

| 现象 | 处理 |
|---|---|
| 模型缺失或校验失败 | 运行官方模型下载脚本；不使用来源不明的权重 |
| 相机无法打开 | 关闭其他占用程序，确认设备/驱动，试 `-Camera 1`；可先用Manual验证机器人流程 |
| 选卡不动 | 先张开手、检查指针位置、必要时重新校准 |
| Replay无动作 | 等待场景就绪，先Reset；确认活动任务路径、界面错误及所选目的地可达 |
| 停止后不能重放 | 必须新点击Reset并等确认；不是取消停止按钮即可恢复 |
| 保存另存了新文件 | 旧任务受到保护；读状态中的新文件名，后续启动指定该路径 |

真人验收步骤与未验证项见 [评测](EVALUATION.md)。
