# Windows 依赖锁与复现边界

记录日期：2026-11-25。此处锁定本机已经运行的 Windows `win-64` / CPython **3.11.18** 环境；不是 RDK ARM64 环境，也不是承诺任意操作系统可直接安装。

## 锁文件与来源

| 文件 | 内容与用途 |
|---|---|
| [Conda explicit](../repro/locked-win-64/conda-win-64.explicit.txt) | 44个实际 Conda 包的完整公开 URL、版本、build 和 MD5；不再重新求解版本 |
| [Pip overlay](../repro/locked-win-64/pip-win-64.lock.txt) | 17个实际由 Pip 管理的包，固定版本与 Windows/CPython3.11 可用 wheel 的 SHA-256 |
| [元数据快照](../repro/locked-win-64/environment-audit.json) | Conda 包的 SHA-256、安装归属、31个非项目 Python distribution 版本、源元数据哈希、NumPy 文件校验 |
| [缓存制品核验](../repro/verification/cached-artifacts.json) | 实际44个 Conda 压缩包和17个 Pip wheel 的哈希、大小；不包含二进制包本身 |
| [导出程序](../repro/capture_environment.py) / [验证程序](../repro/verify_environment.py) | 从真实环境生成新快照；只读比较版本、制品身份和 NumPy 文件，可选基础原生库 smoke |

Conda 来源是 `conda-meta/*.json` 和 `conda-meta/history`；快照保存这些原始元数据的 SHA-256，未复制其中的本机路径。Conda URL 仅接受公开 `https://conda.anaconda.org/conda-forge/`，不输出账户、认证参数、环境 prefix 或 `file://` URL。

源元数据原文可能包含安装位置，因此这些来源哈希证明本次取样，不要求另一prefix生成的元数据原文相同；重建时比较包身份、URL、制品hash及NumPy文件。`repro/.gitattributes`保留锁与验证记录的原始字节，避免Git换行转换改变记录的哈希。

Pip 包由安装器标记及 Conda 文件所有权共同识别，不能把 `pip freeze` 全部交回 Pip 安装。每个锁定 wheel 的 METADATA 哈希还与现有安装匹配。项目本身的 editable/local metadata 刻意排除，最后从当前源码安装。Conda 的 `tzdata` 系统时区文件和 Pip 的 `tzdata` Python 包归属按文件区分。

## 本次确切版本

| 组件 | 已核验值 |
|---|---|
| Python | 3.11.18，CPython，Windows x64 |
| PyBullet | Conda包 `3.25 / py311h3e17986_5`；Python distribution `3.2.5` |
| NumPy | 2.4.6，Conda管理 |
| pytest / pip | 9.2.0 / 26.2.2，Conda管理 |
| setuptools / wheel | 84.2.1 / 0.48.0，Conda管理 |
| MediaPipe | 0.10.35，Pip管理 |
| OpenCV | 仅 `opencv-contrib-python==4.14.0.94`，没有并装 `opencv-python` |
| Pillow | 13.0.0，Pip管理 |
| 17个Pip包的全部版本 | 见上述 Pip 锁，包含实际传递依赖 |

NumPy 不仅检查版本号：`__init__.py`、核心 `_multiarray_umath` 原生二进制、INSTALLER 和 METADATA 均与 Conda `sha256_in_prefix` 相符。本次未发现 Pip 覆盖 Conda NumPy。恢复时先装 Conda、再用 Pip `--no-deps --require-hashes` 安装覆盖层，可避免解析器把 Conda 包改装成另一套 wheel；最后仍须运行 `pip check`。

本机原有一份被忽略的旧项目 `egg-info`，依赖声明已经过时。5F将其原样移至工作目录保留，新 editable distribution 未改变；锁的最终快照排除了项目安装位置。此生成物不是源代码，发布包不应带入旧 `egg-info` 或整个环境。

## 在 Windows 新目录复现

以下命令应在源码根目录执行。`environment-vision.yml` 是便于阅读的依赖范围；需要复现本次制品时使用 explicit 与 Pip 锁。Conda 可从公开 URL 下载；尚未做另一台机器的冷缓存联网安装。

```powershell
$EnvDir = Join-Path $PWD '.visionenv-pinned'
if (Test-Path -LiteralPath $EnvDir) { throw '请选择不存在的新环境目录，保留原环境。' }
conda create --prefix $EnvDir --file .\repro\locked-win-64\conda-win-64.explicit.txt --yes

$env:PATH = "$EnvDir;$EnvDir\Library\bin;$EnvDir\Scripts;$env:PATH"
& "$EnvDir\python.exe" -m pip install --no-deps --require-hashes -r .\repro\locked-win-64\pip-win-64.lock.txt
& "$EnvDir\python.exe" -m pip install --no-deps --no-build-isolation -e .
& "$EnvDir\python.exe" -m pip check
& "$EnvDir\python.exe" -B .\repro\verify_environment.py --audit .\repro\locked-win-64\environment-audit.json --smoke
```

