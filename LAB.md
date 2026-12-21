# 从问题取用

从项目根目录运行 [lab.py](lab.py)。[公开索引](tools/public_index.py) 用 Python 标准库读取问题表、[62 个实作](collections/README.md)、16 个光影问题和 12 份镜头记录。可在其他目录用脚本绝对路径运行。

```bash
python3 -B lab.py --public 建筑 巨大 --limit 1
python3 -B lab.py --public --read H42 --json
python3 -B lab.py --public --read T49
```

搜索词用空格分开。先看摘要，再用 `--read` 读正文。T 编号指向实作，G 编号对应光影问题，H 编号对应工程说明。按 `related` 查看关联条目，按 `--source` 查外部来源。运行示例前请核对输入、依赖和适用范围。

## v0.2 · T44–T49

[路线图](ROADMAP_v0.2.md) 记录排演提案，镜头和切点以样片工程为准。运行 `python3 -B tools/review_deck.py` 生成六部片、14 个版本的`审片台.html`。两片优先读取整套 `edits/`，也识别组装器的 `final/`。定帧试剪可查声音与构图，连续运动请看全帧版。

| 创作问题 | 首先查 | 取用入口 |
|---|---|---|
| 怎样让观众逐渐意识到建筑的巨大？ | T44 运镜调度 · T49 | [导演技法](collections/directing/techniques.py) · [运镜](collections/camera/moves.py) |
| 玻璃拟音如何听出力度和距离，雨声怎样跨镜？ | T45 声音与音乐留白 | [拟音](collections/audio/foley_lib.py) · [配乐](collections/music/arc.py) |
| 陈设怎样留下生活痕迹，动作怎样预备和过冲？ | T46 美术与表现力动画 | [美术说明](collections/art/README.md) · [参考曲线](collections/animation/expressive.py) |
| 增量返修如何只重算受影响的阶段？ | T47 依赖图与公开检索 | [返修计划](tools/incremental.py) · [公开包测试](tools/public_index_bench.py) |
| 雨夜便利店的门铃比入室早多久？ | T48 四镜 24 秒 · F252→F288 早 1.5 秒 | [H42 工程](samples/konbini/README.md) · [四镜返修](samples/konbini/source/pipeline.py) |
| 巨构尺度揭示怎样比较三种运镜？ | T49 三机位 3 秒 · 任选两路或三路同屏 | [H43 工程](samples/scale_reveal/README.md) · [四版组装](samples/scale_reveal/source/assemble.py) |
| 金属材质太光滑像塑料、铭牌扁平、剖切面像灰泥？ | T61 四尺度工业 PBR · 跨物件 AO · 拉丝激光铭牌 | [工业材质库](collections/art/industrial_pbr.py) · [奈奎斯特对照](collections/art/industrial_pbr_bench.py) |
| 工业产品爆炸片如何重叠拆装、切镜零重影与配机械拟音？ | T62 25% 因果重叠 · 居中动模 Handle · 模态拟音 | [产品导演工具](collections/directing/product_film.py) · [切镜与拟音对照](collections/directing/product_film_bench.py) |

## Phase 1 · 按镜头问题查光影

先按 G 编号读[选型](studies/光影选型.md)，再按 T 看复现命令，H 查测量条件。没有可直接复用的实现时，表中标出边界。

