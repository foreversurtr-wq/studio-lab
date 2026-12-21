# 03  照梅 · 乳剂散射、反射晕与鬼影

在 Studio Lab 根目录执行。第一条 Python 调用跑 13 个 CPU 工况，第二条在本机启动 Blender 5.2 Metal。依赖本机的 Blender 内置 Python、FFmpeg 和带 Pillow 的 python3。只跑 10 项 NumPy 单测可用 `python3 collections/lighting/optics_bench.py --unit`。

```sh
Y=${BLENDER_PYTHON}
"$Y" collections/lighting/optics_bench.py .work/g06
"$Y" samples/halo/source/run.py
```

[小样脚本](../../samples/halo/source/run.py) 写入 `samples/halo/candidates/03/`，目录存在时另建 03-r2 等。输出包括可编辑的 HALO.blend、48 张 32F 多层 EXR、Clean.mp4、Optics.mp4、comparison.jpg、shot.json 和 metrics.json。两版共用同一底片，无声，1280×720，16 spp，24 fps。保留底片后可用 `"$Y" samples/halo/source/run.py --post-only samples/halo/candidates/03` 重出该目录的短片和报告。

## G06   从发光层重分配能量

把 `collections/lighting` 加入 Python 搜索路径后使用 [optics.py](optics.py)。

```python
import optics
plate, source = optics.load_exr(path)  # Emission 或 Emit
layers = optics.film(plate, source, optics.Film(diffusion=.135, halation=.085))
clean = layers.image(bypass=True)
print_rgb = layers.image()  # 仍为场景线性 RGB
```

也可用 `group='Ember'` 读取 relight 灯组，或传入 `relight.mix(groups)` 和 `groups['Ember']`。灯组可能带上墙面反射，须确认已隔离灯芯。两者缺失时读取器报错。模型用于不透明 RGB，保留底片负值和超白，只有导出时经 AgX Medium High Contrast 和 sRGB 显示变换后才限幅。

参考图谱 L011、L012、L014。窄核 σ 为 2 px，长尾为 5、14、34 px 三档高斯，按 50%、34%、16% 混合。半径随画宽等比例缩放。两支都取归一化卷积减去原发光层，再按强度加回底片。反射晕用 RGB 相对权重 1、0.26、0.055 近似红偏，未标定具体胶片。画外按零延拓，能量可以散出画框。整幅图参与卷积仅用于基准反例。

在 Blender 里调用 `optics.install(scene, beauty_socket, emission_socket, width=1280)` 返回 SL • Film optics 实例。手动连接 Image 或 Clean 输出。原生 Blur 是近似，边缘可有差异。Ghost 接已计算时序的线性 RGB。小样工程预接乳剂组，导出底片时关闭合成，以免重复处理。

## G07   两种光源消失

每台相机每个光源保留一份 `FlareState`。从左上角量像素坐标，`visible` 是完整光源圆盘未被几何挡住的比例，允许圆心在画外。L042 的即时遮挡与迟滞响应分开。灯芯越界后，在 13.5% 画宽内平滑衰减；内部状态按 `1−exp(−dt/τ)` 趋向目标，默认 τ 为 34 ms。即时可见度限制输出上界，全遮挡立即归零。切镜传 `cut=True` 清空历史。鬼影沿光轴布置，属于附加镜头效果。

```python
state = optics.FlareState(level=1.)  # 开场已稳定
gain = state.step(center, (1280, 720), visible, 1/24, cut=False)
ghost = optics.ghosts((1280, 720), center, radius, radiance, gain)
print_rgb = layers.image(ghost)
```

《照梅》按柱体四角的投影和圆段面积算遮挡，用场景中心射线、EXR 红通道积分交叉检查。F14–19 是全遮挡，F37 灯芯完全出画。对比图来自成片解码。metrics.json 保留每帧的可见比例、响应、投影测区、编码前后亮度与哈希。铜丝指标为两像素线芯与两侧暗木的亮度差，黑位取 12×12 暗漆方块。解码直接读 8-bit 4:2:0 的 Y 平面，按有限范围换算到 255 标度。验收取全段铜丝对比保留率大于 94%、两版黑位最大差小于 2 级，同时列出逐帧损失。帧率测试使用相同时间点切换的分段恒定输入。连续运动还受采样时刻影响。
