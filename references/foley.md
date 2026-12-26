# 从模拟事件生成近岸拟音

`scripts/foley.py` 使用 Python 3.9+ 和 NumPy，在本机生成 48 kHz、16 位 PCM 立体声 WAV。无需音效素材。先根据模拟输出各区域每帧的测量，再把同一时间线的接触事件加入列表。

## 输入

将下列短例保存为 `events.json`。它演示一个浪头和一次碰撞。连续海面需在每帧重复采集各区域，缺少输入时只留下衰减的余声。

```json
{
  "fps": 24,
  "frames": 24,
  "events": [
    {"frame":1,"kind":"surf","speed":1.7,"particles":500,"distance":5,"pan":-0.55,"impact":0.4},
    {"frame":1,"kind":"surf","speed":1.2,"particles":350,"distance":4,"pan":0,"impact":0.2},
    {"frame":1,"kind":"surf","speed":1.4,"particles":380,"distance":6,"pan":0.55,"impact":0.3},
    {"frame":8,"kind":"impact","speed":2.8,"particles":120,"distance":3,"pan":0.4,"impact":0.7}
  ]
}
```

- `fps` 用数值或 `"30000/1001"` 这样的分数字符串。`frames` 是成片完整帧数，`frame` 从 1 起。剪出第 81 至 104 帧时，将源帧减去 80，填写 24 帧。
- `surf` 表示该帧的连续水流测量，按左、中、右等空间分区各给一条。保持粒子采样密度与分区一致。`impact` 表示单次落水或湿碰撞，持续接触只记录一次起始冲击。
- `speed` 是速度大小，单位为米每秒。`particles` 是本区域参与运动的非负整数粒子数。`impact` 从 0 到 1，可按整段固定的参考冲量归一化。保留强弱变化，避免每帧单独归一。
- `distance` 是声源到原监听点的米数。`pan` 是横向偏移除以距离，范围 −1 到 1，右为正。先按前半平面还原声源，再计算监听者平移和转向后的距离与方向。

## 生成、试听与合片

```sh
python3 scripts/foley.py events.json --out sound.wav
python3 scripts/foley.py events.json --out wash.wav --solo surf
python3 scripts/foley.py events.json --out contact.wav --solo impact
python3 scripts/foley.py events.json --out closer.wav --listener 1 2 --yaw 15 --gain-db -3 --seed 31
python3 scripts/movie.py frames film.mp4 --count 24 --fps 24 --audio sound.wav
```

`--listener 1 2` 将耳位向右移 1 米、向前移 2 米。`--yaw 15` 表示向右转 15°。默认监听者在原点朝前，随机种子 31，增益 0 dB。输出需使用新文件名。单独试听的声部各自经过限幅，合片首选直接生成的混音。终端 JSON 报告中的 `peak_dbfs` 与 `rms_dbfs` 是采样峰值和均方根电平，静音时为空。合片后仍要试听压缩结果并复核声画同步。

## 声学近似和边界

- 先把绝对帧时间加上距离除以 343 米每秒的空气声传播时间，最后一次取整到采样点。发生于画面末尾的声音可能晚于片尾，报告用 `delayed_past_end` 计数。成品长度固定为最接近总时长的整数采样数，末尾 24 毫秒淡出。
- 海浪用四个频段分别模拟低频涌动、翻滚、泡沫和较慢消退的水雾。平滑功率包络衔接相邻帧，气泡的短促共振按常压下的半径估算。碰撞用独立的低频冲击和衰减水声。远处高频衰减更多，延展水面比单点撞击衰减慢。
- 双耳采用等功率声像和随频率变化的相关性。没有还原水下传播、障碍物绕射、房间反射或双耳头部传递函数。速度和粒子数驱动听感，输出电平未经真实声压标定。
- 音频按 4096 个采样点分块合成，跨块保留滤波状态和冲击尾声。输入事件表需要驻留内存。标准 RIFF WAV 约有 4 GiB 上限，长片按镜头制作。复测用 `python3 -m unittest discover -s tests -p test_foley.py`。