| 问题与检索词 | 实作或边界 | 源码与样件 |
|---|---|---|
| G01 高光能否按指定时刻扫过镶珠？ | T21 表面绑定与扫光 · T01 拾取 | [lightkit.py](collections/lighting/lightkit.py) `bind_surface` / `sweep_strip` · [荷灯 1A](samples/lotus/1A.md) |
| G02 遮扉怎样收光又留下半影？ | T22 四叶遮扉与 Gobo · H27 | [barndoor.py](collections/lighting/barndoor.py) · [隙光](samples/slit/source/slit.py) |
| G03 保住瓷罩，怎样压暗水面？ | T02 灯组 EXR 区域反求 · T21 | [relight.py](collections/lighting/relight.py) · 只重配已采集光路 |
| G04 单张照片或成片能换光向吗？ | H31 换光边界 | 现有多灯组重配无法恢复几何或消除烘入的硬影 |
| G05 金属细纹闪烁，怎样校准粗糙度？ | T25 七级斜率矩与 GGX · T12 · H29 | [microsurface.py](collections/lighting/microsurface.py) · [云雷](samples/glint/source/mirror.py) |
| G06 辉光 bloom 和红偏 halation 会吃掉铜丝吗？ | T24 发光层与黑位 · H28 | [照梅](samples/halo/source/run.py) · [optics.py](collections/lighting/optics.py) |
| G07 灯被挡住或出画，鬼影怎样退？ | T24 遮挡与出画 | [合成器节点](collections/lighting/optics_nodes.py) · `FlareState` 分机位计算，切镜重置 |
| G08 窗缝体积光和浮尘怎样避开前柱？ | T23 有界雾区与尘粒 | [volume.py](collections/lighting/volume.py) · [穿廊](samples/shaft/source/hall.py) |
| G09 移动机位时近梁变灰，先查哪里？ | T23 世界分层雾 | [volume_bench.py](collections/lighting/volume_bench.py) · Null Scattering 与 Volume Direct |
| G10 倒影和水底焦散怎样分开测？ | T26 水面 MNEE · H30 | [caustics.py](collections/lighting/caustics.py) · [漱玉](samples/caustic/source/dish.py) · 平水 `flat-on` |
| G11 宝石色散和石托落光如何区分？ | T26 三波段玻璃与前向追迹 | [白场对照](collections/lighting/caustics_bench.py) · 未作光谱标定 |
| G12 灯阵如何错开节奏并保持等亮度色温？ | T27 灯具相位与灰卡 · H31 | [rhythm.py](collections/lighting/rhythm.py) · Kelvin |
| G13 木格栅的间接光染红铜饰了吗？ | T22 间接反弹 · H32 | [隙光 F48 吸光与去色对照](samples/slit/1B.md) |
| G14 雾中接触阴影为什么发黑？ | T28 视距衰减 AO · H31 | [portals.py](collections/lighting/portals.py) · `only_local=False` |
| G15 笔触、雨雪附着怎样跟物体走？ | H31 风格化与模拟边界 | 需独立跟踪或状态模拟，当前无通用 NPR 和积雪系统 |
| G16 窗洞 Portal 值得增加单帧耗时吗？ | T28 暗室天光采样预算 · T23 | [portals.py](collections/lighting/portals.py) · [双种子实测](collections/lighting/rhythm_portal_bench.py) |

## Phase 2 · Wave 1 按制作问题查模块

| 问题与检索词 | 实作与说明 | 取用入口 |
|---|---|---|
| 声音有前导，锁扣拟音怎样对齐？ | T29 录音触点 · H22 | [audio/foley.py](collections/audio/foley.py) · `place_take` / `contact_offset_samples` |
| 混音时只挪锁声，哪些分轨要重算？ | T30 共享声场与侧链 · H22 | [audio/mixer.py](collections/audio/mixer.py) · `mix_session` / LUFS / dBTP |
| 音乐动机怎样换句尾、锁住首音？ | T31 速度图和分声部 MIDI · H22 | [music/motif.py](collections/music/motif.py) · `TempoMap` / `replace_cadence` |
| 摄影机改焦距，离轴地标和拉焦如何对齐？ | T32 投影与视廊 · H23 | [camera/cine.py](collections/camera/cine.py) · `Pinhole` / `pull_focus` |
| 动画握持滑手、重量轻、循环跳帧？ | T33 接触和余动 · H23 | [animation/motion.py](collections/animation/motion.py) · `attach` / `detach` / `weight` |
| 机械传动相位和帧间碰撞怎样查？ | T34 行星轮与间隙 · H23 | [mechanics/kinematics.py](collections/mechanics/kinematics.py) · `Drive` / `sweep` / `TwoLink` |
| 滚切剪辑如何只动画面，锁住同期声？ | T35 多轨时间线 · H24 | [edit/timeline.py](collections/edit/timeline.py) · `roll_cut` / J-cut / L-cut / EDL / FCPXML / OTIO |
| 自动审片怎样查单帧闪白、冻结与声画偏差？ | T36 连续质检与收据 · H24 | [review/qc.py](collections/review/qc.py) · `scan` / `av_report` / `verify_receipt` |

