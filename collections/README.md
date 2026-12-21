# 从工程里拿一件东西

各例从 Studio Lab 根目录运行。命令中的 `BLENDER_PYTHON` 需要设置为 Blender 内置 Python 的路径。T15–T19 记录对照实验的步骤与结果，历史输入未随包分发。脚本只在需要时使用。网页阅读和查找均可离线。带有 .work 输出的命令请选一个没有占用的新路径。

## T01 指定铜边上的高光，检查真实遮挡

*光影 摄影* · 本机实跑 · G01 L001 G02 T14 H09

[Blender 灯组与拾取源码](lighting/lightkit.py)　[操作示例](lighting/README.md)

固定相机和目标帧，从画幅归一化坐标取得点和法线，再用 `place_strip` 求灯心。`sightlines` 测中心和四处边缘。原场景 F51 的正面镶珠可以通光，长边一侧被莲瓣截断。最初选在外瓣的点却把灯心送到水下。

在 Blender 5.2 的 Python 控制台从原生工程执行。脚本只读本帧，输出物体名、反射方向和遮挡物。

```python
import sys, bpy
from pathlib import Path
sys.path.insert(0, str(Path(bpy.data.filepath).parents[3] / 'collections/lighting'))
import lightkit as lk
s = bpy.context.scene
s.frame_set(51)
g = bpy.context.evaluated_depsgraph_get()
ob, p, n = lk.pick(s, g, (544.5/1120, 334.5/560))
print(ob.name, lk.reflection(s.camera.evaluated_get(g), p, n))
print(lk.sightlines(s, g, p, bpy.data.objects['04  /  reflected key']))
```

透明度、材质法线、光源尺寸与快门都会改变实际反光。五条样线只查几何遮挡。

## T02 压暗水面，保持灯芯亮度

*光影 后期* · 本机实跑 · G03 T04 L002 P05 H09

[线性灯组求解器](lighting/relight.py)　[四个测区](../samples/lotus/source/quiet.json)　[原始 EXR](../samples/lotus/plates/0128.exr)　[离线调光台](../docs/relight.html)

先看六组能否还原未降噪帧，再固定流萤与掠光，按测区求四个非负倍率。水面约 −1.502 挡，瓷罩约 −0.00001 挡。测区只对 F128 有效。网页用降噪分配近似，精调回到线性 EXR。Python 随本机 Blender 5.2 提供，含 OpenImageIO、OCIO 和 NumPy。

```bash
Y=${BLENDER_PYTHON}
"$Y" collections/lighting/relight.py samples/lotus/plates/0128.exr \
  --fit samples/lotus/source/quiet.json --exposure=-.26 --preview .work/relit.png
```

## T03 荷灯 · 连续镜头和可拆的原生灯组

*光影 美术 摄影 动画* · 原生工程 · T01 T02 T13 G10 H10

[预览](../docs/assets/lotus_lit.jpg)　[调光台](../docs/relight.html)　[场景生成器](../samples/lotus/source/lotus.py)　[重渲与改版](../samples/lotus/README.md)

8 秒，24 fps。先在游光帧关掉流萤，再看掠光。切到灯明，关掉暖光，灯面仍在。回到 Blender 查看第 51 帧、第 88 帧和第 128 帧之间灯光如何交接。六组在合成前相加，再做 HDR 降噪和显示变换。

原片与母版工程不随公开包分发。网页只重配两张静帧。水面是按相位与形态键控制的真实几何，未求解完整流体和水下焦散。

## T04 BlueHour · 旧五组 EXR 进入新调光流程

*光影 后期 工程* · 旧版回读 · T02 G03 H04

[新适配器](lighting/bluehour.py)

两份旧 Blender 4.3.2 正交静态工程已在本机 5.2.3 回读。五组按名字装入，与旧版测区均值比对，再写成多层 EXR，沿用 T02 的混光器。关掉 Strip，保留 Practical，开启 Inner 后斗拱测区从 0.02450 到 0.03600。纸面发光和空间照明可以独立改。

```bash
Y=${BLENDER_PYTHON}
"$Y" collections/lighting/bluehour.py --out .work/blue
"$Y" collections/lighting/relight.py .work/blue/layers.exr --ev Inner=-1 --preview .work/blue/half.png
```

五组逐通道回读相同。原始 Image 和若干诊断层缺失，不能再次测原包相对完整渲染的误差。原脚本有目录写入动作，切勿在档案目录直接执行。需要重建时看 H02 的 SAVE 参数说明。未在新版本重渲旧场景。

## T05 可编辑推拉变焦与过柱时刻

*摄影 导演* · 原生工程 · A03 A04 T06

[Blender 摄影与动作控制器](camera/Framing.blend)　[投影计算](camera/framing.py)　[原生工程构建器](camera/build_rig.py)

打开 Blender 5.2 工程，在视口看空物体参照和摄像机，按小键盘 0 进相机。第一组沿光轴从 2 m 退到 6 m，镜头从 24 到 72 mm。第二组同路早走与晚走，柱后中心第一次露出分别约 0.814 s 和 2.164 s。两处时间线标记是首次越过的整帧。改半宽便能得到物体两侧的通过时间。

```bash
python3 collections/camera/framing.py --depth 2 6 --lens 24 --offset 3 --start .2 1.55 --radius .25
```

若要从源码重建，先选一个没有占用的输出文件。

```bash
blender --background --factory-startup --python-exit-code 1 --python collections/camera/build_rig.py -- .work/Framing-copy.blend
```

这是空物体和摄影机组成的可移植绑定，F12 没有美术场景。过柱按平行轨道、薄柱、单一深度几何求值。关键帧落在整数帧，帧间线性，不等同连续解析轨迹。

## T06 同样两秒，四种运动间距

*动画 表演 机械* · 原生工程 · P01 P08 R07 T10

[原生动作曲线](camera/Framing.blend)　[曲线与接触函数](animation/spacing.py)　[生成 Blender 绑定](camera/build_rig.py)

在第三个集合看 stone、servo、slip、pause 四个空物体的 Z 位移。将道具连到选中的控制器或复制曲线。F24 分别走完 26.47%、91.94%、15.56%、8%。F47 后保持。另有一维夹持区间 `attach` 和检查循环接缝两侧的 `loop_cost`。

```bash
python3 collections/animation/spacing.py --frames 48
```

列值是归一化行程。真实载荷、回弹和接触须另有依据。三维夹持需用相对变换，不能只锁一个分量。

## T07 两种揭示顺序与一次只改画面的滚动修剪

*剪辑 导演* · 本机实跑 · R04 P02 R03 R09

[可独立借用的剪辑函数](edit/cuts.py)

六窗走廊试题用远景 W、手 H、反应 R 作为可选画面。`choose` 用动态规划保留最优解数，穷举核对示例。自由版有两种并列顺序，加上先看纸条的限制后为 WHHHRW。再锁住第三窗的远景得到 WWWHRW。

```bash
python3 collections/edit/cuts.py --roll -4
```

`roll` 让 F60 的画切提前至 F56，两段从源头和源尾彼此借四帧，原声边界保持。只适合同步、同速、无变速的这对片段。`boundary` 从绝对时间求采样点。示例没有接管剪辑软件或自动为画面打分。

## T08 保留对白侧链，单独导出音乐底

*声音 音乐* · 本机实跑 · R10 P09 T13

[FFmpeg 侧链与分轨脚本](audio/duck.py)

需要 Python、NumPy、SoundFile、FFmpeg。无参数时在内存产生控制信号与正弦信号，执行两次真实的 sidechaincompress，量到控制末段 −9.0309 dB，去掉控制后两版残差 RMS 约 0.03098。

```bash
python3 collections/audio/duck.py
```

自己的素材可传 `--bed 音乐.wav --key 控制.wav --out 新底.wav`，可改 `--threshold .125 --ratio 4 --attack 20 --release 240`。底为单声道或立体声，控制为单声道。采样率、长度和实际起点须一致。只写浮点底轨，控制声要另行混入。脚本不读取 BWF 参考时间。

## T09 两段速度图与能改句尾的 MIDI

*音乐 声音 剪辑* · 本机实跑 · R02 R05 T07

[标准 MIDI](music/score/Phrase.mid)　[采样点与帧位 CSV](music/score/positions.csv)　[速度图与声部源码](music/phrase.py)

三轨，480 PPQ。速度轨从 96 切到 120 BPM，两条声部用 D4、E4 提问，再补 A4。改 `VOICES` 可只替换句尾。第 9 拍在 5 秒，排他终点 9 秒。重新生成时可输出分数帧率下的帧位与偏差。

```bash
python3 collections/music/phrase.py --fps 30000/1001 --out .work/phrase
```

