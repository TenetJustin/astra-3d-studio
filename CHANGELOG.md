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
