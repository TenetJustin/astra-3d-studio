# Astra 3D Studio

**用自然语言创建、修改和交付可编辑的三维作品。** 这是一个给 Codex 使用的 Skill。你可以从一句描述、照片、图纸或已有的 Blender 工程开始，让 Codex 建立模型、调整指定部件，再按需导出图片、视频、GLB 或可离线打开的交互网页。

例如，你可以先做一台相机，下一轮只换镜头环的材质，最后用同一个模型做产品展示页。Skill 会引导 Codex 保留原工程、检查改动范围，并重新打开交付文件验证结果。

[安装](#安装) · [试跑示例](#试跑示例) · [常用指令](#常用指令) · [脚本手册](references/commands.md) · [渲染策略](references/render.md)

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

### 按任务准备工具

| 你想做什么 | 运行环境需要什么 |
| --- | --- |
| 试跑下方网页示例、制作 GLB 查看器 | Node.js 18+、npm，以及支持 WebGL 2 的浏览器 |
| 建模、改模、渲染或从 Blender 导出 GLB | 能打开源工程的 [Blender](https://www.blender.org/download/)，通过其内置 Python 执行脚本 |
| 校准图纸、检查场地或比较渲染耗时 | Python 3.9+，可选安装 Shapely 2 做平面拓扑检查 |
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
- **直接调用脚本**时，先阅读[操作手册](references/commands.md)。内置补丁工具覆盖位置、正数缩放和简单材质输入。角色绑定、复杂节点、流体模拟等需要 Codex 根据项目编写专用代码。

## 仓库导航

| 路径 | 内容 |
| --- | --- |
| [SKILL.md](SKILL.md) | Codex 读取的任务选择、制作与验收流程 |
| [scripts/](scripts/) | 工程清点、局部修改、GLB 回读、渲染计时、视频合成和场地校验 |
| [assets/starter/](assets/starter/) | 从 JSON 生成可点选的三维场地 |
| [assets/viewer/](assets/viewer/) | 将自包含的 GLB 打包为交互式 HTML |
| [references/art.md](references/art.md) | 产品、角色、自然景观和建筑的建模与写实检查 |
| [references/flight.md](references/flight.md) | 镜头设计、避碰、动画与成片检查 |
