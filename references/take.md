# 在本机试拍、排期与续渲

适用于一段来自同一份 Cycles 工程、同一时间线的镜头。按镜头拆分长片。建模、照片、网页、渲染器自带的复杂合成或只要一张图时不必走此流程。工具不安装软件，不联网，不上传文件，不替用户表态。用 Python 3.9+，将命令中的路径换成真实位置。脚本只读原工程，保留新的试拍目录。

## 1　先检查运行设备

在**项目电脑**的工作目录中执行。macOS 的应用路径带空格时保留引号。

```sh
export SKILL="$HOME/.agents/skills/astra-3d-studio"
export BLENDER="/Applications/Blender.app/Contents/MacOS/Blender"
python3 "$SKILL/scripts/preflight.py" --require-metal
```

其他平台将 BLENDER 设为实际可执行路径，移除 `--require-metal`。报告列出 Blender 的 Python、Cycles 设备、系统 Python 包、FFmpeg、磁盘和可取得的 Mac 系统信息。Metal 枚举不保证真实渲染或降噪已在 GPU 执行。检查控制台。只为所选功能准备依赖。SciPy 仅供自定义分析。可选库用外部 Python，避免修改 Blender 自带环境。用户要求安装前确认时，把缺项、适用版本与官方来源列在一起，按实际平台查看下载大小，无法查证就标明未知。等同意再安装。

## 2　配置单镜头

复制 [take.json](../assets/take.json) 到项目，按实际场景修改。路径相对配置文件。所有默认值均为示范。正式制作使用独立目录。

- `id` 对应分镜。 `blend` 必须是配置好交付相机、分辨率、采样、运动模糊、色彩与降噪的 Cycles 文件。`device` 选 METAL 或 CPU。其他后端和临时覆盖参数走[原机位工具](render-pass.md)。
- `start`、`end` 含两端，`fps` 与场景实际帧率一致。两个 `windows` 分别覆盖普通帧和最难动作。每段至少 4 帧，按时间排序，不重叠，总计不超过 120 帧。建议每段 8–12 帧，必要时另做连续动作检查。`weight` 是同类帧占剩余任务的预计比例，合计 1。单一场景可用一个窗口。
- `reserve` 为剩余时间中留给烘焙、启动、编码、复核和返修的比例。`extra_gib` 为帧序列以外预留的磁盘 GiB。按场景调节。每次的 `--hours` 都填**此刻实际剩余小时**，不计已经花掉的时间。
- `dependencies` 填自动枚举之外的贴图序列、缓存、外部色彩文件等文件或目录。含依赖前帧的模拟时先顺序烘焙、验证跨帧访问和子帧，标记 `baked: true`。无法安全跳帧时按顺序走项目专用渲染。
- 可加 `"motion": "motion.json"`，试拍前以严格模式运行[动作检查](motion.md)。涉及抓握、脚底支撑、机械连接或突变风险时，按实际动作和尺度指定点、时段、阈值。检查点未覆盖的变形需目测。

## 3　先算预算，再试拍

```sh
python3 "$SKILL/scripts/take.py" plan take.json --hours 8
python3 "$SKILL/scripts/take.py" pilot take.json --out test-A --hours 8
python3 "$SKILL/scripts/take.py" estimate take.json --out test-A --hours 7.8
```

第一条只做算术，不需要 Blender。15 秒 × 60 fps 共 900 帧，8 小时预留 25% 后每帧预算 24 秒。试拍会实际渲染所有窗口，已有单帧审批要求时先按[原机位工具](render-pass.md)试一帧，确认短测范围再运行 pilot。

`pilot` 生成 `frames/`、`proof.json`、`budget.json`、待审的 `review.csv`，指定动作时另有 `motion.json`。试拍期间硬中断，在输入不变、已有输入记录且尚未生成审片证据时，用原命令加 `--resume-pilot`，更新剩余时间。中断若留下不完整清单、无记录文件或冲突目录，保留现场后另开目录。

每个窗口单列首张，后三张或更多帧计算均值、中位数、最慢值。按权重加权均值乘待渲数，加首张相对均值的额外开销。慢帧情形用最慢的热帧替代均值，反映风险，不能保证上限。磁盘按已见最大单帧字节数乘待渲数再加额外预留。换出、降频、加载、缓存、文件校验和后期可能另耗时。试拍时间已从当次报告的剩余时间扣除，断点复核会按逐帧记录重算。比例变化明显时重新评估。

## 4　看过样片再继续

查看原尺寸帧、动作与实拍对照，必要时做[匿名对照](blind-pair.md)和[连续性检查](visual-check.md)。在 `test-A/review.csv` 同一行填写 `technical`、`visual`、`reference`、`note`。写清依据、具体位置和未验证部分。两个结论都真实达到约定目标时才填写“通过”。参考可以是明确的设计目标或旧稿。承诺复刻但实拍缺失时保持待审。保留原来的镜号、证据文件名与摘要。技术检查仅核对记录及证据。按用户的审批条件等候，不可把记录当作用户的开渲授权。

```sh
python3 "$SKILL/scripts/take.py" preview take.json --out test-A --hours 7
python3 "$SKILL/scripts/movie.py" test-A/frames half.mp4 --step 2 --count 450 --fps 30
python3 "$SKILL/scripts/take.py" render take.json --out test-A --hours 4
python3 "$SKILL/scripts/movie.py" test-A/frames final.mp4 --count 900 --fps 60 --srgb
```

上述数字只适用于 1–900 帧 60 fps 的示例。预览可跳过，要求总帧数为偶数。预览按隔帧任务判断能否开渲并另报全片风险。直接 render 或断点重新 render 会逐帧核实缓存、补齐全片。每次运行均校验试拍、审片记录和输入，常规估计超时或磁盘不足时停止。脚本按帧间的时间检查暂停，正在计算的一帧仍可能越界，预留最长帧与进程开销。多次执行时重新输入时间，工具不会追踪外部截止日期。

配音或环境声按需求给 movie.py 加 `--audio mix.wav`。只对已确认 sRGB 的序列传 `--srgb`。成片需另用[逐镜记录](commands.md#逐镜记录)检查声音、色彩、事件可读性和时间连续性。试拍认可仅适用于当前版本。源文件、依赖、渲染脚本或设置改变时，使用新输出目录重做受影响镜头的试拍。

## 5　无素材演练

[机械星仪](../assets/orrery.py) 用程序几何生成 512 × 288、24 fps、48 帧的无声技术样例。可改灯位、材质和轨道时间函数。脚本在支持 OIDN 的构建中启用 CPU 降噪，其余构建保留低采样噪点。样例验证机械连接和拍摄流程，不代表写实水平或通用性能。

```sh
"$BLENDER" -b --factory-startup --disable-autoexec --python-exit-code 1 \
  -P "$SKILL/assets/orrery.py" -- --out dial --device METAL
python3 "$SKILL/scripts/take.py" pilot dial/take.json --out dial-test --hours 1
```

无 Metal 时可在创建示例时明确选 CPU。换新目录并加 `--key front` 可做对照。查看样片、核对报告并按第 4 步记录结论。达标后按实际剩余时间继续。

```sh
python3 "$SKILL/scripts/take.py" render dial/take.json --out dial-test --hours 0.8
python3 "$SKILL/scripts/movie.py" dial-test/frames dial.mp4 --count 48 --fps 24 --srgb
```