MIDI 保存演奏事件与速度，没有绑定样本库。导入时选择读入速度图。未做跨 DAW 的往返验证。

## T10 传动相位、帧间擦碰与手臂分支

*机械 动画 表演* · 本机实跑 · A05 A06 R07

[三个解析函数](mechanics/phase.py)

`planetary` 返回行星轮的载架局部转数和世界转数。`arc_gap` 直接求旋转圆头与静止圆障碍的区间最小间隙。`elbow` 独立给出两种肘向，便于检查插值跨支。

```bash
python3 collections/mechanics/phase.py
```

平面代理的计算不涵盖完整齿面、杆身、关节限位和力学。不能用于制造验收。

## T11 逐帧定位小区域的变化，计算局部返修范围

*审片 后期 剪辑* · 本机实跑 · P06 D03 P05 R09 P07 H02

[原帧区域比较脚本](review/region.py)　原始片段（参考母版）

用 FFprobe 读取显示时间，FFmpeg 按未旋转原始像素坐标解码，以左上角 X、Y、宽、高裁切。无参照时列出与上一帧变化最大的时刻。带 `--reference 参考.mp4` 时比较同尺寸、同时间戳的两版。需要 NumPy。

```bash
python3 collections/review/region.py samples/lotus/preview/荷灯.mp4 --crop 520 585 570 135 --top 4
```

两套本机 FFmpeg 在这块水面都把 F111 放在首位，均值略有差别。另用只有 F47 发生变化的片段实测能检出。比较的是解码后的 RGB 信号，不能替代 HDR 线性测量、原速看片或音轨对齐。

### 已知滤镜窗口时，哪些帧需要重出

[读写区间与 FFmpeg 复算](review/windows.py) 里的 `revision((0,120), (60,61), history=4)` 适用于每帧取自身和前四帧的均值。只改 F60，读 [56,65)，写 [60,65)。相邻镜头之间重置，不读上一镜的尾帧。若滤镜还向后看，另给 `future`。未知长度的反馈、变速和跨切转场需另行求值。

```bash
python3 collections/review/windows.py
python3 collections/review/windows.py
```

本机的 FFmpeg 4.4 对 120 帧输入只输出 116 帧，9.1 输出 120 帧。示例明确在片头重复第一帧，保留完整窗口。以 F60 为 250、其余为 0 的灰阶序列复算，两版从 F60 冷启动都得到 250、200、150、100、50。从 F56 起读后，F60–64 与完整计算相同，均为 50。

## T12 用离线斜率矩保留金属纹理方向

*光影 美术 后期* · 本机实跑 · G05 T25 L051 L106

[NumPy 实现](lighting/slopes.py)

对线性高度图求梯度，为每个区域保存两轴均值与三个二阶矩，求协方差的主方向和两条轴的均方根展宽。默认纹理的中心块均值几乎为零，但两轴展宽约为 0.1414 和 0，普通平均会丢掉方向。边缘块按实际像素数计算。

```bash
python3 collections/lighting/slopes.py --tile 8
```

可传 `height.npy --pitch 1 1 --tile 8 --out moments.npz`。高程与水平像素间距用同一单位，Y 正向随数组行数增加。此脚本只做离线预处理。金属细纹的渲染对照见 T25，未实现闪点字典。

## T13 荷灯 · 可改铜音入点与五条同起点分轨

*声音 音乐* · 原生工程 · P04 R01 P09 T08 H10

[混音](../samples/lotus/audio/Lotus.wav)　[水声](../samples/lotus/audio/Pond.wav)　[游光](../samples/lotus/audio/Drift.wav)　[铜音](../samples/lotus/audio/Bell.wav)　[和声](../samples/lotus/audio/Air.wav)　[空间](../samples/lotus/audio/Space.wav)　[合成源码](../samples/lotus/source/sound.py)

四路激励经各自发送系数进入共用空间，早反射与扩散尾单独打印。在新目录中修改原 F88 的铜音位置，重新计算共享返回。需要 NumPy 和 SoundFile。

```bash
python3 samples/lotus/source/sound.py .work/late-bell --bell-frame 95
```

在 48 kHz、24 fps 下实测，铜音第一个非零采样从 176001 移到 190001，正好晚 14000 个采样。水声、游光和和声逐样本不变，空间返回和总混随之变化。不要平移整条空间返回。原生源为合成脚本，未附 DAW 会话。

## T14 挡板重叠时，灯面究竟还露出多少？

*光影 摄影* · 本机实跑 · G02 L057 L096

[遮挡投影与面积并集](lighting/flags.py)

以受光点为中心，把平行矩形挡片投影到灯面并裁剪，按 X 区间合并 Y 段。两扇各遮一半的挡板，重叠了四分之一，最终还看得见 25% 的灯面。可修改 `visible(point, lamp, flags)` 里的接收点和遮扉尺寸来设计过渡。

```bash
python3 collections/lighting/flags.py
```

每个矩形为平面 Z、左、下、右、上。仅限平行、轴对齐、不透明矩形。可见面积尚未加距离、夹角与 BRDF 权重，不能直接当照度或声称完整复现 MoonRay。

## T15 一块发光材质改色，框外要补多少？

*光影 后期 审片* · 本机实跑 · K07 M02 T02 T11 T13

[区域差异统计](review/spill.py)

用参考实验的 Cycles 原帧比对。旧框是左上角 (36,22)、宽 24、高 40。任一 RGB 通道相差超过 4 时计一个像素。红换蓝影响 2,842 个像素，其中 1,961 个在框外。原图重复渲染为 0。观察方块右侧，原本偏红的阴影也需要一起换色。

比较自己的两张同尺寸静帧时，传入路径和测区。需要 FFmpeg。解码第一帧为 8 位 RGB，保留存储方向，不校准不同色彩空间。测得的影响范围不含间接依赖推断。高动态光照请另查线性分层。

### 对照一次可以复用画面的改动

本机解码八帧 FFV1 与 48 kHz PCM。两次脉冲从第 1500、1980 个采样移到 3300、3780，底片逐字节相同，换音轨和完整重建的音画一致。另一个版本只移画切，变化限于 F3 和 F4，声音不变。声音若驱动灯或动作，先查依赖。

## T16 背饰消失了，换一个视点才能看出来

*摄影 美术 审片 动画* · 本机实跑 · M04 M03 T20 K05

在 Blender 5.2.3 运行六张 64×64 的 Cycles CPU 对照。原机位删除背饰时差 0 像素，换到背面差 196。前板有意改色时差 2,304。先看视点是否暴露要查的细节。

脚本还比较了三条访问 F25 的路径。关键帧驱动的位置始终为 2，故意按回调次数累加得到 2.5、0.1、0.2。原始数据按钳位后的量化线性 RGB 比较。跨版本结论一致，像素摘要不同。

## T17 湿漆闸叶和雨夜电车 · 跟着物体走的细节

*光影 美术 动画* · 本机实跑 · M09 T12 G10 P05

先看 F36 闭合的叶片，再看 F143 打开时的铜边。涂层、伤痕与水珠应该附着在同一块材料上。电车例把车身和地面镜像放在同一时刻求值，雨水扰动反射，路面的磨耗留在原地。

需要 C++20。本机 Apple Clang 21 的材质自检通过，两张灯具图与包内记录一致。电车顺播 F75→F76 和直跳 F76 一致。与 Debian GCC 参考帧比较，160×90 中有 2,646 个像素至少一个通道不同，平均绝对通道差 0.6103/255，最大差 108。误差不能一概当作舍入，未验证整段影片或任意视点。

## T18 共享 128 件道具，旧镜会跟着换色吗？

*美术 素材 工程* · 原生工程 · K03 K04 M08 T16 T39

在 Blender 中重开独立复制和几何节点两份工程。独立复制占 8,674,720 字节，几何节点占 493,348 字节。两者视口求值展开都是 163,840 个三角形。减少原生文件体积不保证同等幅度的计算节省。

对照镜头分别固定在 v1 和跟随 current，后者切换到 v2 时需复核第二机位。

重开历史交付与当前镜头时，探针没有发现缺失的外链库和普通文件贴图。它不覆盖图像序列、模拟历史和所有间接引用。

## T19 闪白只在 F17 · 稀疏抽帧与连续复看

*审片 导演 剪辑* · 本机实跑 · K06 K05 T11 P06 H16

每条 36 帧，12 fps。A 与 D 只有 F17 不同。每五帧抽一张，两者全部相同。原生成器复建的盲看输入与附件逐字节相符。点击连续帧逐张检查，别把画面突变直接判成错误。

