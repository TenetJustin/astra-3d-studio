# 岩岸涌浪的第二次着色与时间检查

适用于[原有海浪工程](surf.md)的方形浅水缓存与正交漂移机位。保留原来的主光、曝光、水色参数、相机、位置场、法线和拟音。对同一帧比较受光、折射、泡沫与湿痕。此工具可以独立运行，写实成品仍需参加工作流的独立评审。

## 重建对照

先检查 Python 3.9+、NumPy、Pillow、OpenCV、C++17 工具链、FFmpeg 和 ffprobe。初次制作原始缓存还需要 Rust 1.80+。使用自己从仓库源码编译的本地工具。不要执行来自未知工程的二进制文件。首条命令已有完整原作时省略，输出目录须为新路径。

```sh
S="$HOME/.agents/skills/astra-3d-studio"
THREADS=2 sh "$S/assets/surf/demo.sh" coast
THREADS=2 sh "$S/assets/benchmarks/surf.sh" coast coast-v4
```

[对照脚本](../assets/benchmarks/surf.sh)先校验整个旧版与物理缓存，再对全部 120 帧执行两个步骤。

1. [再着色](../scripts/surf_finish.py)使用原工程的本地栅格器重算可见性。取实际深度重建世界坐标，按原三角面分割计算岩面高度，避免双线性高度插值在干岩上产生薄水层。[材质着色器](../assets/benchmarks/surf_finish.cpp)将阳光按水面法向和折射率射向浅底，在有上限的光照网格上分摊能量。按水深衰减，按折射交点读取底色。岩石与水面分别参与遮光，湿度控制表面光泽和明度。两个交替的流动相位用局部流速驱动泡沫细纹，周围白沫密度影响浑浊和遮盖。输入仍是原始网格，输出只覆盖 Beauty。完整地算一遍原始可见性可以复核签名，代价是原材质也会计算一遍。
2. [时间采样](../scripts/surf_finish_temporal.py)基于正交机位的匀速漂移，按世界静止点的解析位移对齐前后最多各两帧。[抗锯齿代码](../assets/benchmarks/surf_temporal.cpp)按中心与附近四点的色差降低失配样本权重，减少波峰、高光和遮挡处拖影。只取未滤波原帧，首尾按现有样本处理。该方法适合岸岩等静止表面。快速流体与新露出的纹理仍需观察。再用独立光流在相同有效像素上比较局部残差。

保留 `before.mp4` 和 `after.mp4` 用于原速审片。主对照帧是第 80 帧，留出的复核帧是第 109 帧。比较 `before.png` 与 `after.png`，再比较 `holdout-before.png` 与 `holdout.png`。着色后和时间处理后的序列分别在 `new`、`stabilized`。单独测一次再着色可运行以下命令。

```sh
python3 "$S/scripts/surf_finish.py" --baseline coast/day --cache coast/cache \
    --bin coast/bin --threads 2 --frames 41 80 --out coast-study
python3 "$S/scripts/surf.py" verify --cache coast/cache --render coast/day --compare coast-study
```

仅连续全片可做时间处理。若用户选择其他年份的基线或其他平台的编译器，应在同一设备上重新生成两版与缓存。原栅格器的二进制摘要、缓存、时间或几何签名不符时停止。改机位、改光源或另选镜头时，先用原版 `surf.py render` 生成这一版的对照，不可混用原来的逐帧记录。

## 检查什么

[比较程序](../scripts/surf_finish_compare.py)输出 `metrics.json`。逐帧复核几何摘要，在 1、41、80、120 四帧由浮点原件重算签名并检查五通道。另存的 `grid-deltas.json` 逐帧搜索全部固定网格柱顶的最大相邻高差，`trace.json` 绑定物理索引并取岩石、破浪区、沙滩和来浪区四个位置，不能解释成跟踪单颗水滴。两段 MP4 要求 1024×576、24 fps、120 帧、5 秒，解码音频为相同的 PCM。编解码器或音频有变化时须另查音画同步。报告的 RSS 按命令分开，时长包含各步自身的校验与编译，排除音视频编码。实际 Blender 和系统内存压力需要另测。

取左侧岩石 54×44 像素小块，左上角为 (134, 211)。按[光流检查](visual-check.md)比较相邻帧对齐后的亮度残差，记录覆盖不足的时刻、每帧第 95 百分位和跨时间中位数。各次前后对照只在各自成对有效区域上计算。水花可能挡住岩石，不能把这个局部指标推及全片，更不能用它自动判定摄影质量。

实拍对照可看 [Santa Cruz 浪头](https://commons.wikimedia.org/wiki/File:Big_wave_breaking_in_Santa_Cruz.jpg)的白沫暖面、阴影冷面与明暗过渡，以及 [Porto Covo 海面](https://commons.wikimedia.org/wiki/File:Porto_Covo_Outubro_2014-3.jpg)的水色层次。景别、天气、光向和机位不同，仅对照材质特征。代码和作品没有嵌入这些照片。

此算例使用高度场，浪卷空腔、真实飞沫轨迹和多重散射均未求解。焦散使用局部水深近似折射交点，水下侧壁遮挡仍可能偏差。正交抗锯齿使用显示编码后的局部相近样本，不能替代长曝光物理积分。持久缓存不复制，逐帧读取当前与上一时刻，焦散网格最多 1360² 个 float32，时间处理保留最多五张 RGB 帧。Mac 统一内存上先跑两帧试片，按实机压力配置线程数与并发量。
