# Track 2C · 多轨剪辑与连续审片

在仓库根目录执行。需要 Python 3.9+、NumPy、FFmpeg 和 FFprobe。自测用 FFmpeg 9.1，从零生成素材，重复运行会重建同名测试件。无需 Blender、网络或生产素材。

```sh
python3 -B collections/edit/edit_review_bench.py --test
```

结果在 `.work/edit-review-bench/report.json`。先看 `24/base.mp4`、`24/J.mp4`、`24/L.mp4`，再看同目录的工程、音频独改版 `voice.mp4`、`fx.mp4` 和 `receipt.json`。画面上方的八格二进制条编码源帧号，底部明暗标识机位。三个音调分别标识前后两段同期声和独立音效。流程验证的是时间、内容和证据一致性，样片没有承担表演或美术验收。

## 跑一版双剪法

从根目录用 `PYTHONPATH=collections` 导入 `edit.timeline` 和 `review.qc`。将 FFmpeg 和 FFprobe 加入 PATH，或用 `FFMPEG_BIN` 和 `FFPROBE_BIN` 指定程序。

```sh
PYTHONPATH=collections python3 -B - <<'PY'
from pathlib import Path
from edit.timeline import Timeline, analyze
from review import qc

root = Path(".work/edit-review-bench/24")
base = Timeline.load(root / "base.json")
for name, cut in [("early", base.roll_cut("S02", -4)),
                  ("late", base.roll_cut("S02", 4))]:
    paths = cut.export(root / name)
    movie = cut.render(root / (name + ".mp4"))
    print(name, cut.cuts, qc.scan(movie, cut)["comparison"], qc.av_report(movie))
print(analyze(base, base.move_audio("wheel_pre", 46)))
PY
```

- 《启明》可保留五秒、24 fps、48 kHz，在同一份底片上对比传力先行与光声先行。用 `base.move_audio("wheel_pre", 46)` 改独立音效。同名音频片段随锚点移动，保留源入出点。只有 cue 时只改计划。F43 → F46 会把落点从 S01 改到 S02，保留 beat 3，offset 从 −2 改到 +1。F46 → F53 对应 `base.sample(53) - base.sample(46)`，即 14,000 采样。
- 《钥匙》可把 S02 指向听者的反应镜。`roll_cut("S02", -4)` 使画切从 F45 提前到 F41，前镜声音延续 4 帧形成 L-cut。传入 `+4` 则画切到 F49，后镜声音先入 4 帧形成 J-cut。A1、A2 和总片长锁定。只想滚动同期声切口时用 `roll_cut("voice_2", -3, track="A1")`。操作返回新版本。
- 这些剪点是合成实验参数。正式素材要按实际时长、机位、表演和尾音调整。

### 用自己的素材建工程

```python
from edit.timeline import Segment, Timeline

master = Timeline(
    video=[
        Segment("S01", "wide.mov", (0, 160), 8, 104, 0),
        Segment("S02", "reaction.mov", (0, 180), 12, 132, 96),
    ],
    audio=[
        [Segment("dialogue", "dialogue.wav", (0, 240), 0, 216, 0)],
        [Segment("snip", "snip.wav", (0, 36), 3, 21, 94)],
    ],
    cues=[dict(id="snip", domain="audio", shot="S01", frame=94)],
    fps="24", rate=48000, width=1920, height=1080,
)
reaction = master.roll_cut("S02", -4, before=2, after=2)
```

| 字段 | 约定 |
|---|---|
| `Segment(use_id, source, available, start, end, at)` | 全工程唯一的使用 ID、本地源文件、可用源帧区间、源入点、源出点、成片落点。JSON 对应 `id/source/available/in/out/at`。相对路径以调用工作目录为准。 |
| 时钟 | 从 F0 开始，区间均为左闭右开。源和成片使用同一帧率。传 `"24"`、`"24000/1001"` 或 `"30"`。`sample(frame)` 对绝对边界取最近整数，正好一半时取偶数，`frame(sample)` 返回有理帧位置。片长取两端绝对采样边界之差。 |
| 轨道 | V1 必须连续。A1…An 可留空隙，同轨不重叠，跨轨可同时发声。画面源自带的声音需显式放入音轨。每个音频使用的落点为声音起点。采样级微调和混响尾巴保留在源音频工程。 |
| 滚剪 | 传右侧片段的 ID。沿用 `cuts.roll` 的双侧余量检查，`before/after` 可额外预留过渡帧。拒绝空片段、越界和非相邻滚剪。原切点上的 edit cue 随 V1 移动，其余事件保留绝对帧并更新所属镜头。 |
| 渲染 | 等分辨率、偶数宽高、方形像素、同帧率 CFR 和同采样率音频，按解码序号从零裁切。过滤链按绝对采样延迟各段，以单位增益叠加至立体声，需给混音留余量。无 A 轨时输出纯视频。无变速、转场、源时间码重映射或自动调色。 |