生成器需要 NumPy。本机将 A、D 分别无损封装成 FFV1 后送进已安装的审片工具。A 没有复看窗口，D 返回 `double_jump`，覆盖 F15–19。G 与 D 的画面相同，导演允许 G 的闪光，所以处置不同。

## T20 复拍时用离轴地标对齐传感器

*摄影 工程 后期* · 本机实跑 · M07 T05 A04 M03

[投影函数](camera/filmfit.py)

相机朝局部负 Z，取离轴点 (0.5, 0.25, −2)，传感器 36 × 24 mm，输出 1920 × 1080。36 mm 镜头水平适配得到 (1440, 300)，垂直适配得到 (1365, 337.5)。在本机 Blender 5.2.3 用 world_to_camera_view 复算，坐标差小于 0.00002 像素。

```bash
python3 collections/camera/filmfit.py --point .5 .25 -2 --size 1920 1080 --lens 36 --sensor 36 24
```

输出从左上角计。只处理方像素、无移轴、无畸变的中心透视，坐标可落在画外。切到 3:2 的画幅，两个适配方式会重合。

## T21 荷灯 · 把金属高光的扫过时刻推迟十帧

*光影 摄影 动画* · 原生工程 · G01 G03 T01 T02 H09 T37

[表面绑定与条灯轨迹](lighting/lightkit.py)　[延时副本](../samples/lotus/source/delay.py)　[灯组重配](lighting/relight.py)　[1A 测量与复核](../samples/lotus/1A.md)

用 `bind_surface` 记下镶珠的局部点与法线，`sweep_strip` 按每帧机位重算反射。把轨迹和功率一起从 F51 移到 F61，到达时均为 88 W。Blade 亮度质心拟合过零约晚 9.2 帧。只加一挡的对照复用原 EXR，过零时刻不变。

```bash
B=blender
"$B" -b --factory-startup --disable-autoexec -noaudio samples/lotus/rig/LOTUS.blend \
  --python-exit-code 1 -P samples/lotus/source/delay.py -- .work/lotus-delay --hit 61
```

Blender 5.2.3 只读原工程，另存 F40–71 的副本与轨迹。绑定适用于刚体和可逆缩放，变形表面需另跟踪。32 帧六组线性重建相对 L2 均小于 6×10⁻⁸。一次匿名复核未看出延迟。

## T22 隙光（slit） · 四叶遮扉、Gobo 图案片与木格栅反弹

*光影 摄影 美术* · 本机实跑 · G02 G13 T14 T21 H27 H32

[面灯光学遮罩](lighting/barndoor.py)　[遮扉基准](lighting/1B.md)　[隙光场景](../samples/slit/source/slit.py)　[渲染](../samples/slit/source/render.py)　[间接光对照](../samples/slit/1B.md)

正视近、远两面，物理遮扉的 90% 到 10% 过渡宽 31.95、95.94 mm，解析遮扉均为 2.58 mm。独立 Gobo 灰片按 Non-Color 读取，中心透过率与 128/255 相差 2.23×10⁻⁸。

```bash
B=blender
"$B" -b --factory-startup --disable-autoexec -noaudio --python-exit-code 1 \
  -P collections/lighting/bench.py -- .work/slit-wheel --demo
```

上例保存图案轮工程并渲染 F0、24、48。全套半影测量见 H27，使用 Cycles 5.2 Metal。另看《隙光》F48 铜饰，原木相对去色木材的间接红通道均值增约 5.15%，直接光各通道均值差至多 2.22×10⁻⁸。单个灯组同时含直接和间接光。

## T23 穿廊（shaft） · 窗缝体积光、浮尘与前景黑位

*光影 摄影 后期* · 本机实跑 · G08 G09 G16 T28 H09

[有界体积与世界分层](lighting/volume.py)　[采样基准](lighting/volume_bench.py)　[廊柱与尘粒](../samples/shaft/source/hall.py)　[渲染](../samples/shaft/source/render.py)　[跟踪测量](../samples/shaft/source/measure.py)

《穿廊》96 帧用世界坐标限定雾区，尘粒另建几何。83 帧有可测前柱，柱内 Volume Direct 最大值为 0。312 次尘粒检测中，按世界轨迹命中 270 次，按固定画面坐标命中 13 次，前者命中点的中位偏差为 0.46 px。

```bash
B=blender
"$B" -b --factory-startup --disable-autoexec -noaudio --python-exit-code 1 \
  -P samples/shaft/source/render.py -- .work/shaft-test --pilot 8 40 67 95
```

四帧试拍只查位置。全段读数见本机 `samples/shaft/candidates/02/measurements.json`。Cycles 5.2.3 Metal 使用 Null Scattering、体积反弹 0，`step_rate` 只影响有偏积分。单窄窗 Portal 另测于 T28。

## T24 照梅（halo） · 辉光、红偏反射晕与遮挡鬼影

*光影 后期* · 本机实跑 · G06 G07 T02 H28

[线性卷积](lighting/optics.py)　[合成器节点](lighting/optics_nodes.py)　[照梅双版](../samples/halo/source/run.py)　[渲染](../samples/halo/source/render.py)　[测法](lighting/03-optics.md)

从 Emission 或独立灯组取灯芯的正值。每支按强度将「卷积层减原发光层」加到底片。48 帧同底片 H.264 4:2:0 解码后，铜丝平均对比为 172.99 和 173.07（255 标度），黑位测区最大差 0。F14–19 全遮挡，鬼影增益归零。F37 灯芯出画，响应仍为 0.855。

```bash
python3 -B collections/lighting/optics_bench.py --unit
```

NumPy 跑十项数学检查。完整对照需 Blender 5.2 Metal、FFmpeg 和 Pillow。节点 Blur 近似离线卷积，红偏未按实物胶片标定。限不透明 RGB，切镜须重置 `FlareState`。

## T25 云雷（glint） · 校准金属细纹的粗糙度，减少闪烁

*光影 美术 后期* · 本机实跑 · G05 P05 T12 T26 H29

[七级斜率矩与材质](lighting/microsurface.py)　[同曲率试片](lighting/microsurface_bench.py)　[铜镜](../samples/glint/source/mirror.py)　[渲染](../samples/glint/source/render.py)　[云雷测法](lighting/04-microsurface.md)

对同一周期高度图，先按像素足迹插值矩，再把协方差主轴转成 GGX 粗糙度与各向异性。16 spp 线性试片配准后帧差 RMS 从 0.5842 降到 0.0455，过滤后主轴角误差 0.91°。另测《云雷》48 帧镜背局部，显示域高频帧差 RMS 降 71.3%。

```bash
python3 -B collections/lighting/microsurface_test.py
```

NumPy 只查矩、方向和配准。Cycles 5.2 Metal 用公制 UV，改焦距或画幅后重跑 `calibrate`。足迹封顶 32 texel，展宽为经验近似，不能修复轮廓断线。宝石色散见 T26。

## T26 漱玉（caustic） · 水底 MNEE 焦散与宝石色散

*光影 美术 动画* · 本机实跑 · G10 G11 T03 T25 H30

[波面、刻面和落光](lighting/caustics.py)　[独立基准](lighting/caustics_bench.py)　[水盂和石托](../samples/caustic/source/dish.py)　[渲染](../samples/caustic/source/render.py)　[漱玉测法](lighting/05-caustics.md)

水深 69 mm，以零波平水 `flat-on` 为参照，平底和阶梯弧底的通量回收率为 73.9% 和 68.5%。宝石用 89 个硬切面、三波段玻璃，石托落光用 NumPy 前向追迹。白场平均回返 0.99695，通道极差 0.00133。

```bash
python3 -B collections/lighting/caustics_bench.py --test
```

上例只查几何与折射。16 次渲染对照用 Cycles 5.2.3 Metal。水面用平滑法线，切换阴影焦散时关闭持久缓存。MNEE 几何项有上限，正交板仍有暗十字纹。宝石落光独立于 MNEE，RGB 三点采样不能做光谱计量。

## T27 灯阵按节拍错开，换色温时检查灰卡

*光影 音乐 动画* · 本机实跑 · G12 T09 T28 H31

[节拍包络与色温](lighting/rhythm.py)　[灰卡与灯阵](lighting/rhythm_portal_bench.py)　[实测条件](lighting/06-rhythm-portal-bounds.md)

把节拍、灯具 ID 的微小相位差和沿阵列传播的延迟分开。灯面发光与实际功率各写一条曲线。线性 RGB 按 Rec.709 亮度归一，Metal 灰卡在 2200 K 和 6500 K 的 Y 均约为 2.129489。

```bash
python3 -B collections/lighting/rhythm.py
```

