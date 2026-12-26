# Astra 3D Studio 4.0.0

保留 3.2 及之前的入口、资产、格式和工具。正式制作建议从[项目流程](references/workflow.md)开始。

- 冻结需求、输入、画幅、角色和预算。项目状态支持分阶段执行、设备探测、依赖失效、退回与复审、原尺寸证据与离线进度快照。签署交付核验外部身份、独立项目指纹、评审和文件字节。普通模式仍可制作和查看预览。
- 新增通用 Blender 首交点和可见性抽样、灰模、中性光、双机位与动画轨迹证明。逐帧检查和 FFmpeg 解码，使用真实试渲热区、进程内存与可用的 macOS 系统计数器作资源判断。没有 Mac M5 实机成绩。
- 新增可复用材质摄影棚、区域精修、岩岸水面着色与时间抗锯齿，以及[三组基准](references/benchmarks.md)。原版独立模拟和地图浏览保持兼容。
- 新增测试覆盖跳过步骤、旧审批、缺证、越界文件、过期纹理、虚假计时、帧数、运动、签署归档和遮挡。命令为 `python3 -m unittest discover -s tests -v`，及在 Blender 出厂后台、关闭自动运行的条件下依次执行 `tests/blender_workflow.py`、`tests/blender_finish.py`、`tests/blender_district.py`。继续执行原有回归，依赖缺失和跳过项需单列。

# Astra 3D Studio 3.2.0

沿用原 Skill 名称和已有场地、工程与流程。参考 OpenCities 的位置、证据、分级细节和按需加载方法，在 Astra 中独立实现[大场景工具](references/city.md)。

- 导入本地 OpenCities 地点与分段地标、GeoJSON 和 OSM XML。支持可选高程、ESRI ASCII Grid、未压缩 LAS 及文本点云校准，按字段记录来源、冲突和推测。近岸视觉修正默认关闭。
- 按三维范围分块，轨迹包含地面和航拍视角。LOD0 至 LOD4 支持预算、预取、切换缓冲和穿楼检查。可保存独立地标覆盖，另存项目复验与用户偏好。
- 新增网页路线巡检与 Blender 指定步生成。网页提供按需流式和离线打包。静态 Blender 工程保留地标、窗格、分区与参考来源。面向相机的预览会省去部分视野外物体，拍摄前另查反射和投影。
- 在下方既有回归基础上，运行 `python3 -m unittest discover -s tests -p "test_city*.py" -v`、`python3 tests/web_city.py`、`blender -b --factory-startup --disable-autoexec --python-exit-code 1 --python tests/blender_city.py`。Web 测试使用 Playwright 与 Chromium，流式请求在本地拦截。确认 Shapely 2 的测试实际执行。Linux CPU 的结果不能预测 Mac Metal 帧率或统一内存压力。

# Astra 3D Studio 3.1.0

保留 3.0 及以前的工作流与文件格式。新工具集中在[模拟与反复改稿](references/surf.md)，不改变默认的 Blender 建模入口。

- 新增[选型和本机测量](references/routes.md)。可按项目比较 Blender、Rust、C++、Metal Compute 和混合路线，记录画质证据、耗时、峰值 RSS、缓存体积和修改代价。
- 新增可独立运行的岩岸涌浪项目。Rust 多线程数值场、C++ 分块着色、NumPy 拟音、FFmpeg 合成。可单独重做材质、灯光、摄影机和声音。可选 [Metal Compute](references/optics.md) 运行俯视水体预览并对照 CPU。
- 通用网格索引逐帧校验，支持[分块差分压缩与无损恢复](references/sparse-grid.md)。同一时间点与可见性结果派生五通道，核对实际几何摘要、诊断帧、声音事件和改稿范围。
- 继续运行下方回归命令。原生模块测试需安装编译器并添加到 PATH，或用 RUSTC 和 CXX 指向可执行文件。检查跳过项。Linux 的 CPU 测试没有覆盖 Apple GPU，目标 Mac 需单独复验 Swift、Metal、统一内存压力和持续速度。

# Astra 3D Studio 3.0.0

沿用原名称、命令、资产与证据格式。旧项目不必改成新配置。新增组件均按需使用。

