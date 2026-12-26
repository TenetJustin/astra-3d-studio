# 把一次城市取景做成可编辑的 Blender 工程

[city_blender.py](../scripts/city_blender.py) 读取一个城市包，按计划中某一时刻的实际相机和可见分块生成静态 Cycles 工程。适合核对屋顶、内院与地面视线，或为后续单独精建保存一个轻量起点。相机不会自动播放整条路线。切换到其他时刻时重新生成工程，避免把视野外被省略的建筑当成空地。

## 用架空书屋试拍

在新的项目工作目录运行，将 SKILL 和 BLENDER 指向本机文件。所有输出使用新路径。使用后台的出厂配置，脚本会在进程内初始化空场景。不要在已打开的工程中执行。

```sh
SKILL="$HOME/.agents/skills/astra-3d-studio"
BLENDER=/Applications/Blender.app/Contents/MacOS/Blender
python3 "$SKILL/scripts/city.py" build "$SKILL/assets/starter/site.json" \
    --route "$SKILL/assets/city/park-route.json" --landmark "$SKILL/assets/city/loft.json" \
    --tile 32 --strict --out park
python3 "$SKILL/scripts/city.py" verify park --strict
"$BLENDER" -b --factory-startup --disable-autoexec --python-exit-code 1 \
    --python "$SKILL/scripts/city_blender.py" -- park --step 45 --out bookshop.blend
"$BLENDER" -b --factory-startup --disable-autoexec bookshop.blend --python-exit-code 1 \
    --python "$SKILL/scripts/render_pass.py" -- --device CPU --size 768 432 --samples 8 --out proof
```

`--step` 是从零开始的计划样本序号，默认 0。示例第 45 步对应第 9 秒，应能透过架空层看到后方。复核屋顶时另存第 0 步，检查露天内院有没有被填平。成片前按[原场景试拍](render-pass.md)复测目标分辨率、Metal 和降噪，确认显存与内存压力。

## 回查与编辑

- 索引内的位置按米计，场地的 `[x,y,z]` 转成 Blender 的 `[x,-z,y]`。视场角是垂直角。默认高 1080 像素，宽按计划画幅比取最近偶数。工程保留一个相机、暖侧光和冷色天空作为检查条件。改变这些条件后另存版本。
- 默认逐块载入 `visible`，不载入 `prefetch`。场景保留 `astra_step`、`astra_seconds`、`astra_city_sha256` 与 `astra_windows`。文本区 `Astra sources.json` 存该步计划与来源。每个建筑主体带有 `astra_id`、`astra_lod` 与 `astra_evidence`。按 [ID 修改](parameters.md) 时，留意玻璃、阳台和窗台是主体的子对象。只改一栋窗格网格或共享材质前先将目标数据转成单用户副本。要将修正用于其他机位，应把测量依据与构型改回原数据或地标补丁后重新生成。
- 地标提升一级，最高 4。LOD0 保留轮廓、洞与架空支承，LOD1 增加分段、屋顶色、矩形双坡屋顶和着色器楼层示意。非矩形或有内院的双坡顶退回平屋面。LOD2 采用玻璃带，LOD3 加窗框、窗台和按配置生成的阳台，LOD4 加窗梃和局部边件。楼层信息不足时按约 3.25 米估算。重复构件采用链接网格、阵列修改器和共享材质。生成的窗位、植被和未提供的墙色均为视觉假设，不能作为测绘依据。
- `--max-windows` 默认 100000，累计实体窗格和玻璃带单元。超过上限停止写出。先缩小视野或减少高等级细节，按目标机器试拍决定是否提高限额。阵列可减轻工程编辑负担，渲染求值仍然需要内存。网页预算与 Blender 的峰值不可互换。
- 有高程时按可见分块外包矩形读取地形表面，按东北至西南对角线划分三角面。未指定 `elevation` 的道路、水域贴地切割，指定时取绝对标高。为减少重叠闪烁，道路和水面分别抬高 6 厘米和 2.5 厘米。地形可能遮住固定海面。桥梁、岸线、穿山道路、建筑地基与坡地接缝需单独复核。建筑以 `ground` 作水平基础标高，缺省值为 0。输入场地的道路、树木与未设绝对高程的水面应在地形范围内。
- 遇到数值裁剪形成的小于 1e−8 平方米的退化内孔，跳过并记入 `astra_ignored_slivers`。一般洞口会校验三角化前后的投影面积。接触到外墙顶点的内孔可能产生共点边界，不保证可用于三维打印。
- 脚本核对城市与计划绑定以及选中分块的摘要。如有 `checks.json`，同时核对计划、城市与路线。先用上述 verify 命令独立复查所有分块和碰撞记录。仅有可见块的快照可能缺失画外投影、反射和遮挡。精渲前应补足影响当前构图的画外几何，并按原机位复看。

## 回归

在仓库根目录运行以下命令。回归先生成临时样例，再重新打开工程检查相机、来源、逐级细节、重复网格、地形高程、内庭开口和通行净空。还会故意损坏计划摘要、修改预算、重复写出同一路径，确认这些情况无法被当成成功导出。

```sh
blender -b --factory-startup --disable-autoexec --python-exit-code 1 --python tests/blender_city.py
```
