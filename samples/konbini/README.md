# 雨夜便利店 · Last Warm Light

夜班结束，街上只剩一扇亮着的窗。隔着雨水，先听见门铃。戴手套的手拿起最后一罐热咖啡。罐身那枚冒着热气的圆标，在下一帧变成了整间店的灯。

24 秒，1280 × 720，24 fps。四镜等长，画面区间左闭右开。所有生成物都在仓库的 `.work/konbini/` 下。576 帧全量 Apple Silicon Metal 正式成片与收据已交付在 `final/Konbini.mp4`（`placeholder=false`，`flow=watch` 待人工审片）；八帧联系表（`smoke-contact.jpg`） 与 带标签的声音试剪（`Konbini.mp4`） 亦一并保留。

| 画面 | 镜头 | 画面与声音 | 检查帧 |
|---|---|---|---|
| [0,144) | Cam_01_Approach · 30→34 mm | 绕开电杆。雨棚下的人和自行车给出楼体尺度，金色倒影落在路面。 | 24、120 |
| [144,288) | Cam_02_RainWindow · 40 mm | 沿弧长轨道擦窗而过，先看水珠，再看货架和暖帘。F252 门铃响，雨声开始让位给冷柜声。 | 168、264 |
| [288,432) | Cam_03_WarmCoffee · 65 mm | 冷柜先清晰，F308–330 拉焦。F340–410 压下弹簧托盘，拿起咖啡，价签随之摆动。 | 312、408 |
| [432,576) | Cam_04_BeaconPullback · 40→29 mm | F431 的罐标接 F432 的窗灯，镜头逐渐停在街对面。最后两拍留给雨声。 | 456、552 |

## 从仓库根目录复现

参考渲染使用 Blender 5.2.3、Cycles Metal、带 NumPy 的 Python 3、Pillow 和 FFmpeg / FFprobe 9.1。建场时将日文字形转为网格。可设置 `STUDIO_LAB_CJK_FONT` 指向支持日文的字体文件。原生工程无需外链字体或贴图。材质采用原生 Cycles 节点，玻璃、湿路和墙面由 `art/dressing.py` 生成。人物和手采用风格化几何造型。热气是随时间上升的半透明曲面，雨丝是错开周期的三层空间几何。

```sh
S=samples/konbini/source
python3 -B "$S/scene.py" --test
python3 -B "$S/scene.py" --test
python3 -B "$S/pipeline.py" --test
blender -b --factory-startup --python-exit-code 1 -P "$S/scene.py"
python3 -B "$S/render.py" --smoke --resume
python3 -B "$S/sound.py"
python3 -B "$S/assemble.py" --dry-run
```

`scene.py` 用 Wave 1 的遮挡揭示配方、复合运镜、弧长轨道、屈光度拉焦、注意力交接、图形匹配和二阶响应生成可随机访问的动画。四台相机由时间线标记切换。建场检查遍历全部 576 帧，正序、随机、逆序复测动画物件的世界矩阵和每台相机的焦距、焦点。注意力分数是导演设计指标，尚未经观众眼动测试。6200 K 与 2700 K 为色彩设计意图。交付检查在解码后的画面测量墙面、店窗和路面倒影的色相。

渲染器默认自动选择 Cycles 后端，可传 `--device CPU`。每帧先写临时 PNG，完整解码检测后再发布。相邻 JSON 记录工程和渲染器摘要、帧号、相机、设备、版本、采样及 PNG 摘要。记录缺失、摘要不符或规格有变会重渲。已批准的 `Konbini.blend` 可直接续渲。重新建场会改变工程摘要。建场、渲染、合成都遵守 `tools/job_guard.py` 的主机互斥锁。

## 声音

`sound/master.wav` 为 48 kHz、双声道、24 位 PCM，每声道 1,152,000 个采样。F252 对应第 504,000 个采样点，领先室内切点 72,000 个采样。门铃前后让音乐降低 20 dB。金属接触在 F355，价签轻响在 F383。五条可相加的返回分轨为 Ambience、Music、Foley、Chime、Space。另有 `score/` 的四段配乐、MIDI、提示表和自动化，以及 `mix_manifest.json` 的音源记录和摘要。

