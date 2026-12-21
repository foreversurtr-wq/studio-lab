# 04　云雷｜微纹随镜头退远

从仓库根目录顺序运行。第一条生成基准，第二条在同一目录组装成片与测量。每次重跑都会更新本批同名输出。

```sh
blender -b --factory-startup --disable-autoexec -noaudio --python-exit-code 1 -P collections/lighting/microsurface_bench.py
blender -b --factory-startup --disable-autoexec -noaudio --python-exit-code 1 -P samples/glint/source/render.py
```

输出在 `samples/glint/candidates/04/`。看 `Raw.mp4` 和 `Filtered.mp4`，再对照 `comparison.jpg`、`metrics.json` 及可编辑的 `CloudKey.blend`。短片是 48 帧静音对照，24 fps，1280×720，16 spp，AgX。使用本机 Blender 5.2、Metal、FFmpeg、FFprobe 和系统 Python 的 Pillow。没有 OSL、外部材质或插件。时间取决于着色编译、设备和其他渲染负载。

## 复用

```python
import microsurface as ms
tile = ms.assets()  # 或传 height=二维周期高度图，pitch=采样间距，两者单位均为米
bronze = ms.bronze(tile, 'Filtered')
timber = ms.timber()
ms.calibrate(bronze, scene)
```

铜件采用右手 UVMap，1 UV 单位为 1 米，图像首行对应 V=0。木件局部 Z 沿树干，应用缩放。换焦距、画幅或正交宽度后重新校准。卷云纹、钮和绳为几何，非公制 UV 的浮雕旁路微法线。青铜控制组把 AO 和 Pointiness 作为凹陷、凸起的代理，接触参数可接局部遮罩，氧化层随覆盖降低金属度。端面由局部法线决定，年轮与导管在三维空间延续。没有标定历史磨损、实测铜 BRDF 或木材内部纤维散射。

## 过滤的边界

- 延续 slopes.py 的 x、y、xx、xy、yy 顺序。对周期高度做中心差分，用正权重环绕高斯核预滤 0 / 1 / 2 / 4 / 8 / 16 / 32 texel 七组矩，均值与乘积分别存入浮点 Non-Color 图。按镜头和视角估计最宽像素足迹，先插值矩再求协方差。掠射角用 0.16 下限，超出 32 时封顶。这是标量足迹近似，未做完整椭圆积分。
- 解析法线随滤波均值减弱。额外 Fade 把损失转入 M − μμᵀ。两特征值 λ 映射到 α = √(r⁴ + 1.65 λ)，1.65 是经验宽度系数。按本机 Cycles kernel/svm/closure.h 的主轴约定，把宽窄轴反解为 (α₁α₂)¼、(1 − α₂/α₁)/0.9 及主轴转数，限制到宿主范围。各向异性宽度比上限 10。GGX 的长尾不具有有限二阶矩，此处不声称精确卷积。
- 三组固定相同 Multiscatter GGX，单独开关 multiscatter 可查能量补偿。斜率过滤处理的是微法线方向和采样。外轮廓、倒角断线还要查真实几何、快门、覆盖与灯面角宽。
- L051 提供矩过滤思路，L054 提示按足迹选层。L009、L037 用于区分罩层和方向校准。没有移植闪点字典、CUDA 搜索或实测数据。

## 读数

1. `bench/00.exr` 到 `15.exr` 每帧同拍三个同曲率试片，顺次为原始双线性微法线、按平均斜率方差等方加糙、方向性过滤。正交平移每帧 0.37 × 0.23 px，圆形太阳光，固定种子，线性 32 位，关降噪和运动模糊。两帧向中点各配准半步，在 42 px 半径内统计差分 RMS 及相对于两帧均方能量的 RMS。同时读平均亮度，防止单靠压暗换低闪。该值包含采样残差。
2. 主轴比取 100 px 半径内亮度加权位置协方差的特征值比平方根。角度以屏右为零，向上为正，按 180° 折叠，对照输入斜率分布的实算方向。主轴比接近 1 时角度不稳定。第 17 张 `bench/finish.exr` 上排为端木、侧木、刻槽铜，下排直接输出节点诊断量。木为端面权重、晚材、粗糙度，铜为磨损、基底粗糙度、氧化覆盖。
3. 正片在镜背同一片曲面投影 65 × 65 个采样点，逐帧从 16 位 PNG 的显示亮度减去 7 × 7 局部均值，再算帧差 RMS。保留亮度与细节对比度。两版共享单帧 OIDN，读数还受真实扫光、降噪和缩放影响，与独立线性基准分列。降幅为 1 − Filtered / Raw，负值照录。对照图为同位置裁切放大。
4. `microsurface_test.py` 可用 NumPy 独立检查矩守恒、方向与平移配准。合成测试值不能代替 Metal 实测。
