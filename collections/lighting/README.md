# 光影 01　从高光位置到灯组重配

**[lightkit.py](lightkit.py)** 可在 Blender 5.2 内独立使用。**[relight.py](relight.py)** 在带 NumPy、OpenImageIO、PyOpenColorIO 的 Python 中处理线性 EXR。两份源码不需要访问影片工程。示例命令从 Studio Lab 根目录运行。

## 指定一处高光

以《荷灯》第 51 帧的正面镶珠为例。在 Blender 的 Python 控制台中，用实际路径引入模块。也可以将本段放在单独的 .py 中，用 `blender -b 工程.blend -P 示例.py` 执行。

```python
import bpy, sys
from pathlib import Path
root = Path(bpy.data.filepath).parents[3]  # samples/lotus/rig/LOTUS.blend
sys.path.insert(0, str(root / "collections/lighting"))
import lightkit as lk
s = bpy.context.scene
s.frame_set(51)
g = bpy.context.evaluated_depsgraph_get()
ob, p, n = lk.pick(s, g, ((544+.5)/1120, (334+.5)/560))
print(ob.name, p, n, lk.reflection(s.camera.evaluated_get(g), p, n))
light = bpy.data.objects["04  /  reflected key"]
print(lk.sightlines(s, g, p, light))
```

以完整画幅左上角为原点。先确定机位和帧，再选反射点。点选返回物体、世界坐标与法线。平滑面在求值后的三角形与命中面可核对时插值角法线。无法确认映射时使用几何法线。程序材质里的微表面、景深与快门覆盖需看实际渲染。

给独立场景中一盏未绑定父级的矩形面灯放样，可调用下列代码。这里假定场景单位、距离和竖向窄条适合目标物。

```python
lk.place_strip(light, s.camera.evaluated_get(g), p, n, 3.65, (0, 0, 1))
bpy.context.view_layer.update()
print(lk.sightlines(s, g, p, light))
```

取从点到相机的单位方向 V。正交相机使用世界空间下相机的 +Z 方向。两者都用 L = 2(N·V)N − V。选一点来定光位，随后让高光自然掠过其余表面。每帧重求灯位追着同一点会让亮斑黏在物体上。

**此次的反例。** 最早选外瓣上沿，按 3.65 的距离求出的灯心落在水面以下，实际被水遮住。换到正面凸起镶珠后，取样像素 (544, 334) 命中 Cabochon.026。中心线畅通，长轴 −X 方向的一条样线被第一层第八瓣挡住。保留这段遮挡能让亮边在花瓣处自然收住。五条线只报告几何首个遮挡物，无法代替面光积分或处理玻璃、透明贴图和特殊射线可见性。

## 按名混光

给世界、灯对象和自发光网格指定 `lightgroup`，名称要与 View Layer 上的灯组一致。独立场景的最小布线如下，假设只有世界、Key 面灯与可见发光罩提供光能。

```python
s.render.engine = 'CYCLES'
v = s.view_layers[0]
names = ('Dusk', 'Blade', 'Silk')
lk.groups(v, names)
s.world.lightgroup = 'Dusk'
bpy.data.objects['Key'].lightgroup = 'Blade'
bpy.data.objects['Lamp shade'].lightgroup = 'Silk'
tree = lk.mixer(s, v, names, glow=.18)
lk.apply_gains(tree, {'Blade': 2**-.5, 'Silk': 1.0})
```

先在独立场景副本中使用。已有合成器时 `mixer` 会拒绝覆盖。采用 Blender 5.2 的 `compositing_node_group`、RGBA Mix 与 Group Output。每组先乘 2 的 EV 次幂，在场景线性空间无钳制相加，统一经过 HDR 降噪、可选 Fog Glow 和显示变换。当前实现面向不透明画面。

`apply_gains` 接收能量倍率，未指定组归一。设为 0 时断开该曝光节点输入并置黑，再给正值会按名字接回。直接在 Blender 里按 M 禁用曝光节点只会绕过曝光调节。需要全灭时可将 EV 大幅调低或用 `apply_gains`。

灯光移动、环境遮挡、粗糙度、焦点和几何有变化均需重渲。重配只利用已经采集到的光路。很暗的通道强提亮会放大采样噪声，原通道没有光能时，增益不能补出一盏灯。

## 按区域反推光比

使用 [第 128 帧](../../samples/lotus/plates/0128.exr) 里的六组原始光。保留掠光和流萤，求月色、灯面、暖光、岸灯四组的倍率，尽量压暗周边而保持瓷罩亮度。

