# 大场景建模与镜头巡检

把城市、校园或实测地块编译为独立分块。先沿指定路线检查大范围轮廓、证据、地标和穿行，再把要精修的一步交给 Blender。现有米制 [site.json](starter.md) 可直接使用。原版公园漫游、GLB 查看器、Blender 和影片工作流保持独立。需要简单交互白模时仍可从原版起步。

## 从公园到架空通道

在项目工作目录运行。使用 Python 3.9+ 标准库。构建网页另需 Node 18+ 与 starter 内已锁定的依赖。首次构建网页时如缺依赖，在可写的技能副本中运行一次 `npm ci --prefix "$S/assets/starter"`，需要 npm 缓存或网络。没有 Node 时仍可做分块、验证和 Blender 导出。以下输出目录及文件均须是新路径。

```sh
S="$HOME/.agents/skills/astra-3d-studio"
python3 "$S/scripts/city.py" build "$S/assets/starter/site.json" \
  --route "$S/assets/city/park-route.json" --tile 32 \
  --landmark "$S/assets/city/loft.json" --out park-pack --strict
python3 "$S/scripts/city.py" verify park-pack --strict
node "$S/assets/starter/city-build.mjs" park-pack --out park.html
```

打开 park.html，拖动滑块从航拍转至地面。第 45 步从书屋外看通道，第 60 步进入架空层。用方向键逐步走查，点击建筑看依据。“细节分级”将每个分块从 LOD0 到 LOD4 用灰蓝、蓝、绿、金、橙显示。该模式展示分配给区块的等级，地标可另加一级。网页沿计划路线预演，加载慢时会等待。正式时间和运动以工程渲染为准。用 [Blender 单步导出](city-blender.md) 接手精修。

## 真实地点

1. 读[资料和空间基准](survey.md)，检查数据年份、轴方向、单位、平面与高程基准、使用许可与署名。校内测绘、图纸和现场照片优先保留。先去重，再用外围地图补充街区。严禁把推测立面标记为实拍。
2. 用[地理导入器](city-import.md)处理 OSM XML、GeoJSON、OpenCities 的本地 JSON。使用高程或分类点云时再看[测量方法](city-survey.md)。局部投影适合分区，保留独立控制点和离群值。地形分辨率不足时，近岸台阶、坡道和地基必须逐项核对。
3. 先按天际线核对高度、分段与屋顶。楼面材质、窗格、阳台属于表现层。每个独立建筑保留稳定 ID、证据和原始资料。用单体覆盖修复最醒目的错误。将实际批次的复核记录存入[本地经验库](city-lessons.md)。
4. 香港例子需要 OpenCities 的 hk/hong-kong 地点原始 place.json、scene.json、facts.json 和 buildings/w25590249.json。将前三个和该地标文件放进当前项目的 hk 目录，保留原始版本、所有适用来源与许可。以下命令不自动下载文件。

```sh
python3 "$S/scripts/city_import.py" hk --terrain --shoreline 6 --landmark hk/w25590249.json \
  --source "https://opencities.dev/places/hk/hong-kong/" --title "香港 · 维多利亚港" --out harbour.json
python3 "$S/scripts/city.py" build harbour.json --tile 128 \
  --route "$S/assets/city/harbour-route.json" --out harbour --strict
python3 "$S/scripts/city.py" verify harbour --strict
node "$S/assets/starter/city-build.mjs" harbour --stream
python3 -m http.server 8765 --bind 127.0.0.1 --directory harbour
```

香港示例选择了 6 米以内的近岸视觉修正，原始格点另存于 harbour.json。用于校高时删去 --shoreline 6，复查真实地面。

