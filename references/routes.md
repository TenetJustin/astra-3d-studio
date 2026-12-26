# 选择技术路线，实测首版与改稿成本

先写清最难的画面和最可能的改动。例如浪花镜头要保住薄水层、破碎前缘、泡沫随流动的寿命，导演第二天可能只改夕阳角度。挑同一小段里最难的近景和一段常态运动，固定时长、分辨率、相机、色彩、种子和可接受误差。留一段未参与调参的素材复验。以下选择都是试验起点，实际项目需要测量。

| 路线 | 优先试用的条件 | 先验证 |
|---|---|---|
| Blender、Geometry Nodes、Cycles | 需要可编辑场景、角色绑定、摄影机、材质和多次改稿 | 先以原生工具建立基准。看求值、细分、烘焙、着色各占多少，测试 CPU 与 Metal 的同画质样片 |
| Rust | 自定义求解、空间索引、粒子生命周期、增量缓存 | 先保留单线程参考解。用连续数组、互不重叠的块和固定归并顺序，复查守恒量、边界和确定性 |
| C++17 | 已有原生库、自定义光栅化、采样、CPU 着色 | 按图块切任务，线程私有累积再合并。用编译器向量化报告和轮廓分析确认热点，验证分块接缝与精度 |
| Metal Compute | 大批规则网格、局部模板运算、可同时更新的独立像素或粒子 | 用 CPU 小样对照。按实际管线的线程执行宽度与线程组上限试分块。计入编译、编码、同步、回读和写盘，等 GPU 完成再停表 |
| 混合 | 求解贵、摄影与材质改动频繁，不同阶段各有成熟实现 | 例如 Rust 求解并分块存场，C++ 着色，Python/NumPy 只调度和校验。也可交给 Blender 合成。先测跨语言复制、文件格式与重新载入成本 |

选择依据是交付质量、可修改性、占用和总工时。单张图或一次简单改色通常先沿用现有工具。若新方案首次多用 `B` 秒，每轮能省 `D` 秒，只有在 `D > 0` 且预计修改次数超过 `B / D` 时，节约的计算时间才抵消首版差额。开发维护、人工修补时间另计。

## M5 24 GB 的安排

1. 用[试拍检查](take.md)确认实际机器、原生 arm64 工具链、Blender 版本、Metal 设备和磁盘。24 GB 是共享容量。系统、CPU 工作集、GPU 资源、合成与编码都会占用。先单进程跑代表性连续片段，在活动监视器观察内存压力、交换增量与持续负载。已有[测时](render.md)只覆盖其中列明的场景。
2. 先测单线程，再逐步增加工作线程，观察吞吐与带宽饱和点。让一个层级负责并行，避免 Python 多进程、NumPy 底层线程库和 C++ 线程池同时开满。粒子或像素的同类属性连续存放，便于 arm64 SIMD。单独验证半精度、近似函数及浮点归并顺序对结果的影响。
3. 优先把能持续驻留的数据留在 GPU。共享缓冲区仍要协调读写，使用少量轮转缓冲，在复用前等上次写入完成。避免多份场景抢同一块统一内存。比较 Metal Compute、Cycles Metal 和 CPU 时分别计入相同边界的工作，不把一个核函数的时间直接与完整渲染比较。
4. 只为有活动的体素、浪尖或碰撞区分配高密数据。按邻域半径、速度和时间步留边界，跨块交换边缘，跨帧保留历史。全局压力求解、长距离阴影与反射需统一处理。用小场景全量解验证稀疏近似。连续帧流式写盘，限制解码队列，记录断点、单位、轴向、采样时间和格式版本。
5. 分离几何、求解、着色与编码缓存。仅改光照时验证场数据摘要不变。改变边界、时间步、碰撞或种子时，从最早失效的检查点重算。读取旧缓存和保存新帧的成本都计入改稿。

## 本机实测

`scripts/benchmark.py` 使用 Python 3.9 及以上标准库。只在 `run` 中执行明确写在首个独立 `--` 后的一条命令，参数原样传递，不调用 shell，不从报告执行命令。子进程沿用当前目录、权限、环境和终端。仅运行可信程序，命令行和报告不放密钥。以下在空的项目工作目录比较两档采样，要求能运行 Blender，改稿拼图还需 Pillow。