```bash
Y=${BLENDER_PYTHON}
R=collections/lighting/relight.py
F=samples/lotus/plates/0128.exr
"$Y" "$R" "$F" --fit samples/lotus/source/quiet.json \
  --exposure=-.26 --linear .work/quiet.exr --preview .work/quiet.png
"$Y" "$R" "$F" --off Ember --ev Blade=-0.5 --exposure=-.26 \
  --preview .work/without-bounce.png
```

在其他系统可改用装有上述模块的 Python。显示输出需要 Blender 5.2 的色彩配置，必要时设置 `STUDIO_OCIO` 为该版本的 `datafiles/colormanagement/config.ocio` 路径。线性文件不应用显示曝光。CLI 的 PNG 使用 AgX Medium High Contrast，没有另加降噪和辉光，可直接看到采样条件。

每个矩形由归一化左、上、右、下坐标指定。A 的每列是一盏灯在不同测区里的线性亮度。目标用基准亮度乘以 2 的目标挡数次幂。先扣掉固定光的贡献，以用户权重除以各区初值做相对误差加权。对至多八盏自由灯枚举非负支撑集，求解带有向 1 回缩先验的最小二乘。用 NumPy 求解，保留自由灯数量、矩阵秩、条件数和每区实得变化。

| 第 128 帧测区 | 目标 EV | 实际 EV |
|---|---:|---:|
| 瓷罩 | 0 | −0.00001 |
| 内瓣 | −0.60 | −0.60046 |
| 左侧水面 | −1.50 | −1.50218 |
| 右侧荷叶 | −1.10 | −1.09505 |

矩阵秩 4，条件数约 12.70。月色、灯面、暖光、岸灯倍率分别约为 0.3462、1.0591、0.7056、0.5414。该预设在另一帧也能用，测区目标只对应 F128。用同一测区估计六组时，`identifiable` 会返回 false。应固定几组或增添独立测区。即使满秩，仍要看条件数和实际误差。求解只衡量这些区域的亮度，不能决定哪一版更好看。

## 数据边界和依据