## Phase 2 · Wave 2 按镜头查样片

| 问题 | 版本与复核点 | 工程与组装 |
|---|---|---|
| T37 启明 · First Light 双机位改叙事，晚锁与藏因要重出画面吗？ | 1280×720 Metal 24 spp，Cut C 零重渲在 F76 揭示机关，晚锁版复用 B 视频流（+7f = +14,000 采样） | [H25 工程](samples/firstlight/README.md) · [assemble.py](samples/firstlight/source/assemble.py) · [cut_c.py](samples/firstlight/source/cut_c.py) |
| T38 钥匙 · Key R06 柜台戏，何时切给听者？ | 三机位 648 帧 Metal 正片，一次 `roll_cut`，反应镜 30 → 6 帧，断线声提前两帧 J-cut | [H26 工程](samples/key/README.md) · [assemble.py](samples/key/source/assemble.py) |
| T43 撕不干净 · Clean Tear R06 跨题材借用固定与两版结局 | `borrow.py` 固定借入模块，96 帧固定机位公告板残胶气泡，对比 F96 留看与 F72 硬切 | [H41 工程](samples/tear/README.md) · [assemble.py](samples/tear/source/assemble.py) |

```bash
python3 -B lab.py --public 声音 锁扣 --limit 1
python3 -B lab.py --read T29
python3 -B lab.py --kind 实作 滚切 剪辑
python3 -B lab.py --read T38
```

[光影自检](tools/check_lighting.py) 与 [全库快检](tools/check_studio.py) 只覆盖部分路径。完整剪辑与审片合成测试见 [H24](collections/edit/README.md)。影片版本、验证范围和复现依赖以 T37、T38 的记录为准。

## 按排演、返修与交付问题查证据

| 要查的问题 | 实作与说明 | 检查入口 |
|---|---|---|
| 素材许可覆盖哪种交付，派生分轨能否公开？ | [H33 素材卡](collections/assets/README.md) · T39 四种交付 | [rights.py](collections/assets/rights.py) · [assets_bench.py](collections/assets/assets_bench.py) |
| 发布包是否混入私有路径或未核准的原件？ | T39 候选检查与严格发布 | [release_audit.py](tools/release_audit.py) · `--json` 查完整工作区的排除项，`--stage-public <新目录> --from-head --strict` 从已提交 `HEAD` 导出并核验公开包 |
| 后期 4:2:0 细线消失、透明边发黑？ | [H34 合成边界](collections/post/README.md) · T40 色彩对照 | [color_audit.py](collections/post/color_audit.py) · [post_bench.py](collections/post/post_bench.py) |
| 镜头记录与参考帧相符，怎样另验 BT.709 交付与材质物理基线？ | T40 交付检查 · 下表收录 12 份 sidecar.json | [shot_audit.py](collections/post/shot_audit.py) (`--strict`) · [materials_bench.py](collections/post/materials_bench.py)（青铜/木纹/单色钻戒） |
| 导演案例怎样比较两种调度与反例？ | [H35 排演](collections/directing/README.md) · T41 揭示、动作与反应 | [casebook.py](collections/directing/casebook.py) · [directing_bench.py](collections/directing/directing_bench.py) |
| 视线是否被挡，听者停留多久，拿钥匙的动作连续吗？ | T41 视线与连续性 | [staging.py](collections/directing/staging.py) · [preprod.py](collections/directing/preprod.py) |
| NLE 交换后，JSON、EDL、FCPXML、OTIO 的源入出点是否漂移？ | T42 直切回读 · H24 | [roundtrip_bench.py](collections/edit/roundtrip_bench.py) · 实机导入另验 |
| 时域滤镜预热几帧，导出音乐底要保留侧链吗？ | T42 预热与控制总线 | [temporal_bench.py](collections/review/temporal_bench.py) · `tmix` / `sidechaincompress` |

