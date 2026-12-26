# 逐帧检查抓握、支撑与速度变化

先选动作的接触区间和实际接触点。杯子在移动时，检查掌心相对杯柄的位置。脚踩转台时，检查脚底相对转台的位置。相机运镜可直接检查世界坐标。把故意松手、起跳、碰撞、切镜分成独立时段，分别约定限值，避免将设计好的动作误判为故障。

## 可复现实验

在新的工作目录中运行。将 SKILL 设为技能目录，BLENDER 设为 Blender 可执行文件。下面创建一个沿 X 轴匀速移动并旋转的平台，货物在第 5 帧相对平台滑动 2 厘米。全程使用 Blender 后台模式。

```sh
"$BLENDER" -b --factory-startup --disable-autoexec --python-exit-code 1 --python-expr '
import bpy, os
bpy.ops.wm.read_factory_settings(use_empty=True)
s = bpy.context.scene
s.frame_end = 7
base = bpy.data.objects.new("Platform", None)
s.collection.objects.link(base)
bpy.ops.mesh.primitive_cube_add(size=0.1)
box = bpy.context.object
box.name = "Box"
box.parent = base
for f in range(1, 8):
    base.location.x = f
    base.rotation_euler.z = f * 0.2
    base.keyframe_insert("location", frame=f)
    base.keyframe_insert("rotation_euler", frame=f)
    box.location = (0.02 if f == 5 else 0, 0, 0.05)
    box.keyframe_insert("location", frame=f)
bpy.ops.wm.save_as_mainfile(filepath=os.path.abspath("support.blend"))
'
cat > motion.json <<'JSON'
{
  "substeps": 1,
  "checks": [
    {
      "id": "contact", "start": 1, "end": 7,
      "target": {"object": "Box", "point": [0, 0, -0.05]},
      "relative_to": {"object": "Platform"},
      "max_drift": 0.002, "max_distance": 0.002
    },
    {
      "id": "travel", "start": 1, "end": 7,
      "target": {"object": "Platform"},
      "max_velocity_jump": 0.05
    }
  ]
}
JSON
"$BLENDER" -b --factory-startup --disable-autoexec support.blend --python-exit-code 1 \
  -P "$SKILL/scripts/motion_check.py" -- --config motion.json --out motion-report.json --trace
```

查看 `motion-report.json`。第 5 帧的 `contact` 应出现两项超限，`travel` 应通过。加 `--strict` 并指定新的报告名，可让同一错误在报告写完后返回非零退出码。将示例工程中第 5 帧的局部 X 位移修回零并重新打关键帧，保持检查条件不变，再次执行应通过。

## 配置与判读

- 每条检查要有唯一的 `id` 和场景范围内的整数起止帧，包含首尾。顶层 `substeps` 为每帧等分数，默认 1，最多 16。检测快速穿越时可加密，物理模拟需提前烘焙。
- `target` 和可选的 `relative_to` 都使用当前视图层中唯一的物体名。例如掌心标记可写成 `{"object":"Rig","bone":"Hand.R","point":[0,0.08,0]}`。点坐标相对物体或姿态骨骼，默认取原点。脚底、指尖和杯柄的偏移应从当前模型测得。
- 每个采样时刻都读取依赖图求值后的世界变换。省略参考物时得到世界坐标。指定参考物时，先用它的逆矩阵将目标转到参考物局部空间，再减去参考点。长度按所在空间的 Blender 单位计，速度按该单位每秒计。注意参考物缩放也会改变度量。需要真实距离时使用单位缩放的参考标记并核实工程尺度。
- 至少指定一个非负阈值。`max_distance` 检查到参考点的间距，省略参考物时为到世界原点的距离。`max_drift` 检查相对起始样本的偏移，单独用它会漏掉自始至终存在的间隙。
- `max_speed` 检查相邻样本的速度大小，记在终点帧。`max_velocity_jump` 检查前后两段速度矢量之差的大小，需至少三个样本，记在中间帧。匀速高速运动可只设跳变阈值。速度按 `fps / fps_base` 与采样密度计算。跳变值受采样间隔影响，版本对照应保持相同帧率和分段。
- 总体与逐项 `ok` 反映指定规则。每项含原始规则、样本数、指标峰值 `peaks` 和逐帧超限 `violations`。加 `--trace` 可保留每个采样点的 `[帧号,x,y,z]`。脚本只写新报告，不保存源工程。无效配置、缺少对象或骨骼、参考变换不可逆会直接报错，不能视为已完成检查。
- 该工具追踪指定点，不能证明蒙皮、布料、遮挡、碰撞或运动观感正确。对照报告帧及前后帧检查实际成片，必要时另取多个接触点和独立视角。参见[逐镜验收](realism.md)与[航拍路径检查](flight.md)。

在仓库根目录运行 `python3 tests/test_motion.py -v`。测试覆盖旋转支撑面、约束、姿态骨骼、抓握滑移、反向、子帧、缺失骨骼和过短区间。缺少 Blender 时会显示跳过。
