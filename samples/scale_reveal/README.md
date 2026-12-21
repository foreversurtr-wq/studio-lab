# 巨构尺度揭示 · Scale Reveal 3-Variant Showcase

> 让观众逐渐意识到建筑的巨大。

先看提灯人手里的光，再看门上的圆盘。等相同的圆盘出现在塔顶时，观众已经见过人、门、楼层三把尺子。在最后一帧找一下左下方露台上的第二位提灯人，两个人物都是 1.75 m。

**选镜头**　先打开 三行四列实渲对照（`comparison_3variants.jpg`），再看全帧 三路同步正片（`ScaleReveal_3Way.mp4`）（关键帧定帧预览保留在 dry-run（`ScaleReveal_3Way.mp4`））。216 张连续帧（每机位 F0–71）与四条全帧无声 HD 成片均已在本机 Metal 实渲并通过收据核验，目前处于 `watch` 待人工审片。

| 想让观众感到 | 机位与技术卡变体 | 值得看的细节 | 终点机高 / 焦距 |
|---|---|---|---|
| 人物越退越小，抬头才发现屋顶 | Cam_LowPullback（`ScaleReveal_LowPullback.mp4`） · `low_pullback_tilt` | 右弧最大约 1.29 m，低机位保留地灯和雨后倒影，先读人再读楼 | 1.35 m / 22.08 mm |
| 距离突然拉开，近物快、远物慢 | Cam_PolePass（`ScaleReveal_PolePass.mp4`） · `foreground_pole_pass` | 左弧最大约 2.88 m。F24 前景灯杆入画，第二根杆在 F26–28 掠过人物头部标记，随后让开 | 2.75 m / 21.00 mm |
| 顺着窗格逐层数上去 | Cam_BayAscend（`ScaleReveal_BayAscend.mp4`） · `window_bay_ascend` | 右弧最大约 2.01 m。前景 2.4 m 宽的窗框先划过，4 m 层高在塔身重复 16 次 | 6.35 m / 18.47 mm |

## 工程与测量

打开 `ScaleReveal.blend`，在 Scene 菜单按变体名切换。三个场景共享主体建筑、庭院和照明，各自保留近景和原生摄影机。移动时间线即可取景。F0–71，24 fps，3 秒，时间区间为 `[0, 72)`。

- [scene.py](source/scene.py) 的 `recipes()` 逐项调用 [instantiate_technique](../../collections/directing/techniques.py)，将原始 `move` 交给 [bake_camera_move](../../collections/camera/moves.py)。半径由 3 m 缓入缓出至 28 m，机高从 1.10 m 起，先留出看人的时间再起升、仰拍。将默认起始焦距 55 mm 改为 22.5 mm，人物足顶标记在 F0 相距约 580 px，完整落入 720 px 画高。
- [architecture.py](../../collections/art/architecture.py) 的楼层网格提供 8 列 × 16 层实体洞口、窗间墙与共享网格。主立面宽 32 m，底端位于 15 m 高的台基上，顶端标高 79 m。台阶、两侧灯列和门廊属于台基。露台人物从技术卡标记向外移 0.85 m，站在挑台上。
- [dressing.wet_asphalt_puddle](../../collections/art/dressing.py) 控制石板的积水与微波纹。地灯为 2700 K，天光主灯为 6500 K，方向性噪波做雨痕，8 m 以上用原生体积系数做薄雾。全部为程序化材质，无外部贴图或 OSL。

**读数**　角高度是立面中线上下端对镜头的夹角，包含画外部分。可见覆盖率把同一中线裁到画框，再除以 720 px。它只衡量垂直构图，不计算遮挡物或建筑像素面积。开场看见的是台基，主立面要到 F32 或 F33 才开始入画。因前两列都在入画之前，覆盖率均为零。技术卡自动调节终点焦距，使三个终点的画高占比相同。

| 机位 | F0 | F24 | F48 | F71 | 中线入画 / 四角齐全 | 投影点数 / 最大误差 |
|---|---|---|---|---|---|---|
| LowPullback | 9.974° / 0% | 27.706° / 0% | 42.115° / 67.87% | 44.182° / 88.50% | F33 / F58 | 373 / 0.000327 px |
| PolePass | 9.974° / 0% | 27.824° / 0% | 43.583° / 67.86% | 46.207° / 88.50% | F33 / F59 | 416 / 0.000316 px |
| BayAscend | 9.974° / 0% | 28.131° / 0% | 47.601° / 67.76% | 51.755° / 88.50% | F32 / F58 | 413 / 0.000341 px |

