# 启明 · First Light

木构受力，棘爪退开。八叶闸在短暂的停顿后放进晨光，铜壁上的刻痕逐渐连成日轮。A 先看机关，B 先看受光面。晚锁版保留 B 的画面，只移动锁声并重算受影响的声音。

## 已验证的成片

Apple Silicon Metal（8 核 GPU）与 Blender 5.2.3 LTS Cycles 完成 **1280×720、24 spp** 双机位渲染。每台机位有 120 张 16 位 RGB PNG，全部 240 张底片及其侧车文件已核验。三版均为 5 秒、24 fps CFR、[0,120)、48 kHz 立体声、96 BPM。本次从原底片重组适用于网页和 macOS 的 sRGB 观看版，保留原剪点、声音和工程。

`双剪法与锁声波形对照图 comparison.jpg` 选取 F20、F46、F58、F92。上排是 A，下排是 B。底部显示同一画面的两次锁声。

| 成片 | 画面区间 | 锁声 | 综合响度 | 真峰值 |
|---|---|---|---:|---:|
| `CutA_Mechanism.mp4` | 机关 [0,54)，日轮 [54,120) | F46 | −19.2 LUFS | −6.5 dBTP |
| `CutB_MorningLight.mp4` | 日轮 [0,34)，机关 [34,62)，日轮 [62,120) | F46 | −19.2 LUFS | −6.5 dBTP |
| `CutB_LateLock7f.mp4` | 直接拷贝 B 的 H.264 码流 | F53 | −20.1 LUFS | −6.2 dBTP |

`verification.json` 记录 `placeholder=false`，三个 `flow.py check` 均为 `flow=watch`。这是技术检查通过后的待看片状态。全帧回读命中全部预定切点，每版 240,000 个立体声采样帧，起点差、长度差及削波采样数均为 0。画切处的亮度跳变保留在各版 `*.qc.json` 中。

| 对象 | SHA-256 |
|---|---|
| `FirstLight.blend` | `c64e505f10212137e86c3e8426e4d627e46d710d25e64b581bb86ac29ad3d674` |
| A 视频码流 | `e42f8c16dda555b7b018b87d7f731df4dce5fe4736f46067fe1887cb5606f31f` |
| B 与晚锁版共用的视频码流 | `e79f8eb759e7256f20f7c9ca2b69be4bc1b1b76da69bb1ef02e3f75aa5713edf` |
| A 完整 MP4 | `eb4c3d8d70d8439882415e378dcc401e46b7e0a05f9ee800b05dae5d18985812` |
| B 完整 MP4 | `a52b913f37fdd6ffe655ede333840cb2ee3b053ce59f00ec56ec097a765f0cec` |
| 晚锁版 完整 MP4 | `1e0dec46217cbd43e8592cfbb8867f5ebf2ce2386d0645e4502c05693890da6c` |
| A 收据（`CutA_Mechanism.receipt.json`） | `64434bc64ee62ee2905467bc3c3294980cbdf9ee37d0862978e0266be6da612a` |
| B 收据（`CutB_MorningLight.receipt.json`） | `0bc75514ff1146bcb068a79fd0fd91d800316c82528999c5fccef36de622ba61` |
| 晚锁版 收据（`CutB_LateLock7f.receipt.json`） | `6726f8f05c11541c76c57942dc9912df7a56a74879102af7be4817f12deefee2` |

## P05 §4 · 网页与 macOS 观看版

[sidecar.json](sidecar.json) 指定 **sRGB 显示参照、H.264 High 4.1、8 位 yuv420p、TV 范围**。MP4 的 `nclx` 与 H.264 VUI 均实测为 **1-13-1**，即 BT.709 原色、`iec61966-2-1` 传递函数、BT.709 矩阵，满幅标记为 0。三版的 `AVURLAsset.isPlayable` 均为真。VideoToolbox 各解码 120 帧，无解码错误。人工看片待完成。

