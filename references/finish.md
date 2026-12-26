# 小型产品的材质与摄影复拍

[finish.py](../scripts/finish.py) 在原场景副本上为一个网格分配局部材质，或根据相机和主体尺寸搭一套静态桌面摄影棚。先核对真实尺寸、倒角、厚度和装配，确定镜头。需要保持原光线、特定品牌色或既有节点时，只做适用的改动。工具不验证是否达到照片级。

## 单个网格

在可写工作目录运行。假设源文件有一个名为 Vase 的网格，0 号槽用于釉层。参数是线性 RGB 的基色参考值，材质会生成局部明暗和色相变化。已有复杂材质时先保存原工程，切勿用整槽覆盖来执行“仅微调原色”。

```sh
S="$HOME/.agents/skills/astra-3d-studio"
BLENDER=/Applications/Blender.app/Contents/MacOS/Blender
"$BLENDER" -b --factory-startup --disable-autoexec original.blend --python-exit-code 1 \
  -P "$S/scripts/finish.py" -- --object Vase --kind glaze --slot 0 --color 0.032 0.072 0.29 \
  --out material.blend
"$BLENDER" -b --factory-startup --disable-autoexec material.blend --python-exit-code 1 \
  -P "$S/scripts/finish.py" -- --object Vase --studio --out stage.blend
```

- 可选 glaze、metal、stone，分别模拟釉层与色斑、金属与微粗糙度、矿物基底和孔隙。使用局部三维坐标，适合刚体。各节点均可编辑。形变模型、玻璃、皮肤及纺织物需单独设计着色。釉料配方、折射率和孔径属于艺术设定。
- 按场景单位与对象缩放换算纹理间距。对象局部 Z 轴沿瓶颈方向，起伏用于近似横向拉坯纹。非均匀缩放需要先在副本里处理，保留原绑定及动画。工具采用对象材质槽，网格实例仍共享几何。改后用同光线的局部实拍检查釉层高光、边缘断裂和重复色斑。
- `--studio` 只适合有斜向或水平方向相机、主体独立直立且周围留空的静物工程。保留镜头与曝光，在场景副本中关闭原灯的渲染可见性，替换世界环境，新增侧光、窄条柔光、轮廓光、补光与连续背景。地面接触取当前帧求值网格的最低点。共享灯、多场景、已有地面、动画、变形、实例子物体及渲染细分差异应独立核对。观察反射与落影，再调整灯箱和背景位置。
- 使用[原场景试渲](render-pass.md)分别打开三份工程，复查相机、曝光、网格和光线是否按计划保持。统一在全分辨率观察主体表面和脚底，低采样小图只适合初排。

## 蓝釉花瓶对照

[ceramic.py](../assets/benchmarks/ceramic.py) 可以单独运行。用空目录，Blender 4.3+，无需下载素材。每张都固定 Cycles CPU 双线程作为可比条件，不适合用来估算 Metal 帧率。

```sh
"$BLENDER" -b --factory-startup --disable-autoexec --python-exit-code 1 \
  -P "$S/assets/benchmarks/ceramic.py" -- --out cobalt --size 960 --samples 48
```

1. 复用 3.2 版的 [剖面](../assets/geometry.json) 和 [改色配方](../assets/vase-patch.json)，以原工程的 50 mm 相机、AgX 零曝光与原布光输出 before.blend、before.png。仅改变两版共用的出图预算、尺寸和可重复设置。也可先加 `--phase before`，独立审查后在同目录运行 `--phase after`，后半程继承第一阶段的尺寸和采样。
2. 保留主体几何与摄影机，新增摄影棚和三个新材质，生成 after.blend、after.png。holdout.png 为另一个角度。material.png 使用新材质配旧灯光，单看材质改变产生的效果。聚焦口沿反射、腹部高光形状、底圈和接地处。对照遵循同机位、同采样，最终版同时调整了环境与材质。
3. metrics.json 记录相机和渲染设置、主体求值网格摘要、脚本及工程摘要、单次渲染时间。支持 OIDN 时两边均启用，发行包缺少该功能时两边都关闭。双阶段之间禁止变更工程、原片或 Blender 版本。渲染正常并不等于获得独立视觉认可。

用于观察局部釉面和陶胎的照片有 [宋代青釉瓶](https://commons.wikimedia.org/wiki/File:Song_Dynasty_Celadon_Vase.jpg) 与 [Ian Sprague 粗陶瓶](https://commons.wikimedia.org/wiki/File:Ian_Sprague_spheroidal_stoneware_vase_St_Kilda_1-12-2015.jpg)。本例保持 Astra 的器型、蓝釉和金边。参考物的造型、釉色、布光均不同，仅可观察高光在曲面上的变化、局部颗粒与粗细材质的区别。没有把照片作为贴图或底图，未做同机位实拍验证。

## 回归

```sh
"$BLENDER" -b --factory-startup --disable-autoexec --python-exit-code 1 \
  -P "$S/tests/blender_finish.py"
```

检查共享网格的独立换材质、物理尺度、接触面、相机和几何保持、错误输入以及工程回读。
