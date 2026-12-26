# 用同一组机位检查改稿

适合比较两个版本的静态外形和表面。比如“只加长帽檐”，先从侧面看伸出量，再从正面和顶面确认帽宽与中心线，从后面看本该保持不变的帽带。最后检查帽檐在脸上投下的新阴影。

## 先拍基准，再按原机位复拍

使用能正确打开工程、支持 AgX 和 Cycles 的 Blender。以下命令从项目工作目录运行，`SKILL` 指向技能目录。每次指定新的输出目录。渲染用独立后台进程，关闭脚本自动执行，不保存对源文件的任何改动。先检查第三方素材、驱动、外链和模拟缓存是否可信并可用。

```sh
SKILL="$HOME/.agents/skills/astra-3d-studio"
BLENDER=blender
"$BLENDER" -b --factory-startup --disable-autoexec source.blend --python-exit-code 1 \
  -P "$SKILL/scripts/render_views.py" -- --out before --size 512 --samples 8
"$BLENDER" -b --factory-startup --disable-autoexec revision.blend --python-exit-code 1 \
  -P "$SKILL/scripts/render_views.py" -- --out after --match before/manifest.json
python3 "$SKILL/scripts/compare_views.py" before after --out comparison.png
```

最后一条命令使用普通 Python 环境中的 Pillow 9.1 及以上版本，可在虚拟环境中用 `python3 -m pip install "Pillow>=9.1"` 安装。没有 Pillow 时可直接打开两组同名 PNG 对看。拼图默认每格最多 288 像素，传 `--tile 512` 可放大检查。拼图与源图均避免覆盖旧文件。

| 基准参数 | 用法 |
|---|---|
| `--views front side back 3quarter top` | 默认全部。以世界 Z 为上，正面从 −Y 看，侧面从 +X 看，背面从 +Y 看，斜上方从右前看，顶视从 +Z 看。可只选 `--views front side` |
| `--modes material clay wire` | 默认全部。依次检查对象材质、统一灰色表面、三角线框。可只选 `--modes clay` |
| `--focus Cap` | 按精确对象名的求值包围盒取景，保留周围遮挡。默认用当前视图层几何体的整体范围。大地面、远处物件或离散实例可能让主体过小 |
| `--frame 12` | 选定一个整数帧。默认取工程当前帧。动态变形与模拟先检查缓存 |
| `--size 512 --samples 8` | 正方形像素边长，偶数 16 至 8192。采样 1 至 4096。先以 256 像素、4 采样检查取景 |
| `--match before/manifest.json` | 复用基准的正交机位中心、尺度、帧、模式、视图、取景对象名、分辨率、采样及转台帧数。只与 `--out` 同用，需使用可信清单 |

固定相机可把移动或尺寸变化留在画面中。若新版越界裁切，保留这份证据，再为两版统一重设宽一些的构图。清单中的 `camera` 是实际取景基准，`current_bounds` 是当前模型单独计算的取景范围，`files` 中记录各图机位矩阵、写盘耗时及 SHA-256。只在全部渲染结束时写清单，缺清单的目录按未完成处理。

## 如何读图

- 拼图按列排列视角，每种模式各有原版（Before）、改版（After）和差异（Diff ×4）三行。差异图把两张显示用 PNG 的 RGB 通道绝对差放大四倍并截断到白色。黑色表示像素相同。小图缩放会掩盖微小误差，关键区域需看原尺寸文件，如 `before/clay-side.png` 与 `after/clay-side.png`。
- 脚本核对 Blender 版本、设置、相机、静帧尺寸与摘要。亮斑也可能来自阴影、反射、降采样或路径追踪噪声。结合对象清单、几何测量和原场景渲染判断，拼图本身不给出合格结论。遮挡面和背光细节仍需加拍。
- 工具使用 Cycles CPU、固定种子、AgX、sRGB、固定摄影棚光与正交相机，关闭降噪、运动模糊、合成器与视频序列。材质模式使用对象材质，原场景灯光、视图层材质覆盖与后期效果需另行核验。灰模和线框会覆盖透明等材质效果。
- 为看清控制网，`wire` 拍摄期间会临时关闭本地对象渲染修改器栈末尾的一个表面细分（Subdivision Surface），清单的 `wire_disabled_subdivision` 记录对象与修改器名。完成线框拍摄后恢复。线框展示着色器看到的三角边，轮廓可能与细分后不同。检查原始四边面、布线和法线需回到源网格。
- 自动取景基于当前帧视口求值的网格、曲线、文字、曲面和融球。隐藏状态、仅渲染时启用的修改器、实例、毛发与体积可能造成取景偏差。两次尽量使用相同环境、场景、视图层、资源和脚本版本。外部贴图、缓存和设备差异需另外记录。

## 可选转台

```sh
"$BLENDER" -b --factory-startup --disable-autoexec revision.blend --python-exit-code 1 \
  -P "$SKILL/scripts/render_views.py" -- --out spin --views 3quarter --modes material --orbit 48
python3 "$SKILL/scripts/movie.py" spin/orbit turntable.mp4 --count 48 --fps 24
```

`--orbit` 默认为 0。启用时接受 2 至 3600 帧，在静帧外额外渲染指定数量的原材质转台图，从 `orbit/frame-000001.png` 开始，不重复终点。镜头围绕静止的模型转一圈，源工程时间保持不变。上例需 FFmpeg 和 ffprobe，生成 2 秒的检查片。动作验收另按[命令手册](commands.md)取时间序列。

## 复测

在技能仓库根目录执行 `python3 -m unittest discover -s tests -p 'test_views.py' -v`。示例由临时工程生成。测试读取环境变量 `BLENDER` 或 PATH 中的 blender。缺少依赖时相关测试会显示跳过。
