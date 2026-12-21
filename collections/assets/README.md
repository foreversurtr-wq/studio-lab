# R08 · 素材卡与公开包检查

在仓库根目录运行。完整检查使用 Python 3.10+、NumPy 和 Blender 5.2。Git 工作区按索引读取。无 Git 的公开包按目录清单读取。

```sh
python3 -B collections/assets/assets_bench.py --test
python3 -B tools/release_audit.py --strict
```

第一条运行授权与隐私回归测试，第二条要求所有纳入检查的文件均可公开。公开包中的原创资产见[登记表](cards/studio_lab_originals.json)。检查器用后台 Blender 只读复核场景资源。导出完整流程见[制作公开包](../../README.md#制作公开包)。

## 核许可和取得文件分开记录

以 `PYTHONPATH=collections` 导入。下面按 R08 §6 记录一条未取得的研究线索。权利审核、使用条件和取得渠道均需由制作方据实填写。

```python
from assets import AssetCard, DeliverableClearance, check_clearance

lead = AssetCard(
    asset_id="NPM-3-6MP", original_title="翠玉白菜",
    author="國立故宮博物院", institution="國立故宮博物院，臺北",
    source_url="https://digitalarchive.npm.gov.tw/Collection/Detail/3?dep=U",
    object_id="故玉002103N000000000", representation="6MP",
    acquired_via="单件页核查，未取得文件", verified_date="2026-12-18",
    license_id="CC BY 4.0", license_uri="https://creativecommons.org/licenses/by/4.0/",
    attribution_line="翠玉白菜，國立故宮博物院，臺北", changes_line="拟裁切、调色",
    source_bytes_acquired=False, sha256=None,
    clearance=DeliverableClearance(public_film="conditional", condition_ref="CC BY 4.0 §3(a)"),
)
decision = check_clearance(lead, "public_film")
assert not decision.allowed and "bytes-not-acquired" in decision.reasons
```

取得后用真实文件的 64 位十六进制 SHA-256 建卡。每种表示各用一个 `asset_id`，同一藏品的 1MP 原档应有自己的取得记录。用 `check_clearance(card, target, catalog=[...])` 与现有记录比对，拦截同 ID 多版本。程序不能从像素推断未申报的来源。

- 变换用 `source.derive("cut-01", "WAV clip", "trim[2400:12000]", clip_sha256)`。样本区间左闭右开。每一步保留输入卡、原许可和原摘要，另存本步产物的摘要，默认重新审核。可接着记录 EQ、stem 和镜头。
- 混合多项输入时，新卡的 `derivation` 填 `(DerivationStep(dry, "mix dry"), DerivationStep(wet, "mix return"))`。用 `card.lineage()` 从输出逐层查源。`dataclasses.asdict(card)` 可导出含完整出处的公共记录。私人凭证应单独保存。
- 五栏 `local_edit / archive / public_film / client_sources / public_repo` 独立审核。状态可为 `yes / conditional / no / unknown`。有条件时必须写 `condition_ref`，达成后再明确更新为 yes。实际使用需要本级与所有上游对应栏均为 yes，且已取得文件。对各种转换、署名、使用期限、人物及音乐分层授权仍需人工核实。

## 项目策略

| 记录 | R08 §1 在本工具中的处理 |
|---|---|
| CC0 | 不放宽身份、摘要和逐项审核要求。不能给上游受限的派生物换标 CC0。 |
| BY 系列 | 分享时需要署名、许可链接、变更行。未改动可写“未改动”。适用的 SA 条件需在审核时确认。 |
| BY-ND | 允许已获准的私下检查。成片按同步配画处理，阻断发布。派生源件也不准分享。 |
| BY-NC、BY-NC-SA | 默认按商业用途检查。明确非商业时传 `commercial=False`，公共仓库仍阻断。 |
| Pixabay Content License、stock | 经审核可用于合成片，客户工程和公开包按可独立提取处理，阻断分发。 |
| PDM、NoC-OKLR、In Copyright、未知标识 | 不自动授予使用权。保留原始记录，另核可适用的授权依据。 |

识别 CC0 1.0、CC BY 系列 4.0 和表内简写。仅执行本项目的保守检查，不替代权利人核实或合同审阅。素材许可也不自动授权 API、缓存、训练或云端处理。

## 实录拟音包 · `foley_pack.py`

每个项目用一份 JSON 数组。把下例换成已核实的本地录音和公开署名。相对路径从 JSON 所在目录算起。优先用 48 kHz 单声道或双声道 PCM16/24/32 WAV，系统 Python 可用 `wave` 解码。

```json
[{"wav_path":"takes/key.wav","asset_id":"key-01","event_name":"placement",
  "material":"brass","action":"place","author":"录音者","license_id":"CC-BY-4.0",
  "source_url":"https://example.org/key-01","license_uri":"https://creativecommons.org/licenses/by/4.0/",
  "provenance":"录音者、来源与录音编号"}]
```

```sh
python3 -B collections/assets/foley_pack.py takes.json .work/key-pack
python3 -B samples/key/source/sound.py .work/key-mix --recorded-dir .work/key-pack
python3 -B collections/assets/foley_pack_bench.py --test
```

- Key 可用 `placement / release / thread_cut / pickup / Room / Rain`。Konbini 另建目录，`chime / footsteps / door_slide` 自动映射为 `door_chime / footstep / glass_slide`，也接受原键、`can_clink / tag`。用 `samples/konbini/source/sound.py --recorded-dir DIR` 读取。
- 提交即声明制作方已批准 `public_film`、`public_repo`，其余栏默认待核。可传完整 `clearance`，两项均须通过 R08。两片共同支持 CC0-1.0 和 CC-BY-4.0。NC、ND、SA、单独的 MIT 或 ORIGINAL 均无法通过这组检查。工具不核实授权真伪。
- `ingest_recorded_take(wav_path, **metadata)` 测量峰值、RMS、时长和首个明显起音。缓起音、多次接触或连续底噪可手填零基 `contact_offset_samples`（底噪从头用填 0）。`build_recorded_pack(takes, output_dir)` 将原字节、按 WAV 文件名索引的 `cards.json` 和按事件索引的 `recorded_manifest.json` 写到新目录或空目录。回归测试用临时合成 WAV，需 FFmpeg。

## 候选包

```python
from assets import audit_public_package

report = audit_public_package("release", cards={"audio/cut.wav": cut_card})
for path, code in report.findings:
    print(path, code)
if not report.ok:
    raise SystemExit(1)
```

目录模式以包内相对路径查卡，单文件模式使用文件名，路径列表模式按传入路径查卡。检查实际文件的摘要与 `public_repo` 审核。阻断工作目录、私有研究目录、Git 内部文件、符号链接、未取回的 LFS 指针、未登记的媒体和未知二进制。检查 UTF-8 元数据与卡内的个人主目录及常见密钥模式，不输出命中的字段值。规则可能误报或漏报，压缩包、嵌入音轨与二进制内部的敏感元数据仍需另外拆包核对。

每个 `.blend` 除本身的卡，还需要 `packed_inventory(path)` 回调。回调应返回该文件的完整图片名到 SHA-256 映射，空字典表示已确认无打包图片。缺少回调、执行失败或返回格式错误都会阻断。可在已核对文件身份的 Blender 进程中将以下数据通过标准输出交给回调。审计程序本身不会启动 Blender 或执行候选包中的脚本。

```python
import bpy, json
from assets import packed_image_inventory
print(json.dumps(packed_image_inventory(bpy.data.images), ensure_ascii=False))
```

每个打包条目单独查卡，例如 `demo.blend::lamp[0]`。测试使用模拟的图片清单与真实字节摘要，未打开仓库中的 Blender 工程。清单提供者需确保输出对应受检版本，且未遗漏外链资源、其他类型的打包数据或客户材料。

## R08 §5 的可复算边界

| 函数 | 输入与结果 |
|---|---|
| `clap_repeatpad_equivalence()` | 12,000 样本的第 2,400 个零基下标置 16,384。与重复 40 次的信号分别做整数重复、尾部补零。脉冲数从 1 和 40 变成 40 和 40，差异 0/480,000，最大绝对差 0。 |
| `window_miss_probability()` | 20 s、48 kHz，第 936,000 个样本有事件。穷举全部 480,001 个 10 s 半开窗，命中 24,000 个，命中率 4.999989583%，漏掉 95.000010417%。 |
| `grayscale_phash_collision()` | 32×32 深灰底，圆心 (16,16)、半径 9。红色与灰度 76 的圆有 253/1024 个 RGB 像素不同，按 Pillow 的 Rec.601 L 取整后差异 0/1024。 |

这些控制只测预处理与裁窗覆盖。没有运行 CLAP 或 ImageHash，也不能据此判断真实素材的听感、语义召回率或分发权。
