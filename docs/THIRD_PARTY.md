# 第三方软件、模型与资产

核对日期：2026-11-25。范围为当前 `pyproject.toml`、本机验证环境的发行元数据和实际许可文件、运行时使用的资产，以及下列官方来源。本页是交付审计记录，不代表已完成任意二进制分发的全部许可核查。

当前交付不附带 Python/Conda 环境、依赖 wheel、模型权重、字体、RDK SDK 或实体机器人 SDK。安装依赖与下载模型由使用者显式执行。若今后改为打包这些文件，须按实际制品重新核对并保留其全部 LICENSE、NOTICE、版权及第三方组件说明，不能只复制本表。

## 直接依赖与构建工具

本机版本是本轮读取的实际发行元数据；版本范围和可选分组仍以 [pyproject.toml](../pyproject.toml)、[视觉环境文件](../environment-vision.yml) 为准。

| 软件 | 本机版本 / 用途 | 许可核对与官方来源 |
|---|---|---|
| Bullet / PyBullet | `3.2.5`，仿真可选依赖 | 发行元数据为 zlib；[Bullet LICENSE](https://github.com/bulletphysics/bullet3/blob/master/LICENSE.txt) 对部分第三方目录有例外，不能推断所有 `pybullet_data` 资产均为 zlib。引擎作者为 Erwin Coumans 及贡献者。 |
| MediaPipe Python SDK | `0.10.35`，手部感知可选依赖 | 主许可 Apache-2.0；安装包 LICENSE 还含特定第三方代码说明。[对应版本 LICENSE](https://github.com/google-ai-edge/mediapipe/blob/v0.10.35/LICENSE)。SDK 许可与模型出处分别核对。 |
| OpenCV contrib Python | `4.14.0.94`，图像与窗口 | 发行元数据列 Apache-2.0；底层 [OpenCV 4.14.0](https://github.com/opencv/opencv/blob/4.14.0/LICENSE) 为 Apache-2.0，Python 包装/构建项目为 [MIT](https://github.com/opencv/opencv-python/blob/4.x/LICENSE.txt)。安装包同时带 `LICENSE.txt` 与 `LICENSE-3RD-PARTY.txt`。 |
| NumPy | `2.4.6`，数组处理 | [主许可 BSD-3-Clause](https://github.com/numpy/numpy/blob/v2.4.6/LICENSE.txt)；实际发行元数据的表达式为 `BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0`，安装包另含组件许可。 |
| Pillow | `13.0.0`，中文文字渲染 | [MIT-CMU](https://github.com/python-pillow/Pillow/blob/13.0.0/LICENSE)；安装包 LICENSE 另收录 FreeType 等所带组件说明。不能把整个二进制包概括为仅有一份 MIT 文本。 |
| pytest | `9.2.0`，开发测试 | [MIT](https://github.com/pytest-dev/pytest/blob/9.2.0/LICENSE)。测试依赖不属于应用中的机器人控制能力。 |
| setuptools / wheel | `84.2.1` / `0.48.0`，构建工具 | 项目主许可均为 MIT：[setuptools](https://github.com/pypa/setuptools/blob/main/LICENSE)、[wheel](https://github.com/pypa/wheel/blob/main/LICENSE.txt)。工具内置/传递组件仍按其自身 notices 核对。 |

OpenCV 官方说明其 wheel 包含 FFmpeg，并列出 LGPLv2.1 等第三方许可；Linux 非 headless wheel 还可能包含 Qt。不同平台制品不可视作同一组件清单，后续若分发二进制须以该制品的 `LICENSE-3RD-PARTY.txt` 为准。[官方包装项目许可说明](https://github.com/opencv/opencv-python/blob/4.x/README.md#licensing)

MediaPipe 还声明 `absl-py`、`certifi`、`sounddevice`、`flatbuffers`、`matplotlib` 等传递依赖。本页核对直接依赖，不声称是完整环境 SBOM；当前通过安装工具获取它们，没有把环境复制进源码包。

Windows 验证使用 conda-forge 的 `pybullet` 包 `3.25`（`py311h3e17986_5`），其 Python 发行元数据为 `3.2.5`；两者是不同版本字段，不作掩盖。精确运行环境见 [EVIDENCE.md](EVIDENCE.md)。

## 仿真资产与截图

- **Franka Panda**：运行时从已安装的 `pybullet_data/franka_panda/panda.urdf` 及其网格读取，未修改或复制模型到本仓库。该资产目录附 Apache-2.0，已保留 [许可副本](licenses/PANDA_APACHE_2.0.txt)；来源为 [Bullet 官方资产目录](https://github.com/bulletphysics/bullet3/tree/master/examples/pybullet/gym/pybullet_data/franka_panda)。本次实际安装资产目录中的许可文件与许可副本均为 10,172 字节，SHA-256 均为 `59899c6091b540582ed617e8eeaac4919dc985ccfc35459ee9752b699be5205b`。
- **地面**：场景也从 `pybullet_data` 加载 `plane.urdf` 及其地面网格/材质/纹理；这些文件不在本仓库内重新分发。来源为 [Bullet 的 plane.urdf](https://github.com/bulletphysics/bullet3/blob/master/examples/pybullet/gym/pybullet_data/plane.urdf)，适用上面的默认许可与相应资产说明。
- 桌面、红色方块和 A/B 目的地区域由本项目代码创建简单几何体。实际 PyBullet 截图包含上述 Panda/地面渲染，来源和历史阶段见 [截图清单](screenshots/README.md)，不是生成插图或实体机器人照片。
- 中文窗口使用已安装系统字体；本机为 Microsoft YaHei。仓库不包含或分发 Windows 字体文件，`MIRRORBOT_FONT` 可指定使用者有权使用的已安装 CJK 字体。字体的使用权不能由 Pillow 许可代替。

## 官方 MediaPipe 手部模型

`scripts/fetch_hand_model.py` 下载固定的 Hand Landmarker float16 version 1，校验 SHA-256 后才保存：

- [Google 官方模型文件](https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/1/hand_landmarker.task)
- [官方 Hand Tracking Lite/Full 模型卡](https://storage.googleapis.com/mediapipe-assets/Model%20Card%20Hand%20Tracking%20%28Lite_Full%29%20with%20Fairness%20Oct%202021.pdf)：列明 Apache License 2.0；模型卡中的评测不等同于本项目效果。
- 固定 SHA-256：`fbc2a30080c3c557093b5ddfc334698132eb341044ccee322ccf8bcf3607cde1`。
- 本次重新读取本地文件：7,819,105 字节，SHA-256 与脚本常量一致。此哈希是项目实际固定/验证的制品标识，不冒称为 Google 发布的签名。

模型位于 Git 忽略的 `models/hand_landmarker.task`，不包含在源码交付包。未来若分发权重，须同时保留模型来源、适用许可和相应说明；不能只依据 SDK 的 Apache-2.0 得出权重授权结论。

## MediaPipe 输入处理与遥测

Google 官方条款称，输入图像/视频等在设备上处理，不发送这些输入至 Google；同时 SDK 会联系 Google 并发送性能、使用及环境等指标。应用方须按适用要求告知使用者。因此本项目不能描述为完全无网络通信或完全没有遥测。[官方条款](https://developers.google.com/edge/mediapipe/legal/tos)

历史本机运行出现 Clearcut 指标上传失败日志，未阻止推理；这只能说明当次观测，不能证明所有运行均不发送指标。项目默认不录制相机图像/视频，事件和物理日志仍会保存；公开导出须另做隐私审查，不把许可核对当作脱敏验收。

## RDK 未来接入与项目自身许可

[RDK 路线图](RDK_INTEGRATION.md) 引用的 D-Robotics 手部节点代码声明 Apache-2.0；原权重的精确上游版本、转换配方和独立授权尚未核实完整。该代码声明不能替代模型溯源。本项目未实现或部署 RDK 适配器，也没有复制/分发 RDK 模型、runtime 或 SDK；实体机器人 SDK 同样未包含。

**自有源码采用MIT许可证。** 2026-11-27项目所有者明确确认 `Copyright (c) 2026 Wang Heng`，并授权创建公开GitHub仓库及推送；正式文本见[项目LICENSE](../LICENSE)，`pyproject.toml`引用该文件。此项授权仅更新本项目自有源码许可，不替换本页列出的第三方软件、模型、字体、Panda资产或未来SDK的条款；现有许可与声明继续保留。许可决定记录见[许可说明](LICENSING_OPTIONS.md)，报名提交仍须另行授权。
