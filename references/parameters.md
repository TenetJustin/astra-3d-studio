# 在同一份工程上局部改稿

用 [场景清单](commands.md) 确认对象及依赖。保留已确认的工程和资源。补丁是 UTF-8 JSON，外层键默认按当前场景内的对象名匹配。对象已有非空字符串自定义属性 `astra_id` 时，可加 `--by-id` 按它匹配。复制对象后须分配新 ID。重名、未知对象、重复 JSON 键、任意脚本和未开放的属性不予执行。

同一对象若由多个场景共用，默认拒绝修改。若已确认要同步修改这些场景，可加 `--shared-scenes`。检查 `changes.json` 的 `scenes`，逐个复查关联场景。自动对照只覆盖当前场景。

## 两次改稿示例

先按 [几何指南](geometry.md) 生成 `vase.blend`，用以下命令改变釉色与粗糙度。脚本仅在新目录写入。下次改稿继续打开已确认的 `revision.blend`。

```sh
blender -b --factory-startup --disable-autoexec vase.blend --python-exit-code 1 \
  -P "$SKILL/scripts/scene.py" -- --out glaze --patch "$SKILL/assets/vase-patch.json" --by-id
```

检查 `glaze/changes.json` 的 `observed` 只含 Vase，`changed_fields` 不含几何或世界矩阵变化。金属饰边、底圈和相机均应保持原样。下一轮若需减少细分，可用另一份补丁。

```json
{"vase":{"modifiers":{"Subdivision":{"levels":1,"render_levels":1}}}}
```

建议用同机位线框与灰模分别验证控制网和细分结果。带细分的网格以视口级别参与默认 GLB 导出准备。视口与渲染级别不同时，在交付副本上明确选择所需精度。

## 可用参数

所有值都是绝对值。按实际工程单位填写长度。先读 `inventory.json` 的 `objects` 和 `controls`，再生成此次需要的字段。

| 字段 | 取值与限制 |
| --- | --- |
| `location`、`scale`、`rotation_deg` | 三个有限数值。位置在父空间，缩放须为正，旋转用度数，沿用对象的欧拉顺序。四元数与轴角模式须按工程单独处理 |
| `material` | `slot` 从 0 编号，默认 0。可改线性 RGB `color`、`roughness`、`metallic`，分量范围 0 到 1。仅支持连到活动输出的 Principled BSDF 未接线输入。复制材质到当前对象槽，其他实例仍可使用原材质 |
| `modifiers` | 先写修改器名称，再写参数。支持倒角 width、segments、profile，细分 levels、render_levels，实体化 thickness、offset，阵列 count，平滑 factor、iterations，置换 strength、mid_level。脚本对数量与细分等级设有范围限制，先用小值试算内存 |
| `nodes` | 按几何节点修改器名称和输入标识符匹配。例 `{"Pattern":{"Socket_2":1.75}}`。从清单获取标识符，勿照搬编号。仅限直接输入的浮点、整数和布尔值，属性模式需另行处理 |
| `shape_keys` | 按相对形态键名写入权重，例 `{"Smile":0.6}`。必须在滑块范围内。共享数据、基态、静音和绝对形态键不适用 |
| `pose` | 按骨名写入姿态变换，例 `{"Jaw":{"rotation_deg":[8,0,0]}}`。骨骼坐标空间和欧拉顺序沿用绑定。已有动作和约束应在相应控制器或动画曲线上改 |
| `data` | 单用户相机 lens（毫米）、ortho_scale，灯光 energy、color，曲线 bevel_depth、bevel_resolution、extrude、resolution_u。共享或链接数据须事先明确修改范围 |

## 验证修改范围

1. 给父级、骨架或几何节点改参数时，先列出应当联动的子件。默认检测到其他对象的清单属性或网格变化就停止。只有已确认联动的对象可用 `--allow-affected 名称` 显式列出，多件可重复传入。按 ID 修改时这里也填 ID。不要看到失败后把所有对象放行。
2. 程序刷新当前帧并读回写入的值。若动画或驱动将其重置就拒绝保存。清单还记录世界矩阵、材质绑定和当前帧求值网格的顶点、面连接与面材质索引摘要。大场景的比较需要额外时间。检查不覆盖任意节点内部、其他帧、全部实例或最终像素。
3. 用 [复拍工具](views.md) 对照修改区域及需保留的部分。材质和灯光改动可能经反射影响其他部件。骨骼与表情修改要复看极限姿势、邻近帧和导出后的真实模型。技术通过后仍应检查实际效果。
