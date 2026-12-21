# P05 · 合成与交付边界诊断

在项目根目录运行。库依赖 Python 3.9+ 和 NumPy。色度往返和完整测试需要 FFmpeg，色度探针优先使用 Homebrew 版本，再从 PATH 查找。所有合成输入走内存，生产 EXR 只读文件头。

```sh
python3 -B collections/post/post_bench.py --test
PYTHONPATH=collections python3 -B -c 'from post import check_thin_graphics_chroma_safety as check; print(check(stripe_width=2, phase=1))'
```

## 在哪一层查问题

| 检查 | P05 §3–5 的对照 | 解释与下一步 |
|---|---|---|
| `srgb_decode_error(0.5)` | 误解码值 0.214041140482 | 返回错误输入变换后的数值。粗糙度、法线、遮罩和 ID 按数据读取。 |
| `premult_over_check(.8, .25, .1)` | 正确 0.275，重复预乘 0.125，`dark_edge=True` | 默认传线性直通前景，已预乘的 0.2 要指定 `premultiplied=True`。支持单通道或 RGB，保留负值与超白。检查透明边缘时先核实实际 alpha。 |
| `spatial_aliasing_rms()` | 点采样 0.6073025559，盒积分 0.1420312583 | 均值 0.5、幅度 0.45 的正弦纹以 0.8 周期/像素、0.5 像素/帧移动。120 帧取 119 个相邻差。1 像素盒积分衰减系数为 `sinc(0.8)`，仍有残余混叠。 |
| `crypto_half_truncation_audit()` | `0x3f812345 → 0x3f812000` | 以 float32 位型经 half 回转。可传 `channels={"CryptoObject00.R": "FLOAT"}` 同时查类型。 |

## 细线和字幕

`chroma_subsampling_probe()` 生成 128×64 RGB24 竖条。两种颜色为 (224,40,40) 和 (40,73,255)，Rec.709 编码亮度分别为 79.1184 和 79.1246。用 swscale 双线性、BT.709 矩阵在 full RGB 和 limited 8-bit YUV 之间往返，强制中间像素格式，无有损编解码。剔除左右各 8 列后计算两组平均 R−B 的有符号差。

| 条宽与相位 | 原始 | 4:4:4 | 4:2:0 |
|---|---:|---:|---:|
| 1 px | 399 | 400 | 0 |
| 2 px 对齐 | 399 | 400 | 399 |
| 2 px 偏移 1 px | 399 | 400 | 0 |

表内为本机 FFmpeg 9.1 实测。P05 的 FFmpeg 7.1.6 对齐 2 px 结果为 401，相差 2 个码值。测试对保留对比的结果允许 ±2，要求合并后的差严格为 0。可用 `ffmpeg_bin` 指定其他构建复查，原始两类 RGB 均值见 `means`。

`check_thin_graphics_chroma_safety(rgb_a, rgb_b, stripe_width, phase=0)` 用两组平均 RGB 的欧氏距离计算 4:2:0 相对 4:4:4 的保留率，避免把 R−B 同为零的黑白条当作消失。默认 `passes_probe` 仅表示该相位仍可测到区分，参考本身无法区分时也不通过。可设项目自己的 `min_retention`。相位、缩放和二压都会改变结果。字幕和 UI 可先增加亮度差或宽度，再检查实际播放文件和目标设备。

## EXR 交接

`inspect_exr_header(path_or_bytes)` 以标准库读取 OpenEXR v2。返回 `flags`、`multipart`、`tiled`、`deep` 和全部 `parts`。每个 part 包含 `channels`、`compression`、`dataWindow`、`displayWindow`（两端均包含的 xMin, yMin, xMax, yMax）等字段。单一普通文件在顶层也有这些字段。遇到 deep 标志或 deep part 直接抛出 `ValueError`，不尝试扁平化。总头部上限 64 MiB，支持压缩编号 0–9。只核对相关头字段，不能证明图块、样本或 manifest 完整。

按通道或 part 名中的 `crypto`（忽略大小写）以及内嵌 `cryptomatte/*/name` 声明识别，逐个要求 FLOAT，保守拒绝含这些通道的有损压缩模式。无法单凭字节推断无声明的自定义 ID 层，可用 `validate_crypto_channels(channels, layer_names=["IDs"])` 补充已知名称。交接后仍需重新点选验证。

- 合成 4×1、442 B、无压缩 FLOAT RGBA 控制，手动解扫描线并与 FFmpeg 独立解码逐值对照。−0.25、4、16 原值保留，16 个分量最大绝对误差 1.19209289662×10⁻⁸。原研究未列全 16 个数和全部属性，这里保留给定样本，另选 0.30 等分量并写入自有 writer 字段。大小相同不代表复现 Blender 4.3.2 的原文件或打包流程。
- 仓库 `samples/lotus/plates/0128.exr` 为单 part、1120×560、ZIP、24 个 FLOAT 通道，标记 `lin_rec709_scene`，只有 RGB。不能从黑底推断 alpha。

## P05 §7 最小病例记录

`validate_shot_sidecar(case)` 成功返回 True，失败以 `ValueError` 列出问题字段。下例使用待核验记录，帧号为整数，帧率可用正数或分数字符串，尺寸为两个正整数。贴图按来源映射到角色，无贴图时用空字典。通道清单非空且无重复。其余字段为非空文本。

```python
case = dict(
    shot="wood-A", frame=0, fps="24000/1001", resolution=[128, 64],
    camera="A", world_unit="m", material_model="Principled v2",
    texture_roles={"grain.exr": "roughness / data"}, alpha_mode="none",
    color_space="Linear Rec.709", ocio_config="demo config, dependencies pending",
    display="sRGB", view="AgX", passes=["Combined"], verification_state="pending",
)
```

通过结构检查仍需核实 OCIO 配置、LUT 和实际核验状态。保留线性母版、显示参考和播放文件三份身份。遮挡、反射、溢光等光路问题回到三维，对已有贡献的调整再进线性合成。