```sh
SKILL="$HOME/.agents/skills/astra-3d-studio"
BENCH="$SKILL/scripts/benchmark.py"
BLENDER=blender
for S in 4 8; do
  python3 "$BENCH" run --case vase-v1 --route "cycles-$S" --stage build \
    --spec "$SKILL/assets/geometry.json" --input "$SKILL/scripts/studio.py" \
    --artifact "base-$S/views/material-3quarter.png" --out "base-$S.json" -- \
    python3 "$SKILL/scripts/studio.py" "$SKILL/assets/geometry.json" --blender "$BLENDER" \
    --out "base-$S" --size 384 --samples "$S" --views 3quarter --modes material
  python3 "$BENCH" run --case vase-v1 --route "cycles-$S" --stage edit \
    --spec "$SKILL/assets/vase-patch.json" --input "base-$S/model.blend" \
    --artifact "edit-$S/views/material-3quarter.png" --out "edit-$S.json" -- \
    python3 "$SKILL/scripts/studio.py" "base-$S/model.blend" --blender "$BLENDER" \
    --out "edit-$S" --size 384 --samples "$S" --views 3quarter --modes material \
    --patch "$SKILL/assets/vase-patch.json" --by-id
done
python3 "$BENCH" compare base-4.json base-8.json --out build-cost.json
python3 "$BENCH" compare edit-4.json edit-8.json --out edit-cost.json
```

- `--case` 和 `--stage` 必须配对。建议两边给同一个 `--spec FILE`，写清共同任务、质量标准和版本，工具核对文件摘要。省略时只核对案例名与阶段。不同实现的代码、配置、输入和产物可重复指定 `--input FILE` 与 `--artifact FILE`，记录 SHA-256。记录编译器版本和优化选项，约定是否将编译计入首版。
- 有独立缓存时在分隔符前加 `--cache DIR`。每条路线使用自己的目录，改稿沿用该路线的缓存。报告放在缓存外。前后按普通文件路径累加逻辑字节，稀疏洞计入，同一硬链接的多个路径分别计入，跳过内部符号链接。路径不存在时记 0，未指定时为 `null`。差值可为负，不代表物理占用、写入量或峰值。
- `wall_s` 是启动命令到退出的墙钟秒数，含命令自己的加载和保存，排除包装器的哈希与目录统计。命令需等所有任务完成。输入哈希可能预热文件缓存。区分首次和稳态，交替运行两方案多轮，报告中位数、慢样本和异常原因。
- `peak_rss_bytes` 来自对直接子进程的 `wait4`。Linux 将 `ru_maxrss` 的 KiB 乘 1024，macOS 直接使用字节。系统可能纳入该进程已等待的后代高水位。它没有对并行进程同时求和，也不能测出 GPU 独立用量或系统统一内存峰值。无法获取时记 `null`。必要时单独包住求解器和渲染器，并对照系统监控。
- 每次使用新报告路径。命令非零退出记为 `failed`，命令成功却缺少所声明的产物或质量记录时记为 `incomplete`，均不能参与比较。报告记录平台、部分线程配置和显式参数。`host_metadata_equal` 只比较已采集的元数据，不能证明同一台机器或同等温度和负载。

## 质量证据与匿名评审

运行时可在分隔符前给 `--quality FILE`，命令结束后读取。稍后完成[匿名对照](blind-pair.md)时，导演核对随机映射与原图摘要，保留原始意见，再为两条路线分别整理同一评估方案的 JSON。下面仅为字段示例，数值不能作为实测或审片记录。

```json
{
  "protocol": "vase-holdout-v1",
  "metrics": {"edge_error_px": 1.2},
  "blind": [{"judge": "J1", "label": "X", "score": 4, "note": "瓶口高光连续"}]
}
```

`metrics` 与 `blind` 至少提供一项。指标使用有限数值，名称带单位，在评估方案中写清真值、帧号、裁切、方向和误差定义。盲评采用预先约定的 1 至 5 分，每名评审每条路线一条记录。原始评审只有偏好票时保留原票，不擅自换算分数。评审后绑定已拍图像时使用以下命令。

```sh
python3 "$BENCH" assess base-4.json --quality q4.json --out reviewed-4.json
python3 "$BENCH" assess base-8.json --quality q8.json --out reviewed-8.json
python3 "$BENCH" compare reviewed-4.json reviewed-8.json --out reviewed-cost.json
```

`assess` 要求原记录至少绑定一个 `--artifact` 并复核文件未变，不重跑命令。`compare` 读取已有报告并绑定其摘要，不会打开报告中列出的源文件或运行程序。差值统一为 B 减 A。不同评估方案不计算质量差。缺失指标、同名评审缺席或两边匿名标签相同时对应差值为 `null`。保留分歧，并以原尺寸画面、正常速度连续片段和项目要求判断。工具不自动宣布优胜。

在仓库根目录运行 `python3 -m unittest discover -s tests -p 'test_benchmark.py' -v` 复测。