本次 CPU 自检的六盏灯在 F12 包络极差约 0.443，H31 先前记录为 0.430。灰卡另用 Blender 5.2.3 渲染。等线性亮度不保证有色材质和显示变换后的观感一致。

## T28 暗室窄窗 Portal 与雾中接触阴影

*光影 后期 工程* · 本机实跑 · G14 G16 T23 T27 H31

[窗洞采样和接触 AO](lighting/portals.py)　[双种子对照](lighting/rhythm_portal_bench.py)　[耗时和边界](lighting/06-rhythm-portal-bounds.md)

单窗 0.45 × 1.2 m，32 spp 不降噪。安装 Portal 后墙面双种子相对 RMS 从 2.527 降到 0.869，均值从 0.006354 到 0.006382，单帧从 0.36 s 增到 0.62 s。另测直角接缝，随视距衰减 AO，1.5 m 和 22 m 的系数分别约 0.581、0.964。

```bash
python3 -B collections/lighting/portals.py
```

上例只查解析衰减和预算预设。渲染用 Apple Silicon Metal、`AreaLight.cycles.is_portal` 和跨物体 AO。换暗室需覆盖各主要采光口并复测噪声与耗时。AO 用视距近似雾衰减。

## T29 锁扣声音对不齐，先找拟音素材里的触点

*声音 剪辑* · 本机实跑 · R01 P04 P09 T30 T37 H22

[录音摆放与临时拟音](audio/foley.py)　[触点测试](audio/audio_bench.py)　[声音与音乐](audio/README.md)

`place_take` 从目标采样减去 `contact_offset_samples`。48 kHz 测试信号保留 30 ms 前导，触点定在 48000，文件从 46560 放起，峰值距触点 7 个采样。铜锁草图在 0.15–2.20 s 的包络最大回升约 0.204 dB。

```bash
python3 -B collections/audio/audio_bench.py --test
```

需要 NumPy 和 FFmpeg。测试用合成信号模拟带前导的录音。实录须自行标触点。木构受力、锁扣和闸叶等 `temp_sketch` 只供试演。

## T30 分轨混音 · 锁声挪了，怎样重算空间返回与音乐侧链？

*声音 音乐 后期* · 本机实跑 · T08 T29 T31 P09 R10 H22

[多总线混音](audio/mixer.py)　[侧链](audio/duck.py)　[分轨回读](audio/audio_bench.py)

只移锁声 14,000 个采样。隔离该声源后，共享 Space 返回在淡出前的平移残差峰值为 1.11×10⁻¹⁶。侧链凹口按 120 个采样步长测得移动 13,800，容差 ±240。F46 版磁盘分轨求和最大误差约 1.34×10⁻⁷。

```bash
python3 -B collections/audio/audio_bench.py --render .work/mix-replay
```

导出需 NumPy、SoundFile 和 FFmpeg。该例 PCM 和 AAC 解码均为 −19.2 LUFS，真峰分别为 −6.5、−6.4 dBTP。换实测脉冲响应先查前 5 ms 的直达声。多声源共用返回时应重算发送，平移整条返回会拖走其他声源。

## T31 改音乐动机的句尾，让首音等到落锁之后

*音乐 声音 剪辑* · 本机实跑 · R02 R05 T09 T29 T37 H22

[速度图、动机和分声部导出](music/motif.py)　[锁点与半拍试验](audio/audio_bench.py)

`firstlight_motif` 用 96 BPM 写八拍。固定版首音在第 4.5 拍处，从零计为采样 135000，晚于 F46 和 F53 两个锁点。24 fps、48 kHz 下半拍为 7.5 帧，时间线前移半拍实得 −15,000 个采样。无旋律版与 Drone 干轨逐采样相同。

```bash
PYTHONPATH=collections python3 -B -c 'from music.motif import firstlight_motif; t, m = firstlight_motif("open"); print(t.cue_table([4.5, 8]))'
```

需要 NumPy。`replace_cadence` 换指定声部的句尾。改 `lock_type="follow"` 才让乐句跟随触点。分轨和 MIDI 保留可改事件，音色及跨宿主回读另验。

## T32 摄影机换了焦距，离轴地标和焦点还对吗？

*摄影 导演 工程* · 本机实跑 · A03 A04 M07 D04 T20 T38 H23

[投影、揭示与屈光度拉焦](camera/cine.py)　[轨道和原生对照](camera/camera_motion_bench.py)　[测量条件](camera/README.md)

`Pinhole` 按画幅、像素比例和移轴投影，180 个样本对照 Blender，最大二维误差 0.00035844 px。`pull_focus` 在 2 m 和 6 m 之间按屈光度插值，中点是 3 m。视廊筛选保留 160 个实例中的 129 个，25 个 CPU 姿态的侵入计数从 406 降到 0。

```bash
python3 -B collections/camera/camera_motion_bench.py --test
```

命令只用标准库。原生对照需按 H23 在 Blender 5.2.3 运行 `--blender`。调用方剔除镜后点并处理输出缩放。改用贝塞尔轨道或运动实例要重采样视廊。

## T33 动画握持不滑手，松开后保留重量与余动

*动画 表演 机械* · 本机实跑 · P01 P08 R07 T06 T34 T38 H23

[刚体夹持、重量与循环](animation/motion.py)　[三点夹持和跳帧检查](camera/camera_motion_bench.py)

`attach` 在手部局部坐标锁住道具，`detach` 从离手姿态接回自由轨。F8–32 闭区间检查三个不共线锚点，最大漂移 CPU 为 1.69×10⁻¹⁶ m，Blender 烘焙后为 1.005×10⁻⁷ m。原生场景 97 个时刻顺播、乱序直跳和倒播的快照最大差为 0。

```bash
python3 -B collections/camera/camera_motion_bench.py --test
```

标准库检查含四种 `weight` 曲线与循环接缝。原生烘焙另需 Blender 5.2。锁定刚体位姿不能排除手指穿模，重复的循环末帧只供核对。

## T34 机械传动相位正确，为什么两帧之间还会碰？

*机械 动画 工程* · 本机实跑 · A05 A06 T10 T33 T37 H23

[行星轮、凸轮与区间碰撞](mechanics/kinematics.py)　[反例与网格抽查](camera/camera_motion_bench.py)

`Drive` 以未取模主轴角驱动。主轴 3.5 圈，行星架 1 圈，解析啮合相位残差不超过 5.05×10⁻¹³ rad。碰撞反例两端净距均为 +24.105 mm，半帧为 −2 mm。窄碰撞在 0.171875 处检出。

```bash
python3 -B collections/camera/camera_motion_bench.py --test
```

标准库跑解析检查。`sweep` 需保守速度上界，返回的碰撞时刻只证明该处相交，不宜当作首次接触声点。`unresolved` 表示未判定。内置叶片间隙下界约 0.05249 mm，换网格和烘焙步长后须重验。

## T35 多轨剪辑 · 滚切画面，锁住声音和总片长

*剪辑 声音 工程* · 本机实跑 · T07 P02 R09 T36 T37 T38 T42 H24

[可重开的时间线](edit/timeline.py)　[双剪法对照](edit/edit_review_bench.py)　[交换与返修](edit/README.md)

24 fps 合成例里，`roll_cut("S02", 4)` 将画切从 F45 移到 F49，声切留在 F45，形成四帧 J-cut。改为 −4 得到 F41 的 L-cut。三种帧率共 11 个导出版本，解码 PCM 与预期的最大差为 0。

```bash
python3 -B collections/edit/edit_review_bench.py --test
```

需 Python 3.10+、NumPy、FFmpeg 和 FFprobe，重建 `.work/edit-review-bench/` 同名测试件。V1 连续、源同速，滚切受两侧余量限制。JSON 可重开，EDL、FCPXML、OTIO 只做字段回读，未验证剪辑软件导入。

## T36 自动审片 · 从单帧闪白查到声画与收据

*审片 后期 剪辑* · 本机实跑 · K06 T11 T15 T16 T19 T35 T40 T42 H24

[连续扫描、声画与收据](review/qc.py)　[反例生成器](edit/edit_review_bench.py)　[判定条件](edit/README.md)

36 帧样件连续解码在 F17 报 `double_jump`，复看 [15,20)。每五帧取一次只看了 8 帧，漏检。另测背饰缺失，正面差 0 像素，背面差 196。逐项替换或移走收据列出的 11 项依赖，两组都拒绝了 11 次。

```bash
PYTHONPATH=collections python3 -B -c 'from review import qc; print(qc.scan(".work/edit-review-bench/flash.mp4")["events"])'
```

先按 T35 生成测试件。`av_report` 另查首尾采样、静音、削波和响度。快速运镜可能触发误报，时长对齐不能证明动作同步。收据只覆盖列出的依赖，技术通过后仍须原速看听。

