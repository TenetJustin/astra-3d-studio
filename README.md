# Astra 3D Studio 4.0

**用自然语言创建、修改和交付可编辑的三维作品。** 这是一个给 Codex 使用的 Skill。你可以从一句描述、照片、图纸或已有的 Blender 工程开始，让 Codex 建立模型、调整指定部件，再按需导出图片、视频、GLB 或可离线打开的交互网页。

例如，你可以先做一台相机，下一轮只换镜头环的材质，最后用同一个模型做产品展示页。Skill 会引导 Codex 保留原工程、检查改动范围，并重新打开交付文件验证结果。

[安装](#安装) · [试跑示例](#试跑示例) · [常用指令](#常用指令) · [脚本手册](references/commands.md) · [渲染策略](references/render.md)

## 4.0 按证据推进制作

> 用 $astra-3d-studio 做一段茶壶倒水的写实特写。目标设备是 M5 24 GB。先看参考和壶口轮廓，测壶嘴、液面及倒影。沿途检查水流与动作，先给我看最难的一秒和一个备用角度。保留执行记录与未验证项。

[从任务到交付](references/workflow.md) · [按题材选检查点](references/criteria.md) · [三组作品对照与限制](references/benchmarks.md)

| 使用场景 | 4.0 工具 |
|---|---|
| 摄影、动画、可编辑资产、交互原型 | [冻结项目要求](assets/workflow/brief.json)，实际执行、判退、续作和离线进度页 |
| 设备和画面预算 | [测量直接可见面积](scripts/focus.py)，保护指定主体，以本机试渲和内存压力安排批次 |
| 产品与静物 | [材质和摄影棚](references/finish.md)，物理尺度的釉面、陶胎、金属和多角度检查 |
| 真实场景 | [幕墙、道路与海岸](references/district-finish.md)，保留地图依据和表现假设 |
| 动画与自然现象 | [基于同一物理缓存的画面与时间检查](references/surf-finish.md)，逐帧检查轨迹和成片解码 |

无需迁移旧工程。新流程以一个镜头或资产为单位，项目保存在仓库外。Python 3.9+，检查图像需 Pillow。Blender、FFmpeg 和签署工具按工作类型选用。运行以下命令只创建制作记录，不会安装软件、下载参考或执行项目内命令。

```sh
python3 scripts/workflow.py start ../ceramic-job --brief assets/workflow/brief.json
python3 scripts/workflow.py status ../ceramic-job --html ../ceramic-job/progress.html
```

独立评审需要真实观察。预览无需配置签署，正式签署包由外部保存的项目指纹和审查身份共同约束。Skill 无法控制绕开脚本的手工操作，技术通过也不能证明画面达到摄影水平。

## 3.2 城市、校园和航拍

**先沿镜头走一遍，再决定精建哪些楼。** 支持 OpenCities、本地 OSM XML、GeoJSON、地形格网与分类点云。将场景分块，按航线选择细节、预载并回收。可以单独替换地标，检查改动涉及的区块，再把指定时刻导出为可编辑的 Blender 工程。原有 Skill 名称、建模、模拟、渲染与网页入口保持不变。

> $astra-3d-studio 在 M5 24 GB 上制作这片街区的可编辑模型。先从数据核实地标位置、高度和来源，用一次航拍和一次地面穿行检查天际线、入口和架空通道。比较 64 米和 128 米分块，按实测内存和画质选方案。先交互预览，再把最难的机位导出到 Blender，明确哪些立面和高度仍是推断。

| 目标 | 操作 |
| --- | --- |
| 先用自带公园检查低飞和架空层 | [分块、预算、两种网页与航拍预览](references/city.md) · [路线](assets/city/park-route.json) · [单体改稿](assets/city/loft.json) |
| 用自己的数据建城 | [地图及 OpenCities 导入](references/city-import.md) · [高程和点云校准](references/city-survey.md) |
| 只把镜头需要的部分交给 Blender | [机位、地形、分段楼体、材质与阵列](references/city-blender.md) |
| 本机对比与经验复用 | [分块对照脚本](assets/city/compare.sh) · [记录与召回](references/city-lessons.md) |

在仓库根目录运行以下命令可直接检查原版公园的镜头路径。使用 Python 3.9+ 标准库，输出目录要是新路径。网页预览、地图导入和 Blender 分别按需准备依赖。

```sh
python3 scripts/city.py build assets/starter/site.json --tile 32 --strict \
  --route assets/city/park-route.json --landmark assets/city/loft.json --out park-pack
python3 scripts/city.py verify park-pack --strict
```

在已装好 starter 的 npm 依赖后，运行 `node assets/starter/city-build.mjs park-pack --out park.html`。香港测试的 [21 秒航线](assets/city/harbour-route.json)与[复现说明](references/city.md)也已提供。仓库未内置真实地区的地图或图像。

## 3.1 模拟与改稿

**同一阵浪，换一次光。** 内置一个可以独立跑通的[岩岸涌浪项目](references/surf.md)。Rust 计算水面与退水后的湿痕，C++ 从同一份几何输出五个通道，Python 从流速、白沫和撞击事件生成双声道拟音。改夕阳、吸收系数、镜头或监听位置时，复用原来的水面运动。

![用项目求解器和渲染器生成的岩岸涌浪第 41 帧](assets/surf/preview.png)

> $astra-3d-studio 在我的 M5 24 GB 上，用岩岸项目先试最难的浪头。比较 CPU 线程数，核对 Metal 预览，保留第一次求解。只改太阳高度和水色，用四帧原尺寸图与几何签名核对改动，再用同一份事件表调整听音位置。告诉我画质短板、耗时、内存和缓存的实测范围。

| 目标 | 使用说明 |
| --- | --- |
| 在 Blender、Rust、C++、Metal Compute 和混合流程中选择 | [选型、M5 内存与实测工具](references/routes.md) |
| 一条命令制作 5 秒有声样片，再改四张关键帧 | [运行和验收](references/surf.md) · [浅水模型](references/waves.md) |
| 只改变一个环节 | [压缩和恢复物理缓存](references/sparse-grid.md) · [俯视光学预览](references/optics.md) · [同步拟音](references/foley.md) |

以上模块按需加载。普通 Blender、交互网页和旧工程无需安装 Rust 或 C++ 工具链。升级方式见[安装](#安装)。

## 3.0 影片流程

**新影片从最难的一小段开始。** 先看机位、实拍与光线，再测一段连续动作。样片认可后只渲缺帧。保留原有建模、场地、交互和视频入口，旧工程无需迁移。详见[更新和测试](CHANGELOG.md)。

> $astra-3d-studio 在我的 M5 24 GB 上做 15 秒 1080p60 单镜头。先按参考确定构图和光线，让两个候选竞争同一关键画面。我选定方向后再动画。试一帧后等我确认短测预算。用普通段和最难动作估时，检查支点和闪烁，先给 30 fps 预览，保留原帧补齐 60 fps。剩余时间不足先告诉我能保住画质的片长。

| 需求 | 入口 |
| --- | --- |
| 逐秒动作、参考和拍摄约定 | [导演流程与第一人称模板](references/director.md) · [来源表](assets/sources.csv) |
| 在 Mac 核对 Metal，计算剩余帧与预算 | [试拍、审片和分批执行](references/take.md) · [配置](assets/take.json) |
| 原场景渲染、中断后继续 | [原机位渲染](references/render-pass.md) |
| 对照实拍、定位纹理闪烁与角色滑动 | [亮度、色偏和光流](references/visual-check.md) · [逐帧接触检查](references/motion.md) |
| 比较两个匿名候选和反转左右 | [盲评包](references/blind-pair.md) |
| 不用外部模型试跑 | [机械星仪示例](references/take.md#5无素材演练) |

在仓库根目录可先运行 `python3 scripts/take.py plan assets/take.json --hours 8`。这一步不会开渲。示例给出每帧 24 秒的时间上限，实际速度由本机试拍决定。

## 可编辑建模快速上手

继续使用 `$astra-3d-studio`。已有项目不需要迁移。旧的对象名补丁、场地模板、视频工具、设备测试和逐镜验收仍可用。[版本说明与测试方法](CHANGELOG.md)

**试一次只改釉色的任务**。在 Codex 发送下面的指令，验证同一个模型能否反复修改。

> $astra-3d-studio 用内置 geometry.json 制作青瓷花瓶。按 vase-patch.json 只调整釉面颜色和粗糙度，保留金边、底圈、形状和相机。生成五个角度的材质、白模和线框对照图，检查几何、UV 与 GLB 回读。看完图再说明修改是否符合要求。交付两版 Blender 工程和新版 GLB。

也可以在独立工作目录运行下方命令。需要 Blender、Python 和 Pillow 9.1+。完整参数见[组合工作流](references/studio.md)。

```sh
SKILL="$HOME/.agents/skills/astra-3d-studio"
python3 "$SKILL/scripts/studio.py" "$SKILL/assets/geometry.json" \
  --out vase-check --by-id --patch "$SKILL/assets/vase-patch.json" \
  --require-closed --require-uv --require-material --size 256 --samples 4 --glb
```

先看 `vase-check/comparison.png`。上面两排显示青色和蓝色釉面，下一排显示放大的像素差异。白模和线框可以帮助发现意外的形状变化。新模型保存在 `edit/revision.blend`，通过回读的 GLB 在 `export/scene.glb`。技术检查与视觉结论分开记录。

| 想做什么 | 使用哪些工具 |
| --- | --- |
| 从毫米剖面建立带内壁、UV 和分区材质的旋转体 | [geometry.py 与网格检查](references/geometry.md) |
| 调整修改器、节点输入、表情、姿态、镜头或灯光 | [scene.py 参数与改动范围](references/parameters.md) |
| 同机位比较新旧版本，制作转台视频 | [多视角、灰模、线框与差异图](references/views.md) |
| 验证 GLB 中的部件、材质、形态键、骨骼和动作 | [导出覆盖范围与限制](references/export.md) |
| 在离线网页切换动作、拖动时间轴和调整形态权重 | [GLB 查看器](references/commands.md#离线网页与网站) |

## 写实任务

从[写实流程](references/realism.md)选择最难的近景和动作，先看实拍依据、原生裁切和另一机位，再决定是否批渲。用[逐镜检查](references/commands.md#逐镜记录)区分技术与视觉结论，核实每个镜头的证据。检查器不能自动判断画面是否写实。

> $astra-3d-studio 请按原机位重做这段画面。保留原时间线和曝光，找出最先暴露模型感的细节。先做同机位样片，换角度检查副作用，保留新旧对照和未通过项。

## 安装

在运行 Codex 的电脑上执行以下命令。下面采用 macOS 或 Linux 的终端语法。

```sh
mkdir -p "$HOME/.agents/skills"
git clone https://github.com/TenetJustin/astra-3d-studio.git "$HOME/.agents/skills/astra-3d-studio"
```

也可以点击 GitHub 的 **Code → Download ZIP**，解压后将文件夹改名为 `astra-3d-studio`，放到用户目录下的 `.agents/skills/`。只想在一个项目中使用时，放到该项目根目录的 `.agents/skills/` 即可。

确认 `astra-3d-studio/SKILL.md` 直接位于技能目录内。打开 Codex，在项目对话里输入 `$astra-3d-studio` 选中它。若列表还没刷新，重启 Codex。安装步骤不需要在 Blender 的插件面板中操作。

已经通过 Git 安装的用户可在技能目录运行 `git status --short`，确认本地改动已妥善保留，再运行 `git pull --ff-only`。ZIP 安装请先备份本地修改再更新整个技能目录，保留同目录的脚本依赖。项目工程单独存放。

### 按任务准备工具

| 你想做什么 | 运行环境需要什么 |
| --- | --- |
| 城市分块、地形校准与经验记录 | Python 3.9+。原始地图导入另需 Shapely 2 和 GEOS 3.11+，WebGL 巡检复用 starter 的 npm 依赖 |
| 试跑下方网页示例、制作 GLB 查看器 | Node.js 18+、npm，以及支持 WebGL 2 的浏览器 |
| 建模、改模、渲染或从 Blender 导出 GLB | 能打开源工程的 [Blender](https://www.blender.org/download/)，通过其内置 Python 执行脚本 |
| 组合工作流、同机位对照拼图 | Python 3.9+ 与 Blender，拼图需在普通 Python 环境中安装 Pillow 9.1+。已用 Blender 4.3.2 测试 |
| 匿名对照、实拍测量、光流检查 | 分别按需准备 Pillow、NumPy、OpenCV。与渲染器的内置 Python 分开，详见[画面检查](references/visual-check.md) |
| 校准图纸、检查场地或比较渲染耗时 | Python 3.9+，可选安装 Shapely 2 做平面拓扑检查 |
| 独立海浪样例 | Rust 1.80+、C++17、Python 3.9+、NumPy、Pillow、FFmpeg 和 ffprobe。可选 Metal 预览另需 macOS、Swift 编译器和 Apple SDK |
| 把连续 PNG 帧合成为 MP4 | Python 3.9+、带 libx264 的 FFmpeg 和 ffprobe |

工具要装在**实际执行任务的机器**上。使用云端 Codex 时，本机的 Blender、文件和 GPU 不会自动共享到云端。首次构建网页通常需要联网下载 npm 依赖，生成的单文件 HTML 可以离线打开。

## 试跑示例

仓库提供了一个虚构的滨水公园。没有自己的模型、没有安装 Blender，也可以用它试跑。

**在 Codex 中**，打开一个空项目，发送下面这段话。

> $astra-3d-studio 请复制自带的 assets/starter 到当前项目的 park-demo 目录，用示例数据生成滨水公园的交互式单文件 HTML。运行庭院开口测试，检查能否点选建筑、切换俯视和复位。保留可编辑的 site.json，告诉我网页保存在哪里。

打开生成的 `park-demo/index.html`，拖动旋转、滚轮缩放，点选「庭院展馆」查看高度和依据。然后继续发送第二条指令，测试局部修改。

> 只把庭院展馆从 11 米加高到 15 米，保留中庭开口、其他建筑和树的位置。另存为新版，重新构建网页，并说明哪些数据变了。

<details>
<summary>也可以在终端直接运行示例</summary>

在一个尚无 `park-demo` 子目录的工作目录中执行。若使用项目级安装，请相应修改第一行路径。

```sh
SKILL="$HOME/.agents/skills/astra-3d-studio"
cp -R "$SKILL/assets/starter" ./park-demo
cd park-demo
npm ci --ignore-scripts
npm test
npm run build
```

成功时输出 `index.html`。修改 [site.json](assets/starter/site.json) 的副本后再次执行 `npm run build`。实际项目可参考[场地数据说明](references/starter.md)替换边界、道路、水域、建筑和植被。

</details>

## 常用指令

说明**素材、要改的部分、需要保留的部分和交付格式**，通常就能开始。将下列文件名替换为项目中的真实路径。

### 从参考图建模

> $astra-3d-studio 参考 front.jpg 和 side.jpg，制作一台宽 140 毫米的复古相机。机身、对焦环、镜片和快门分件建模。先做正面、侧面和背面预览，注明看不到的部分如何推断，保留可编辑的 .blend 工程。

### 只改一个部件

> $astra-3d-studio 打开 camera.blend，只把对焦环改成拉丝黄铜。保持机身、几何、相机和灯光不变。另存新版，导出同机位对照图和 GLB，重新导入检查材质。

### 制作交互网页

> $astra-3d-studio 将 product.glb 做成单个离线 HTML，支持拖动、缩放、自动旋转和复位。用手机竖屏尺寸检查布局，说明哪些操作已经实测。

### 制作视频并控制渲染成本

> $astra-3d-studio 基于 scene.blend 制作 10 秒、24 fps 的产品环绕视频。先用低分辨率预演镜头，比较 CPU 和可用 GPU 的首帧及后续耗时。保留工程与帧序列，交付 1080p MP4，检查总帧数和播放时长。

## 选择合适的工作流

- **需要反复改模**时，保留原生工程和外部贴图。GLB 适合交换和展示，部分 Blender 节点、修改器和驱动无法完整迁移。
- **从实景或历史资料复原**时，按对象区分有证据的细节和推断。单张照片不能确定所有尺寸和背面结构。参见[空间基准](references/survey.md)与[场地建模](references/modeling.md)。
- **设备资源有限**时，先检查构图，再用最终分辨率试渲关键区域。批量任务按代表帧估算时间和存储，云端 GPU 需另行配置。参见[设备与预算](references/render.md)。
- **直接调用脚本**时，先阅读[操作手册](references/commands.md)。内置补丁提供[限定参数](references/parameters.md)的编辑。新建角色绑定、复杂节点、流体模拟等需要 Codex 根据项目编写专用代码。

## 仓库导航

| 路径 | 内容 |
| --- | --- |
| [SKILL.md](SKILL.md) | Codex 读取的任务选择、制作与验收流程 |
| [scripts/](scripts/) | 工程清点、局部修改、GLB 回读、渲染计时、视频合成和场地校验 |
| [assets/starter/](assets/starter/) | 从 JSON 生成可点选的三维场地 |
| [assets/viewer/](assets/viewer/) | 将自包含的 GLB 打包为交互式 HTML |
| [references/art.md](references/art.md) | 产品、角色、自然景观和建筑的建模与写实检查 |
| [references/flight.md](references/flight.md) | 镜头设计、避碰、动画与成片检查 |
