# 城市中远景试拍

[维港复现实验](../assets/benchmarks/harbour.py)以已发布的 3.2 维港工程第 63 步为基线，按同机位、画幅、采样、曝光和种子复渲。原工程保留 3.2 保存时的项目默认值。对照脚本显式应用 3.2 试片使用的 1024 × 576、Cycles CPU、12 次自适应采样上限和 Open Image Denoise。第三次从保存后的处理工程重新打开，移动镜头复查。所有参数是这个案例的取值。

## 完整实验

在仓库根目录运行。输入是 3.2 香港独立示例包中的原始 `Astra-3.2-Harbour.blend` 与 `hk/scene.json`，及本地 `relief` 目录下的四张 Terrarium 原始瓦片。若使用 4.0 对照包，`before.blend` 和 `scene.json` 是相同输入。脚本核对这两个输入的原版摘要，输出目录请用新路径。瓦片按 [Mapzen Terrarium](https://registry.opendata.aws/terrain-tiles/) 原名改成 `1673-893.png`、`1673-894.png`、`1674-893.png`、`1674-894.png`。URL 为 `https://s3.amazonaws.com/elevation-tiles-prod/terrarium/11/{x}/{y}.png`。脚本只读取本地数据，不联网。

```sh
set -e
EXAMPLE="/path/to/harbour"
BLENDER="/Applications/Blender.app/Contents/MacOS/Blender"
for view in before after holdout; do
  "$BLENDER" -b --factory-startup --disable-autoexec --python-exit-code 1 \
    -P assets/benchmarks/harbour.py -- "$view" \
    --base "$EXAMPLE/before.blend" --map "$EXAMPLE/scene.json" \
    --tiles "$EXAMPLE/relief" --out harbour-rerun
done
```

示例在 Linux 的 Blender 5.2.2 bpy 实测。各次运行记录进程峰值 RSS、准备耗时和渲染耗时，外部负载和缓存会影响结果。默认两个渲染线程。该脚本用 macOS 和 Linux 的 `resource` 记录统一指标，不测 Metal。用 [原场景试渲](render-pass.md)对导出的工程另做本机 Metal 对照。

## 复用方法与范围

1. 用 [3.2 单步生成](city-blender.md)做独立的未修改快照。根据实际视角的投影面积、叙事重点、倒影与投影挑选要精修的建筑，检查目标所在分区和相邻遮挡。先看同尺度实拍的玻璃分格、转角、屋顶与建筑接地关系。
2. 在后台工作副本中调用 [district_finish.py](../scripts/district_finish.py) 的 `finish(scene, {建筑 ID: 风格编号})`。编号 0、1、2 分别用银蓝幕墙、蓝色办公楼与暖色外墙模板。仅限米制、Z 向上且已应用缩放的 Astra 原始导出。它更新**当前副本**的建筑、场地材质和天光，隐藏旧的示意窗带，在单独集合中成批加入实体窗棂、层间带与屋顶设备。低优先级楼体共享按实际边方向投影的着色器，减少逐窗的网格开销。请保留原工程及确有依据的单体素材。
3. 仅当 OpenCities 数据与工程原点和比例一致，才可用 `context` 补充局部道路、桥面和堤岸。东、北和桥面高度按半米解码，路宽以米计。树木避让可检测的建筑和道路。绿地轮廓、桥面、桥墩取自本地数据。塔脚外扩曲面按参考照片估计。园路、补植范围、船只、车流、栏杆及支撑截面均为示意。若航线包含近景、隧道、梯级、桥面穿行或真实规划任务，须另做采样与碰撞核查。
4. `backdrop` 只用于城市外侧的远山。将原始样本按经纬网投到局部平面，量化保留到 1/256 米。展示副本对偏离 3×3 邻域中值超过 80 米的样本取邻域中值，抑制海岸瓦片的异常尖峰。在距中心约 3.8 至 5.35 公里处将边缘下沉拼接。原始瓦片不改动。近景地形仍沿用原包处理。摄像机距离衰减模拟空气透视，海水采用方向性凹凸和反射。远景采用不透射的幕墙代理，这些做法不适合室内视角、测绘和水体近拍。
5. 将 `metrics.json` 与两张真实渲染、额外角度、原版项目、输入来源及独立复核意见一起保存。多项制作条件同时发生了变化，不能从图像差异推导出某个孤立参数的因果贡献。整个案例不能充当其他题材的验收结论。

## 来源和验收

- [© OpenStreetMap contributors](https://www.openstreetmap.org/copyright)，[OpenCities 香港](https://opencities.dev/places/hk/hong-kong/)，[ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/)。保留原始数据与派生数据库授权、来源及修正记录。
- [GEDTM30 v1.2](https://zenodo.org/records/18887460)，OpenGeoHub 与 Open-Earth-Monitor，Ho 等，2025，CC BY 4.0，经 OpenCities 和示例处理。远景 [Mapzen Terrain Tiles 署名](https://github.com/tilezen/joerd/blob/master/docs/attribution.md)，AWS 托管，原始数据许可按地区保留。
- 参考 [Ank Kumar 的 ICC 摄影](https://commons.wikimedia.org/wiki/File:International_Commerce_Centre_skyscraper%2C_in_West_Kowloon%2C_Hong_Kong_%28Ank_Kumar%29_09.jpg) 与 [Ashley Pomeroy 的西九龙摄影](https://commons.wikimedia.org/wiki/File:International_Commerce_Centre_7484.jpg)，均为 CC BY-SA 4.0。图片不贴进工程。年代、角度与镜头不相同，主要核对幕墙层间带和港区景深关系。
- 执行 `blender -b --factory-startup --disable-autoexec --python-exit-code 1 -P tests/blender_district.py`，核对错误输入、工程重复处理、相机保护和局部上下文。仍需检查实际画面中窗格重复、前景树种、屋顶、港岸拼缝和远山细节。
