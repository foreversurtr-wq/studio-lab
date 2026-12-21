# 《钥匙》 · 雨夜修伞铺

九秒的无对白几何偶戏。按 R06 原文排演动作次序，检验“把人再留一刻”能否通过肢体行动和反应镜传达。保留雨声、拟音和音乐，没有录制或合成台词。人物关系的解读仍需观众看完动态版本后判断。

## 表演和剪辑

24 fps，216 帧，F0 到 F215。48 kHz 双声道，每声道 432,000 个采样。区间左闭右开，动作时刻用单帧标记。

| 锚点 | linger | take_first |
|---|---|---|
| F0–28 | 小余递钥匙，F28 落在玻璃柜面 | 相同 |
| F28–96 | 指尖一直压着铜环，F96 最后一帧接触 | 相同 |
| 松手后 | 手指先抬起，钥匙留在原处 | 老褚立刻伸手，F104 拿起钥匙 |
| 递线 | 老褚 F100–118 抬起绷紧的红线，小余伸手接住自由端 | 老褚 F108–118 才递线 |
| F127–131 | 小余俯身咬线，F127 嘴唇与线相接，F128 分开，两端回弹 | 相同 |
| 拿钥匙 | 老褚 F166 才拿起钥匙，小余没再挡 | 已在手里 |

两种动作顺序各自建模。拟音、剪辑和连续性检查共用 `scene.Action(order)` 的松手、咬线和拿钥匙时刻。`sound.py --snip-frame` 可单独试移咬线声，锁定母带仍须与动作时刻一致。

主剪辑实验的 A、B 全都使用 **linger** 三机位同一表演与同一个母带。B 仅对 A 执行一次 `roll_cut("reaction", 24)`。所有片段保留源帧位置，音轨跨画切连续播放，F128 咬线声领先 F130 手部画切两帧。

| 机位 | A · 迟疑挽留 | B · 公事公办 |
|---|---|---|
| Wide | [0,18) | [0,18) |
| Hands | [18,100) | [18,124) |
| Listener | [100,130) · 30 帧 | [124,130) · 6 帧 |
| Hands | [130,186) | [130,186) |
| Wide | [186,216) | [186,216) |

唯一改变的是 [100,124)。A 在小余松手后立即看老褚如何递线，B 跟住小余手的去向，到咬线前才看老褚。反事实 `take_first` 只用于单独检验表演顺序。

## 生成和检查

在 Studio Lab 根目录使用 Blender 5.2、带 NumPy 的 Python 3、FFmpeg 和 FFprobe 9.1。可用 `--flow PATH` 或 `VIDEO_STUDIO_FLOW` 指定外部验片脚本。未配置或传入 `--skip-flow` 时只做本地校验。

```sh
python3 -B samples/key/source/scene.py
blender -b --factory-startup --python-exit-code 1 -P samples/key/source/render.py -- --build-blend .work/key/Key.blend --order linger --smoke --device METAL --samples 24 --res 1280 720
blender -b --factory-startup --python-exit-code 1 -P samples/key/source/render.py -- --build-blend .work/key/take_first/Key.blend --order take_first --output .work/key/take_first
```

原生工程保存真实三机位、镜头拉焦、手指和口型、红线两段、四组 Cycles 灯光及 14 张打包材质贴图。打开工程可直接拖动时间线。脚本渲染需要仓库中的相对模块。建场后重新打开核对 216 帧的腕肘接合、三点刚体夹持、唇边接触、断线距离和乱序求值。检查针对指定接触点，未做全身物理碰撞求解。

在 `.work/key/smoke/<机位>/` 查看三个机位的 `0096.png`、`0103.png`、`0118.png`、`0127.png`、`0128.png`、`0131.png`、`0174.png`。听者机位另有 `0112.png`。以 `smoke.json` 的 `checked` 路径、规格和摘要为准。

## 母带和双剪验证

```sh
python3 -B samples/key/source/sound.py .work/key/audio --order linger
python3 -B samples/key/source/assemble.py --dry-run --overwrite
```

首条命令用于新建或有意重做母带。拼装时若母带和清单均不存在，会自动调用 sound.py；已有母带时校验清单、动作锚点、响度和 SHA-256。响度目标 −19 至 −17 LUFS，真峰上限 −3 dBTP。事件、Room、Guqin、Air、各导出分轨、空间返回与母带在 `audio/mix_manifest.json` 中均标为 `temp_sketch`，是合成草样。Guqin 和 Air 是 Music 中的两个合成声部。改用实录时应更新来源和对应校验。

预演和正片分别写入 `.work/key/dry-run/` 和 `.work/key/final/`。已有目录默认拒绝覆盖。显式传 `--overwrite` 才整目录更换，失败回滚。预演用三张实渲图做缓慢平移代理，分别取 Wide F118、Hands F96 和 Listener F112，供连续帧质检、切点、声音及证据链测试。代理不能用来判断动作接触或表演，动作次序以分帧图和 Blender 原生工程为准。

