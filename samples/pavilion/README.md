# 万象神宫 · Pavilion Unfold

6 秒，24 fps，1280×720，F0–143。看 F48 时前排花瓣的转速，再听 F71–88 的三次落锁。到 F143，两版都已展开，电影版的视线从仰看塔尖转为俯看灯心。

一个 `Pavilion.blend` 内有两个场景。三层各四瓣，共用花瓣网格、锁销网格、石座、灯笼、回廊、材质、灯光和 `light_mist` 高度雾。青铜锈色、鎏金和刻石纹理由原生 Cycles 节点生成，无外部贴图。

| 对照项 | CAD_Uniform | Cinema_Choreo |
|---|---|---|
| 花瓣 | 每隔 9 帧起动，32 帧匀速走完全程 | 黄金节奏，重叠 0.72，先回收再冲过开位并衰减 |
| 摄影机 | 高 7.4 m，匀速绕行 64° | 高 0.95 → 13.60 m，缓入缓出绕行 151° |
| 12 根黄铜锁销 | 匀速抵住止挡 | 加速落锁，恢复系数 0.30 |
| 落锁帧 | 32、41、50、59、68、77、86、95、104、113、122、131 | 32、45、51、60、71、76、88、96、103、116、121、131 |
| 起动间隔变异系数 | 0.000000 | 0.325947 |
| 单瓣运动期峰值速度与均速之比的均值 | 1.000000 | 3.586250 |
| 综合响度 / 真峰值 | −18.0 LUFS / −3.2 dBTP | −18.0 LUFS / −3.0 dBTP |

[scene.py](source/scene.py) 用 0.6–6.0 kg 作为编舞质量参数。电影版的固有频率随质量平方根的倒数变化，质量与频率的相关系数为 −0.898042。起动间隔扣除 3 帧最小提前量后，最小余量为 74.75 ms。整段铰链行程内，花瓣网格到各自 30° 扇区边界至少有 82.12 mm，销杆与灯柱套环净距至少 115.72 mm。这两项检查只覆盖上述部件。

[sound.py](source/sound.py) 直接读取起动时刻、质量和落锁速度。木、铜、玻璃触声与低音持续音、钟声共用石殿混响，湿声不含直达声。每版有 48 kHz 立体声 PCM24 母带和六条分轨。每帧 2,000 个采样，每声道共 288,000 个采样。两版削波数均为 0，分轨回读求和最大误差为 3.5763 × 10⁻⁷。包络从零起音，所有铜销声首次过阈值都在落锁帧起点后 1 个采样。

## 已验证的范围

两套 Python 的场景与声音测试已通过，同版 WAV 的 SHA-256 一致。Blender 5.2.3 后台建场、保存、重开后，对每版 12 片花瓣、12 根锁销及摄影机逐帧正序、乱序、逆序求值。解析和烘焙跳帧漂移均为 0.0，越过止挡的距离均为 0.0。

**尚未运行 Metal 渲染。** 定帧与连续帧合成、音轨回读、收据和 `flow.py` 已用临时 CPU 投影测试图跑通。实渲画面、正式成片和人工审片待完成。测试目录已清理。

## 复现

在当前工作树根目录运行。依赖 Blender 5.2、Python 依赖、FFmpeg 和 FFprobe。可用 `--flow PATH` 或 `VIDEO_STUDIO_FLOW` 指定外部验片脚本。未配置或传入 `--skip-flow` 时只做本地校验。默认输出在当前工作树的 `.work/pavilion/`，可用 `PAVILION_WORK` 统一改到独立目录。

**只验 CPU**，下面的命令使用临时目录，不出图。

```sh
P=samples/pavilion/source
python3 -B "$P/scene.py" --test
python3 -B "$P/sound.py" --test
python3 -B "$P/scene.py" --test-blender /tmp
```

**主机空闲后再执行下面的制作命令。** [render.py](source/render.py) 用 `job_guard` 互斥。单独的 `--build-only` 保存并重开核验工程，不渲染。`--smoke` 和 `--frames` 使用 Cycles（默认 `--device AUTO`）固定 24 spp。

```sh
P=samples/pavilion/source
python3 -B "$P/sound.py"
python3 -B "$P/render.py" --build-only
python3 -B "$P/render.py" --smoke --resume
python3 -B "$P/assemble.py" --dry-run
python3 -B "$P/render.py" --frames 0 144 --resume
python3 -B "$P/assemble.py"
```

- `--smoke` 取两版 F0、48、96、143，共 8 帧。`comparison_2x4.jpg` 左列 CAD，右列 Cinema，可用 `--sheet` 重制。预览在 `dry-run/`，每张标注源帧并停留 36 帧，声音连续播放。
- `--frames FIRST END` 不含 END。帧图与 JSON 分别从临时文件原子换名，最后发布带 SHA-256 的 JSON。`--resume` 仅复用规格、摘要及图像检查通过的帧。建场依赖变化后核查并用 `--build-only --rebuild` 重建，重新生成声音和帧图。
- [assemble.py](source/assemble.py) 将 `Pavilion_CAD.mp4`、`Pavilion_Cinema.mp4`、`Pavilion_AB.mp4` 写入 `final/`。同屏版显示帧号、平均开度、锁销数、机高和落锁刻线，默认播放 Cinema，可切到 CAD。音轨均为无损 ALAC。已有目录会保留，重做可加 `--out-name final-v2`。
- [P05 交接记录](sidecar.json) 指定 AgX - Medium High Contrast、sRGB PNG、H.264 High 4.1、CRF 16、yuv420p、1-13-1 和 TV 范围。合成核验容器与码流、全部时间戳、解码画面、音轨逐样本一致性和相对路径收据。`verification.json` 中 `placeholder` 区分定帧与全帧，`watch` 表示等待人工观看。