## T37 启明 · First Light 双机位四版，藏因与晚锁七帧

*光影 机械 摄影 声音 音乐 动画 剪辑 审片* · 待审样片 · H25 T21 T29 T30 T31 T32 T34 T35 T36 T40 T41 T42

[双剪法与封装](../samples/firstlight/source/assemble.py)　[藏因 Cut C](../samples/firstlight/source/cut_c.py)　[建景](../samples/firstlight/source/scene.py)　[逐帧渲染](../samples/firstlight/source/render.py)　[分轨](../samples/firstlight/source/sound.py)　[工程说明](../samples/firstlight/README.md)

《启明》两机位各 120 帧，Cycles Metal 1280×720、24 spp。A 在 F54 从机关切到日轮，B 从日轮起在 F34、F62 切换，C 零重渲复用同一 240 帧与 F46 母带，在 [0,76) 全程隐藏机关、直到 F76 才切回揭示因果。晚锁版复用 B 的 H.264 码流，F46 → F53，24 fps、48 kHz 下实测 +7f = +14,000 个采样。Space 和侧链 Music_Drone 随动，七条对照轨逐采样不变。

```bash
python3 -B samples/firstlight/source/assemble.py --latch-frame 46 --out .work/firstlight/replay
python3 -B samples/firstlight/source/cut_c.py
```

需同一 Blender 5.2.3 工程和 240 张带清单的底片、NumPy、SoundFile、Pillow、FFmpeg、FFprobe 与 Video Studio 的 `flow.py`。本机 `.work/firstlight/edits/` 与 `edits/cut_c/` 四版各 5 秒、240,000 个立体声采样帧，起点差与长度差均为 0，均为 High 4.1 sRGB 1-13-1，收据状态 `watch`，待原速看听。`--dry-run` 只用两张静帧。

## T38 钥匙 · Key 三机位柜台戏，只移一次反应镜

*导演 表演 摄影 动画 剪辑 声音 审片* · 待审样片 · R06 H26 T29 T32 T33 T34 T35 T36 T40 T41 T42

[双剪法](../samples/key/source/assemble.py)　[动作与拉焦](../samples/key/source/scene.py)　[三机位渲染](../samples/key/source/render.py)　[声音](../samples/key/source/sound.py)　[工程说明](../samples/key/README.md)

《钥匙》按 R06 把修伞铺交接拆成全景、手部、听者三机位（各 216 帧、共 648 帧 1280×720 24 spp Metal 正片），两版共用 `linger` 表演与同一母带。B 从 A 只做一次 `roll_cut("reaction", 24)`，反应镜由 [100,130) 缩到 [124,130)，30 帧变 6 帧。F128 访客俯身咬断伞线的声音先入，F130 回手部，两版保留两帧 J-cut。

```bash
python3 -B samples/key/source/scene.py
python3 -B samples/key/source/assemble.py --root .work/key-copy --dry-run
```

首行只验动作解算（`linger` 与 `take_first`）。正片 648 帧与 `CutA_Linger.mp4` / `CutB_Business.mp4` 位于本机 `.work/key/final/`，各 9 秒、24 fps、216 帧、432,000 个立体声采样帧，解码 PCM 对锁定母带最大差为 0，通过 High 4.1 sRGB 1-13-1 严格影调核验。技术状态 `watch`，仍须原速看听。

## T39 素材许可 · 能在本机剪，能否随工程交付？

*素材 工程 审片* · 本机实跑 · R08 T18 T40 H33

[MIT 许可](../LICENSE)　[素材卡与派生链](assets/rights.py)　[许可反例](assets/assets_bench.py)　[发布检查](../tools/release_audit.py)　[原件登记](assets/cards/studio_lab_originals.json)　[审核约定](assets/README.md)

`local_edit` 单列本机编辑。四种交付分别看归档 `archive`、公开成片 `public_film`、客户源件 `client_sources` 和公开仓库 `public_repo`。沿 `AssetCard.lineage()` 追到每个输入。Studio Lab 源码与公开包内 18 项原创资产采用 MIT 许可；两件只读《荷灯》母版保持未修改并从公开分发目录排除。

```bash
python3 -B collections/assets/assets_bench.py --test
python3 -B tools/release_audit.py
python3 -B tools/release_audit.py --stage-public /tmp/studio-lab-public --strict
```

需 Python 3.10+、NumPy、Git 与本机 Blender 5.2（只读校验 `.blend` 全部 6 类内嵌资源）。默认发布检查会在临时目录构建并核验 MIT 公开包（`public_bundle_ready=true`），完整工作区因含两件只读母版保持 `release_ready=false`；对 `--stage-public` 输出目录执行 `--strict` 返回 `release_ready=true`。通过扫描不能代替授权审核。

## T40 后期交付 · 4:2:0 吃掉细线，怎样从镜头记录查到成片与材质？

*后期 审片 光影 工程* · 本机实跑 · P05 D05 T11 T24 T25 T36 T37 T38 T39 T43 H34

[色彩与通道检查](post/color_audit.py)　[合成对照](post/post_bench.py)　[逐镜核验](post/shot_audit.py)　[材质与钻戒对照](post/materials_bench.py)　[字段与边界](post/README.md)

亮度近似相等的红蓝条宽 1 px 时，R−B 对比从 4:4:4 的 400 降到 4:2:0 的 0。加宽至 2 px，对齐时为 399，错开 1 px 又降到 0。另测透明边缘，线性合成应为 0.275，重复预乘得到 0.125。`materials_bench.py` 另以物理基线对照 P05 青铜磨损（边棱/凹槽高光比 12.73× CPU / 12.10× Metal vs 均匀绿噪 1.01×/0.98×）、锯材纵横与端面纹理（7.02× / 16.93×），以及 D05 单色无辉光八面体钻戒转台（暗面率 90.8%，相对 Metal 线性 MAE 0.0371）。

```bash
python3 -B collections/post/post_bench.py --test
python3 -B collections/post/materials_bench.py --test
python3 -B collections/post/shot_audit.py --test --strict
```

`validate_shot_sidecar` 查字段结构。`shot_audit` 核对镜头名、帧号、尺寸、24 fps、参考帧及《启明》《钥匙》高清成片交付。每份 `sidecar.json` 区分场景通道、盘上文件、显示变换与验证状态。

| 参考文件 | 镜头记录与帧号 |
|---|---|
| 线性 EXR，FLOAT | [荷灯 F128](../samples/lotus/sidecar.json) · [隙光 F48](../samples/slit/sidecar.json) · [穿廊 F40](../samples/shaft/sidecar.json) · [照梅 F3](../samples/halo/sidecar.json) |
| 16 位 RGB PNG | [云雷 F24](../samples/glint/sidecar.json) · [启明 F92](../samples/firstlight/sidecar.json) |
| 8 位 RGB PNG | [漱玉 F24](../samples/caustic/sidecar.json) · [钥匙 F96](../samples/key/sidecar.json) · [撕不干净 F90](../samples/tear/sidecar.json) |

本机用 Python、NumPy、FFmpeg 与 FFprobe 9.1 核对了 9/9 份记录、参考帧及五版 1280×720 High 4.1 sRGB 1-13-1 成片（《启明》三版与《钥匙》两版，F0 平均 Y 偏移均 ≤ 0.024 码值、F0 Y MAE ≤ 0.602、峰值 BRNG ≤ 0.116%、0 损坏帧）。严格检查通过，原速看听仍待完成。`--strict` 让交付检查失败时返回非零。

## T41 导演案例 · 切给听者，还是改变拿钥匙的时刻？

*导演 表演 剧作 摄影 剪辑* · 本机实跑 · D00 D01 D02 D03 D04 D05 D06 R06 R07 T02 T37 T38 H35

[案例与反例](directing/casebook.py)　[视线、停留与切点](directing/staging.py)　[连续性与分镜](directing/preprod.py)　[检查脚本](directing/directing_bench.py)　[输入约定](directing/README.md)

四张卡分别问《启明》先看机关还是晨光、《钥匙》何时拿走和何时看听者、《荷灯》怎样压暗水面。两版《钥匙》沿用同一次 `linger` 表演，代理只在 [100,124) 换机位。反应镜从 30 帧缩到 6 帧，平均镜长仍为 43.2 帧，相邻镜长差的绝对值均值从 42 增至 66 帧。

```bash
python3 -B collections/directing/directing_bench.py --test
PYTHONPATH=collections python3 -B -c 'from directing import query_cases; print(query_cases("听者", topic="reaction"))'
```