顺序不可交换；不要再安装 `opencv-python`，不要对锁定环境进行无约束升级。项目使用 `sys.exception` / 异常notes等 Python3.11接口，不应为迁就板端解释器直接降低项目版本要求。

已有完整本地缓存时，可将第一条安装改为 Micromamba 的离线 explicit 恢复；Pip wheelhouse也必须事先准备好并符合锁中SHA-256。缓存和 wheelhouse不随源码分发：

```powershell
# $Mamba/$MambaRoot/$CondaCache/$Wheelhouse 是操作者已有工具与缓存；$EnvDir仍须不存在。
$env:MAMBA_PKGS_DIRS = $CondaCache
& $Mamba --no-rc --root-prefix $MambaRoot create --prefix $EnvDir --file .\repro\locked-win-64\conda-win-64.explicit.txt --offline --always-copy --yes
& "$EnvDir\python.exe" -m pip install --no-index --find-links $Wheelhouse --no-deps --require-hashes -r .\repro\locked-win-64\pip-win-64.lock.txt
& "$EnvDir\python.exe" -m pip install --no-index --no-deps --no-build-isolation -e .
```

## 本次实际验证

原环境 `pip check` 输出 `No broken requirements found.`；只读验证程序已核对44个Conda身份、31个distribution版本和4个NumPy文件。基础smoke实际执行了NumPy运算、OpenCV空数组色彩转换、MediaPipe Tasks API导入、PyBullet DIRECT连接/步进/断开及Pillow创建图像。

本次确实从不存在的新prefix离线重建；没有clone或覆盖原环境，Conda使用 `--always-copy`。Micromamba版本为2.10.0。为了不在原源码树产生构建metadata，另复制29个构建必需源码/配置文件到隔离目录，最后在新环境执行该副本的editable安装；副本来源哈希见 [isolated-source.json](../repro/verification/isolated-source.json)。本次没有改动原仓库的 `src`。

| 实际步骤 | 结果与记录 |
|---|---|
| 原环境pip check与原生库核验 | 均退出0；[pip check](../repro/verification/original-pip-check.log)、[核验](../repro/verification/original-verification.log) |
| Conda explicit离线创建 | 44包，下载0 B，退出0；[安装记录](../repro/verification/conda-create-native.log) |
| Pip hash锁离线安装 | 17包，使用已有本地wheel，`--no-index --no-deps --require-hashes`，退出0；[记录](../repro/verification/clean-pip-install.log) |
| 隔离源码安装 | `--no-index --no-deps --no-build-isolation -e <ISOLATED_SOURCE>`，0.1.0，退出0；[记录](../repro/verification/clean-project-install.log) |
| 新环境pip check | `No broken requirements found.`，退出0；[记录](../repro/verification/clean-pip-check.log) |
| 新环境锁与原生库核验 | 44个Conda身份、31个distribution版本、4个NumPy文件全部匹配，smoke通过；[记录](../repro/verification/clean-verification.log) |
| 新环境mirrorbot doctor | 退出0；[记录](../repro/verification/clean-doctor.log) |

[完整命令与验证账本](../repro/verification/offline-rebuild.json) 记录实际参数、退出码和耗时；日志中本机位置被替换为角色占位符，并保留原始日志SHA-256与公开副本SHA-256，原始日志仍在本机工作目录。安装缓存和wheel本身未提交，审计期间无网络下载。此处的“新环境”是**同一Windows主机的新prefix**，不等于另一台新电脑验收。

源元数据库存摘要：`7ae91ec8eb96dbc876e37c1ae9f3c77948f442954d3b81c8c8f57c3d06173f05`。Conda锁SHA-256：`67246a68ce6d9a1a30658fe177409b52b51a82fc4cfaf16ab2e2f2b75b2e74ca`；Pip锁SHA-256：`f31fa456851a6e3b1f81c64f39829605d7ac9b7a34c095ab997557a111b08d9f`。逐文件来源与hash见快照和账本。

默认工具沙箱中 Micromamba 的信息/创建调用没有输出进度，创建目标也未出现，已取消；随后在获授权的原生环境以相同离线缓存创建。没有把这一操作环境差异隐藏成第一次就成功，也未以此判定依赖锁本身失效。

## 尚未验证的范围

- 同一Windows主机、现有缓存的恢复，不能替代另一台机器、冷缓存下载、受限网络和未来软件源可用性验证。
- 锁文件不包括系统字体、摄像头驱动、摄像头权限、GPU驱动、MediaPipe模型权重、RDK SDK或机械臂SDK。
- smoke不打开相机、GUI或模型，不证明真人手势、MediaPipe推理质量、BPU加速或硬件控制；应用完整回归和统一协议由5F另行记录。
- RDK使用ARM64镜像、配套Python/runtime和原生库ABI。此Windows锁不能复制到RDK；现场适配见 [RDK路线](RDK_INTEGRATION.md)。
