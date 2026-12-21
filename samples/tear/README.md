# 《撕不干净》 · Clean Tear

一角旧照片被揭起，点名表还钉在原处。新贴的音乐会海报上，五线谱在残胶处拱起，木指把它按平。固定机位，24 fps，48 kHz，无对白。第一次看片只放一个版本，放完再问「最后是什么留下了？」

| 剪法 | 同一条画面和声音 | 出点 |
| --- | --- | --- |
| A · `CutA_LingerBubble.mp4` | [0, 96) · 192,000 个立体声采样帧 | 多看一秒，纸面重新隆起 |
| B · `CutB_CutFlat.mp4` | [0, 72) · 144,000 个立体声采样帧 | F71 最后一帧，F72 硬切结束。放映时接黑，不额外编码黑帧 |

## 当前证据

Apple Silicon Metal（8 核 GPU）与 Blender 5.2.3 LTS Cycles 已完成 **96 帧完整高清渲染（1280×720、24 spp，3 分 26 秒）** 与双结局组装（`.work/tear/edits/`，`placeholder=false`）。按顺序、乱序、倒序共寻帧 288 次，最大漂移为 0。旧照与海报印版由程序生成并打包，形态键控制卷边和气泡。F58 拱高 5.6 mm，F66、F71、F72 压平后相对平面高度为 0，撤指后 F90 重新回弹至 4.45 mm（F95 为 4.8 mm）。没有进行胶体或纸张力学仿真。

| 已验证高清成片（High 4.1 · yuv420p · sRGB 1-13-1 · TV） | 帧数 | 采样帧 | 响度 | 削波 | 特征 |
| --- | ---: | ---: | ---: | ---: | --- |
| `.work/tear/edits/CutA_LingerBubble.mp4` | 96 | 192,000 | −18.4 LUFS | 0 | 连续渲染撤指后气泡回弹 |
| `.work/tear/edits/CutB_CutFlat.mp4` | 72 | 144,000 | −17.6 LUFS | 0 | 与 A 共享前 72 帧与 PCM 前缀，F71 压平后 F72 硬切结束 |

另有 `.work/tear/smoke-contact.jpg`（F12、48、66、90 四帧试拍）及 `.work/tear/dry-run/` 代理预演供快速复核链路。全部声音为合成的 `temp_sketch`，均为 −5.1 dBTP，零削波。可用 `--flow PATH` 或 `VIDEO_STUDIO_FLOW` 指定外部验片脚本。未配置或传入 `--skip-flow` 时只做本地校验。

## 从仓库根目录复现

需 Blender 5.2、Python 3.11+、NumPy、SoundFile、FFmpeg/FFprobe。接触表用带 Pillow 的 Python，默认 `python3`，可用 `TEAR_PYTHON` 指定。以下命令用于空工程。已有工程直接使用下节命令。

```sh
R=.work/tear
B=blender
python3 -B samples/tear/source/scene.py --pin "$R"
python3 -B tools/borrow.py verify --manifest "$R/vendor/studio_lab/BORROW_MANIFEST.json"
cp -R samples/tear/source samples/tear/sidecar.json samples/tear/README.md "$R/"
python3 -B tools/job_guard.py --work-dir "$R" -- "$B" -b --factory-startup --python-exit-code 1 -P "$R/source/render.py" -- --build-blend "$R/Tear.blend" --device AUTO --smoke
python3 -B "$R/source/sound.py"
python3 -B "$R/source/assemble.py" --dry-run
```

`scene.py --pin` 调用 `tools/borrow.py borrow`，固定动画、灯光、木纹、剪辑、审片和 P05 校验模块。此后可整目录搬走 `.work/tear/`。渲染和剪辑校验项目内的 SHA-256 和模块加载路径。两版的 `*.receipt.json` 均列出全部借入文件及哈希。运行环境和外部可执行文件需另备。

## 完整 96 帧渲染与组装

```sh
python3 -B tools/job_guard.py --work-dir .work/tear -- blender -b --factory-startup --python-exit-code 1 -P .work/tear/source/render.py -- --blend .work/tear/Tear.blend --device AUTO --samples 24 --frames 0 96 --resume
python3 -B .work/tear/source/assemble.py
```

整段只渲染一次。两版共用 `edits/Board.mp4`（`-bf 0 -g 72`）和 `sound/Master.wav`，核对前 72 帧逐帧解码哈希与 PCM 前缀。输出含 JSON、EDL、FCPXML、OTIO 与 QC。再次剪辑请用 `--out` 选择空目录。色彩规格见 [sidecar.json](sidecar.json)。
