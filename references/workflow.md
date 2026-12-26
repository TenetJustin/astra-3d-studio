# 一项工作怎样从要求走到交付

每个项目目录对应一个可独立返工的资产或镜头。一个长片先冻结全片镜头清单，逐镜使用独立目录，片尾还要重新检查合并后时长、声音、画质、所有镜号和缺帧。通用工具不猜测创作意图。Codex 负责建立项目、调用步骤、对比实图和返工，用户只在已约定的审批点介入。

## 先固定验收条件

从[静态模板](../assets/workflow/brief.json)或[动画模板](../assets/workflow/animation.json)另存一份，替换所有案例值，逐条写出用户要求与退回条件。每个 ID 对应可观察的一条要求，可加机位、时间段与部位。优先使用用户资料。没有可靠参照就指出缺口。写实任务的 references 至少有一张 photo，虚构设计可用 study 或 drawing。登记文件、来源、许可和可比范围。程序能解码及去重，并不鉴定照片真伪或版权。在参考类型、任务范围和设备要求上不得私自降级。

- `id`、制作人 `maker`、评审 `reviewers`、可选委托方 `approver` 用独立标识。指定多名评审时要全部作答。要求、目标画幅、预算、交付文件都必须在启动前明确。完整样片、留出角度和静帧成品同尺寸，允许灰模和材质小样用较小画幅。
- `files.source` 是主工程或求解配方，`dependencies` 注册影响结果的外部素材、渲染脚本、缓存等。可用已封装的资源包。引用文件变了必须重新导出审计记录。可编辑资产或交互项目以其主文件为 source，final 交付同镜头预览，extras 列出 GLB、网页或其他附加交付物。附加文件只校验字节，按格式另做专业回读，写入验收项。
- Python 3.9+ 和 Pillow 用于图片，动画成品使用 FFmpeg、FFprobe 和 MP4/MOV，正式签署用支持 `ssh-keygen -Y` 的 OpenSSH。先检查已有依赖，缺项遵守用户安装约定。不要在 Skill 内创建工作目录。不运行来源不明的脚本。

```sh
S="$HOME/.agents/skills/astra-3d-studio"
P="$PWD/project"
W="$S/scripts/workflow.py"
python3 "$W" start "$P" --brief brief.json
python3 "$W" status "$P"
```

将启动时的 pin 保存在工作区以外可信的位置。每项改版保留原目录，修订范围变更时用新 brief 建新项目。切勿把新生成的指纹当成以前批准过的原件。状态保存在项目的 `.astra-v4.json`。内容按阶段原子写入，运行中可读最近一次快照，意外中断留下 IN_PROGRESS，确认进程停止、将残件归档后重试。工作目录内路径必须相对、无符号链接、无回退段，不得复用同一路径代替多种证据。

## 真实执行

`run` 从项目目录直接启动显式指定的程序，不经过 shell，不执行 brief 内容。命令中用绝对脚本路径。非零退出阻止登记。已做的检查可通过 `advance` 验证现有结果，灯光试渲必须通过 run 同时新生成 trial 与 holdout。状态机允许互不依赖的步骤独立进行。每轮 `status` 都重新校验文件内容；发现不一致显示 UNVERIFIED，下游显示 BLOCKED。重新执行原阶段即可使其后续关联检查失效。

| 阶段 | 实际要求 |
|---|---|
| reference | 解码每个实拍或参照文件、要求来源与用途，拒绝空图和同像素复用 |
| device | 自动调用 preflight，记录实际主机、磁盘、工具和 Cycles 可用设备 |
| layout | 白模或已确认的原版相机图，复核轮廓、接触、空间与构图 |
| asset | 主工程及依赖摘要、技术审计。缺失资源或有错误就退回 |
| material | 固定材质的中性光或原环境独立试图 |
| motion | 动画轨迹每帧检查。静态计划按无运动处理，结果页不列此项 |
| lighting | 计时生成原尺寸试片，提交另一角度或另一时刻。计入首启、磁盘、进程 RSS 和可用的系统压力数据 |
| pilot | 独立检查试片、未参与调参的复验角度和参考，退回时不能进入 output |
| output | 成品必须可解码且规格吻合，动画完整解码、核对帧数、帧率、声音与时长 |
| review / approval | 重查实际成品。委托人确认只在 brief 指定时启用。仅本地判断显示 LOCAL_REVIEW |
| delivery | 重新解码、重新计算预算、验证外部签署，逐文件核对归档字节后发布为全新文件 |

