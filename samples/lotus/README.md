# 荷灯　·　光影 01

[预览](../../docs/assets/lotus_lit.jpg)　／　[调光台](../../docs/relight.html)　／　[场景生成器](source/lotus.py)　／　[灯组工具](../../collections/lighting/README.md)

公开包提供静帧、分层底片与生成脚本。以下播放和原生工程记录来自参考版本。

一颗暖色的光从画面右侧游过来。它绕到正面，在釉色上留下短促的反射，掠过一颗镶珠，最后落在灯芯上。

| 游光 · F051 | 灯明 · F128 |
|---|---|
| ![暖光掠过正面的镶珠](preview/游光.jpg) | ![内层铜瓣接到光，水面出现暖色倒影](preview/灯明.jpg) |

8 秒，24 fps，F000 至 F191。播放版是原生 1600 × 800 的 H.264 视频与 48 kHz AAC 立体声。全段由 Cycles 逐帧渲染。声音和画面分别保留源文件。工程默认精修尺寸为 1920 × 960，播放版实际采用的采样上限为每像素 18 次。

## 先看哪三处

1. **F051，掠光。** 在调光台点「游光」，先关「流萤」，再关「掠光」。一个光点的反射沿铜面移动，条形面灯保留的长亮边仍能说明金属曲率。
2. **F088，落灯。** 光点落到瓷罩顶端。灯芯先亮，内壁随后接到反射光，外瓣的嵌点和底座再接上。金丝和罩面的亮度梯度保留了厚薄感。
3. **F128，水纹。** 在「灯明」关掉「暖光」，灯面仍能看见。再只关闭「灯面」，观察内瓣。选「水暗灯明」可直接比较四个测区反求得到的光比。

调光台支持最新本机 Chrome，双击 HTML 即可。参数在两帧之间共用，眼睛图标开关单组，左右拖动改变挡数，双击滑杆恢复这一组。按住「按住看原图」可以临时恢复初始光比。网页播放固定的小样，滑杆只重配这两张静帧。要把光比用于整段，请导出 JSON 并重渲。

## 1A 动态掠光

[实验记录与复拍命令](1A.md) · 本机三版同屏（`comparison.mp4`） · 本机曲线（`curves.png`）。本机候选和原始序列均独立于母版，未纳入基线提交。

## 工程里改哪里

| 名称 | 直接调整的内容 |
|---|---|
| Dusk · 月色 | 世界环境、冷色轮廓、左侧水面反射与正面柔光 |
| Blade · 掠光 | 沿镶珠定位的矩形面灯。第 51 帧按反射关系求位，其余时刻由关键帧驱动 |
| Drift · 流萤 | 点光源、可见光体、尾迹和向上飘起的小火星 |
| Silk · 灯面 | 瓷罩与嵌点的自发光。关闭了主动发光采样，部分光泽反射仍会保留 |
| Ember · 暖光 | 灯芯点光、暖反光板、底缘补光。实际改变周围受光和倒影 |
| Shore · 岸灯 | 远处散景、空气里的微光与右侧反射 |

**Blender 5.2.3 LTS。** 先用下面的命令生成工程副本，再打开副本。F12 后切到 Compositing，Home 查看全图。修改 `EV •` 节点可在同一帧上快速重混。要让金边落在另一片莲瓣上，改 `04  /  reflected key` 的位置、大小和旋转，重新渲染。时间线有五个定位标记。新工程不依赖外部贴图、缓存、自动执行脚本或旧样景。

[lotus.py](source/lotus.py) 的 `sheet` 用同一个曲面函数生成三层共 27 片铜瓣以及包边、金丝和细小镶嵌。花心、金丝与镶珠均有单独几何体。水面将方向波和两组径向波叠加，使用正交相位基与局部脉冲形态键，允许跳到任意帧。第 96 帧后的一圈涟漪是设计的波形，未做流体动力学求解。花灯保持固定，远岸景物仅为这个观看角度布置。

### 用导出的参数生成新的 Blender 副本

以下命令从 Studio Lab 根目录执行。将 `P` 换为导出 JSON 的实际位置。命令会生成一张预览图。新副本保留原生节点，方便细调。

