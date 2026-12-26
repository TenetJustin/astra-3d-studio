# 把本地地图资料转换为米制场地

[city_import.py](../scripts/city_import.py) 读取一个本地数据源，写出新的 [site.json](starter.md) 以及内嵌的来源、坐标变换和导入记录。适合以街区或城区为单位搭建可修改的场地。使用 Python 3.9+ 与 [Shapely 2.x](https://shapely.readthedocs.io/en/stable/installation.html)，底层 GEOS 需支持 remove_repeated_points（3.11+）。工具不联网，也不会更改输入。

## 先跑一个街区

在工作目录设置 SKILL。以下三种入口各自独立。输出须指向已有目录中的新文件。地标替换仅适用于 OpenCities 地点。

```sh
SKILL="$HOME/.agents/skills/astra-3d-studio"
IMPORT="$SKILL/scripts/city_import.py"

# 已知经纬度原点的 WGS84 GeoJSON，保留道路和水面
python3 "$IMPORT" block.geojson --origin 114.168 22.288 \
    --bounds -800 -600 800 600 --out block-site.json

# 普通 OSM XML，节点和关系成员须齐全
python3 "$IMPORT" local.osm --origin 114.168 22.288 \
    --floor-height 3.2 --default-height 9 --road-width 6 --out osm-site.json

# OpenCities 本地副本，手动指定一份精细地标替换同 ID 的普通楼
python3 "$IMPORT" hk --landmark hk/w25590249.json --bounds -2000 -2400 1100 1020 \
    --title "香港 · 维港局部" --source "https://opencities.dev/places/hk/hong-kong/" \
    --out harbour.json
python3 "$SKILL/scripts/check_site.py" harbour.json
```

`--origin` 顺序始终为 **经度 纬度**。未指定时，OpenCities 地点用 place.center，独立地标用首段首点，GeoJSON 用首个支持要素的首点，OSM 用源文件顺序中第一个用到的节点。合并多份资料时必须明确固定同一个原点、坐标系和资料年代，在项目中复核[空间配准与控制点](survey.md)。每次只生成一个场地，合并、边界遮罩和去重需另行处理。

- 局部 X 向东，Z 向南，Y 向上，水平位置以米计。换算使用局部等距圆柱近似，X 为经度差乘 111320 再乘原点纬度的余弦，Z 为纬度差乘 −111320。原点和比例分别见 `origin`、`importReport.metersPerDegree`。仅用于局部视觉搭建，不提供测量级转换。跨日期变更线、纬度绝对值超过 85° 或大跨度区域应另作处理。
- `--bounds XMIN ZMIN XMAX ZMAX` 为局部米制窗口。道路和水面裁切，树木按中心取舍。保留相交建筑的完整轮廓以免截断外墙，场地边界可略大于窗口。边缘部分复合楼群会省略窗口外的分段。相邻窗口拼接时，应以共同原始源为准，按整栋建筑确定归属，避免重复。
- `--source` 填本地资料出处、版本号或链接，`--license` 填已核实的许可，未指明许可的 GeoJSON 记为 unknown。不要把带访问凭据的 URL 作为来源。文件名及 SHA-256 在 `importReport.inputs`。请在导入期间保持源文件不变。
- 路面与平面轮廓先按平地检查。GeoJSON 的第三坐标不会直接变成地面或楼高。需要校高时，另按[高程与点云](city-survey.md)对齐水平原点、米制比例和垂直基准。

## GeoJSON 与 OSM XML

接受 RFC 7946 WGS84 Feature 或 FeatureCollection。点按 `[lon, lat]` 读取。旧式 crs 标签会被拒绝。请先转换数据并检查控制点，再移除旧标签。下表也列出 OSM 标签。

| 内容 | 识别标签 | 处理 |
| --- | --- | --- |
| 建筑 | building 有值且非 no，或 kind / layer 是 building、buildings | Polygon、MultiPolygon，保留内院。无分类的纯建筑图层可显式加 `--buildings-only` |
| 道路 | highway 或 kind / layer 是 road、roads | 线按 width 缓冲成面，也接受 GeoJSON 多线和路面。OSM 闭合道路标记 area=yes 时才按面处理 |
| 水域 | natural=water、waterway=riverbank 或 kind / layer 是 water | 读取面与洞，未从单线河道猜测岸线 |
| 树木 | natural=tree 或 kind / layer 是 tree、trees | Point，缺少 height 时先用 6 米 |

GeoJSON 优先取 Feature 的 id，其次是 properties.id。两者均缺失时才对坐标取摘要，修改坐标将使该编号失效。OSM 以 w 和 r 前缀区分 way 与 relation。独立多部件按面积从大到小排序，第一个使用原编号，其他附加 ~2、~3 等。修改后若面积排序变化需复核对应关系。重号时工具报错。

OSM 仅支持未压缩的本地 .osm 或 .xml。多遍顺序解析，保留参与的路段、关系和节点索引。支持关系自身带分类标签的 multipolygon，可拼接闭合的多条 way，避免对成员重复建楼。不解析嵌套关系、楼群组成关系、PBF 或 Overpass JSON。切片时保留完整关系和节点。将不完整的面强行闭合容易制造长墙。

高度优先采用正数 height，支持米和 ft 或英尺符号。其次用整数 building:levels 或 floors 乘约定层高。缺失时用默认高。默认层高 3.2 米，占位楼高 9 米，道路默认宽 6 米，小径、步道与台阶默认 2 米。均为制作假设。逐栋查看 `level`、`note` 和 `evidence.height.method` 的 record、floors 或 estimate。record 只说明资料中有这一数值。立面、屋顶、背侧和窗格仍需独立资料。

## OpenCities 的格式与限制

将 [OpenCities](https://github.com/william-wei-zhu/opencities) 同一地点、同一版本的 place.json、scene.json、可选 facts.json 放入一个文件夹。例如 [香港地点](https://github.com/william-wei-zhu/opencities/tree/main/places/hk/hong-kong)。可以只准备所需的数据文件。添加精细地标时可另存 [w25590249.json](https://github.com/william-wei-zhu/opencities/blob/main/places/hk/hong-kong/buildings/w25590249.json)，以 `--landmark` 显式指定，可重复。也可将单份包含 sections 的地标 JSON 作为唯一输入。地点目录中的其他建筑文件不会被自动执行或加载。

- 对照 [SceneData](https://github.com/william-wei-zhu/opencities/blob/main/packages/opencities/src/engine/build.ts) 和 [分段布局](https://github.com/william-wei-zhu/opencities/blob/main/packages/opencities/src/engine/parts.ts) 实现导入。scene 中普通楼的平面位置和高度、parts 的底高顶高、道路中心线坐标以半米编码。道路宽度和 reach 已是米。place.center 和独立地标 outline 按纬度在前读取。独立地标分段高度为米。
- 同编号的下部体块和 parts 合并投影，保留各段的 outer、holes、bottom、top 等。普通楼优先用 facts 中的高度，否则保留场景高度并标记 scene。分段楼按最高 top 建模并标记 sections，可能包含估计。替换地标保留同一 ID，记录 shapeSources 和 notes，并标记 landmark。独立地标与场景的资料版本应相符。
- 除 water 面外，临海场景还会在 reach 窗口内计算 land 的补集，再扣除 islands 和 piers。该处理仅恢复平面范围。模型贴图、立交、桥面、远山、植被和自定义二进制近景模型等不随本工具转入。地点内部地形可另选 --terrain。详见 `importReport.omitted`。涉及街道通行时需独立补建桥梁与净空。
- OpenCities 精简后的轮廓可能自交。此入口会尝试几何修复，其他格式须显式加 `--repair` 才尝试修复非法多边形。修复后只保留面。检查 `counts.repaired`、`counts.collapsed`，并对照原图。相交计算产生极小碎洞时，面积不超过 1e-8 平方米的洞会省略，数量见 `counts.submillimetreHolesDropped`，避免它们在 float32 渲染时退化为线。未出现的计数默认为零。
- 保留 [© OpenStreetMap contributors](https://www.openstreetmap.org/copyright)、OpenCities 与地点元数据中的来源署名，另查地点 SOURCES.md 和素材自有许可。公开改进的城市数据库需按相应 ODbL 条件共享。代码许可与数据许可分别处理，详见 [OpenCities 数据说明](https://github.com/william-wei-zhu/opencities/blob/main/DATA-LICENSE.md)。来源链接不等于可分发素材。

### 导入 OpenCities 高程

```sh
python3 "$IMPORT" hk --terrain --landmark hk/w25590249.json \
    --bounds -2000 -2400 1100 1020 --out harbour-ground.json
```

`--terrain` 仅用于含 scene.hills 的 OpenCities 地点，缺失或截断时停止。按 [OpenCities 高程约定](https://github.com/william-wei-zhu/opencities/blob/main/packages/opencities/src/engine/hills.ts) 将 steps 从西北角向东、由北往南连续累加，换行时不重置，分米转米。原始 low 在 importReport.terrain.zeroMeters 中保留，表示场景零高的位置，不能重复加到解码值上。行列间距为两倍 half 除以 across 减一。更换纬度原点会沿 X 轴重新采样。输出到 site.terrain 的 values 按行优先，列沿 +X、行沿 +Z，单位米。

- 使用地形时，如果地点按海平面为零、包含海岸陆地掩码且未标为内陆，工具仅对 land 补集扣除岛屿和码头后的海面指定 elevation=0。湖泊等独立水面仍沿地形表达。粗格网抬高海岸时，地形可能遮住部分海面，需结合航拍与岸线修正。
- 裁切窗口时按实际导入范围向外多取一格。超出源覆盖的道路或建筑采用最近边缘值延拓，数量记在 edgeReplicated。这些延拓值不代表新增测量。单次输出限制为 4,194,304 个格点，大场景请先缩小窗口。未导入地下通道和下沉广场模型。
- 沿东北至西南对角线拆成两个三角形求高程。每栋楼取外环顶点地面最低值为 ground，保留楼高不变，evidence.ground 中记录 terrain-outline-min 和各顶点高差 rangeM。优先复查高差大的裙楼与高架桥附近建筑。这是防止山坡上露出悬空底面的近似，不能证明地基或屋顶标高准确。
- 香港一次全范围试算的原始网格为 395×395，间距约 31.98 米，局部高程为 0 至 588.6 米。道路边缘超出原网格约十米，最后为 397×397，其中 1,584 点为边缘延拓。实际应按每次导入的 SHA-256、范围与质量报告复核。落差陡的海岸和道路可能存在明显误差。需另核高分辨率地形和可通行净空。

## M5 24 GB 的试跑与验收

先取覆盖一条路线和两侧地标的窗口，观察前景正确性、轮廓数量与内存，再扩展。GeoJSON 和 OpenCities JSON 在导入阶段整份解析，窗口可减少下游几何量，无法消除解析开销。大范围源资料应先按区域提取，不宜与 Cycles 和网页构建同时争用内存。小样用 `check_site.py 文件.json --geometry` 检查平面相交和拓扑。该附加检查会两两比较楼体，整城请分区抽验。即使通过也需检查高差、重叠建筑、地标辨识度、通道和不同距离的外观。

在仓库根目录运行 `python3 tests/test_city_import.py -v`。回归夹具为合成数据，覆盖孔洞、半米尺度、海面补集、关系拼接、地标替换、浮点退化小孔、无效输入及禁止覆盖。

## 可选的岸线视觉修正

当地形格网较粗时，部分低地会遮住零高程的海面。在已经确认岸线可信、只做视觉表现的情况下，OpenCities 导入可以加 `--terrain --shoreline 6`。程序将带绝对海平面标记的海域和周围一个格距内、原高度大于 0 且不超过所选阈值的采样点调整到 0。默认关闭，最大阈值 20 米。不会主动把内湖作为海面。此操作可能压平堤防、岸边低台及沿岸建筑的地坪。请保留关闭该选项的基准图，同时复查地形、实际建筑和照片。

输入文件保持原样。输出 `originalShoreSamples` 记录所有调整点的行主序零基序号和原始标高，`importReport.terrain.shoreline` 写入缓冲距离、阈值和影响数量，地坪估算标记为 visual-shore-min。测量、碰撞安全或工程分析时不要使用调整后的地形。