以下脚本片段对应上述静帧模板。将授权参考放在 ref.jpg，准备好原尺寸和两台相机（包括 Reserve）的 work.blend。真实任务先做布局，完成资产后再登记最终源工程。不要在确认前覆盖原件。

```sh
export BLENDER=/Applications/Blender.app/Contents/MacOS/Blender
python3 "$W" advance "$P" reference --note '对照口沿、胎体及釉面，色彩由委托确定'
python3 "$W" advance "$P" device --note '确认当前工作站与设备枚举'
# 仅在实机确认可用后选 METAL，其他工作站可用 CPU
DEVICE=METAL
proof() {
  stage="$1"
  note="$2"
  shift 2
  python3 "$W" run "$P" "$stage" --note "$note" -- \
    "$BLENDER" -b --factory-startup --disable-autoexec "$P/work.blend" \
    --python-exit-code 1 -P "$S/scripts/blender_proof.py" -- "$stage" --device "$DEVICE" "$@"
}
proof layout '灰模检查口沿、底足和屏幕占比' --samples 8
python3 "$W" run "$P" asset --note '主体在画面中可见，按表面类型另验几何' -- \
  "$BLENDER" -b --factory-startup --disable-autoexec "$P/work.blend" --python-exit-code 1 \
  -P "$S/scripts/focus.py" -- --root . --hero vase --out audit.json
proof material '中性照明下检查口沿与釉面起伏' --samples 8
proof lighting '两机位原尺寸试片，记录冷启动上界' --samples 48 --alternate-camera Reserve
python3 "$W" request "$P" pilot --out "$P/reviews"
```

替换示例说明为实际观察。试渲使用独立后台进程，py 文件不保存修改。动画可用 `--alternate-frame`，有模拟先烘焙并检查外部依赖。试片命令中两张图的总时间乘总帧数是保守粗估，与最终采样不同就不能作工期承诺。用 [take.py](take.md) 继续做分段冷、热帧测试。不要用单张静帧代替运动审查。

### 跨引擎接口

- [focus.py](../scripts/focus.py) 按多帧 `--frames 1 15 30` 分块构建视口求值网格 BVH。每帧输出首个几何交点的覆盖率、对象三角形数和建议。指定主体 `--hero ID` 必须被采到。用 `--keep ID` 保护间接贡献者。ID 优先 astra_id，次用物体名。网格采样宽度默认 192，可用 `--width` 增大，`--chunk` 控制临时三角形。纹理、脚本等路径重复传 `--include`。实例按 ID 聚合，仅统计视口可求值的几何。透明、折射、阴影、毛发、体积和渲染细分需要另做渲染对照。无命中不能直接删。小物件、眼睛、手和镜面另列保护。质量检查还需按题材运行 [网格工具](geometry.md)、动画检查和反射对照。
- Rust、C++、CAD 或其他引擎可生成相同字段的 audit.json。inputs 为 source 和所有 dependencies 的相对文件名到 SHA-256 的完整映射。tool 为实际工具名。geometry、materials、camera 分别为有名称的正数测量字典，如三角数、材质数、镜头数。errors 为空列表，warnings 列出待观察项。拒绝拿演示数字当测量结果。接口验证数字结构与文件绑定，生成器是否可信由独立评审和外部重跑保证。
- 动画使用 `proof motion '逐帧跟踪足部锚点' --anchor Foot --start 1`。生成 trace.json，由 sourceSha256、fps 和 tracks 组成。每个具名轨迹按 `[从零开始的帧号,x,y,z]` 排列，连续无缺帧。maxJump 使用每帧场景单位。随运动方式定阈值，停脚、手指、骨骼、角速度和接触滑移另用 [motion_check.py](motion.md) 检查，逐帧检查不能确证人的动作真实。流体可跟踪浮标、波峰等有明确连续定义的量。音频要按事件对齐检查，时间闪烁另用 [光流检查](visual-check.md)。
- [资源测量](../scripts/resource_plan.py) 选 brief、实际物理内存和 Linux cgroup 中可知的最小容量，减去项目所留余量。以直接子进程峰值 RSS 做初筛，不能测出完整统一内存、渲染子孙进程或 GPU 峰值。直接调用前台渲染器。macOS 按可用系统计数器取压力及交换增量。压力警告或监测期间交换使用量增长超过 256 MiB 即建议重新规划并拒绝本轮，属保守操作值，不能归因给单个任务。缺计数器会显示 CHECK，需核对活动监视器。缓存复用、实例化、局部分块、单 Metal 进程优先。不得自动降低用户约定的规格。