- 使用 OpenImageIO 读取分部与交错的 EXR。在 `ViewLayer.Combined_组名.R/G/B` 下按通道名匹配，`Noisy Image` 作为原始同帧参考，`Combined` 是降噪参考。打包保留两种参考与六层 RGB32F，剔除无关辅助层和原始元数据。另一个 View Layer 请指定 `--layer`。
- 两帧均为独立的 1120 × 560、最高 88 samples 的 Cycles 重渲。打包回读时各组逐通道相同。六组单位倍率求和对降噪前渲染的相对 L2 误差，F051 为 4.20 × 10⁻⁸，F128 为 1.47 × 10⁻⁷。未分组的发光体、体积或环境贡献都值得优先排查。该实测不承诺所有场景都能以相同精度重建。
- 离线页把降噪参考图按局部 RGB 比例分配给六组，再转成半精度，用 65³ 采样的显示 LUT 快速预览。它适合比较光比，极端增益、单灯与暗部细节以全精度通道和重渲为准。
- 研究线索来自已有的《光落在何处》和静态 BlueHour 实验。可对照 [LumiFlow 的高光定位](https://github.com/ProductViz/LumiFlow/blob/f304be191d505cddbb894b50095dc34c838e3da2/operators/positioning/highlight_ops.py#L151-L199) 与 [lightmatch 的参数搜索](https://github.com/chrisrogers3d/lightmatch/blob/ebedbc826f62ff213b8dbeef5b8407f382ecc031/lightmatch.js#L723-L752)。这里独立写了位置求解、遮挡诊断、节点和测区求解代码。没有打包第三方示例媒体或该两项目的源码。

## 1A · 让高光经过一处表面

在原生工程的独立副本中使用。以下代码接续上方的拾取示例，`strip` 是另建的无父级、无约束、单位缩放、尚未添加物体动画的矩形面灯。它必须拥有自己的灯光数据。已有的功率动画可以保留。

```python
from math import radians
binding = lk.bind_surface(ob, g, p, n)
report = lk.sweep_strip(s, g, strip, binding, (40, 51, 71),
                        distance=3.65, width=radians(3), speed=-.58,
                        roll=radians(4), axis=(0, 0, 1))
print(report)
```

`binding` 存局部点和局部法线，支持刚性物体和可逆缩放。蒙皮、拓扑变化和材质位移需另作表面跟踪。每个姿态重新求值相机和物体，法线按逆转置变换。角宽是目标处灯具短边所张的全角，速度为沿滚转后短轴的有符号平均弧度每秒，滚转为弧度。传入 `length` 可指定长边全角，省略时保留长边实际尺寸。角尺寸固定仍要单独核对灯的功率归一化、表面亮度和照度。默认 `easing="LINEAR"`，`"SMOOTH"` 按全区间三次缓入缓出，在指定时刻过零。自动轨迹逐帧求解，必要时加子帧，使相对扫角步长不超过 `max_step`（默认 3°，参数单位弧度）。关键帧间用线性插值近似弧线。跟拍相机或目标高速移动时仍需核对运动。目标出画、背向、掠角退化或源在切平面下会报错。有遮挡时保留候选并记录相机与五条灯面样线遇到的物体。需要导入已有运镜时，先用 `strip_offset` 取得相对理想反射方向的长、短轴角偏移，传入 `offsets={帧号: (长轴角, 短轴角)}`，此时保留手工控制帧的贝塞尔曲线，取代自动步长、速度和缓动。取样与回放的 roll 须相同。经过帧的偏移为零。功率曲线独立编辑。可运行用例见 [delay.py](../../samples/lotus/source/delay.py)。

在 Blender 随附的 Python 中，输入为四位帧号 EXR，区间左闭右开。输出目录须为新目录。

```bash
"$Y" collections/lighting/relight.py .work/retake/rawA --range 40 72 \
  --ev Blade=1 --linear .work/retake/plus-one --pack .work/retake/compact
```

`--linear` 输出增益后的 RGB。对应的 `--pack` 保存原组及已有参照和辅助通道，法线以 XYZ 保存。序列统一使用固定配方，不做逐帧反求。Python 接口 `load_exr(..., with_beauty=True, with_guides=True)` 返回组、Noisy Image、Combined 与辅助通道字典。已有两张旧 plates 缺失辅助通道，不能用来完成原生重合成。

原生重混在 Blender 后台独立进程调用 `relight.compose_sequence(scene, source, frames, {目标目录: 灯组倍率})`。使用现场 mixer 的副本，将多层 EXR 按通道名接到原节点，保留同样的求和次序、降噪和显示。缺失所需通道时停止。`--preview` 仅作快速查看。[完整复拍方式和误差](../../samples/lotus/1A.md)。

---

## G01–G16 扩展模块总索引（Cycles 5.2.3 LTS / Apple Silicon Metal 实测）

| 专项 | 核心问题 | 可复用实现 | 说明与实测 | 展示小样 |
|---|---|---|---|---|
| **G01 / G03** | 反射高光轨迹与 EXR 线性重配 | [lightkit.py](lightkit.py) · [relight.py](relight.py) | [1A.md](../../samples/lotus/1A.md) | [samples/lotus](../../samples/lotus/source/) |
| **G02 / G13** | 物理/解析四叶遮扉、Gobo 图案轮与间接反弹对照 | [barndoor.py](barndoor.py) · [bench.py](bench.py) | [1B.md](1B.md) · [slit/1B.md](../../samples/slit/1B.md) | [samples/slit](../../samples/slit/source/)（《隙光》） |
| **G08 / G09 / G16** | 局部有界体积域、世界分层雾与 Null Scattering 预算 | [volume.py](volume.py) · [volume_bench.py](volume_bench.py) | [volume_probe.py](volume_probe.py) | [samples/shaft](../../samples/shaft/source/)（《穿廊》） |
| **G06 / G07** | 场景线性乳剂散射、红移 Halation 与遮挡/出画炫光 | [optics.py](optics.py) · [optics_nodes.py](optics_nodes.py) | [03-optics.md](03-optics.md) | [samples/halo](../../samples/halo/source/)（《照梅》） |
| **G05 / P05** | 7 级斜率矩（LEAN）抗闪烁、接触磨损铜与截锯木纹 | [microsurface.py](microsurface.py) · [microsurface_bench.py](microsurface_bench.py) | [04-microsurface.md](04-microsurface.md) | [samples/glint](../../samples/glint/source/)（《云雷》） |
| **G10 / G11** | 水面 MNEE 曲面焦散与多波段色散宝石火彩 | [caustics.py](caustics.py) · [caustics_bench.py](caustics_bench.py) | [05-caustics.md](05-caustics.md) | [samples/caustic](../../samples/caustic/source/)（《漱玉》） |
| **G12 / G14 / G16** | 节奏灯阵等亮度色温、雾耦接触 AO 与窗洞 Portal | [rhythm.py](rhythm.py) · [portals.py](portals.py) · [rhythm_portal_bench.py](rhythm_portal_bench.py) | [06-rhythm-portal-bounds.md](06-rhythm-portal-bounds.md) | 含 G04 / G15 架构边界 |

快速语法与 CPU 数学回归检查：`python3 tools/check_lighting.py`。
