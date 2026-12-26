# 2.0 组合工作流

`scripts/studio.py` 在普通 Python 中运行。它把建模、局部改稿、网格检查、多视角渲染和可选 GLB 回读串到一起。按需单独调用脚本仍然可行。大场景、渲染农场、粒子、角色绑定或布料模拟应沿用原工程和适合该项目的检查方式。

## 试跑

在项目目录指定 `SKILL`。需要 Python 3.9+、可执行的 Blender（本版测试环境为 4.3.2）。通过 `--blender` 或环境变量 `BLENDER` 传入其他安装路径。带补丁的对照拼图需要运行此脚本的 Python 安装 Pillow 9.1+。例如 macOS 可指定 `export BLENDER=/Applications/Blender.app/Contents/MacOS/Blender`。

```sh
SKILL="$HOME/.agents/skills/astra-3d-studio"
python3 "$SKILL/scripts/studio.py" "$SKILL/assets/geometry.json" \
  --out vase-check --by-id --patch "$SKILL/assets/vase-patch.json" \
  --require-uv --require-material --require-closed --glb --size 256 --samples 4
```

这条命令先用[剖面配方](geometry.md)建一件青瓷花瓶，再将釉色改成蓝色，调整粗糙度，保留金边、底圈和轮廓。新建工程写入 `model.blend`。若已有工程，可把第一个参数换成绝对路径或相对路径指向的 `.blend`。脚本不接受任意 JSON 场景、图片或 GLB 作为这个参数。照片与概念图先按[题材](art.md)建模，再把工程送检。

```sh
python3 "$SKILL/scripts/studio.py" product.blend --out product-check \
  --views front side 3quarter --modes material clay --focus Body --size 384 --samples 8
```

已有工程无补丁时只读原文件，省略新建、另存和对照步骤。需要只改属性且不做整体验收时，直接使用 [scene.py](commands.md)。不需要 GLB 时省略 `--glb`。

## 按顺序看结果

| 文件 | 用法 |
| --- | --- |
| `report.json`、分步日志 | 保存执行状态和警告。失败时定位到具体步骤，保留失败证据并在新目录重试 |
| `edit/inventory.json`、`edit/changes.json`、`edit/revision.blend` | 有补丁才生成。先确认[改动范围](parameters.md)，再将已通过的版本用于下一轮 |
| `mesh.json` | 检查当前帧求值网格，遇错误停止。开口、UV、材质、近重合点按用途选择 `--require-closed`、`--require-uv`、`--require-material`、`--welded`。按项目需要加 `--max-stretch` |
| `views/`、`before/`、`comparison.png` | 默认五机位各渲染材质、灰模和线框。带补丁时额外生成基准及放大四倍的差异图。摄影棚照明会替代原场景灯光，改灯光或相机时请用原机位另渲 |
| `export/glb-validation.json`、`export/roundtrip.json`、`export/scene.glb` | 仅在要求 GLB 时执行[导出和回读](export.md)。检查失败不会发布该 GLB |

`technical=passed` 仅说明本次选中的步骤完成。自动流程保持 `visual=unreviewed`。Codex 需打开实际图像，检查基准、目标和另一个保留视角，记录缺陷位置和修正。文件存在、差异像素少和三角面数量相同都不能替代审片。

## 如何继续迭代

- **产品或角色**。首轮看大轮廓与接触点。下一轮先处理影响最大的一处，在相同帧、机位和光照下复拍。如果改动改变了尺寸，不要用自动重新取景掩盖它。跨轮对比时使用 `render_views.py --match`，详见[复拍方法](views.md)。表情与动作另查静止、中间、极限姿势和实际 GLB 播放。
- **场景和物理效果**。先确认单位、时间步长、关键接触、碰撞体与缓存依赖。布料要看固定点、滑落和穿插，风场、水面与粒子共享时间轴。镜头、天气和资产分开调。先打样一个事件，再按[设备预算](render.md)扩展，不把抽样成功写成全片通过。
- **交付**。手工修改过的母版保留原始工程和依赖，配方只描述初始形状。只提交要求的成果。对写实影片继续用独立分镜表配合 [review.py](commands.md#逐镜记录) 验证记录。

这些方法参考了 [Animating Worlds](https://openai.com/index/animating-worlds/) 的局部创作示例及[官方角色制作提示词](https://openai.com/index/next-generation-game-development/#from-concept-art-to-animated-characters) 对导出件的多角度和动作检查要求。运行本工具不需要 Voyager 权限。
