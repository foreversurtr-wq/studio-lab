# Studio Lab · 镜头实验室

**用可复现的镜头实验，研究一束光、一次运镜或一个剪点怎样改变观感。**

Studio Lab is an open collection of 62 filmmaking experiments and 12 sample projects. Search the notes offline, compare camera and lighting choices, or run the Python and Blender tools on your own shots.

[浏览作品](docs/index.html) · [给荷灯调光](docs/relight.html) · [按问题查找](LAB.md) · [阅读全部实作](collections/README.md) · [MIT](LICENSE)

[![雨夜便利店，四个镜头里的冷雨与暖光](docs/assets/konbini.jpg)](samples/konbini/README.md)

**雨夜便利店**　门铃在画面切入室内前 1.5 秒响起。沿着[剪辑与声音设计](samples/konbini/README.md)追踪这次声音先行，或从下面的对照实验开始。

| [荷灯 · 保住灯芯，压暗水面](samples/lotus/README.md) | [巨构 · 三种运镜揭示尺度](samples/scale_reveal/README.md) |
| --- | --- |
| ![荷灯亮起后的铜瓣与倒影](docs/assets/lotus_lit.jpg) | ![人物与建筑的尺度对照](docs/assets/scale_reveal.jpg) |
| [启明 · 把锁声推迟七帧](samples/firstlight/README.md) | [钥匙 · 给听者留几帧](samples/key/README.md) |
| ![启明的机关与日轮](docs/assets/firstlight.jpg) | ![钥匙的柜台场景](docs/assets/key.jpg) |

[![撕不干净，压平和回弹之间的两个结局](docs/assets/tear.jpg)](samples/tear/README.md)

**撕不干净**　在 F72 切走，或等到气泡再次鼓起。[同一条底片的两个结局](samples/tear/README.md)只改变最后一个剪点。

## 三条命令开始

在项目根目录使用 Python 3.10+。下面的例子离线查找镜头，再运行无需 GPU 的运镜测试。只查资料时可跳过依赖安装。

```sh
python3 -m pip install -r requirements.txt
python3 -B lab.py --public 建筑 巨大 --limit 1
python3 -B collections/camera/camera_motion_bench.py --test
```

查询会返回 T44。用 `python3 -B lab.py --public --read T44` 查看实作，按关联编号找到 T49 的三机位对照。样片目录保留制作代码与镜头记录，文档中的全帧视频、缓存和收据通常需要自行生成。

## 从问题找到模块

| 想验证的选择 | 代码入口 | 示例 |
| --- | --- | --- |
| 高光何时到达，水面能否单独降一挡 | [光影](collections/lighting/) · [后期](collections/post/) | [荷灯](samples/lotus/) · [隙光](samples/slit/1B.md) · [穿廊](samples/shaft/) |
| 拉远、遮挡和对焦怎样引导视线 | [摄影](collections/camera/) · [导演](collections/directing/) | [巨构](samples/scale_reveal/) · [雨夜便利店](samples/konbini/) |
| 材料细节和机械动作怎样随镜头变化 | [美术](collections/art/) · [动画](collections/animation/) · [机械](collections/mechanics/) | [万象神宫](samples/pavilion/) · [照梅](samples/halo/) · [云雷](samples/glint/) · [漱玉](samples/caustic/) |
| 声音、动作和剪点如何逐帧对齐 | [声音](collections/audio/) · [音乐](collections/music/) · [剪辑](collections/edit/) | [启明](samples/firstlight/) · [钥匙](samples/key/) · [撕不干净](samples/tear/) |
| 如何检查输出和素材授权 | [审片](collections/review/) · [素材卡](collections/assets/) | [公开包审计](tools/release_audit.py) |

## 运行与验证

直接打开 [离线展厅](docs/index.html) 即可看样片、操作四个交互实验和检索 98 篇文档。调光台需要支持 `DecompressionStream` 的现代浏览器，导出的 JSON 包含六组光的线性增益。更新公开资料或网页模板后，用 `python3 -B tools/build_site.py` 重建页面，或加 `--out DIR` 导出独立站点。构建只需 Python 和 NumPy，可用 `python3 -B tools/site_bench.py --test` 验证。

- 完整检查使用 Git、FFmpeg 和 FFprobe（建议 6 或更高版本，含 libx264）以及 Blender 5.2。可通过 `BLENDER_BIN`、`BLENDER_PYTHON`、`FFMPEG_BIN`、`FFPROBE_BIN` 和 `STUDIO_LAB_PYTHON` 指定程序。部分样片另需字体或 Python 3.11+。Windows 作业锁由启动进程持有，强制结束启动进程后需确认子进程已退出再重试。
- 便利店、巨构、万象神宫和撕不干净的渲染器优先使用命令行 `--device`，其次读取 `STUDIO_LAB_DEVICE`，默认值为 `AUTO`。自动模式依次尝试 OPTIX、CUDA、METAL、HIP、ONEAPI，最后回退到 CPU。显式指定的 GPU 后端不可用时会报错。渲染耗时和画面可能随设备变化。
- 外部验片可通过 `--flow PATH` 或 `VIDEO_STUDIO_FLOW` 接入。未配置或显式传入 `--skip-flow` 时保留本地检查。外部脚本失败会中止验证。`watch` 表示等待观看。
- 运行 `python3 -B tools/check_studio.py` 检查模块、样片、检索和素材。运行 `python3 -B tools/public_index_bench.py --test` 可单独检查公开索引。

## 制作公开包

从已提交的 Git 版本导出，目标目录必须尚不存在。先确认新增源码、网页和已登记的预览图都已纳入该版本。

```sh
python3 -B tools/release_audit.py --stage-public ../studio-lab-public --from-head --strict
cd ../studio-lab-public
python3 -B tools/release_audit.py --strict
```

导出器校验素材摘要、授权、嵌入资源、文本与本地链接，通过后才写出目标目录。公开分发只使用通过检查的目录内容。详见[贡献指南](CONTRIBUTING.md)、[安全报告](SECURITY.md)和[版本记录](CHANGELOG.md)。