```bash
B=blender
D=samples/lotus
P=lotus-128.json
export LOTUS_RIG="$PWD/.work/rebuilt.blend"
"$B" -b --factory-startup --disable-autoexec -noaudio --python-exit-code 1 \
  -P "$D/source/render.py" -- --save "$LOTUS_RIG" --range 0 0 --output .work/rebuilt
"$B" -b --factory-startup --disable-autoexec -noaudio "$LOTUS_RIG" \
  --python-exit-code 1 -P "$D/source/render.py" -- --grade --recipe "$P" \
  --save .work/alternate.blend --frames 128 --width 960 --spp 12 --output .work/alternate
```

选择单独的输出目录以免复用先前帧。只需新工程时把 `--frames 128` 换成 `--range 0 0`。也可跳过 Blender，直接对 32 位线性 EXR 使用同一份配方。

```bash
Y=${BLENDER_PYTHON}
"$Y" collections/lighting/relight.py "$D/plates/0128.exr" \
  --recipe "$P" --preview .work/alternate.png --linear .work/alternate.exr
```

### 重渲、导出、重建

```bash
D=samples/lotus
bash "$D/source/render.sh" .work/my-take
bash "$D/source/export.sh" .work/my-take .work/my-take.mp4
```

`render.sh` 用相对路径重开原生工程，每 16 帧重新启动一次 Blender。默认遇到同名帧即停止。续渲需显式加 `--resume`，逐帧校验配套 JSON 的输入、渲染设置与内容摘要。改动画、灯光、画幅或采样后应换新目录。可以在目录参数后加 `--recipe "$P"`，也可设置 `LOTUS_RIG` 指向另存的工程。脚本默认使用本机 Blender 与 Homebrew FFmpeg，可通过 `BLENDER_BIN` 和 `FFMPEG_BIN` 覆盖。此片使用 Apple Silicon Metal 作为参考平台。其他设备未实测，自动选择可用 GPU，找不到时回退至 CPU。

使用上面生成的副本独立出两帧。

```bash
"$B" -b --factory-startup --disable-autoexec -noaudio "$LOTUS_RIG" \
  --python-exit-code 1 -P "$D/source/render.py" -- --exr --frames 51 128 \
  --width 1120 --spp 88 --output .work/raw
"$Y" "$D/source/viewer.py"
```

最后一行使用随项目提供的 `plates` 重建并替换调光台。新版 `--exr` 关闭渲染器预降噪，以 Combined 为原始参照。用 `relight.py 原文件 --pack 新文件` 可保留六组、已有参照和降噪辅助通道。旧版 plates 的 Combined 已经降噪，原始参照为 Noisy Image。两张分层画面来自独立高采样渲染，降噪、镜头光晕和分辨率与播放版有区别。

## 声音

[Lotus.wav](audio/Lotus.wav) 是 24 位参考混音。其余五个 32 位浮点 WAV 在同一时刻开始，都是 384,000 个立体声采样帧。将五轨按原增益相加即可重建参考混音，监听时另将参考混音静音。

- **Pond** 包含风、水泡与远处的细小虫声。
- **Drift** 用移动声像和高频金属分音跟随流萤。
- **Bell** 在 F088 落下，成对的近频模态形成慢拍频。
- **Air** 在铜音衰减时延续和声。
- **Space** 保留独立立体声返回。

[source/sound.py](source/sound.py) 使用 Python、NumPy 和 SoundFile 合成全部声音。可以运行 `python3 samples/lotus/source/sound.py .work/new-audio --bell-frame 89` 把铜音推迟一帧，同时重算空间返回。导出脚本的可选第三个参数为新混音路径。这里交付的是小样配套的源码和音轨，没有搭建独立音频工作站工程。

## 本次留下的取舍

一开始的面灯使水面出现大片白斑。减小岸灯强度、增加不规则的水面法线变化，并将灯面与实际照明分开后，前景才有亮度余量。原来的瓷罩过亮，轮廓内部接近纯白，后来增加罩面明暗梯度和螺旋状金线。铜音第一版盖过水声，最终减轻主敲击，让余音跟着水波退去。
