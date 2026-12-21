# 声音与音乐模块（R01 / R02 / R10 / P04 / P09）

本目录与 `collections/music/` 构成 Studio Lab 的**实录素材对齐基线、多总线共享声场混音与可改写音乐动机**工具，完全基于 Python + NumPy + FFmpeg 9.1（`soundfile` 仅在导出 float32 WAV 时按需懒加载，纯内存测试可在系统 Python 3.9 / Blender Python 3.13 运行），保留原有 `duck.py` 与 `phrase.py` 全部接口兼容。

> **研究边界（R01 L7/L16、R09 L11、P04 L6/L24）**：默认主路径是按素材内部触点偏移（`contact_offset_samples`）摆放真实录制拟音素材（绝不把文件第 0 采样当作接触瞬间）。`foley.py` 中的程序生成器仅作无实录前的**离线临时占位草图（`temp_sketch`）**用于 A/B 验证与时序试演，不构成通用 DAW 或全套音效合成引擎；各样片特有占位音隔离在各自样片源码内，不混入通用库。

## 模块清单

| 文件 | 职责 | 核心能力 |
|---|---|---|
| [foley.py](foley.py) | 实录素材触点摆放基线 + 标注临时草图 | `load_take` / `place_take(contact_offset_samples=...)`（记录触点与摆放清单）、`event_sample`（直接复用 `collections/edit/cuts.boundary` 单一时钟）；另含标注为 `temp-sketch` 的 `wood_stress`、`bronze_latch`（单调衰减防“第二道机关”回弹）、`shutter_slide`（保留原始物理速度 m/s，不归一化抹平）、`room_tone` |
| [mixer.py](mixer.py) | 多总线分轨、共享声场返回与响度核验 | `room_ir` / `inspect_ir`（实检前 5 ms 直达窗能量比）、`biquad_coeffs` / `apply_biquad`（按最慢极点估算 RBJ 双二阶滤波器的冲激响应长度）、`convolve_stereo`、`mix_session`（共享 `Space`、立体声侧链、未压低中性床与 P09/R10 清单）、`true_peak_dbtp`（零填充多相 FIR 4× 真峰值）、`measure_loudness` / `measure_encoded_loudness`（PCM 与 AAC 解码双测 EBU R128） |
| [duck.py](duck.py) | 独立侧链压缩（原 T08） | 保持原有 CLI 与 `duck()` 接口不变 |
| [../music/motif.py](../music/motif.py) | 速度图、分声部同起点导出与可改句尾 | `TempoMap`、`Motif.replace_cadence`、`render_motif_stems`（输出同起点分声部 `voices`、无旋律版 `no_melody`、独立音乐返回 `music_return` 及锁定元数据）、`firstlight_motif`（96 BPM / 8 拍，因果锚定于 `lock_confirmed` 之后） |
| [audio_bench.py](audio_bench.py) | 回归验证 | 实测 30 ms 预留触点对齐、铜锁回弹 `< 0.5 dB`、孤立 `Space` 平移误差 `< 10⁻¹³`、50 Hz Q=10 滤波误差 `< 10⁻¹²`、50 Hz Q=0.1 低通直流增益误差 `< 10⁻⁴`、反向预响、采样间削顶和时间线联动。导出时另测磁盘回读分轨求和误差 |

## 时序与声场

- **锁止与侧链**　24 fps、48 kHz 下从 F46 移到 F53，锁扣瞬态峰精确移动 **14,000 采样**。受侧链起压、释放平滑及 RMS 测量窗影响，压低包络最低点实测移动 **13,800 ± 240 采样**（窗长 480，步长 120）。左右声道先按 `sqrt((L²+R²)/2)` 合并再检峰。反相键控信号 `[+0.5, -0.5]` 在阈值 0.125、压缩比 4∶1 时仍压低 9.03 dB。
- **直达声与反向预响**　若传入的 IR 前 5 ms 能量占比达到 `10⁻⁶`，`mix_session` 默认抛出 `ValueError`。有意保留直达声可传 `reject_direct_spike=False`，清单仍记录实测值。R10 反例 B 将正反向 IR 的直达峰对齐到同一锁止采样，再检查峰前能量。
- **音乐跟随**　`build_firstlight_audio(anchors=tl.audio_anchors(), music_lock="follow")` 兼容已保存的 `latch_hit` 与 `lock_confirmed`，并将 `strain` 映射到 `wood_load`。Chime 和 Drone 的起音分别跟随锁止后 ¼ 拍、½ 拍，句尾保留在原拍点。PCM 起音按采样定位，实测移动 +14,000、−15,000 和 +720（15 ms）采样。MIDI 导出量化到每拍 480 tick。默认 `absolute` 保持音乐锁定。

## 验证命令

```bash
# 内存回归（需要 FFmpeg，不依赖 soundfile）
python3 -B collections/audio/audio_bench.py --test

# 导出分轨 WAV + MIDI + 磁盘回读求和 + PCM/AAC 双测 EBU R128
python3 -B collections/audio/audio_bench.py --render .work/audio-bench
```