## 评审与退回

把生成的 inspect.json、其中列出的实际文件和评审表交给未参与制作的评审。涉及隐私时在本机评审。不得自动发送。逐条填 area、observation、fix 和 result（pass、return 或 unverified），填写总的 limitations。退回项要给出具体修法。保持项目、阶段、身份、binding 与要求 ID 不变。独立评审可用 [盲评工具](blind-pair.md) 先挑图，再对照原图。未经签名的本地评审仅支持预览，程序不能凭名字验证人员独立性。

```sh
python3 "$W" advance "$P" pilot --note '读取评审员实际决定'
python3 "$W" status "$P" --html "$P/status-01.html"
```

退回时退出码 2，任务列出位置、依据和修法。用 `python3 "$W" rework "$P" asset`（换成最早受影响的阶段）使关联证据失效。旧文件及评审表由制作方移入独立版本目录，禁止覆盖旧图。按任务逐条修正，再运行被清除的步骤。上游主动改稿用 `reopen "$P" material --note '说明'`。改动整个 .blend 时按 asset 重验。保留角度参与返工后另选新样本。状态机生成返工任务；具体艺术修改由 Codex 执行，没有自动修图或保证审美通过的功能。

试片通过后，按用户同意范围计算输出。普通预览可运行 `proof output '同机位成品候选' --samples 48`。正式批渲建议使用 `run "$P" output --pin "$PIN" --signers "$TRUST" --note '正式渲染' -- ...`，在启动前复核试片签署。动画用受控的批渲命令输出 final.mp4，也可以对已有成片调用 advance。随后生成新的评审请求。

```sh
python3 "$W" request "$P" review --out "$P/final-request"
# 评审方将填写好的 review-评审ID.json 放进项目 reviews 子目录
python3 "$W" advance "$P" review --note '成品尺寸、保留机位和各项限制复查'
```

如有 approver，再用 approval 执行相同步骤。所有评审目录只接受当前绑定的表。最终试片与成品可为同一张原质量图，保留角度不可重复。快照是离线 HTML，显示当前文件与冻结状态，移动时保留相对位置，另存页面后才能反映最新变更。

## 正式交付的信任边界

正式签署模式使用发布方持有的外部指纹和 OpenSSH allowed_signers 文件。每人一行 `标识 ssh-ed25519 公钥数据`，包含制作人、每位评审、可选确认人，密钥各不相同。只交给制作方公钥。评审在可信机器复核绑定的内容后，自行签当前阶段的 JSON 原件。示例中的 private_key 是评审自己控制的路径，制作方不能取得或复制。缺少外部审核时直接报告为预览，仍可看图、改稿、获得可编辑文件和诊断。

```sh
ssh-keygen -Y sign -f "$private_key" -n astra-v4 "$P/reviews/pilot-critic.json"
# 对每份独立决定分别签署。由可信发布者使用启动时保存的指纹
python3 "$S/scripts/delivery.py" "$P" --pin "$PIN" --signers "$TRUST" --out "$PWD/accepted.zip"
```

发布者从可信版本调用命令。校验每份 .sig、文件、依赖、审核状态和归档字节。参考图默认不打包，额外素材要自行确认再分发许可。release.json 记录目标类别与交付文件摘要，不产生“照片级分数”。保留原工作目录用于后续复核。若允许同一人修改校验器、重选受信身份和项目指纹，或完全绕过此入口，就没有外部隔离保证。签名证明对具体记录的认可，不证明作品本身为实拍。独立判定视觉质量仍依赖真实观察。

## 经授权的经验库

`python3 "$S/scripts/experience.py" "$LIB" --tag glaze` 查询外部本机目录。指定 `--record "$P" --lesson '具体问题、修法及复查范围'` 可记录经验，默认 unverified。只摘录主动输入的说明、标签、检查状态及指纹，不复制参考图。不要把未复核的经验当成固定偏好。原版[城市经验库](city-lessons.md)仍独立可用。