### T40 · 按样片查参考帧

| 镜头记录（24 fps） | 参考帧规格 | 复核点 |
|---|---|---|
| [荷灯 F128](samples/lotus/sidecar.json) | 1120×560 · FLOAT EXR | T40 · 24 通道，单 part，参考帧与预览片分辨率不同 |
| [隙光 F48](samples/slit/sidecar.json) | 1600×800 · FLOAT EXR | T40 · Early，35 通道，12 个 part |
| [穿廊 F40](samples/shaft/sidecar.json) | 1600×800 · FLOAT EXR | T40 · 未降噪，31 通道，12 个 part |
| [照梅 F3](samples/halo/sidecar.json) | 1280×720 · FLOAT EXR | T40 · 两版共用底片，11 通道，3 个 part |
| [云雷 F24](samples/glint/sidecar.json) | 1280×720 · 16 位 RGB PNG | T40 · Filtered 版 |
| [漱玉 F24](samples/caustic/sidecar.json) | 1280×720 · 8 位 RGB PNG | T40 · Caustics 版，含红蓝分波段裁片 |
| [启明 F92](samples/firstlight/sidecar.json) | 1280×720 · 16 位 RGB PNG | T40 · Cam_Dial 的 sRGB 底片，另查三版 BT.709 视频 |
| [钥匙 F96](samples/key/sidecar.json) | 1280×720 · 8 位 RGB PNG | T40 · Cam_Hands 帧，另查两版高清正片交付 |
| [撕不干净 F90](samples/tear/sidecar.json) | 1280×720 · 8 位 RGB PNG | T40 · Cam_Board 公告板气泡回弹帧 |
| [雨夜便利店 F408](samples/konbini/sidecar.json) | 1280×720 · RGB PNG | T48 · Cam_03_WarmCoffee 举罐，另查 F431→F432 圆标匹配 |
| [巨构尺度揭示 F71](samples/scale_reveal/sidecar.json) | 1280×720 · 8 位 RGB PNG | T49 · 三个机位终点均覆盖画高 88.5% |
| [万象神宫 F143](samples/pavilion/sidecar.json) | 1280×720 · 8 位 RGB PNG | T57 · 两种展翼节奏 |

## 光影 01　荷灯

| 需求与检索词 | 先读 | 可拿走的实现 |
|---|---|---|
| 反射、指定亮边、金属、正交、透视、遮挡 | [指定一处高光](collections/lighting/README.md#指定一处高光) | [lightkit.py](collections/lighting/lightkit.py) 的 pick / reflection / place_strip / sightlines |
| 灯组、光比、EV、发光面、冷暖分层 | [按名混光](collections/lighting/README.md#按名混光) | 同一文件的 groups / mixer / apply_gains |
| 改亮度、保留主体、反求、EXR、线性合成 | [区域拟合](collections/lighting/README.md#按区域反推光比) | [relight.py](collections/lighting/relight.py) 和 [实用测区](samples/lotus/source/quiet.json) |
| 夜水、铜器、掠光、游光、光与水、原生动画 | [制作记录](samples/lotus/README.md) | [莲瓣与动画源码](samples/lotus/source/lotus.py)、[灯组分层](samples/lotus/plates/) |
| 不开三维软件看灯光变化 | [调光台](docs/relight.html) | [数据打包](samples/lotus/source/viewer.py) 与 [界面](samples/lotus/source/panel.html.in) |

只复制需要的文件到新项目，注明取用时的修订。相机、遮挡、材质改变后回三维重算。调整同一帧的灯光强度可以复用 EXR。网页近似值只用于选方向。对本镜头有效的 EV、光位与节奏需要结合新机位重新判断。