`render` 生成 H.264 4:2:0 + ALAC MP4，使用 `-fps_mode passthrough`。ALAC 便于核对解码样本，播放端需要支持 ALAC。输出前检查实际使用的源区间，临时成片复核所有视频 PTS、音视频起点、流时长和解码采样数，通过后再替换目标文件。长 GOP 会从头解码，增量窗口用于指导上游返修，成片仍重封装。

`export(prefix)` 返回路径字典，JSON 工程可用 `Timeline.load` 重开。`*.edl` 是 V1 的 CMX 3600 NDF 直切表，`*.A1.edl` 等为逐轨声音表，每表至多 999 刀，23.976 按名义 24 帧读时码。FCPXML 1.9 用 [media-rep](https://developer.apple.com/documentation/professional-video-applications/media-rep) 和连接音轨。OTIO JSON 用 [Clip.1 与 Gap.1](https://github.com/AcademySoftwareFoundation/OpenTimelineIO/blob/main/tests/sample_data/clip_example.otio) 表示使用区间和间隙，在 metadata 保留精确帧率。自测独立回读三种交换格式的时码、轨道和区间，未验证 Final Cut Pro 实机导入、1.9 DTD 或官方 OTIO 解析器。

## 返修与复用

`analyze(old, new, changed=None, history=0, future=0)` 接受 Timeline、工程字典或 Video Studio 的 `shots/cues` 计划字典。旧版假设已有效。结果按镜头 ID 和 `@final` 索引。素材需要按内容追踪时，先用 `old = snapshot(plan, project_root)` 保存旧版，修改后再取新快照。每镜 `inputs` 只绑定本镜，顶层 `inputs` 只绑定总片，缺失文件会阻塞。单纯传两个字典只能比较已经记录的修订。

| 计划改动 | S01 | S02 | @final |
|---|---|---|---|
| 未改动 | valid | valid | valid |
| 无声底片，独立 wheel_pre 跨切 | valid | valid | stale |
| 再声明 `drives=["S02"]` | valid | stale | blocked |

所有 cue 影响总片。省略 domain 或设为 visual、av 时作用于落点镜头。audio、music 只影响带声落点，多镜默认无声，单镜继承顶层 audio。edit 默认只影响总片，实改镜头边界仍会使对应镜头失效。`drives` 追加使用者，`needs` 只沿声明的依赖传播。旧消费者移除和新消费者增加都会检查。无效引用、环和错误落点会被拒绝。

```python
from edit.timeline import analyze

patch = analyze(master, master, changed={"S02": [(110, 111)]}, history=4)
print(patch["S02"])  # read [[106, 115]], write [[110, 115]]
```

`changed` 是已知受影响的原始绝对帧区间列表，每镜可传多个。按 `review.windows.revision` 分别外扩读写范围，合并重叠区间，并在切点截断。未传范围时，局部点事件采用变更前后的落点，镜头参数变更或镜外驱动保守取整镜。若灯光曲线、模拟、持续发声影响一段时间，传入实际完整区间。状态指向待核对的产物，不能据此自动删缓存、批准成片或推断整镜都要重渲。

## 质检和证据

- `qc.scan(movie, planned=master, tolerance=0)` 连续解码。查看 `events` 的 `kind/frame/review`、`cuts`、`comparison` 和 `rhythm`。冻结事件给整段范围。单帧亮度往返会给 `double_jump`，孤立白黑闪帧的两次突变保留在 `raw_cuts`。复看区间也是左闭右开。稀疏对照 `stride=5` 只分析 F0、F5 等，仍顺序解码。
- 切点按 RGB 平均绝对差和变化面积定位。可调 `cut/coverage/jump/black/white/still/freeze`。快摇、渐变、刻意静止和相似机位都可能误判，实际作品需按内容复核。节奏保留有序镜长、均值、直方图、相邻镜长差和平均绝对差，单位为帧。
- `qc.check_views({"front": (ref1, test1, box1), "back": (ref2, test2, box2)}, threshold=4)` 统计配准静帧中最大通道差严格大于阈值的像素，框为 `(x, y, w, h)`。正面零差不能排除背面缺件，框外有变化要重查全幅。
- `qc.av_report(movie)` 返回首尾采样差、解码数量、最长静音、削波候选采样数、综合 LUFS 和真峰值。按每个采样时刻的最大绝对声道值计数。默认静音阈值 1e-5，近满幅阈值 0.999。时长对齐无法证明动作与声源语义同步。
- `qc.write_receipt(path, movie, ["edit.json", "mix.wav"], tester="export 1", metadata={"frame": 45})` 的依赖路径相对于收据。用 `qc.verify_receipt(path, movie)` 验证，失败抛出异常。需要防止收据本身被重写时，另存可信的 `qc.sha256(path)` 并通过 `receipt_sha256=` 核对，或交给 Video Studio 的 `flow.py` 登记。摘要只绑定列出的证据。