另换动作顺序 `take_first` 才将拾取从 F166 移到 F104，松手 F96、断线 F128 不变。`ActionTimelineFactChecker` 对师傅是否知道车次返回 `unknown`。32 帧交叠对白测试里，`listener_hold_metrics` 按人物标注在 F12 量到 J-cut −3 帧和 L-cut +4 帧。`sightline_visibility` 只查几何遮挡，视线畅通不代表角色在看。

标准库跑 15 项。节奏比较读取现有 QC 和时间线，缺少成对的本机 QC 文件会跳过对应检查。案例保留反例与失效条件，不自动导演、不做审美评分。

## T42 剪辑交换与时域预热 · 切点没漂，为什么返修首帧和音乐底变了？

*剪辑 审片 后期 声音 工程* · 本机实跑 · T08 T11 T30 T35 T36 T37 T38 R09 R10 H24

[交换格式与返修依赖](edit/roundtrip_bench.py)　[预热与侧链对照](review/temporal_bench.py)　[时间线](edit/timeline.py)

24 fps、48 kHz，合成时间线一份、《启明》三份、《钥匙》代理两份。重开 JSON 并独立回读逐轨 CMX 3600 NDF EDL、FCPXML 1.9 和 OTIO，源区间与成片区间最大漂移 0 帧。合成例 F53 加 720 个采样落在 106720，只改采样偏移使 `@final` 过期，镜头仍有效。

```bash
python3 -B collections/edit/roundtrip_bench.py --test
python3 -B collections/review/temporal_bench.py --test
```

Python 在临时目录重导，缺少本机样片工程时跳过对应项。只有工程 JSON 保留完整事件表。测试限直切子集，未验证第三方剪辑软件导入或播放。

FFmpeg 9.1 五帧因果均值 `tmix` 从 F60 冷启动得到 250、200、150、100、50。预读 [56,65) 并丢掉前四帧，F60–64 均为 50，与全片的最大误差从 200 降至 0。四帧历史只适用本例。另测 48 kHz 侧链，保留控制信号时稳态增益 −9.0309 dB，静音控制后为 0 dB，两秒差值 RMS 为 0.030983。导出时应保留控制总线，避免混入可听总和。

## T43 撕不干净 · Clean Tear 跨题材借用固定与两版结局

*导演 表演 美术 剪辑 声音 工程* · 待审样片 · R06 D06 T33 T35 T36 T39 T40 T41 H41

[建景与借用固定](../samples/tear/source/scene.py)　[渲染](../samples/tear/source/render.py)　[拟音](../samples/tear/source/sound.py)　[双结局组装](../samples/tear/source/assemble.py)　[镜头记录](../samples/tear/sidecar.json)　[工程说明](../samples/tear/README.md)

《撕不干净》按 R06 的校园公告板意象做 4 秒（96 帧、24 fps、48 kHz）无对白固定机位诗意短片，并通过 `tools/borrow.py` 将所需的 Studio Lab 模块连同 SHA-256 固定到独立项目目录的 `vendor/studio_lab/`。全片共用一条底片与 `temp_sketch` 声带，对比两个排他出点：A 留到 F96 看气泡重新拱起（4.45 mm），B 在压平后的 F72 硬切结束（不额外编码黑帧）。

```bash
python3 -B samples/tear/source/scene.py --pin .work/tear-copy
python3 -B tools/borrow.py verify --manifest .work/tear-copy/vendor/studio_lab/BORROW_MANIFEST.json
```

全程序生成 0 外链贴图，288 次顺序/乱序/倒序寻帧漂移为 0，修改任意借入文件都会在编码前被拒绝。双版收据均登记全部借入文件哈希，技术状态 `watch`，仍须原速看听与观众盲测。

## T44 导演技法与运镜调度 · 让观众逐渐意识到建筑的巨大

*导演 摄影 剪辑* · 本机实跑 · D01 D04 A03 A04 T32 T41 T49 H35

[复合运镜](camera/moves.py)　[注意力与图形匹配](directing/attention.py)　[导演技法卡](directing/techniques.py)　[运镜对照](directing/v02_directing_bench.py)

先给观众看清提灯人的身高，再让灯杆掠过或沿窗格抬升。用 `query_techniques` 按意图找到 `scale_reveal_architecture`，用 `instantiate_technique` 选机位，交给 `bake_camera_move` 逐帧取样。

运行 `python3 -B collections/directing/v02_directing_bench.py --test`。三种运镜终点的立面都占画高 88.5%，角高度分别约 44.2°、46.2°、51.8°。固定机位只变焦无法改变这个夹角。几何量能核对取景，压迫感还要并排看 T49。

## T45 声音艺术与实录链路 · 材质力度距离、跨镜雨声与音乐留白

*声音 音乐 剪辑* · 本机实跑 · R01 R02 R10 P04 P09 T29 T30 T31 T38 T48 H22

[材质拟音与雨声](audio/foley_lib.py)　[配乐段落与留白](music/arc.py)　[声音对照](audio/v02_sound_bench.py)　[实录替换示例](../samples/key/source/sound.py)

听玻璃落在木面上的差别。用 `materialize_contact` 改触碰力度，固定力度后用 `apply_distance_space` 改远近。跨镜共用一条 `render_ambience_bed` 雨声，在门铃处用 `BreathWindow` 给音乐留白。

运行 `python3 -B collections/audio/v02_sound_bench.py --test`。测试配乐在留白处降低 18 dB。《钥匙》用 `--recorded-dir` 读入带来源和接触点的 WAV，保留 1,440 个前导采样，F28 触点落在第 56,000 个采样，误差为 0。未替换的程序声仍标 `temp_sketch`。

## T46 电影美术与表现力动画 · 模块化建筑、生活痕迹与参考曲线提取

*美术 动画 光影* · 本机实跑 · P01 P03 P05 P08 T06 T33 T48 T49 H42

[建筑布局](art/architecture.py)　[陈设与表面](art/dressing.py)　[美术说明](art/README.md)　[表现力动画](animation/expressive.py)　[场景与动作对照](art/v02_art_anim_bench.py)

用 `generate_facade_layout` 定门窗和货架，再用 `scatter_lived_in` 摆放日常物件。让物件先回撤、越过目标再停稳，`expressive_move(0, 1, 72)` 可分别检查预备、过冲和回稳。

运行 `python3 -B collections/art/v02_art_anim_bench.py --test`。动作从约 −0.12 到 1.08，最终回到 1。`extract_motion_from_video` 在选区内跟踪亮点，24 帧合成圆片的质心平均绝对误差约 0.021 px。遮挡和复杂实拍需另验。

## T47 增量返修 DAG 与公开版独立索引 · 只重算受影响阶段

*工程 审片 剪辑* · 本机实跑 · R08 R09 K07 T15 T39 T42 T48 H24

[返修依赖图](../tools/incremental.py)　[全量对照](../tools/incremental_bench.py)　[公开索引](../tools/public_index.py)　[隔离检索](../tools/public_index_bench.py)　[命令行](../lab.py)

用 `Stage` 向 `ProductionGraph` 声明输入和材质，先用 `plan_revision` 查影响范围。锁声提前三帧，`execute_plan` 只重算分轨、混音和封装。玻璃改变间接光时，要把受影响的机位都列入依赖，整镜重渲。

`python3 -B tools/incremental_bench.py --test` 的五次返修都与全量重建逐字节一致，执行 16 个阶段、复用 49 个。公开包直接运行 `python3 -B lab.py --public 增量 返修`，用 `python3 -B tools/public_index_bench.py --test` 复核无本机阅读器时的检索与源行。

## T48 雨夜便利店 · Last Warm Light 四镜头 24 秒情绪短片

*导演 摄影 美术 动画 声音 音乐 剪辑 审片* · 待审样片 · T44 T45 T46 T47 T49 H42

[场景与机位](../samples/konbini/source/scene.py)　[续渲](../samples/konbini/source/render.py)　[声音](../samples/konbini/source/sound.py)　[组装](../samples/konbini/source/assemble.py)　[返修图](../samples/konbini/source/pipeline.py)　[镜头记录](../samples/konbini/sidecar.json)　[工程说明](../samples/konbini/README.md)

从暗巷绕到雨窗，切进店内拿起热咖啡，最后从罐标切回店窗。24 fps 共 576 帧，三处画切在 F144、F288、F432。F252 的门铃先于入室 36 帧，48 kHz 下提前 72,000 个采样。

参考平台 Apple Silicon Metal 已完成全部 576 帧（568 新渲 + 8 复用，3438.91 s，24 spp）并在 `final/` 交付完整 24 秒 H.264 High 4.1 1-13-1 成片与 48 kHz 无损 ALAC 音轨（`placeholder=false`，三处切点零偏差，PCM 与母带逐样本一致，通过 `shot_audit --strict`，`flow=watch` 待人工审片）；`dry-run/` 另保留八帧试剪。

