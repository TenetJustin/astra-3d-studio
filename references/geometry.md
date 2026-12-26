# 从轮廓到可编辑网格

先量或估算尺度，选择近距离、侧后方和一个独立的检查角度。用中性白模锁定比例、接触面和负空间，再做倒角、纹理与装饰。同机位确认改动后，从保留的角度复查。源工程留存控制网格、曲线、修改器、材质和原始参数。

## 按造型选择方法

| 题材 | 制作与验收 |
| --- | --- |
| 瓶罐、镜筒、旋钮 | 将轴向剖面旋转成连续网格。用支撑环约束唇边、脚圈与转折，局部剖切确认内外壁和底厚。通过掠射光找挤压痕。 |
| 机身、结构件 | 依据装配关系分件，保留带轮廓、厚度和圆角的参数。检查布尔后的薄片面、转角阴影、缝隙和活动件限位。制造件保留约束 CAD，另验公差与壁厚。 |
| 人物与生物 | 先在同一骨架上锁定头身比、关节点和剪影。连续表面按肌肉和屈伸方向布线，围绕嘴、眼和关节设置环线，极点避开大变形处。头发、服装和刚性饰品分别处理。雕刻或体素融合后重拓扑，重新投射、烘焙和绑定。用眨眼、笑、半握拳和极限屈肘检查挤压、拉伸、穿插及贴图接缝。 |
| 管线、毛发与重复构件 | 保留 Bézier 曲线、截面或几何节点原型。标明端点和局部轴，按对象 ID 分配随机种子。只在导出副本上按需转网格和展开实例。 |

## 试做一件空心器物

在独立工作目录运行。以下命令沿用 [操作手册](commands.md) 的 SKILL 和 BLENDER 环境变量。输出路径须尚未存在。

```sh
cp "$SKILL/assets/geometry.json" vase.json
"$BLENDER" -b --factory-startup --disable-autoexec --python-exit-code 1 \
  -P "$SKILL/scripts/geometry.py" -- --config vase.json --out vase.blend

"$BLENDER" -b --factory-startup --disable-autoexec vase.blend --python-exit-code 1 \
  -P "$SKILL/scripts/validate_mesh.py" -- --object Vase --out cage.json \
  --require-closed --require-uv --require-material --welded --strict
"$BLENDER" -b --factory-startup --disable-autoexec vase.blend --python-exit-code 1 \
  -P "$SKILL/scripts/validate_mesh.py" -- --out smooth.json --evaluated \
  --require-closed --require-uv --require-material --welded --strict
```

[配方](../assets/geometry.json)中 `profile_mm` 依次记录环的半径和高度，单位为毫米。第一环从外底开始，沿外壁上升，绕过口沿，再沿内壁返回内底。两端用方向相反的平面盖封闭，内底高于外底，瓶口自然敞开。半径应为正，截面连同底盖不能重叠或自交。普通实心件可沿外壁直接走到底面和顶面的边缘。

- `segments` 为每环顶点数，范围 8 至 512。`subdivision` 为可修改的细分级别，范围 0 至 3。细分后重新测量实际尺寸。控制点是成形参考，不能直接用于承诺公差。
- `materials` 使用线性 RGB、粗糙度和金属度。`bands` 每项为 `[起始环, 结束环, 材质槽]`，编号从零开始，覆盖两环之间的面。未指定时用槽 0，重叠时后项优先。底盖沿用相邻带的材质。
- `name` 用于查找，`id` 写入 `astra_id`。原配方快照保存在 `astra_profile`。改变瓶肩半径时先复制配方，输出到新文件，再对比新旧轮廓。重新生成会从配方新建场景，手工编辑另存于源工程。仅调釉色与粗糙度时可用 [现有补丁](../assets/vase-patch.json) 和 `scene.py --by-id`。
- 示例 UV 将接缝放在背面，按剖面弧长与当地周长之比排布侧壁，两个底盖单独展开。带有手绘纹样时用棋盘格检查颈部和底部，按实际要求拆岛、重排和留边。

## 如何判读网格检查

`validate_mesh.py` 只读取当前场景的网格对象。默认检查原控制网格，`--evaluated` 读取当前帧视口的修改器求值结果。可重复传入 `--object` 限定对象名。检查器不自动修复或保存源工程。

- 报告顶层 `ok` 表示所选规则无错误。逐对象保留 `errors` 和 `warnings`。`--strict` 在写完报告后对错误返回失败，命令行要带 `--python-exit-code 1`。找不到指定对象、空网格、无效坐标、退化面、多面共边、相邻面绕向不一等均记为错误。
- 开口边对薄布和叶片可能合法，要求封闭时加 `--require-closed`。近重合顶点默认只提示，按需用 `--welded` 升为错误。`--epsilon` 使用局部网格单位，默认取包围盒对角线的千万分之一。检查接缝、镜像和硬边后再决定是否焊接。
- `--require-uv` 要求存在 UV 且各层三角形没有压成线或点。镜像、超出首个纹理块会提示。每层给出局部空间内纹理拉伸比的第 95 百分位、峰值和最差面索引。1 表示沿各方向等比。按需要用 `--max-stretch` 限制峰值，此参数同时要求 UV。此量不衡量整体纹素密度，也不检查岛间重叠。
- `--require-material` 检查面使用的材质槽、顶层图像节点及未打包的普通单文件路径。节点组、序列、UDIM、程序着色与最终导出的材质另行比对。
- 封闭网格的整体有向体积只辅助判断整体反向。分离壳体、内部空腔、法线贴图、动态穿模、最小壁厚和真实物体的外观需要另验。交付时再做 [GLB 回读](export.md) 及多视角检查。

在技能仓库根目录运行 `python3 tests/test_geometry.py -v` 复测。可用环境变量 BLENDER 指定可执行文件。未找到 Blender 时测试会显示跳过。
