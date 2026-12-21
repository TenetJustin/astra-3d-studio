# 可运行的白模与数据约定

下面的相对路径以技能目录为起点。例子使用 POSIX shell。`SKILL` 指向此目录，`PROJECT` 指向待新建的本地项目目录。复制前先确认目标为空，已有项目只整合需要的模块。若已有自己的数据结构，可编写适配器，保持权威数据不变。

## 配准平面图

`scripts/fit_plan.py` 仅需 Python 3.9+ 标准库。输入 CSV 为 UTF-8，表头 `id,u,v,x,z,role`。`fit` 参与拟合，`check` 只做外部检验。u、v 是图上点，x、z 是同名点的目标平面坐标。默认 u 向右、v 向下，源 v 向上时加 `--v-up`。经纬度须先转换为一致的平面坐标，详见 [资料和空间基准](survey.md)。

```sh
SKILL="$HOME/.agents/skills/astra-3d-studio"  # 安装到其他位置时改为实际路径
PROJECT="$PWD/place-demo"  # 新建目录
python3 "$SKILL/scripts/fit_plan.py" "$SKILL/assets/anchors.csv" --max-error 1
```

示例独立检查点误差为 0.5 个目标单位，阈值 1 可以通过，换成 0.3 应拒绝。此表演示数学关系，与公园示例独立。实际使用时换成本地锚点，可传 `--points vertices.csv`，其表头为 `id,u,v`，用唯一顶点编号按原环序关联返回的 `mapped`。输出 JSON 的 `matrix` 两行直接乘原始 `[u,v,1]`，得到 `[x,z]`，已经包含指定翻转。仅将源图面的长度乘 `scale`，高度按其自身单位换算。面积换算因子是尺度平方。

拟合求等比例缩放、旋转、平移。至少两组不重合点，推荐分散的三组以上拟合点及独立检查点。`leave_one_out` 每次少用一个拟合点再预测它，诊断外推风险。`--max-error` 比较独立点的最大平面误差，超限、缺少检查点或输入非法时返回非零退出码。不加阈值只报告，退出成功不能证明符合某个精度要求。

### 按原始顶点顺序重组多边形

给每个图形保存独立的环索引表，记录顶点 ID 顺序。比如 `rings.json` 的一个元素为 `{"outer":["a1","a2","a3","a4"],"holes":[["h1","h2","h3","h4"]]}`。将所有顶点的 `id,u,v` 写入 `vertices.csv`，不要按坐标排序。以下示例约定索引表为数组，阈值应换成项目要求。

```sh
python3 "$SKILL/scripts/fit_plan.py" anchors.csv --points vertices.csv --max-error 1 > registration.json
```

仅在命令成功、复查误差后运行下面的 Python 片段。将结果按图层归类，再加上名称、高度及来源。

```python
import json
from pathlib import Path
def load(name):
    return json.loads(Path(name).read_text(encoding="utf-8"))
registration = load("registration.json")
if not registration["within_limit"]:
    raise ValueError("配准未通过")
def points(ids):
    return [registration["mapped"][key] for key in ids]
polygons = [{"outer": points(r["outer"]), "holes": [points(h) for h in r["holes"]]}
            for r in load("rings.json")]
```

## 场地数据

[site.json](../assets/starter/site.json) 是假设平地的最小例子。统一使用局部右手系，+X 东、+Z 南、+Y 上。全部平面顶点按 `[x,z]`。不确定米制比例时写 `unit: "model"`。

| 字段 | 约定 |
|---|---|
| `title`、`unit` | 场地名、`m` 或 `model` |
| `boundary`、`roads`、`water` | 各为多边形数组。单个多边形含 `outer` 和 `holes`，后者为空也写 `[]`。环内至少三个不同点，不重复首点。路面使用面，中心线需先按宽度缓冲 |
| `buildings` | 多边形外加唯一字符串 `id`、`name`、总高度 `height`、`level`（实拍、同组、文字、待核四选一）、`note`、`sourceIds`。不连通的多部件拆成不同轮廓，另存逻辑楼号对应表 |
| `base`、`clearance` | 架空建筑可同时提供。`base` 是地面至净空高度的接地多边形数组，净空以上使用完整主体，`height` 含净空。底部若伸出上层轮廓则另拆体块 |
| `sources` | 数组，每条有唯一字符串 `id` 与 `ref`，可放 URL、文件名加页码或时间码。`sourceIds` 指向此表，实拍、同组、文字至少关联一条。详尽记录可另列 |
| `trees` | 数组，每项为 `x`、`z`、`height`。只表达种植点和高度，具体树种、冠幅与栽培状态需扩展 |

## 构建和验证

```sh
cp -R "$SKILL/assets/starter" "$PROJECT"
cd "$PROJECT"
python3 "$SKILL/scripts/check_site.py" site.json
# 环境已有 Shapely 2 时进一步检查
python3 "$SKILL/scripts/check_site.py" site.json --geometry
npm ci
npm test
node build.mjs
```

`npm test` 以四种内外环绕向组合测试屋面开口和内外墙可见性。模板会在坐标翻转后统一绕向。测试使用固定样例，实际场地也要单独验证。

模板包含锁文件。新目录用 `npm ci`，需要可用的 npm 源或本地缓存。已有匹配版本的依赖时可以跳过安装，在已有工程集成时保留自身依赖与锁文件。打开 `index.html`，断网复测俯视、旋转、缩放、复位和选楼看依据。替换 `site.json` 后重新校验、构建。原型仅含可检查的白模、树形示意与轨道相机。精细立面、地形高差、第一人称通行、天气与拍摄按目标另做。

`check_site.py` 基础模式检查字段、有限数、环、编号、引用和架空参数。`--geometry` 额外用 Shapely 验拓扑、洞、接地面和边界。无效数据会非零退出。`review` 是需复核的提示，例如桥位会出现路水相交，允许人工注明理由后保留。拓扑检查只看平面，不能验证来源真伪、净空、摄像机碰撞或实测精度。大量轮廓时用空间索引缩小候选对。

这套格式面向新工程，海大旧版的 `plan.json`、`names.json` 与 `evidence.json` 曾按数字 ID 分表，需映射后才兼容。不要把示例数值、测试锚点或占位地名带入成果。