## T49 巨构尺度揭示 · Scale Reveal 三种运镜实拍范例

*导演 摄影 美术 光影* · 待审样片 · D01 A03 A04 T44 T46 T48 H43

[三机位建景](../samples/scale_reveal/source/scene.py)　[续渲与对照图](../samples/scale_reveal/source/render.py)　[四版组装](../samples/scale_reveal/source/assemble.py)　[镜头记录](../samples/scale_reveal/sidecar.json)　[工程说明](../samples/scale_reveal/README.md)

同一名 1.75 m 提灯人、同一座 64 m 高的主立面。用 3 秒（72 帧）对比低位后拉仰拍、前景灯杆擦过与窗格竖直升降。按机位投影，前两路在 F33、第三路在 F32 开始露出立面。F71 立面中线覆盖画高 88.5%。

参考平台 Apple Silicon Metal 已完成全部 216 帧（3 机位 × 72 帧，24 spp，971.66 s）实渲并在 `final/` 交付三路单机位全帧成片与三路同屏对比片（`placeholder=false`，收据与 `shot_audit --strict` 全部通过，`flow=watch` 待人工审片）；`dry-run/` 另保留 4 关键帧定帧预览。

## T50 自然环境与天气过渡 · 风场枝叶、雨丝涟漪与分层雾

*美术 光影 动画* · 本机实跑 · G14 G16 T17 T46 T48 H42

[自然环境与天气](art/nature.py)　[天气物理对照](art/nature_bench.py)

用 `WindField` 和 `sway_chain` 驱动枝叶与灯笼的相位滞后次级摆动；用 `RainField` 生成跨周期不重复的斜雨丝与 `puddle_ripples` 非色散阻尼径向波纹；用 `WEATHER_PRESETS`、`interpolate_weather`、`wind_from_weather` 与 `rain_from_weather` 联动分层雾光学深度、风场雨丝、湿润粗糙度、色温与雨声增益，全程支持任意帧直跳。

运行 `python3 -B collections/art/nature_bench.py --test`。9 项 CPU 回归全部通过：顺序/逆序/乱序直跳漂移 0.0，跨下落周期雨丝不重复，9,794 条雨丝斜角误差 4.15e-14 rad，分层雾斜程光学深度较中点数值积分误差 1.18e-9，单滴涟漪半径按波速线性扩散并单调衰减；`apply_weather_world` 另已在无头 Blender 5.2.3 LTS 验证构建 12 节点 `SL / Weather` 世界着色树。

## T51 多部件机械表现力编排 · 节奏错落、质量耦合与零穿透锁止

*动画 机械 导演* · 本机实跑 · P01 P08 T06 T33 T34 T46

[机械编排与混合弹簧](animation/choreography.py)　[表现力对照](animation/choreography_bench.py)

把多部件展开（如万象神宫多瓣亭阁或机关阵列）从匀速 CAD 工程演示变成带重量与节奏的电影表演。`PartSpec` 将质量耦合至加速度、预备与自然落定频率；`stagger_cascade` 提供 `golden`/`accelerating`/`wave`/`breath` 节奏并强制间隙约束；`hybrid_keyframe_dynamics` 以解析阻尼弹簧实现 0.0 漂移的 `spring_follow`、C1 连续衔接 `c1_blend` 与零穿透机械锁止 `lock_impact`。

运行 `python3 -B collections/animation/choreography_bench.py --test`。解析弹簧较精细 RK4 误差 ≤ 2.14e-11，C1 接缝速度跳变 1.57e-6/帧，硬锁止穿透为 0.0；12 瓣亭阁展开对照将起止变异系数从 0 提升至 0.326、峰均速比从 1.0 提升至 3.51，全程直跳漂移 0.0。

## T52 物理参数化空间声场 · 镜像早期反射与 Eyring 立体声混响

*声音 后期 工程* · 本机实跑 · R01 R10 T29 T30 T45 T48 H22

[空间脉冲响应库](audio/spatial_ir.py)　[声学校准对照](audio/spatial_ir_bench.py)

用 `RoomSpec` 与 5 套片场空间预设（修伞木铺、瓷砖便利店、雨巷庭院、玻璃巨构中庭、石构神宫大厅），经三维镜像声源（ISM）早期反射、方位 ITD/ILD 与三频段 Eyring 扩散尾音生成双声道 48 kHz 卷积脉冲响应，可直接接入 `mixer.mix_session`。

运行 `python3 -B collections/audio/spatial_ir_bench.py --test`。五类空间实测 Schroeder RT60（0.443 s–2.786 s）与 Eyring 理论值紧密吻合，尾音互相关 IACC ≤ 0.065，距离由 0.8 m 增至 4 m 时直达混响比下降 14.65 dB；接入 `mixer.mix_session` 分轨相加误差为 0。

## T53 扩展导演技法卡 · 推拉变焦、环绕翻转、穿门与动作匹配

*导演 摄影 剪辑* · 本机实跑 · A03 A04 R03 T05 T41 T44 H35

[扩展导演技法卡](directing/techniques_ext.py)　[运镜与连续性对照](directing/techniques_ext_bench.py)

在基础六卡之外补充四套可逐帧求值的经典调度：`dolly_zoom_vertigo`（推拉变焦锁住主体像高同时背景缩放 2.14×）、`orbit_power_reversal`（150° 非匀速环绕翻转双人主导权）、`threshold_pass_through`（带门框净空校验的内外冷暖穿越）与 `action_match_continuity`（跨切动作向量匹配与 180° 轴线校验）。

运行 `python3 -B collections/directing/techniques_ext_bench.py --test`。四套技法顺序/逆序/乱序漂移均为 0.0；推拉变焦主体像高波动 4.55e-13 px（纯推轨与纯变焦反例均被拒绝），穿门净空 0.52 m（撞框反例被拒绝），动作匹配角误差 0.0°（越轴 180° 反例被拒绝）。

## T54 统一 10 技法卡与多镜头分镜预演 · 双语意图检索与剪辑表导出

*导演 摄影 剪辑* · 本机实跑 · A03 A04 R03 T35 T41 T44 T53 H35

[分镜预演编译器](directing/storyboard.py)　[预演与导出对照](directing/storyboard_bench.py)

合并基础六卡与扩展四卡为 10 套不重复技法卡，用 `query_all_techniques` 支持中英文改写检索并过滤泛词噪声；用 `Storyboard` 与 `compile_storyboard` 串接多镜头、L-cut/J-cut 声画错切，按任意全局帧零漂移取样，一键导出 `Timeline`（JSON / EDL / FCPXML / OTIO）与 Markdown 镜头表。

运行 `python3 -B collections/directing/storyboard_bench.py --test`。10 项测试在两套 Python 均通过：35 条中英改写全命中、15 条无关噪声全返回空集，360 帧四镜分镜全局直跳漂移 0.0，切点与 J/L-cut 声画错位在往返导出中精确保留。

## T55 三维声场路由与门窗声学遮挡 · 多镜自动混音与母带定标

*声音 音乐 后期* · 本机实跑 · R01 R02 R10 T29 T30 T45 T52 H22

[三维声景混音](audio/scene_mix.py)　[声学遮挡对照](audio/scene_mix_bench.py)

串联拟音、物理空间脉冲响应、配乐呼吸与混音器：按镜头三维坐标把每个发声体路由到对应空间的早期反射与 Eyring 尾音；用 `AcousticBarrier` 与 `apply_barrier_occlusion` 模拟玻璃门、木门或石墙随开合变化的连续声学滤波；对 `priority=True` 叙事提示自动触发配乐留白，并统一标定响度与峰值上限。

运行 `python3 -B collections/audio/scene_mix_bench.py --test`。7 组测试（8 项物理检查）在两套 Python 均通过：关闭玻璃门高频（4–16 kHz）衰减 57.96 dB，石殿较木铺晚混响高 +17.73 dB，优先提示使配乐自动让位 15.48 dB，实录署名严格绑定 WAV 字节摘要，导出母带 −18.0 LUFS / −7.14 dBTP、0 削波、浮点分轨相加误差 0。

## T56 电影色彩脚本审计与便携色带 · OKLab 帧分析与镜头连续性

*美术 后期 审片* · 本机实跑 · P05 D05 T40 T46 T48 H34

[色彩脚本与色带](post/color_script.py)　[色度与连续性对照](post/color_script_bench.py)