- `comparison.jpg` 上排 A、下排 B，三列为成片 F33、F115、F140。每版有 MP4、JSON 工程、V1 和 A1 的 CMX 3600 EDL、FCPXML 1.9、OTIO 和逐帧 QC 报告。
- 预演与正片均要求切点零帧误差、音画时长一致、两版与原始 WAV 解码 PCM 完全相同。仅允许计划切点的亮度跳变。黑白帧、冻结、闪帧、未计划跳变或其他意外事件都会中止拼装。
- `measurements.json` 在签发收据前固定。每版的 `*.receipt.json` 绑定实测结果、素材、工程和源码。`*.flow.json` 为 Video Studio 的单候选核验计划。外部 `flow.py check --evidence` 会调用 `native_evidence` 并独立复核媒体，核对事件中的收据摘要后才写入 `report.json`。状态 `watch` 表示技术检查通过、待人审片。
- 观看版与《启明》共用 [sRGB 显示目标](sidecar.json)，保留 AgX PNG 的传递特性。视频采用 H.264 High 4.1、8 位 4:2:0、TV 范围，原色和矩阵为 BT.709，传递为 iec61966-2-1（1-13-1）。播放器需支持 High 4.1 和 ALAC 音频。仅支持 Baseline 的设备可能无法播放。

## 正片和断点续渲

渲染使用同一份已保存的工程。不要在续渲时重新生成 .blend。与《启明》相同，默认要求所有机位、帧段的工程摘要、分辨率、采样数、设备标识和 Blender 版本一致。可用 `--frames FIRST END` 按半开帧区间分片。下面是刻意混用 Metal 与 OptiX 的双机示例，拼装时需显式允许混用。

```sh
blender -b .work/key/Key.blend --python-exit-code 1 -P samples/key/source/render.py -- --render --device METAL --samples 24 --res 1280 720 --cameras Cam_Wide --resume
blender -b .work/key/Key.blend --python-exit-code 1 -P samples/key/source/render.py -- --render --device OPTIX --samples 24 --res 1280 720 --cameras Cam_Hands Cam_Listener --resume
```

每帧检查 Blender 返回值、PNG 可读性、分辨率、有限数值、亮度分位数与黑白截断比例，通过后以 `os.replace` 发布。每机位 `frames/<机位>/frames.jsonl` 逐条落盘，`spec.mode` 区分 smoke 和 render。只有记录、规格、摘要、实际图像检查都通过才可跳过。损坏的末行不会授权复用。每批全部成功后才生成 `render-*.json`。

合并各机位的 PNG、日志和批次清单到同一工程根目录。运行 `python3 -B samples/key/source/assemble.py` 生成正片。只有确认需要跨设备时才加 `--allow-mixed-devices`，该选项仅放宽设备间差异。Blender 版本仍须一致，缺帧、摘要冲突和帧记录与批次声明不符均会报错。`measurements.json` 的 `render_inputs` 记录设备、版本和混用开关。

旧版渲染脚本只在批次层记录设备，未写入 Blender 版本。正片缺少 `version` 时，根据各批次实际运行日志核实版本，在拼装根目录提供 `blender-versions.json`，以每份 `render-*.json` 文件的完整 SHA-256 为键、对应版本字符串为值。可用 `shasum -a 256 .work/key/render-*.json` 取键。该文件随收据核验。续渲沿用的帧也要核实原始设备与版本，批次声明无法识别未记录的切换。仅旧版预演允许版本缺失，记为 `null`。

### 参考渲染（Blender 5.2.3 LTS · Apple Silicon Metal）

三机位全量 648 帧（1280×720，24 spp，`Key.blend` SHA `dcc50b3f...`，`allow_mixed_devices=false`）已在 `.work/key/final/` 拼装通过：

- `CutA_Linger.mp4`（5.1 MB，High 4.1 `1-13-1`，216 帧，切点 `[18,100,130,186]` 零误差，`source_max_mae=0.406`，−18.1 LUFS / −4.5 dBTP，收据绑定 674 文件，SHA `fa2483f0...`，`flow=watch`）。
- `CutB_Business.mp4`（5.2 MB，High 4.1 `1-13-1`，216 帧，切点 `[18,124,130,186]` 零误差，`source_max_mae=0.428`，−18.1 LUFS / −4.5 dBTP，收据绑定 674 文件，SHA `d937b8a3...`，`flow=watch`）。
- 两版 `pcm_max_delta=0`、`pcm_vs_master=0`，变更严格限于 `[100,124)`（区间外最大误差 `0.416`，区间内均值差 `62.30`）。`Cam_Hands` F139–145 咬线后快速下摇峰值为 RGB MAE 33.2（远低于真实切点 61.8–77.6，拼装使用 `cut=42`）；F28–96 压钥匙静停区间内 68/68 张 PNG 摘要互异。仍待人工按原速复看松手、递线、咬断、拿钥匙四处动作。
