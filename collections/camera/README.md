# Track 2B · 运镜、接触与机关

在 `studio-lab` 根目录运行。第一行只用 Python 标准库。第二行使用空白后台进程，先跑同一组数学检查，再求值 Blender 原生动画。不会打开、保存或渲染工程。

```sh
python3 -B collections/camera/camera_motion_bench.py --test
blender -b --factory-startup --disable-autoexec -noaudio --python-exit-code 1 -P collections/camera/camera_motion_bench.py -- --blender
```

## 本机实测

2026-12-19，Apple Silicon，Python 3.12 / 3.13，Blender 5.2.3 LTS `e13b728c6880`。一次完整运行，纯 CPU 检查 0.025 s，含 Python 启动 ~0.11 s。Blender 场景检查 0.35 s，含进程启动及 CPU 检查 ~1.38 s。任一断言失败返回非零。注意：`kinematics.sweep()` 返回的是区间内碰撞见证时刻（如 0.5），而非首次接触时刻（A06 为 0.4618），请勿直接作为音效触点。

| 检查 | 结果 |
|---|---|
| A03 / M07 投影 | 180 个样本对照 `world_to_camera_view`，最大二维误差 **0.00035844 px**，门槛 0.05 px。包含横竖画幅、三种 fit、非方像素、移轴、非均匀缩放、镜后点 |
| A04 遮挡揭示 | 整体旋转平移后，首露 / 中心 / 全露分别为 0.754682 / 0.813695 / 0.869381 s，第二轨为 2.104682 / 2.163695 / 2.219381 s |
| D04 拉焦 | 2 m → 6 m 的屈光度中点为 3 m。实建双机位共 22 条线性 F-Curve，逐键核对焦点距离 |
| P03 视廊 | 160 个实例保留 129 个。CPU 25 个姿态的侵入计数 406 → 0。Blender 193 个含子帧的姿态为 **3142 → 0**。计数按实例与时刻配对 |
| P08 接触 | F8–32 闭区间，检测三个不共线锚点。最大手部局部漂移 CPU 1.69×10⁻¹⁶ m，Blender **1.005×10⁻⁷ m**，门槛 10⁻⁶ m |
| P01 重量与循环 | 四种重量曲线均在硬限位内，导数与中心差分最大差 2.77×10⁻¹¹。循环两端值相同，单侧速度向量差 1.39×10⁻¹⁷ |
| M03 跳帧 | CPU 49 个整帧，Blender 97 个半帧间隔时刻，顺播、固定种子乱序直跳、倒播最大差均为 **0.0**。快照覆盖双机位、光学参数、接触父子与 19 个机关部件 |
| A05 相位 | 主轴 3.5 圈，行星架 1 圈，181 个烘焙时刻。解析啮合相位残差 ≤ 5.05×10⁻¹³ rad，Blender 行星轮心轨迹误差 ≤ 3.46×10⁻⁸ m |
| A06 反例 | 整帧两端净距 +24.10524 mm，Blender 半帧 **−1.9999994 mm**。另一个窄碰撞中心在 0.173，递归在 0.171875 捕获 |
| A06 合法机关 | 连续包络下界，齿销 0.82865 mm、推杆 0.24 mm、棘爪 0.60 mm、叶片 0.05249 mm。另用 Blender 三角网格 BVH 抽查整周期 65 个时刻，每次 171 对部件，0 对相交 |
| R07 逆解 | 两根 300 mm 连杆反向跨支插值会多伸 150 mm。固定肘侧绕行一周，193 个位置的腕点最大误差 4.78×10⁻¹⁶ m |

## 《启明》双机位与《钥匙》拉焦

把 `collections/camera`、`collections/animation`、`collections/mechanics` 加入脚本的 `sys.path`，分别导入 `cine`、`motion`、`kinematics`。长度用米，焦距和传感器用毫米，角度用弧度。可运行范例见 [camera_motion_bench.py](camera_motion_bench.py) 的 `rail()`、`grip()`、`blender()`。

