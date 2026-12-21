# G12 · G14 · G16 实测与 G04 · G15 工程边界

本文档收口 Studio Lab 光影专题剩余五项：**G12 节奏灯阵与等亮度色温**、**G14 接触阴影与雾耦 AO**、**G16 窗洞 Portal 与 Metal 采样预算**（均已完成 Cycles 5.2.3 LTS / Apple Silicon Metal 实测），以及 **G04 照片/成片重打光**、**G15 风格化笔触与雨雪附着** 的明确技术边界。

## 一、G12 · 节奏灯阵与等亮度色温（`rhythm.py`）

针对 `光影选型.md` 中“灯阵按节奏点亮避免一齐闪，且改变色温不改变观感亮度”的要求（参考 `L028` / `L030` / `L041`）：

- **三层解耦**：全局节拍（`bpm`）+ 稳定 ID 微相位偏移（`lamp_phase_offset`，BLAKE2b 确定性哈希，与列表顺序无关）+ 空间波前延迟（`wave_step_beats`）；六灯阵列在 F12 瞬时包络展宽实测 `0.430`，杜绝齐闪。
- **等亮度色温（Iso-luminant Kelvin）**：`kelvin_to_linear_rgb()` 将 1200–15000 K 普朗克色温归一化至 Rec.709 单位亮度 $Y = 1$。Apple Silicon Metal 实拍漫反射灰卡在 **2200 K vs 6500 K** 跨度下渲染亮度均为 `2.129489`，亮度漂移仅 **`4.8×10⁻⁶ %`**。
- **灯纸与实光分离**：`apply_array_keyframes()` 同步驱动灯具物理瓦数（照亮周围表面）与可选灯纸 `Emission` 着色器强度，防止“只亮屏幕不照环境”。

## 二、G14 · 细栏杆阴影与雾耦接触 AO（`portals.py`）

结合 1B《隙光》实体格栅、2《穿廊》前景柱遮挡与本批 `SL • Fog-safe AO` 原生节点（参考 `L044` / `L100`）：

- Cycles 路径追踪无级联阴影跳变，细栏杆/格栅稳定性优先保真实几何厚度与无偏采样，绝不混叠烘焙 AO 与实时 AO 造成双重压黑。
- `build_fog_attenuated_ao_group()` 在着色器内按视深与雾消光系数 $\exp(-\sigma_t \max(0, d - d_{\text{start}}))$ 衰减 `Ambient Occlusion`（`only_local=False` 以涵盖跨物体墙地接缝）。Apple Silicon Metal 实测 90° 接缝在 `1.5 m`（起雾前）保留扎实接触暗部 **`0.581`**，`22 m`（雾深处）平滑放松至 **`0.964`**，消除远雾黑圈。

## 三、G16 · 窗洞 Portal 与 Apple Silicon Metal 采样预算（`portals.py`）

参考 `L038 pbrt-v4 PortalImageInfiniteLight`，在 6×6×3 m 暗室单窄窗（0.45×1.2 m，天光强度 6.0，32 spp 无降噪双种子）实测 `install_portal()`（`AreaLight.cycles.is_portal = True`）：

| 条件 | 墙面均值 | 双种子相对 RMS | 单帧耗时 s | 备注 |
|---|---:|---:|---:|---|
| 无 Portal | 0.006354 | 2.527 | 0.36 | 天球全向抽样大量撞墙 |
| **加窗洞 Portal** | **0.006382** | **0.869** | 0.62 | **相对噪声降 65.6%**（同采样方差降 ~8.5×，等时间效率提 ~4.9×，均值偏差 0.44%） |

**工程红线**：场景中一旦放置任意 Portal，Cycles 会将天光采样集中至已声明的 Portal，因此**每个重要透天窗洞都必须配 Portal**，漏掉侧窗会直接引入欠采样噪声或能量偏差。`apply_budget()` 提供 `preview`、`hero_surface`、`hero_volume`（强制 `volume_bounces=0`、`volume_biased=False`）、`interior_portal` 四档参考预设。

复现命令（约 3.5 秒完成全套 CPU + Apple Silicon Metal 实测）：

```bash
blender -b --factory-startup --disable-autoexec -noaudio \
  --python-exit-code 1 -P collections/lighting/rhythm_portal_bench.py
```

## 四、G04 与 G15 的明确架构边界（按需引入，不硬塞进 PBR 灯光栈）

| 专项 | 工程边界与推荐策略 |
|---|---|
| **G04 照片/成片换光向**（`L005–L008`） | 本库 `relight.py` 覆盖**已知三维场景的多灯组线性 EXR 无损重打光**（误差 `< 2×10⁻⁷`）。对**无三维工程的单张照片或实拍成片**，原画已烘入的硬影不会自动消失，也不能由纯着色器恢复缺失几何；需先具备法线/深度/反照率分解（如本征分解或神经网络重打光模型，在独立 GPU/Colab 环境运行并单独验证跨帧人物与纹理一致性），不将其伪装成 Cycles 节点。 |
| **G15 画风与雨雪附着**（`L022/023/032`） | 属于**非真实感渲染（NPR）与粒子/高度场状态模拟**分支，而非物理光影核心；其核心约束为物体/重心坐标锚定防形变漂移、以及高度场无法表达多层悬挑遮挡。按需在风格化专案中独立接入（如几何线稿/Malt 或 Blender Geometry Nodes 积水积雪状态），不在当前 PBR 光影基础库中堆砌无实际镜头需求的演示脚本。 |