在浏览器访问 [本机预览](http://127.0.0.1:8765/)。只在本机服务这个导出包，结束后停止服务器。网页会按需取分块并在解码前校验 SHA-256。流式版本需 localhost 或 HTTPS。交付离线小样可用 `--out harbour.html` 取代 `--stream`。离线版会嵌入路线涉及的所有 JSON 文本，解码和几何按需创建。大型项目优先流式预览，不要把整个城市和所有细模塞入一个页面。

## 机位、预算与改稿

- [路线文件](../assets/city/harbour-route.json) 使用米与秒。eye、target 依次是东、上、南，fov 是垂直视角度数。time 从 0 连续递增。按每段时间和 hz 线性采样，包含末端，避免视线完全竖直。aspect 缺省 16/9。far 是轴向最远距离。相同帧率不保证相同移动速度。快速转向或紧贴建筑时提高 hz，逐帧检查切换。
- 默认 128 米网格。按外轮廓包围盒中心给每个对象分配唯一所属块，保留完整内院和架空结构。按实际三维范围与相机视锥检查可见性，细长岸线等跨区物体会扩大所属块。没有进行墙后遮挡剔除。用 distances 由近到远给出四个正数，分别限定 4、3、2、1 级，超出后为 0 级。hysteresis 在远离时按比例放宽退出距离，减少来回切换。离开视锥后按预取计划回收。
- 0 级保留主体，1 级引入分段与立面色带，2 级加入层间细节，3 级划分开间，4 级可增加阳台与分梃。Web 采用索引缓冲、程序窗格和合批，Blender 用独立楼体、链接构件和阵列。两种表示不保证逐像素一致。对照原始点位和同机位照片检查。手动地标在分块等级上提升一级，封顶 4。
- lead 是预取秒数。先保留地形和所有可见区块的最低级，再按距离分配可选细节，最后用余量预取后续的区块与等级。可见保底都容不下会失败。plan.json 的 visible 是当前视野，prefetch 可含同一区块的另一级。peakResident 是两者中区块与等级组合的峰值，reduced 是可见项中低于目标等级的次数。转弯时两次采样之间仍可能出现临时缺口。对阴影和反射敏感的镜头需保留额外视野外物体。最终拍摄应锁定该段所需的共同几何与细节，复查时序。
- triangles 和 memoryMiB 缺省为 180 万和 384，仅作规划起点。估算含常驻地形、各等级三角形和按比例估算的分块数据。浏览器再核对实际顶点与索引数组字节、三角形数量，含预载和底图。均不含浏览器或 Blender 进程总内存、材质与阴影纹理、解析时副本、系统占用和驱动缓存。所有分块的元数据及 DEM 仍常驻。编译与完整核验需容纳整份输入。超大地区先裁成相邻片区。
- --strict 拒绝眼点轨迹穿越建筑或触及已知 DEM。路径会与外墙、内院、架空支撑、分段和高程三角面求交，检查两采样点间穿越。边界相切、装饰件、行人身体半径、未覆盖地形、树木、桥梁与道路通行性仍需复看。summary.collisions 给出步骤和对象。先不用 --strict 定位故障，修复后用新目录重跑。
- 复制[书屋补丁](../assets/city/loft.json)按 id 改色、屋顶、楼层、开间和阳台。支持多次 --landmark 指定不同建筑。改几何时明确 note、level、sourceIds 与变化字段的 evidence。未涉及的字段证据会保留。改分段顶高时同时核对总楼高。修改体量、地坪和形状后重新核验定位、阴影和碰撞。
- tiles 目录是分块原始数据，city.json 保存来源、网格与分块索引，route.json 保存路线，plan.json 保存各时刻的工作集。verify 复核 checks.json、分块字节并重新推算整条计划。摘要发现意外改动，不能确认来源真实性。发布前核对最终 HTML 和 .blend。不可将内部经验记录打包给无关人员。

## M5 24 GB 本机试验

```sh
sh "$S/assets/city/compare.sh" harbour.json "$S/assets/city/harbour-route.json" local-run
```

[对照脚本](../assets/city/compare.sh)记录当前主机清单并比较同一条路线的 64、128 米分块，包含编译、索引写盘与分块体积，两次完整验证单独执行。看两份 plan.json、compare.json 和 device.json。重复试跑交换先后顺序并记下预热影响。用同样的视距和采样位置分别拍出最大负载、近景与留出机位，检查天际线、窗格闪烁、近岸、地面和镜面。不同分块会改变细节分配，须先判断画质。用[成本工具](routes.md)将人工看图和技术指标附回测时记录。

实际 M5 上先用单个预览窗口，关闭无关的重负载进程。观察活动监视器内存压力与交换增量。只启动一个 Cycles Metal 任务测普通段和最难连续段。先减少预载时间、减小远景细节半径、拆分大区块并检查画质，再依据[本机试拍](take.md)决定完整拍摄范围。遇到瓶颈分别计算地图导入、分块、着色、BVH、纹理和合成开销，不把手机或 Linux 速度直接带入 Mac 预算。

## 技术参考与授权

参考 [OpenCities 建模经验](https://github.com/william-wei-zhu/opencities/blob/main/BUILDING.md)、[细节资源调度](https://github.com/william-wei-zhu/opencities/blob/main/packages/opencities/src/engine/near.ts)及[地理坐标格式](https://github.com/william-wei-zhu/opencities/blob/main/packages/opencities/src/builder/geo.mjs)，在 Astra 中独立实现。未打包其城市数据。OpenCities 的代码与城市数据许可不同，使用地点数据须按[数据条款](https://github.com/william-wei-zhu/opencities/blob/main/DATA-LICENSE.md)保留 © OpenStreetMap contributors、OpenCities 和当地其他来源的署名，公开派生数据库时按 ODbL 共享。自行核对地点附加许可和目标用途。
