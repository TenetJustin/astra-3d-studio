# 俯视水体光学预览

从 `surf.py solve` 已封存的缓存中读一帧，检查岸线、水深、湿沙、岩石和白沫。默认使用本机 Python、NumPy 和 Pillow。将示例中的 `cache` 改为含 `cache.json` 的目录。两条命令使用独立的新输出目录。

```sh
python3 scripts/optics.py --cache cache --frame 1 --out optics-cpu
python3 scripts/optics.py --cache cache --frame 1 --out optics-metal --device metal
```

- `color.png` 采用全域正俯视，每个网格点对应一个像素，世界坐标 +Y 朝上。可传 `--look 文件.json`，默认读取 `assets/surf/look.json`。俯视预览忽略镜头参数和太阳方位角，保留太阳高度、强度、水体参数和曝光。
- `depth.png` 从 0 到 5 米映射为黑到白，超过 5 米显示为白色。`depth.npy` 以同一朝向保存未截顶的 float32 水深，单位米。水深取水面减床面，负值归零。
- `optics.json` 记录缓存标识、帧号、外观配置指纹、计算设备和校验结果。CPU 路径没有 GPU 误差数据。

光程取太阳光折射入水至床面的距离加垂直返回距离。红、绿、蓝三通道分别用 Beer–Lambert 透射率 `exp(−吸收系数 × 光程)`，再近似叠加散射、正入射反射、湿润暗化与受速度影响的泡沫。预览沿用七通道小端网格，省略斜视遮挡、微表面和焦散。正式多通道出图仍用 `surf.py render`。

## Mac 对照测试

`--device metal` 需要 macOS、Metal 设备、`swiftc` 和可用的 Apple SDK。脚本临时编译 Swift 程序并在当前设备运行 Metal Compute 内核。每个线程处理一个网格点，输出线性 RGB 和水深。写图前逐像素与 NumPy 核对，单通道绝对误差须不超过 `2e-5 + 2e-5 × |参考值|`。编译、计算或校验失败时终止，不会自动切换到 CPU。总耗时含编译、读写和 CPU 复核，不能用来推算正式渲染速度。

```sh
python3 -m unittest discover -s tests -p test_optics.py -v
```

确认本机 `test_metal` 实际运行并通过。该测试还比较两条路径的 PNG，允许相差一个灰阶。非 Mac 或缺少 Swift 编译器时会标为跳过。