两套 Python 在 216 个机位帧上用余弦定理和像平面裁切独立核对技术卡。Blender 重开工程后，对所有帧顺序、乱序、逆序求值，矩阵、焦距及焦点距离的最大漂移均为 0.0。画内标记与 `world_to_camera_view` 对照，逐帧覆盖率与技术卡误差最大 0.000269 px。角高度全程严格增加，覆盖率入画前为零，入画后严格增加。F26–28 的遮挡来自光线与圆柱的几何检查，四张定帧无法展示擦过的连续动作。

## 本次实测

- Blender 5.2.3 LTS，Apple Silicon 八核 GPU，Cycles Metal，1280×720，固定 24 spp。12 张关键帧（`smoke.json`） 用时 49.2743 s（单帧均值 4.1062 s）。全量 216 帧续渲（`frames_0_72_resume.json`） 复用 12 张关键帧、补渲 204 张中间帧，运行耗时 971.66 s（约 16 分 12 秒，累计帧耗时 1009.58 s，均速约 4.67 s/帧）。
- 全帧正式版（`final/verification.json`，`placeholder: false`）：三个单机位成片各核验 152 个依赖文件、三路同屏核验 440 个，均解码全部 72 帧并与源图逐帧抽样比对，最差帧平均绝对误差 ≤ 2.44 / 255；三个单机位全帧成片均已通过 `shot_audit.py --test --strict`（High 4.1 / 1-13-1 / 收据绑定）。四条成片及 `dry-run/` 定帧预览的 `EDIT` 节点均为 `watch`，待人工审片。

## 复现与交接

在仓库根目录运行。使用 Blender 5.2、Python 依赖和 FFmpeg / FFprobe。渲染器支持 `--device AUTO`。可用 `--flow PATH` 或 `VIDEO_STUDIO_FLOW` 指定外部验片脚本。未配置或传入 `--skip-flow` 时只做本地校验。构建及输出均在 `.work/scale_reveal/`。

```sh
P=samples/scale_reveal/source
python3 -B "$P/scene.py" --test
python3 -B "$P/scene.py" --test
python3 -B "$P/render.py" --smoke --resume
python3 -B "$P/assemble.py" --dry-run
```

`render.py` 可直接用 Python 启动后台 Blender。首次自动建工程，单独建工程可传 `--build-only`。已保存的工程、镜头和依赖摘要在 `build.json`。每帧先写同目录临时文件，验证图像后原子换名，再发布包含 SHA-256 的同名 JSON。续渲仅复用规格、摘要和解码检查都匹配的帧。变更建场代码或共享模块后须先核查再用 `--rebuild`，重建会使旧帧和原收据失效。重做联络表可用 `--sheet`。

**全帧复现命令**（复用已通过核验的帧，写入 `final/`）：

```sh
python3 -B samples/scale_reveal/source/render.py --frames 0 72 --resume
python3 -B samples/scale_reveal/source/assemble.py
```

[assemble.py](source/assemble.py) 会在编码前校验 [P05 sidecar](sidecar.json)、构建依赖、工程和帧摘要。预览在 `dry-run/`，F0、F24、F48、F71 各停留 18 帧，标注源帧号。正式版在 `final/`，逐帧读取连续图像，缺帧即停。三路比较图保留各自完整画幅，下方曲线表示烘焙摄影机的画高覆盖率。已有输出目录会保留，可指定新目录名，例如 `--out-name final-v2`。

1280×720，24 fps，AgX Medium High Contrast 转 sRGB，H.264 High 4.1，CRF 16，yuv420p，TV 范围。逐一核对容器 nclx 和码流 VUI 的 1-13-1、全部时间戳、解码帧和预览停帧。每片配套 QC、相对路径收据及 `flow.py` 计划。`final/verification.json` 与 `dry-run/verification.json` 记录校验结果。`watch` 表示等待观看，全帧成片已交付，人工审片仍待进行。