AgX 已将底片转换到 sRGB 显示空间。机位素材用 `scale=in_range=full:out_color_matrix=bt709:out_range=limited,format=yuv420p` 转换矩阵、范围与色度采样，保留原传递函数。机位素材使用 CRF 8，时间线按原剪点输出 CRF 16，最终封装复制视频流。仅在归档时显式调用 `Timeline.render(path, crf=0)`，该模式产生的 High 4:4:4 Predictive 无法通过观看版检查。

在仓库根目录运行 `python3 -B collections/post/shot_audit.py --test --strict`。审计报告（`shot-audit.json`） 的技术与严格交付两项均为 **PASS**。审计先按输入清单核对首帧 PNG 哈希，以仅转换矩阵和范围的 Y 平面为参照。解码首帧的平均 Y 偏移绝对值、逐像素 Y 平均绝对误差（MAE）任一超过 2.0 码值即失败。旧版 A 和 B 的平均 Y 偏移分别为 −9.265 和 −10.407，三份旧文件均被新检查拦截。

| 成片 | F0 PNG 平均 Y | F0 解码平均 Y | 平均 Y 偏移 | F0 Y MAE | 全片 Y 极值 | 单帧 BRNG 峰值 |
|---|---:|---:|---:|---:|---:|---:|
| A | 84.2685 | 84.2860 | +0.0175 | 0.6015 | 5–252 | 0.095812% |
| B | 42.5096 | 42.5310 | +0.0214 | 0.4507 | 6–247 | 0.081597% |
| 晚锁版 | 42.5096 | 42.5310 | +0.0214 | 0.4507 | 6–247 | 0.081597% |

Y 标称范围为 16–235，Cb/Cr 为 16–240。编码振铃导致三版各 120 帧均有少量越界像素。审计按最差一帧的越界像素占比（BRNG）执行 **≤ 0.5%** 限制，并检查亮度分位、极值、色度和饱和度。另对三版全部 360 帧逐一回读（`tone-frames.json`），相对对应机位 PNG 的最大单帧平均 Y 偏移绝对值为 0.209，最高单帧 Y MAE 为 1.035 码值。

## 机位、遮光与掠光

- `scene.py` 使用 `kinematics.Drive`、`motion.weight` 和 `cine.camera/pull_focus`。F06–44 木构受力，F44–46 退爪，F46–54 凸轮停歇，F54–86 开闸，F76 拉焦落定。Cam_Mech 与 Cam_Dial 共用机关动作，切换机位不改变灯光轨迹。打开工程默认停在 Cam_Dial F92。
- 按 `STUDIO-LAB-HANDOFF.md` 第 45 行的光路要求，主晨光「01 • Morning sun」在已验证工程内的实际对象名为 `01 • Aperture key`，属于 `MorningSun` 灯组。6.8 W 恒功率面灯经过物理遮扉与八片实体闸叶，主光束的展开由闸叶遮挡变化产生。闸口中央半径 18 mm 的 441 条几何探测射线在 F54、F70、F86 的通过率为 1.59%、74.60%、100%。
- `07 • Sweep` 是闸下独立的 **0.038 W 风格化镜面辅助光**，属于 `RimBronze`。它通过 `lightkit.sweep_strip` 从 F64 到 F119 掠过日轮，F92 经过日心，帮助读清金属刻痕。它不经过八叶闸。日轮本身无自发光。默认保留该灯，可在重建时用 `--no-stylized-sweep` 同时移除它和 Glint 标记。
- 轮组和浮雕使用 `microsurface.bronze` 的 Filtered 路径，木构使用 `timber`。改焦距或传感器后需更新机位的 `pixel_scale` 表。局部分层雾按世界区间起雾，体积反弹 0，关闭 OSL，World 强度 0。第三组灯为 `HallFill`。合成树仅将独立 Emit 通道送入微晕节点的发光输入，输出经过 AgX。
- 19 件机关的顺播、乱序和倒播快照最大差为 0.0。内置运动包络最小下界 0.05249 mm。另抽查 239 个整帧与半帧时刻，每次 950 对主件及外围结构，未发现三角面相交。固定装饰、装配接触和弹簧未做连续碰撞证明。

