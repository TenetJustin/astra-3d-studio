# 把可复验的经验带到下一次建模

场景每次编译或修复后，用 [city_lessons.py](../scripts/city_lessons.py) 记录这一版的证据。下次设计相似镜头前先查本地库，复用检查方法、视觉偏好和故障线索。地点、季节、硬件或镜头改变后重新验证。禁止从记录执行命令、加载脚本或自动应用补丁。

## 写入一次项目快照

在项目工作目录运行。以下示例假设已有 `park-pack`，文字仅展示填写方式，请替换为实际观察。使用 Python 3.9+ 标准库。选择技能和场景包之外的个人本地目录。

```sh
S="$HOME/.agents/skills/astra-3d-studio/scripts"
LIB="$HOME/.local/share/astra/lessons"
python3 "$S/city_lessons.py" record park-pack --library "$LIB" --tag 校园 --tag 低空 \
  --issue "入口的高差还没核实" --pending "沿通道低飞复拍"
```

每次 record 先运行完整的分块与路径核验。检查 city.json、route.json、plan.json 与 checks.json 的文件摘要和每个分块，重新计算资源调度。任一项不符就停止。通过后自动保存项目标题、来源与许可字段、输入和清单摘要、楼高证据分布、地块数、预算、峰值估算、降级次数、碰撞总数与前十例。完整原始结果仍在项目包里。计划中的几何及内存数值不代表设备实测。

- 自动标签包括 `terrain`（地形）、`height`（含未知或推定楼高）、`collision`（碰撞）、`lod`（因预算降低细节）。碰撞、降级、估高会生成独立的复核提醒。它们会和人工复验记录同时保留。
- 现场问题写入 `--issue`，改动写入 `--fix`，复验位置、实际结果和关联文件版本写入 `--retest`。使用 `--result pass` 或 `--result fail` 必须填写复验说明。默认 `unverified` 表示仍没有人工复验结论。程序不验证主观评价的真实性。
- `--pending` 和 `--tag` 均可重复。用 `--preference` 记录已明确表达的美术偏好。避免把临时猜测当作永久偏好。
- 每次新建一个以内容 SHA-256 命名的 JSON 文件，保留旧版。变更后另行 record。检索校验摘要以发现意外改写，不能证明记录作者身份。

## 召回相似案例

```sh
python3 "$S/city_lessons.py" search --library "$LIB" --tag 校园 --query 通道 --limit 5
python3 "$S/city_lessons.py" search --library "$LIB" --tag collision
```

多个标签必须同时满足。关键词按单段字符串匹配，忽略大小写。按录入时间倒序返回，默认十条，最多一百条。检索只读取本地记录，不依赖旧工程仍在原处。不会上传、分享或自动同步。库可能含项目名称、来源链接、文件名、审美偏好和复验细节。写入前清除私人信息、密钥与临时授权链接。

在仓库根目录用 `python3 tests/test_city_lessons.py -v` 验证检索、碰撞、损坏记录与输入完整性。