在纯标准库 + NumPy（不依赖 Pillow）下实现 sRGB↔线性 Rec.709↔OKLab 精确转换、便携 PNG 编解码（支持全部五种滤波与隔行扫描）、冷暖占比与主色调提取、`ColorScript` 逐镜审计与无外链暖调纸面编辑风格 HTML/PNG 色带条导出。

运行 `python3 -B collections/post/color_script_bench.py --test`。18 项测试在两套 Python 均通过：216 点 OKLab 往返最大误差 5e-15、对照公开参考值误差 3.61e-7，多渐变 PNG 无损往返误差 0，《雨夜便利店》四段色彩脚本审计可准确定位误着色帧并区分有意转场与意外跳色。

## T57 万象神宫 · 多瓣机械展翼 CAD 匀速与电影表现力对照工程

*动画 机械 导演 声音 美术* · 建场已验 · P01 P08 T06 T50 T51 T52 T53 H44

[双模式建景](../samples/pavilion/source/scene.py)　[双版声场](../samples/pavilion/source/sound.py)　[续渲](../samples/pavilion/source/render.py)　[双版与分屏组装](../samples/pavilion/source/assemble.py)　[镜头记录](../samples/pavilion/sidecar.json)　[工程说明](../samples/pavilion/README.md)

12 瓣青铜石构机械莲穹、12 枚冠顶铜锁销与 `light_mist` 分层薄雾，在同一 `.blend` 中并列 `CAD_Uniform`（等距匀速展开 + 平移机位）与 `Cinema_Choreo`（`golden` 质量耦合编排 + 零穿透锁止回弹 + 抬升环绕机位），各配 6 秒 48 kHz 石殿空间混响母带（均 −18.0 LUFS、0 削波）。

运行 `python3 -B samples/pavilion/source/scene.py --test` 与 `sound.py --test`，并已在无头 Blender 5.2.3 LTS 验证建场重开（两模式烘焙直跳漂移 0.0、硬锁止穿透 0.0，起止变异系数 0 → 0.326、峰均速比 1.0 → 3.59）。Metal 画面渲染与人工审片待执行。

## T58 参数化资产 LOD 与实例化预算 · 投影像素切换与防抖滞回

*美术 摄影 工程* · 本机实跑 · K03 K04 T18 T32 T46 T57 H42

[多级 LOD 与预算审计](art/lod.py)　[LOD 与视锥对照](art/lod_bench.py)

为 `lantern`、`column`、`can`、`pavilion_rib` 生成三级参数化三角网格（LOD0/1/2），按相机内参投影像素直径和视锥裁剪选择层级，支持时间滞回带防跨帧抖动与 `audit_scene_budget` 实例显存/三角面预算核验。

运行 `python3 -B collections/art/lod_bench.py --test`。8 项测试在两套 Python 均通过：四类资产面数削减 10×–56× 且外包盒轮廓误差 0.000%，128 实例庭院节省 78.17% 三角面与 32× 网格内存，12% 滞回带将跨阈值抖动从 47/47 降至 0/47，无状态直跳漂移 0.0 px。

## T59 自适应电影配乐与节拍命中点 · 多帧率变速求解与动机变奏

*音乐 声音 剪辑* · 本机实跑 · R02 T09 T31 T45 T55 H22

[命中点配乐引擎](music/adaptive_score.py)　[变奏与导出演算对照](music/adaptive_score_bench.py)

用 `solve_hit_point_tempo` 按导演标记的画切、门铃或揭示帧在 BPM 上下限内求解平滑变速图，使每个视觉命中点精确落拍；用 `generate_variation` 从同一主题派生 `theme`、`fragile_inversion`、`tension_ostinato`、`warm_resolution` 四类情绪变奏，并用 `render_adaptive_score` 输出带呼吸留白的分轨、Type-1 MIDI 与提示表。

运行 `python3 -B collections/music/adaptive_score_bench.py --test`。8 项测试在两套 Python 均通过：24 / `24000/1001` / 30 fps 命中误差 0.000 ms，`30000/1001` fps 为 0.0083 ms（单采样内）；呼吸窗衰减 19.64 dB，浮点分轨相加误差 0，PCM24 残差 1.19e-7、0 削波。

## T60 线性多灯组 EXR 零重渲重合成 · 纯 Python 解码与增量 DAG 桥接

*光影 后期 工程* · 本机实跑 · K07 T04 T15 T21 T40 T47 H34

[EXR 灯组增量重合成](post/exr_relight_dag.py)　[莲灯底片与增量对照](post/exr_relight_dag_bench.py)

在纯标准库 + NumPy（不依赖 Pillow / OIIO）下读取 `NONE`/`ZIPS`/`ZIP` 及多部件 FLOAT32 OpenEXR 灯组，与 `tools/incremental.py` 串联实现「水面/岸光暗一档」零重渲增量重合成与 sRGB/AgX 预览导出。

运行 `python3 -B collections/post/exr_relight_dag_bench.py --test`。9 项测试在两套 Python 均通过：只读解码真实底片 `samples/lotus/plates/0128.exr`（8×560×1120×3）六灯组叠加对照 `Noisy Image` 相对 L2 误差 1.44e-7（与 OIIO 一致），`Shore −1 EV` 增量修订跳过 `render_exr_plate`（0 次重渲）且输出 PNG 与 JSON SHA-256 与全量重建逐字节一致。

## T61 工业金属多尺度 PBR 与激光拉丝铭牌 · 奈奎斯特抗闪烁与跨物件接触 AO

*美术 光影 工程* · 本机实跑 · G05 G14 T25 T28 T40 T46 H-ART H09

[工业金属材质库](art/industrial_pbr.py)　[奈奎斯特与贴图对照](art/industrial_pbr_bench.py)

消除商业机械三维片中金属过度平滑与塑料反光的根因：在 Object 米制空间内叠加宏观阳极色斑（`46–165 m⁻¹`）、像素可读中尺度喷砂/带锯剖切/飞刀铣痕（`680–2,400 m⁻¹`、凹凸 `72–138 µm`）、稀疏门控微划痕与跨物件 `AO`（`only_local=False`, `samples=2`），并在圆柱件上收紧 `Pointiness`（`0.538–0.640`）防发黑钢误泛银；同步提供纯 NumPy 确定性水平拉丝深阳极 + 光纤激光氧化微纹与热影响暗边铭牌贴图合成器，以及适配暗阳极金属的 OIDN `RGB_ALBEDO_NORMAL` 与 `adaptive_threshold=0.0095` 配置。

运行 `python3 -B collections/art/industrial_pbr_bench.py --test` 与 `--blender`。全部 10 套工业预设通过奈奎斯特与有效凹凸门禁（Hero 特征宽度 ≥ 3.0 px、微距 ≥ 10 px），拒绝亚像素平滑反例；铭牌合成器确定性通过拉丝各向异性与激光烧蚀明暗/金属度/粗糙度/凹深对比校验；无头 Blender 5.2 验证生成 10 套原生 Cycles 着色树（0 OSL 节点、`AO samples=2` 且跨物件开启）。在真实 900 帧机械产品实测中，`48 spp` 对比 `64 spp` 的 PSNR 达 43.54 / 43.40 dB，连续剖切运动帧二阶时间残差仅 0.482/255，且 `AO samples` 从 8 降至 2 提速约 2×。

## T62 商业机械产品短片导演管线 · 25% 重叠拆装、切镜零重影与模态拟音

*导演 摄影 机械 声音 剪辑* · 本机实跑 · T32 T34 T44 T51 T53 T61 H23 H35

[商业产品导演工具](directing/product_film.py)　[拆装切镜与拟音对照](directing/product_film_bench.py)

封装商业工业产品动画的核心制作原语：`overlapped_stage_schedule` 与 `verify_stage_overlap` 以精确 25% 因果重叠编排多级拆装节奏；`shot_handles` 为多机位时间轴标记生成 1 帧前后 handle，配合渲染期按帧锁定 `sc.camera` 彻底消除 Cycles 居中动态模糊（`CENTER`）跨切镜重影；`solve_reflection_sweep` 按视线与法线精确逆解扫光灯带位置；`evaluate_action_match_splice` 校验切点前后屏面轨迹、速度比与 180° 轴线；`synthesize_modal_impact`、`synthesize_spring_recoil` 与 `write_pcm24_wav` 在纯 NumPy + 标准库下合成 48 kHz 24-bit 零削波机械拟音。

运行 `python3 -B collections/directing/product_film_bench.py --test`。5 项测试覆盖 12 级精确 0.25 阶段重叠、900 帧多机位 handle 接缝、精确入射反射角定律（误差 < 1e-12）、亚像素动作匹配切镜（拒绝越轴与跳位反例）及确定性 24-bit 立体声峰值定标（≤ −1.5 dBFS）WAV 往返导出。
