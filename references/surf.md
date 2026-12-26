# 岩岸涌浪 · 一次求解，多次改稿

从空目录制作一段 5 秒、1024×576、24 fps 的程序化岩岸动画。试一次只改太阳、水色与曝光的任务，再换监听位置或机位。全片由数值场、程序材质和合成拟音生成，无外部素材、音乐或生成式图像。样例独立实现，用于练习[路线选择与测量](routes.md)。未用其他海浪案例的速度估算本机性能。

## 一条命令跑通

在 macOS 或 Linux 上使用原生小端工具链。先检查 [Rust 1.80+](https://www.rust-lang.org/tools/install)、C++17 编译器与链接器（Mac 可用 [Apple 命令行工具](https://developer.apple.com/xcode/resources/)）、[Python 3.9+](https://www.python.org/downloads/)、[NumPy](https://numpy.org/install/)、[Pillow](https://pillow.readthedocs.io/en/stable/installation/basic-installation.html)、带 libx264 和 AAC 的 [FFmpeg 与 ffprobe](https://ffmpeg.org/download.html)。无须 Blender、CUDA 或额外的 Rust 包。脚本不会安装依赖。另在工作盘预留约 2 GiB，若同时做归档、恢复与更多版本，另留空间。

在存放项目的目录中运行，把 SKILL 改为本机仓库路径。脚本只接受新的工作目录。需要约束并行度时修改 THREADS，或用 RUSTC 和 CXX 指定编译器路径。

```sh
SKILL="$HOME/.agents/skills/astra-3d-studio"
THREADS=4 sh "$SKILL/assets/surf/demo.sh" inlet
```

先看 `inlet/surf.mp4` 和 `tide.wav`，再比较 `day` 与 `amber` 两个目录的第 1、41、80、120 帧。后者仅重渲这四帧。两版使用[日光](../assets/surf/look.json)与[低角度光](../assets/surf/amber.json)。`solve.json`、`render.json` 和 `edit.json` 分别记录首次求解、120 帧出图、4 帧改稿的时间、缓存和峰值 RSS。三次任务的范围不同，请勿把时间直接相除当作加速比。编译、验收、拟音及合成另计。

## 小样与改稿

可以先跳过整片，在新项目目录单独执行下面的短测。四个子命令都支持 `--help`。`--native` 让编译器面向构建机优化，复制到别的 CPU 时重新编译。若旧工具链不支持原生参数，省略该选项。向量化由编译器决定，可在 Clang 中用 `-Rpass=loop-vectorize -Rpass=slp-vectorizer` 查看实际应用处。不要把开启编译选项等同于加速。

```sh
S="$SKILL/scripts"
python3 "$S/surf.py" build --out bin
python3 "$S/surf.py" solve --bin bin --grid 256 --frames 48 --fps 24 --seed 42 --threads 2 --out coast
python3 "$S/surf.py" render --bin bin --cache coast --size 768 432 --threads 2 \
    --frames 1 25 48 --diagnostics 1 25 48 --out base
python3 "$S/surf.py" render --bin bin --cache coast --size 768 432 --threads 2 \
    --look "$SKILL/assets/surf/amber.json" --frames 25 --diagnostics 25 --out revision
python3 "$S/surf.py" verify --cache coast --render base --compare revision
python3 "$S/foley.py" coast/events.json --listener 2 1 --yaw 15 --out side.wav
```

每次指定新目录。要交付整片，去掉 render 的 `--frames` 选项以渲染全序列，按[示例脚本](../assets/surf/demo.sh)调用 movie.py 并使帧数、帧率与缓存完全一致。单独补拍可直接指定正序帧号，求解器会保留原始时间线，渲染器会取原上一帧计算运动。此独立渲染器不合并多个目录的清单。Blender 工程继续使用[断点续渲](render-pass.md)。

| 需要改动 | 复用与重做 | 验收 |
| --- | --- | --- |
| 太阳方向、亮度、水色、泡沫呈色、曝光 | 复用场和声音，只改 look 文件并 render | 保持机位和尺寸，逐帧比较几何签名。灯光也会影响 Clay |
| 机位 | 复用场，重做投影、遮挡、着色和运动矢量 | 新机位单独 verify。比较缓存 ID，允许几何签名改变。越出网格将报错 |
| 声音 | 复用事件和画面，只运行 foley.py 与 movie.py | 核对时间、距离、左右、峰值，听碰撞起点。改变机位后按需另调监听点 |
| 求解器、种子、地形、网格、力学参数、时间采样 | 新目录重新 solve，重做受影响产物 | 检查水线与湿痕历史、岩石分流、姿态和声音同步 |

## 把工作流移植到自己的项目

1. **固定求解与时间。** [waves.rs 的场与边界](waves.md)按米、秒输出。第 n 帧时间为 `(n−1)/fps`。通用 [field_cache.py](../scripts/field_cache.py) 的 `seal` 接受目录、规格和可选的逐帧采集函数。规格至少有 schema 为 astra-grid/1、dtype 为 <f4、width、height、frames、fps 及顺序唯一的 fields。加入物理输入摘要、单位、边界、种子和求解器版本。每帧按 H×W×C 连续小端 float32 写盘。`Cache.data(n)` 按摘要验证再用内存映射读取。不要用其他字段布局直接喂给海浪着色器。
2. **测内存与 IO。** 此例的物理帧占 `28 × N²` 字节。448 格的 120 帧约 643 MiB。C++ 同时读取当前与上一帧，用 32×32 像素分块处理可见性，另有顶点、三角形索引与每像素 40 字节的帧缓冲。诊断帧另存完整浮点栅格。按硬件选择[稀疏分块归档](sparse-grid.md)，先恢复再读。求解器用规则网格，分块差分只压缩存储。若每块都变化，跳过空块的收益为零。
3. **从状态计算外观。** 相机 x、y、水平宽度按米，漂移沿 x 轴，单位米每秒。yaw 绕 z 轴转动，tilt 从正俯视开始，角度均用度。光源方位从 +x 向 +y，仰角从地面起算。着色器按折射方向估算水下交点，按 RGB 吸收系数（每米）和光程计算 Beer–Lambert 透射，叠加菲涅耳反射、天空、局部遮挡、浪面散射和近似焦散。湿度改变岩沙颜色与光泽。水深、泡沫与速度来自同一时刻。光只反馈到外观。可用[俯视预览](optics.md)核对 CPU 和 Metal Compute。
4. **派生声音。** 将近岸分成三个声区，按泡沫加权流速、白沫面积与岩石处通量突增生成连续事件和冲击起点。particles 是面积换算的代理量，距离和方向使用三个预设声源，未跟踪单颗水滴。实际粒子或刚体项目可写入真实碰撞冲量、粒数、速度和距离。详见[拟音与声传播](foley.md)。渲染清单绑定原始事件表、缓存和时间线。单独混音保留原表，交付时另检最终 WAV 和 MP4。
5. **核对几何与图像。** 渲染同一网格与深度缓冲，按投影、相机、缓存、时间、尺寸和实际几何采样计算 SHA-256。每帧保存 Beauty 和签名，诊断帧另存以下所有通道的原始数据与预览。`verify` 复核物理源帧、清单、事件和文件摘要。诊断帧还重新计算几何签名，逐像素比对每张 PNG。`--compare` 要求改稿每一帧都在基准中且签名相同。只测了部分帧就只报告这部分。摘要用于发现意外改动，不证明视觉真实性。

| raw-NNNNNN.npy 的通道 | 含义 | PNG 预览 |
| --- | --- | --- |
| 0–2 Beauty | 色调映射后的 sRGB | 根目录，8 位 |
| 3 Clay | 几何法线与主光下的灰模 | 8 位灰度 |
| 4 Depth | 正交相机轴向距离，米 | 33 至 47 米从白到黑 |
| 5–7 Normal | 世界空间单位几何法线 | −1 到 1 映射到 0 到 1 |
| 8–9 Motion Vector | 当前投影减上一时刻投影，像素每帧，右下为正，首帧清零 | Motion 目录，红绿表示 ±24 像素 |

回查上一帧时用当前像素减去运动矢量。水面按流速反推，未标出所有新显露区域。真实泡沫、反射和折射的运动可能不同。不要用已经截断的 PNG 作数值输入。逐帧检查浪缘硬边、泡沫贴片、近处湿痕和四角。用[连续帧检测](visual-check.md)辅助定位闪烁，快速变化的高光需人工复核。该高度场无法呈现翻卷空腔和真实飞沫。低机位特写需要补充独立粒子、体积或三维流体解。

在仓库根目录运行 `python3 -m unittest discover -s tests -v`，确认没有因依赖缺失跳过需要的路线。测试会主动换错深度帧、修改原始几何、损坏物理缓存和改变事件时间线，并要求验证失败。