默认声音均标记为 `temp_sketch`。使用 `python3 -B samples/konbini/source/sound.py --recorded-dir DIR` 替换已获许可的实录。DIR 内包含 48 kHz 单声道或双声道 WAV 和 `recorded_manifest.json`。下列字段示意需要换成真实文件数据。

```json
{
  "door_chime": {
    "file": "bell.wav",
    "sha256": "<64 hex digits>",
    "contact_offset_samples": 1440,
    "license_id": "ORIGINAL",
    "provenance": "<recordist and source>",
    "cleared": true,
    "verified": true
  }
}
```

可用键为 `footstep`、`glass_slide`、`door_chime`、`can_clink`、`tag`。接触点按文件内从零开始的采样编号对齐，保留前导。只替换提供的事件并标为 `recorded`。默认音效、氛围、原创合成音乐和混响仍标为 `temp_sketch`。

## 全片实测与复现命令

参考平台 Apple Silicon 八核 GPU（Blender 5.2.3 LTS，Cycles Metal，1280×720，24 spp）已完成全量 576 帧续渲（复用 8 帧关键帧，补渲 568 帧，渲染总耗时 3438.91 s / 57 分 19 秒），并完成正式封装输出至 `final/`。第四镜高速拉远段（F450–460）跨过高对比货架立面时帧间像素差峰值为 34.69/255（三处真实画切均 ≥ 82.0/255），`assemble.py` 以 `cut=42` 准确识别三处切点（`delta=0`）；源 PNG 转换至 `yuv420p` 限幅零越界（`BRNG=0.000%`），H.264 High 4.1 `crf=16` 在第四镜极暗雨夜黑场（`YLOW=18`，细雨丝跨过 `Y=16` 暗区）处解码振铃峰值 `0.902%`（均值 `0.149%`，其中 `0.596%` 为 `Y=15` 单码值抖动，位于 EBU R103 1% 压缩 SDR 面积容限内），完整通过 `shot_audit.py --test --strict`。

以下两条命令使用现有工程，复用已核验帧并输出至 `final/`。

```sh
python3 -B samples/konbini/source/render.py --frames 0 576 --resume
python3 -B samples/konbini/source/assemble.py
```

也可由增量图管理全片。默认 `python3 -B samples/konbini/source/pipeline.py --plan` 只读。首轮 `--build` 会执行正式任务，已有帧可通过逐帧校验复用。四镜与声音各有清单，合成依赖五者。后续调整音乐或录音只重跑声音与合成。用 `--build --shot-samples 3=48` 单独提高第三镜采样，再次运行时保留需要的覆盖选项和录音目录。共享场景改动需先重建工程，整份工程摘要变化会使四镜失效。测试以隔离的进程替身执行真实 ProductionGraph 和 576 帧文件检查，不会触发全片渲染。详见 `dag/test.json`。

`dry-run/` 提供八张实渲静帧的带标记试剪，每镜两张之间有八帧叠化。三处硬切位于 F144、F288、F432。它适合检查声音节奏、剪辑结构和交付格式。判断运动、焦点和匹配切点需要看原生工程或完成全片。正式模式要求 576 帧齐备，拒绝意外冻结。两种模式均输出以下文件。

- `Konbini.mp4` 使用 AgX sRGB、H.264 High 4.1、4:2:0、TV 范围和 1-13-1 色彩标签。播放器需要支持 ALAC。解码 PCM 必须与母带逐样本一致。
- `timeline.json`、`timeline.edl`、`timeline.A1.edl`、`timeline.fcpxml`、`timeline.otio` 关联 `rolls/` 的四段源画面和跨切点母带。保留相对目录。
- `Konbini.qc.json` 记录全帧扫描、音画校验和色彩测量。`Konbini.receipt.json` 绑定媒体、源码、混音、时间线和 QC。再次发布保留上一版到相邻的 `.prev` 目录。
- `verification.json` 记录收据摘要和 `flow.py check` 的事件位置。`watch` 表示技术证据已核验，待人工审片。可用 `--flow PATH` 或 `VIDEO_STUDIO_FLOW` 指定外部验片脚本。未配置或传入 `--skip-flow` 时只做本地校验。