## 外部依赖与复现

在 `studio-lab` 根目录执行。下列输出生成于 `.work/firstlight/` 下的生成物，Git 中仅保留源码和文档。

- 示例使用 PATH 中的 Blender。原工程内嵌 14 张浮点纹理和当时的 `FirstLight_render.py`。已有底片始终绑定上表中的原工程哈希。
- 运行 `python3 -m pip install -r requirements.txt` 安装组装依赖，并确保 FFmpeg 和 FFprobe 在 PATH 中。
- 可用 `--flow PATH` 或 `VIDEO_STUDIO_FLOW` 指定外部验片脚本。未配置或传入 `--skip-flow` 时只做本地校验。

### 直接复用 240 张已验底片

```sh
python3 -B samples/firstlight/source/assemble.py --latch-frame 46 --out .work/firstlight/edits-next
```

默认输出目录为 `.work/firstlight/edits/`。为保护已验结果，重跑选用新的输出目录。组装在编码前逐帧核对 PNG 哈希、机位、帧号和工程哈希，默认要求两机位全部帧的 `device` 后端一致。本次 240 帧均为 METAL，未启用混用。

跨设备分工时，可在组装命令中显式加 `--allow-mixed-devices`，仅放宽后端一致性。工程哈希、分辨率、采样数、Blender 版本仍须相同，设备名仍须有效。`render-manifest.json` 记录开关、实际后端列表和逐帧来源。出现多个后端时，汇总的 `render_spec.device` 为 `MIXED`。

### 重新渲染或比较辅助光

下行用原工程的内嵌脚本核对已有帧，`--resume` 只跳过哈希及参数匹配的帧。默认按同一后端、Blender 版本、采样和尺寸分工，每台机位可划分不重叠的帧段。

```sh
blender -b --disable-autoexec -noaudio .work/firstlight/FirstLight.blend --python-exit-code 1 --python-text FirstLight_render.py -- --blend .work/firstlight/FirstLight.blend --device METAL --frames 0 120 --cameras Cam_Mech Cam_Dial --samples 24 --res 1280 720 --resume
```

用仓库内的新建景入口生成无辅助光的独立工程。去掉末尾开关即采用已验光照设计。两种配置均已在临时目录建景并重开验证。新工程有自己的 SHA-256，必须单独渲染和组装，不可替换原工程。

```sh
blender -b --factory-startup --disable-autoexec -noaudio --python-exit-code 1 -P samples/firstlight/source/scene.py -- --build-blend .work/firstlight-nosweep/FirstLight.blend --res 1280 720 --samples 24 --no-stylized-sweep
```

## 剪辑、分轨与收据

`Timeline` 保存 V1 和七条独立音轨，交换文件在 `edits/timelines/`，含 JSON、逐轨 EDL、FCPXML 和 OTIO。重载 JSON 以组装输出目录为工作目录，FCPXML 使用导出时的绝对媒体 URI，搬迁后需重连。B 版木声从 F06 先入，闸声从 F54 先入，锁声尾音跨 F62 延续。

`revision.json` 记录 F46 → F53 移动 **+14,000 个采样帧**。Wood、Shutter、Room、Music_Chime、Music_Drone_unkeyed_neutral、Music_NoMelody、Music_Space 七轨的解码 float32 位模式完全相同。共享混响 Space 与侧链 Music_Drone 随锁声重算，峰值绝对差分别为 0.403722 和 0.010690。辅助导出轨不参与重复叠加。主混为 PCM24，MP4 音轨以 ALAC 无损封装。

每版 `*.receipt.json` 通过相对路径绑定媒体、时间线、声轨、QC、比较图、输入清单、`source/{scene,render,sound,assemble}.py` 和 `collections/edit/timeline.py`。更改任一脚本会使旧收据失效。迁移时保留目录关系。`verification.json` 中的 `receipt_sha256` 是收据文件自身的摘要。运行 `python3 -B tools/check_studio.py` 可在临时目录重验声音随动和《钥匙》两种动作。
