# 操作手册

4.0 正式制作先按[项目执行与复验](workflow.md)建立记录，再由各阶段调用下列工具。[题材验收条件](criteria.md) · [同机位基准](benchmarks.md)

在项目副本中运行。将 SKILL 设为实际的技能目录，BLENDER 设为匹配工程的可执行文件。macOS 常见路径为 /Applications/Blender.app/Contents/MacOS/Blender。不要在技能目录存放项目数据。查看器和地点模板需要 Node 与 npm，合成需要 FFmpeg 与 ffprobe。

## 选择入口

- 一次完成几何检查、复拍和交付，请看[组合工作流](studio.md)。只运行某一步时沿用本页命令。
- [按剖面建模及检查 UV](geometry.md) · [参数与作用范围](parameters.md) · [五视角、差异图和转台](views.md) · [导出与回读](export.md)

- [原机位试拍与预算](take.md) · [续渲](render-pass.md) · [匿名评审](blind-pair.md) · [动作](motion.md) · [实拍和闪烁](visual-check.md)

- [技术选型和改稿测时](routes.md) · [海浪项目](surf.md) · [数值场](waves.md) · [分块归档](sparse-grid.md) · [Metal 预览](optics.md) · [拟音](foley.md)

- [城市分块、航拍与地面巡检](city.md) · [地图导入](city-import.md) · [高程与点云](city-survey.md) · [Blender 单步工程](city-blender.md) · [本地经验](city-lessons.md)

## 检查与修改

先核实文件版本、外链路径、合成器写出节点、插件和驱动。关闭自动执行可能影响依赖脚本的项目，需单独检查。默认操作当前场景，使用新输出目录。复杂绑定或库覆盖先写任务专用脚本。

```sh
SKILL="$HOME/.agents/skills/astra-3d-studio"
BLENDER=blender
"$BLENDER" -b --factory-startup --disable-autoexec source.blend --python-exit-code 1 -P "$SKILL/scripts/scene.py" -- --out audit-v1
```

读取 inventory.json 的对象名、层级、单位、修改器、世界矩阵、材质槽和外链。依据用户要求写 patch.json，样例如下。颜色为线性 RGB，位置为父空间坐标，缩放是绝对比例。只写需要修改的属性。

```json
{"Cap":{"material":{"slot":0,"color":[0.12,0.35,0.08],"roughness":0.32}}}
```

```sh
"$BLENDER" -b --factory-startup --disable-autoexec source.blend --python-exit-code 1 -P "$SKILL/scripts/scene.py" -- --out v2 --patch patch.json --glb --frames 1 2 3 --size 640 360 --samples 8 --no-denoise --device CPU
```

- 参数可以独立使用。兼容原有 location、正数 scale 和 material。2.0 还支持 rotation_deg、modifiers、nodes、shape_keys、pose、data，按[参数说明](parameters.md)使用。material 支持指定槽内与活动输出直接连接的 Principled BSDF 上未接线的 color、roughness、metallic。更复杂操作保持节点网络，单独实现。选择单件时材质复制到对象槽。changes.json 比较清单可见属性，发现非指定对象变更会停止，需复核父子或约束影响。它无法检查所有形变、驱动或像素。
- revision.blend 仅在有补丁时另存，先于预览参数和导出副本处理。外部资源应另行打包，回读检查。普通网格应用修改器。带形态键时自动选择支持的路径，详见[回读检查](export.md)。回读会生成 roundtrip.json 和 glb-validation.json。仅验收通过才交付 scene.glb。复杂绑定或程序材质按需另做导出副本与贴图烘焙。回读后比对尺寸、变换、有效材质、面数和图像。显示副本不可代替可编辑源工程。
- 渲染参数只改本次预览。取帧为 Cycles 预览。其他引擎保留原路径复现，只有明确要改用 Cycles 做预览时才传入 `--cycles-preview`。取帧默认 CPU，Mac 可选 METAL，其他设备可选 OPTIX、CUDA、HIP、ONEAPI。设备不可用就诊断，不要隐性切换。timings.json 记录请求后端与写盘时间。长序列使用专用循环按未完成帧取样，保持同一进程。需要透明背景或专业合成时另配 EXR、颜色和通道。

## 可选 Mac 复测

把 scripts/probe_m5.py 复制到可写项目目录，用 python3 probe_m5.py 运行。每次创建新目录。比较同一脚本在两台机器的测试结果，按输入顺序编号。脚本只读取计时，不联网。基准无需每次项目重复。脚本按 Blender 版本和基准脚本指纹分组，旧报告缺指纹时只在报告内比较。结果只反映该基准。真实镜头需另查画面可比性、设备回退、峰值内存及进程启动时间。

```sh
python3 "$SKILL/scripts/compare.py" local/report.json cloud/report.json --frames 4
```

## 逐镜记录

对写实镜头使用 UTF-8 CSV，表头为 `id,technical,visual,reference,note,file,sha256`。依次填写镜号、技术结论、视觉结论、实拍参照来源、帧号与具体观察、证据文件相对 CSV 的路径、审片当时该文件的 SHA-256。缺少参照时写明原因并标记视觉未验证。镜号从本批已约定的分镜表独立取得。每镜一行，证据可为同一影片或各自的样片。

```sh
python3 "$SKILL/scripts/review.py" checks.csv A1 A2
```

只有两列结论都为“通过”、镜号齐全且证据文件校验一致时才返回 0。脚本只核对记录，无法判断画质、参照是否合适或审片是否充分。更改证据后重新看片，勿直接刷新校验值。自编渲染与合成脚本也须按 [缓存规则](render.md) 核查全部依赖，缺少来源记录时用新目录复测。

## 离线网页与网站

将 assets/viewer 复制到新的工作目录。使用嵌入贴图、未用 Draco、Meshopt 或 KTX2 的自包含 GLB。安装锁定依赖并内联脚本、模型和许可。

```sh
cp -R "$SKILL/assets/viewer" web-preview
(cd web-preview && npm ci --ignore-scripts && node build.mjs ../v2/scene.glb ../preview.html)
```

最后一个可选参数为加载后节点名，用于指定取景中心，例如 Cap。默认框选完整场景，巨大地面可能影响构图。模板支持拖动、缩放、复位和旋转。有动作时可选片段、播放暂停、拖动时间轴。存在形态键时可选网格与目标并调整预览权重，动作轨道播放时可能再次接管权重。网页预览不回写源工程。它使用中性展示光照。交付前用目标浏览器断网检查模型、触控和资源。网站按需求加入导航、部件选择、热点和移动端降级。大型模型优先按需加载分块资源，另行验证缓存、跨域和解码器。发布范围遵循用户授权。

## 视频

```sh
python3 "$SKILL/scripts/movie.py" v2 preview.mp4 --count 3 --fps 24
```

输入为同尺寸偶数宽高的显示用 SDR PNG。确认输入为全范围 RGB、sRGB 编码后可加 `--srgb`，按 BT.709 矩阵转为有限范围 YUV，保留 sRGB 传递特性并回读四项颜色标记。默认沿用原流程。其他色彩配置请单独转换，核对目标播放器。默认从 frame-000001.png 开始。可选 --start、--audio 和分数帧率。输入隔帧序列时加 `--step 2`，`--fps` 给输出帧率，`--count` 给实际要编码的帧数。默认步长 1。音轨过短补静音，过长裁切，先确认符合剪辑需要。脚本用 FFmpeg 编码 H.264，ffprobe 计帧并完整解码，输出需支持硬链接的文件系统。发布前另验色彩、响度、音画同步和连续帧。专业母版按项目指定编码、位深和显示变换单独交付。