- **导演与参考**。新增[第一人称委托和视觉评审](references/director.md)、两组左右反转的匿名原尺寸候选、实拍局部亮度与阴影色偏测量。
- **动作与连续性**。支持骨骼、物体、相对支点、子帧检查。可选光流测量会排除低置信区域，保留未测帧和复看位置，不自动处理画面。
- **本机预算**。用设备检查、普通与高负载连续段、冷启动和磁盘余量制定[单镜头计划](references/take.md)。超过预算、审批记录未通过或证据改变时阻止该流程的批渲。底层工具可独立使用。
- **原场景和恢复**。用原工程相机、色彩和光照，保留帧号，检查依赖、设备、设置与图像完整性。movie.py 增加输入步长，支持先做半帧率预览再补全。内置机械星仪可用于演练。
- **验证范围**。下方 2.0 的测试命令继续适用。完整套件还需 NumPy、OpenCV，缺依赖时检查跳过项。Linux 的 CPU 回归与 Blender 5.2.2 Python 模块上的星仪试拍不能替代目标 Apple GPU 的速度、峰值内存及降噪验证。Mac 请按[试拍步骤](references/take.md)实测。

# Astra 3D Studio 2.0.0

沿用 `$astra-3d-studio`。现有场地数据、旧版补丁格式、航拍与渲染流程、交互网页和验收表格均可继续使用。更新时请保留整个技能目录，`scene.py` 需要同目录中的编辑和导出模块。推荐从[青瓷改稿示例](references/studio.md)开始。

## 本版新增

- **可编辑几何**。从毫米剖面创建旋转体，保留控制网、内外壁、UV、分区材质、稳定 ID 和细分修改器。网格检查器可分别检查控制网和当前帧求值网格。
- **参数化修改**。按原对象名或 `astra_id` 定位，控制选定的修改器、几何节点输入、材质、表情、骨骼姿态、曲线、相机和灯光。比较求值几何，复核父子对象联动。关键帧恢复原值时提示冲突。
- **视觉复查**。材质、灰模和线框支持五机位复拍、前后拼图、放大差异和转台取帧。组合流程生成独立的技术报告，视觉结果仍需看图。
- **交付验证**。GLB 导出在临时副本中进行，回读比对源资产的关键属性。修复受支持的细分网格导出时丢失相对形态键的问题。查看器新增动画选择、进度控制和形态键预览。

## 行为变化

- 过去可能悄悄丢失内容的导出现在会停止并报告原因。复杂驱动、稳定拓扑无法确认的修改器组合、多层动画等需要专门处理，详见[导出说明](references/export.md)。
- 跨场景共享的对象需要确认修改范围后用 `--shared-scenes`，或先隔离对象。合成器节点组中的文件输出也会阻止 `scene.py --frames` 意外写入。详见[参数说明](references/parameters.md)。
- 新建完整角色绑定、高级材质库、复杂物理模拟与游戏交互仍按项目定制。内置旋转体只适用于符合该结构的资产。旧的 Three.js 白模入口不需要 Blender。

## 复测命令

在仓库根目录中运行。Python 3.9+、Blender（含 Cycles、glTF 插件）、Pillow 9.1+、FFmpeg 与 ffprobe 覆盖建模、复拍和视频测试。安装 Shapely 2 还会检查场地拓扑。查看输出中的跳过项，缺少依赖时不应计作通过。

```sh
python3 -m unittest discover -s tests -v
blender -b --factory-startup --disable-autoexec --python-exit-code 1 -P tests/blender_parameters.py
blender -b --factory-startup --disable-autoexec --python-exit-code 1 -P tests/blender_export.py
```

以下命令需要 Node.js 18+ 和 npm。最后一步还需要 Python Playwright 与 Chromium。浏览器测试在断网页面中载入构建后的 HTML，验证虚构公园、动作、时间轴与表情控件。最终使用的浏览器和设备需要另做实际文件打开检查。

```sh
(cd assets/starter && npm ci --ignore-scripts && npm test && npm run build)
(cd assets/viewer && npm ci --ignore-scripts && npm test)
python3 tests/web_preview.py
```