- `Pinhole.from_blender(scene, cam).project(point, cam.matrix_world)` 返回左上角起算的全分辨率像素坐标和有符号轴深。相机朝局部 −Z，镜后深度为负。调用方负责剔除深度 ≤ 0、裁切和输出缩放。在依赖图更新后读取有约束的相机。
- M07 的地标为相机空间 `(.5, .25, -2)`。1920×1080、36 mm 镜头、36×24 mm 传感器下，水平适配投到 (1440, 300)，垂直适配投到 (1365, 337.5)。光轴中心看不出 75 px 横差。AUTO 由画幅和像素宽高比选适配轴，传感器尺寸仍取宽度。读取真实 film gate 和 shift 即可消除错位。
- `Edge(a, b, clear, width)` 定义有限遮挡边，`clear` 指向开口，向反方向延伸宽度。调用 `reveal(eye_at, edge, (p,q), start, end)` 得到 `first/center/full/curve`。按目标三维线段长度计算可见率，边与目标也可随时间变化。时间单位沿用轨道。未达事件为 `None`。短暂反复开合需增加 `steps`，让采样间距小于最短可见窗口。
- `pull_focus(f, start, end, world, pin, disc)` 按运动机位的两段轴深重新计算屈光度过渡。交换两点可拉回听者。`Key(f, eye, aim, optics, focus)` 描述一个姿态，`camera(collection, name, keys)` 新建原生相机，位置、短弧四元数、焦距、移轴与对焦距离都可编辑。场景分辨率和像素比例须与 optics 一致。
- `corridor(keys, instances, rect=..., near=..., far=..., margin=...)` 返回保留的唯一 ID。实例按散布后的世界包围球 `(id, center, radius)` 输入，矩形顺序为归一化左、上、右、下。沿每段线性键轨道保守覆盖平移、短弧转动和变焦，允许多剔除。双机位取两组保留 ID 的交集。外部贝塞尔轨道、约束或移动实例需重新采样，并用 margin 或半径覆盖未采样的位移。

## 接触、重量与接缝

- `Pose(position, rotation)` 使用 wxyz 四元数。`attach(hand, prop, first, last, fade_in=5, fade_out=4)` 接收两条绝对帧到 Pose 的函数。默认在 first 求手部局部锚点，也可传 `local`。先平滑自由轨迹，再锁定闭区间。释放时 `detach` 将后续相对运动接到离手姿态，可传 `after` 替换自由轨迹。
- `bake_attachment(collection, name, grip, frames)` 返回两级空物体。将道具挂到 Socket 下，锁定期局部姿态恒定。自由运动和渐变段按所给帧采样。
- `weight(style, frame, travel=.31, rebound=.14)` 支持 stone / servo / slip / pause，返回位移、每帧速度、每帧平方加速度。节点采用右导数，slip 撞停瞬间另有速度突变。按秒换算时分别乘 fps 与 fps²。回弹只向行程内部发生。
- `best_loop` 联合比较端点邻域、速度差与方向。`close_loop` 修正两端把手。最后一个重复样本只参与校验，循环播放时剔除。`seek_error(evaluate, frames)` 比较绝对帧求值返回的数值向量。

## 青铜机关与间隙

```python
from math import tau
import kinematics as kin

drive = kin.Drive()
parts = kin.build_mechanism(collection, drive)
kin.bake(parts, drive, [(0, 0.0), (48, 3.5 * tau)])
```

`Drive.solve(master)` 接收未取模主轴角，返回各部件的局部位置、角度和父级。默认 24 / 18 / 60 齿、四颗行星轮、十二槽分度轮和八叶遮光闸。轮心挂在行星架下，分度前先退爪，步进后复锁，凸轮升停回驱动推杆和叶片。生成的是分开展示的圆销轮运动模型。换成美术部件时沿用部件名和父级，用无旧动画的 XYZ 对象，烘焙仅写局部 X、Y 和 Z 轴转角。

`Drive.clearance()` 在行星架坐标中扫过一个完整齿距，另计轮盘、邻星、销底、凸轮、爪和叶片的间隙。所列连续下界仅适用于内置几何及对应烘焙步长。BVH 检查独立抽查真实网格，替换造型后需重新验证。`sweep(gap, start, end, speed_bound)` 用区间中点净距减去变化速率上界乘半段时长进行判定。速度界必须覆盖角运动造成的端点速度。负值给出碰撞见证，预算或精度不足返回 `unresolved`。球形代理可直接使用 `sweep_spheres`。

`TwoLink(a, b, branch=1).track(wrists)` 先采样腕点，再用固定肘侧逐点求解并展开肩角，拒绝奇异或不可达位置。避免直接插值相反肘侧的关节角。
