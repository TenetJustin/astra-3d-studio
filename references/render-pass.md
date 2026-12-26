# 原机位试渲与续渲

`scripts/render_pass.py` 用一次 Blender 后台进程渲染原 Cycles 工程，输出带原帧号的 PNG。沿用场景中的相机切换、灯光、世界、帧率、色彩、采样、降噪和运动模糊。脚本只修改内存，不保存工程。校看白模和线框请用[多视角工具](views.md)。需把试渲、预算和审片串起来时优先用 `scripts/take.py`。

## 先试再扩

从仓库根目录运行。将文件名、帧号、设备和画质选项换成项目实际值。以下例子假定时间线已设为 60 fps。每次使用相同画质，始终保留真实帧号和运动速度。

```sh
render_shot() {
  blender -b --factory-startup --disable-autoexec shot.blend --python-exit-code 1 \
    -P scripts/render_pass.py -- --out shot-A --device CPU "$@"
}
render_shot --frames 1 2 3 4 97 98 99 100
render_shot --resume --start 1 --end 120 --step 2
python3 scripts/movie.py shot-A preview.mp4 --start 1 --step 2 --count 60 --fps 30
render_shot --resume --start 1 --end 120 --max-seconds 900
python3 scripts/movie.py shot-A shot.mp4 --start 1 --count 120 --fps 60
```

- 默认只渲染当前帧。`--frames` 接受独立帧号，`--start` 与 `--end` 同时指定且包含两端。逐帧顺序使用 `--order sequential`。需要在一个进程中先算第 1、3、5… 帧，再补 2、4、6… 帧，使用步长 1 和 `--order alternating`。
- `--step 2` 只计算间隔帧。它不会修改快门、帧率或补帧。预演时给 `movie.py` 相同步长，数量按实际取帧数计算，帧率减半。完整输出应使用原时间线实际帧率，分数帧率传如 `60000/1001`。
- `--max-seconds` 是本次脚本的墙钟预算，含准备与校验。每个待渲帧开始前检查，耗尽时保存已有进度并非零退出。单帧可能超时，预留最长帧及进程启动时间，按[设备与预算](render.md)检查余量。

## 设备与画质

- `--device` 必填，可选 CPU、METAL、CUDA、OPTIX、HIP、ONEAPI。脚本只启用所选后端，设备不可用会停止。Apple Silicon 上可试 `--device METAL --denoise oidn --oidn-device gpu`。此组合需要 Blender 支持 OpenImageDenoise 且识别到支持 GPU 降噪的已启用设备。能力无法确认时检查构建与驱动，或明确选 `--oidn-device cpu`，在新目录对照时间与画质。控制台需另存并检查路径追踪、降噪设备和回退提示。记录的请求与启用设备不能证明实际 GPU 利用率。
- `--denoise scene|off|oidn` 和 `--oidn-device scene|cpu|gpu` 默认均沿用工程。当前 Blender 缺少所需降噪器会中止。明确选择 `oidn` 时启用各视图层的降噪。`--samples N` 会取消各层的采样数覆盖。`--adaptive scene|on|off` 沿用原阈值。`--size W H` 将尺寸百分比设为 100%。
- `--motion-blur scene|on|off` 控制真实 Cycles 运动模糊。可在启用后用 `--shutter 0.5` 指定半帧快门。检查镜头和变形对象是否有连续子帧运动。改动这些参数后使用新目录。
- 本路径适用于单视图、完整画幅。存在合成器写出节点、启用的剪辑条或分区渲染时改用专用流程。线性 EXR、多通道及专业色彩母版另行交付。

## 缓存与交付

1. 在渲染前确认所有跨帧模拟已烘焙，每轮加 `--baked`。该选项声明已完成烘焙，不会执行烘焙。脚本检查常见模拟和可访问的点缓存。还需自行核对粒子、流体、几何节点、外部插件和子帧缓存是否完整。
2. 用可重复的 `--dependency PATH` 补充磁盘缓存、序列图、UDIM、外部查找表等文件或独立目录。输出目录放在依赖目录之外。保持源工程和资产在运行期间不变。首次使用新目录，后续用 `--resume`。多个进程不要共用同一目录。
3. `manifest.json` 保存工程、脚本、外部依赖内容和路径、Blender 版本、场景、设备与参数的指纹。更换选帧范围、次序和时间上限可复用。指纹变化需新开目录。清单含本机路径，对外分享前先检查。
4. 每张 PNG 在临时目录完整解码，逐帧原子提交。恢复时仅对本轮请求的帧校验记录、字节数、摘要、尺寸和解码。缺失帧重算，损坏帧保留为 `unverified-*`。遇到无记录的同名文件停止，先移出再继续。
5. `records/` 逐帧保存，`timings.json` 在脚本结束时按生成顺序汇总。强制中止后可用同参数续渲重建汇总。每行含原始 `frame`、`fps`、`seconds`、`bytes`、`run_id`、`fingerprint` 和 `sha256`。计时从切帧到 Blender 写盘结束，另计校验和进程开销。复用时保留原记录。合片前对完整范围续渲一次，复查总帧数、镜头切换、曝光、拖影和播放速度。
