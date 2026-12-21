#!/usr/bin/env python3
"""Build Studio Lab's offline screening room. Only the HTML is written.

The editorial plan is useful even on a checkout without renders. Local evidence
is a separate layer. Media stay in place and are opened by the browser.
"""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import re
import tempfile
import shlex
import sys
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]
FPS = 24
sys.path.insert(0, str(ROOT / "collections"))
from runtime import find_blender

BLENDER = shlex.quote(find_blender() or "blender")
BUILD = BLENDER + " -b --factory-startup --python-exit-code 1 -P "
TEAR = "python3 -B .work/tear/source/assemble.py"
FIRST = "python3 -B samples/firstlight/source/assemble.py --latch-frame 46"
REVEAL = "python3 -B samples/firstlight/source/cut_c.py"
KEY = "python3 -B samples/key/source/assemble.py"
KONBINI = "python3 -B samples/konbini/source/assemble.py --dry-run"
SCALE = "python3 -B samples/scale_reveal/source/assemble.py --dry-run"
PREPARE = {
    "konbini": [
        BUILD + "samples/konbini/source/scene.py",
        "python3 -B samples/konbini/source/render.py --smoke --resume",
        "python3 -B samples/konbini/source/sound.py",
    ],
    "scale_reveal": ["python3 -B samples/scale_reveal/source/render.py --smoke --resume"],
    "tear": [
        "python3 -B samples/tear/source/scene.py --pin .work/tear",
        "python3 -B tools/borrow.py verify --manifest .work/tear/vendor/studio_lab/BORROW_MANIFEST.json",
        "cp -R samples/tear/source samples/tear/sidecar.json samples/tear/README.md .work/tear/",
        "python3 -B tools/job_guard.py --work-dir .work/tear -- " + BUILD
        + ".work/tear/source/render.py -- --build-blend .work/tear/Tear.blend "
          "--samples 24 --frames 0 96",
        "python3 -B .work/tear/source/sound.py",
    ],
    "firstlight": [
        BUILD + "samples/firstlight/source/scene.py -- --build-blend .work/firstlight/FirstLight.blend "
        "--frames 0 120 --cameras Cam_Mech Cam_Dial --samples 24 --res 1280 720",
    ],
    "key": [
        BUILD + "samples/key/source/render.py -- --build-blend .work/key/Key.blend --order linger "
        "--render --samples 24 --res 1280 720",
    ],
}

# A track is a list of (first frame, view). Stops are exclusive throughout.
BOARD = [(0, "揭角"), (24, "盖上新海报"), (40, "鼓起"), (63, "压平")]
MORNING = [(0, "日轮"), (34, "机关"), (62, "日轮")]


def counter(reaction):
    return [(0, "全景"), (18, "手部"), (reaction, "听者"), (130, "手部"), (186, "全景")]


def cut(name, label, text, frames, track, command=None, latch=None):
    return dict(name=name, label=label, text=text, planned=frames, track=track,
                command=command, latch=latch)


FILMS = [
    dict(
        id="konbini", title="雨夜便利店", english="Last Warm Light", question="雨里，谁还为你亮着灯？",
        story="雨夜的暗巷里，镜头绕过湿漉漉的电线杆，只有「夜灯商店」还亮着暖光。隔着挂满雨珠的玻璃扫过货架，人还没进店，门铃先响了。焦点从冷蓝的冰柜移到一罐热咖啡（¥140）。一只手举起罐子，画面从罐身的圆标切到店窗上同样的圆标，缓缓退回雨夜。",
        meaning="v0.2 的第一支四镜头情绪短片。让声音先带你进门，让目光从冷处移向暖处。最后两个圆标接在一起，手里的那点暖意，成了雨夜里唯一一盏陪着你的灯。",
        compare="点下方四镜的关键瞬间。听 F252（10.50s）的门铃，比 F288 入室早 1.5 秒。再看 F431→F432（17.96s→18.00s），咖啡罐和店窗的圆标中心在构图上只差 0.0005 px。",
        window=[252, 288], focus="门铃先响，36 帧后才进店", pairs=[], folder=".work/konbini",
        preview="八张实渲静帧配完整声带。可听门铃和雨声，拉焦与圆标匹配要用全帧版复核。",
        cuts=[
            cut("Konbini", "四镜连映", "从街上走进店里，再带着咖啡的暖意回到街上。", 576,
                [(0, "暗巷"), (144, "雨窗"), (288, "热咖啡"), (432, "孤灯")], KONBINI),
        ],
        moments=[
            (24, "电线杆遮挡起幅"), (120, "夜灯商店全貌"), (168, "雨珠玻璃与货架"),
            (252, "门铃 J-cut 先入", "早 1.5 秒"), (288, "切入暖光室内"), (360, "焦点切向热咖啡"),
            (408, "举起热咖啡罐"), (432, "圆标构图匹配切出", "F431 → F432"), (552, "退回雨夜孤灯"),
        ],
        sheets=[(".work/konbini/smoke-contact.jpg", "四镜八帧 · 从雨巷到热咖啡，再回到店外")],
    ),
    dict(
        id="scale_reveal", title="巨构尺度揭示", english="Scale Reveal", question="何时才看出楼有多高？",
        story="湿石板广场上站着一名 1.75 米高的提灯人。镜头从他身边拉开，露出 64 米高的建筑立面。三次都从这里出发，一次低位后拉仰拍，一次擦过前景灯杆，一次沿着窗格竖直升起。",
        meaning="怎样让观众逐渐意识到建筑的巨大？同一座楼，同一个提灯人。抬头看楼顶、看灯杆飞快掠过、顺着窗格一层层往上数，感到的压迫感和空间层次各不相同。",
        compare="点「并排对比」任选两种运镜同步看。F33 主立面刚入画（窗格版早一帧）。看 F48→F71，立面在眼前张开的垂直视角逐渐增大，最后达到 44°–52°。",
        window=[48, 72], focus="最后一秒 · 留意楼顶与提灯人的距离", silent=True,
        pairs=[[0, 1, "低位后拉与灯杆擦过"], [1, 2, "灯杆擦过与窗格升降"]],
        folder=".work/scale_reveal",
        preview="每路只展示 F0、F24、F48、F71，各停 18 帧。跳转按剪辑时间定位，F33 入画和连续运镜需看全帧版。",
        cuts=[
            cut("ScaleReveal_LowPullback", "A · 低位后拉仰拍", "人越来越小，抬头才看见楼顶。", 72,
                [(0, "低位后拉仰拍")], SCALE),
            cut("ScaleReveal_PolePass", "B · 前景灯杆擦过", "灯杆掠过，远处的楼几乎没动。", 72,
                [(0, "前景灯杆擦过")], SCALE),
            cut("ScaleReveal_BayAscend", "C · 窗格竖直升降", "沿窗格向上数，四米一层，共十六层。", 72,
                [(0, "窗格竖直升降")], SCALE),
            cut("ScaleReveal_3Way", "三路同屏", "同时看三种运镜，下方曲线表示立面占画面高度的比例。", 72,
                [(0, "三路同屏")], SCALE),
        ],
        moments=[
            (0, "1.75m 提灯人锚定尺度"), (24, "拉离广场 / 过前景"), (33, "64m 主立面初现"),
            (48, "视角张开过 42°"), (71, "巨构顶天立幅", "覆盖画高 88.5%"),
        ],
        sheets=[(".work/scale_reveal/comparison_3variants.jpg", "三种运镜 · 每行依次为 F0、F24、F48、F71")],
    ),
    dict(
        id="tear", title="撕不干净", english="Clean Tear", question="旧痕真的压平了吗？",
        story="校园公告板上，那张看着像旧课表的纸没撕干净，留下一撮白纸和残胶。新贴的「06.18 校园音乐会」海报正好盖住它，很快就顶出一个气泡。一根木棒伸进来，用力压平，又撤走了。",
        meaning="以为贴上新海报就能翻篇，可没清理干净的旧痕迹，手一松还是会悄悄鼓回来。",
        compare="前 3 秒的 72 帧画面和声音完全相同。只差最后 1 秒，留不留？",
        window=[72, 96], focus="最后 1 秒，只有 A 还在继续",
        pairs=[[0, 1, "看两种结局"]], folder=".work/tear/edits",
        cuts=[
            cut("CutA_LingerBubble", "A · 多留一秒", "气泡又鼓起来了，原来根本没过去。", 96,
                BOARD + [(72, "回弹")], TEAR),
            cut("CutB_CutFlat", "B · 压平就停", "在纸面平整时结束，仿佛已经翻篇了。", 72, BOARD, TEAR),
        ],
        moments=[
            (12, "揭角露出残胶"), (36, "新海报盖上"), (58, "气泡鼓到最高", "5.6 毫米"),
            (66, "木棒压平"), (71, "撤棒，纸面平整", "B 版到这里结束"),
            (90, "气泡悄悄回弹", "A 版 · 4.45 毫米"),
        ],
        sheets=[(".work/tear/smoke-contact.jpg", "试拍 · 揭角、起泡、压平与回弹")],
    ),
    dict(
        id="firstlight", title="启明", english="First Light", question="光和锁响，谁先到？",
        story="暗室里，一架木头和青铜做的机关在第 2 秒「咔哒」一响。锁开了，八瓣快门向外张开，第一束晨光照亮对面刻着太阳纹的青铜日轮。",
        meaning="先看到机关，你会明白光从哪来。只看日轮，听见锁响，你会等着谜底揭开。把声音放晚一点，机关还像真的咬合了吗？",
        compare="同样的 5 秒，先并排看 A 和 C，留意什么时候才看到机关。再听 B 和晚锁版，画面完全相同，锁声只晚了约 0.3 秒。",
        window=[46, 53], focus="两声「咔哒」相隔 7 帧 · 0.29 秒",
        pairs=[[0, 2, "看 A 与 C"], [1, 3, "听 B 与晚锁"]], folder=".work/firstlight/edits",
        cuts=[
            cut("CutA_Mechanism", "A · 机关先行", "先交代机关怎样解锁，再看日轮亮起，因果一目了然。",
                120, [(0, "机关"), (54, "日轮")], FIRST, 46),
            cut("CutB_MorningLight", "B · 晨光先行", "从暗日轮开始，F34 转向机关，F62 回到日轮，等光出现。",
                120, MORNING, FIRST, 46),
            cut("CutC_WithheldCause", "C · 藏因", "前 3 秒只看日轮。锁响，金光爬上铜盘，到 F76 才看见快门。",
                120, [(0, "日轮"), (76, "机关")], REVEAL, 46),
            cut("CutB_LateLock7f", "晚锁版", "和 B 用同一段画面，锁声晚 7 帧。听听机关有没有松垮的感觉。",
                120, MORNING, FIRST, 53),
        ],
        moments=[
            (20, "开场先看哪里"), (34, "B 转向机关"), (46, "咔哒，锁开了", "A、B、C"),
            (53, "晚锁版才响"), (54, "A 转向日轮"), (76, "C 揭开谜底"),
            (92, "晨光掠过日心", "A、B、晚锁版"),
        ],
        sheets=[(".work/firstlight/edits/cut_c/comparison_ABC.jpg", "三种顺序 · A、B、C"),
                (".work/firstlight/edits/comparison.jpg", "两种开场和锁声的早晚")],
    ),
    dict(
        id="key", title="钥匙", english="Key", question="这是交接，还是告别？",
        story="雨夜，修伞铺的访客放下钥匙，犹豫了好一会儿才松手。师傅没急着收，先递出一段绷紧的红伞线。访客俯身，一口咬断红线，退开。直到第 7 秒，师傅才默默收走钥匙。",
        note="为了看清动作和停顿，人物用没有表情的极简模型扮演，全片无对白。",
        meaning="同一场表演，同样的声音。多看一眼师傅的反应，像一场舍不得的告别。只看手上的动作，就成了冷淡的生意交接。",
        compare="盯紧 4.0–5.5 秒（F96–F132）。只有从 F100 到 F124 之前的 1 秒换了画面，其余 8 秒用的都是相同镜头。",
        window=[100, 124], focus="只有这 1 秒换了画面 · [100, 124)",
        pairs=[[0, 1, "看师傅的反应"]], folder=".work/key/final",
        cuts=[
            cut("CutA_Linger", "A · 迟疑挽留", "看着师傅 1.25 秒（30 帧），先听见断线声，才回到手上。", 216,
                counter(100), KEY),
            cut("CutB_Business", "B · 公事公办", "只看师傅 0.25 秒（6 帧），其余时间紧跟手的动作。", 216,
                counter(124), KEY),
        ],
        moments=[
            (28, "放下钥匙"), (96, "访客松手"), (100, "两版从这里分开", "A 看师傅，B 看手"),
            (124, "B 才看师傅", "只停 6 帧"), (128, "一口咬断红线", "声音比手部画面早 2 帧"),
            (166, "师傅收走钥匙"),
        ],
        sheets=[(".work/key/final/comparison.jpg", "上排 A，下排 B · 留意中间一列")],
    ),
    dict(
        id="lotus", title="荷灯", english="Lotus", question="一盏灯怎样点亮池水？",
        story="夜水上浮着一盏青铜莲花灯。一点游光落下，点亮灯芯。光先透过薄瓷罩，再染暖内瓣，最后在一圈圈水波上散开。",
        meaning="一盏灯的亮，有六组光在配合。沿着光走一遍，就能看出瓷的薄、铜的厚和水的流动。",
        compare="这是工作室最初的调光样片。打开离线调光台，试试「水暗灯明」，只压暗水面，看看瓷罩能不能一直亮着。",
        window=None, focus="一个连续镜头 · 跟着光走", pairs=[], folder="samples/lotus/preview",
        cuts=[cut("荷灯", "原版", "留意光从哪里来，又落到哪里去。", 192, [(0, "游光"), (88, "灯明")])],
        moments=[(51, "游光掠过铜面"), (88, "落灯，铜音响起"), (128, "灯明，水纹散开")],
        sheets=[("samples/lotus/preview/游光.jpg", "游光 · F51"), ("samples/lotus/preview/灯明.jpg", "灯明 · F128")],
    ),
]


def mapping(obj):
    return obj if isinstance(obj, dict) else {}


def record(path):
    """Return both the parsed object and the digest of exactly the bytes read."""
    try:
        raw = path.read_bytes()
    except OSError:
        return {}, None
    try:
        data = mapping(json.loads(raw))
    except (ValueError, UnicodeError):
        data = {}
    return data, hashlib.sha256(raw).hexdigest()


def local_url(path, parent):
    if path.is_file():
        return quote(Path(os.path.relpath(path, parent)).as_posix(), safe="/")
    return None


def format_spec(sidecar):
    target = mapping(sidecar.get("viewing_target"))
    profile = target.get("profile", "")
    level = target.get("level")
    if isinstance(level, int):
        profile = f"{profile} {level // 10}.{level % 10}"
    display = sidecar.get("display", "")
    if (target.get("color_primaries"), target.get("color_transfer"), target.get("color_space")) == (
            "bt709", "iec61966-2-1", "bt709"):
        display = f"{display} 1-13-1"
    return " · ".join(str(x) for x in (profile, target.get("pix_fmt"), display) if x)


def metric(value):
    return value if type(value) in (int, float) and math.isfinite(value) else None


def nonempty(path):
    try:
        return path.is_file() and path.stat().st_size > 0
    except OSError:
        return False


def edition(root, film):
    """Keep all angles on one timeline, even during a multi-file export."""
    folder = Path(film["folder"])
    def coverage(stage):
        base = root / folder / stage
        count = sum(nonempty(base / (c["name"] + ".mp4")) for c in film["cuts"])
        # The last MP4 appears before encoding, QC and publication finish.
        report, _ = record(base / "verification.json")
        return count, type(report.get("placeholder")) is bool

    # Both assemblers publish to final/ by default. Prefer staged edits/ on ties.
    stage = max(("edits", "final", "dry-run"), key=coverage)
    return dict(film, folder=(folder / stage).as_posix())


def clip_data(root, parent, film, plan, sidecar):
    name = plan["name"]
    folder = root / film["folder"]
    base = folder / "cut_c" if plan["command"] == REVEAL else folder
    movie = base / (name + ".mp4")
    url = local_url(movie, parent) if "preview" not in film or nonempty(movie) else None
    receipt, digest = record(movie.with_suffix(".receipt.json"))
    qc, qc_hash = record(movie.with_suffix(".qc.json"))
    meta = mapping(receipt.get("metadata"))
    files = receipt.get("files")
    if film["id"] == "key":
        report, _ = record(base / "report.json")
        result = mapping(mapping(report.get("cuts")).get(name))
        audio = result or mapping(mapping(meta.get("cuts")).get(name))
    else:
        report, _ = record(base / "verification.json")
        result = mapping(mapping(report.get("results")).get(name))
        audio = mapping(qc.get("av")) or result

    scan = mapping(qc.get("decoded") or qc.get("scan") or qc)
    counts = [scan.get("frames"), result.get("frames")]
    # Lotus has a reference plate as well as a separate master. The sidecar's
    # "frame" and "resolution" describe the plate, not the film.
    if film["id"] == "lotus" and url:
        span = re.search(r"荷灯\.mp4 covers F(\d+)[–-](\d+)", str(sidecar.get("verification_state")))
        if span:
            counts.append(int(span[2]) - int(span[1]) + 1)
    bounds = meta.get("frames")
    if isinstance(bounds, list) and len(bounds) == 2 and all(type(i) is int for i in bounds):
        counts.append(bounds[1] - bounds[0])
    counts = [x for x in counts if type(x) is int and x > 0]
    frames = counts[0] if counts else plan["planned"]
    latch = qc.get("latch_frame", meta.get("latch", plan["latch"]))
    if type(latch) is not int or not 0 <= latch < frames:
        latch = plan["latch"]

    # Chrome may ignore ALAC in MP4. These are the PCM masters used at conform,
    # not new encodes. Tear B stops at its own video out, before the WAV ends.
    master = {
        "konbini": "sound/master.wav",
        "tear": "sound/Master.wav", "key": "audio/Key_linger.wav",
        "firstlight": f"edits/sound/F{latch}/FirstLight.wav",
    }.get(film["id"])
    wav = local_url(folder.parent / master, parent) if master and (url or film["id"] == "konbini") else None
    warnings = []
    if digest and not receipt:
        warnings.append("收据无法读取")
    if result.get("receipt_sha256") and result["receipt_sha256"] != digest:
        warnings.append("收据与验收记录不符")
    if qc_hash and mapping(files).get(name + ".qc.json", qc_hash) != qc_hash:
        warnings.append("质检文件与收据不符")
    if any(x != plan["planned"] for x in counts):
        warnings.append("实测帧数与剪辑计划不符")
    badge, placeholder = None, None
    if "preview" in film and url:
        # A directory name or a full frame count alone cannot certify motion.
        flags = {doc["placeholder"] for doc in (report, meta, qc)
                 if type(doc.get("placeholder")) is bool}
        if len(flags) > 1:
            warnings.append("定帧标记不一致")
        placeholder = any(flags) if flags else None
        try:
            movie_hash = hashlib.sha256(movie.read_bytes()).hexdigest() if movie.is_file() else None
        except OSError:
            movie_hash = None
        receipt_verified = (
            bool(receipt) and bool(digest)
            and receipt.get("result") == "pass"
            and bool(result.get("receipt_sha256"))
            and result.get("receipt_sha256") == digest
            and bool(receipt.get("candidate_sha256"))
            and receipt.get("candidate_sha256") == movie_hash
        )
        if placeholder:
            badge = "冒烟定帧试剪"
        elif placeholder is False and not warnings and receipt_verified:
            badge = "高清全帧正片"
        else:
            badge = "版本待核实"
    elif any(doc.get("placeholder") for doc in (qc, meta, report)):
        warnings.append("试拍代理")
    flow = result.get("flow") or report.get("flow")
    if not url:
        flow = "unbuilt"
    elif warnings or not flow:
        flow = None
    return dict(plan, available=bool(url), src=url, audio=wav, frames=frames,
                placeholder=placeholder, badge=badge,
                measured=bool(counts), latch=latch, flow=flow, warnings=warnings,
                lufs=metric(audio.get("integrated_lufs")), true_peak=metric(audio.get("true_peak_dbfs")),
                receipt_sha256=digest, candidate_sha256=receipt.get("candidate_sha256"),
                dependencies=len(files) if isinstance(files, dict) else None,
                result=receipt.get("result") if not warnings and url else None)


def build_data(root, parent):
    films = []
    for film in FILMS:
        key = film["id"]
        if "preview" in film:
            film = edition(root, film)
        sidecar, _ = record(root / "samples" / key / "sidecar.json")
        cuts = [clip_data(root, parent, film, c, sidecar) for c in film["cuts"]]
        sheets = [dict(src=local_url(root / path, parent), caption=label) for path, label in film["sheets"]]
        console = local_url(root / "samples/lotus/荷灯调光台.html", parent) if key == "lotus" else None
        fps = metric(sidecar.get("fps"))
        films.append(dict(film, cuts=cuts, sheets=sheets, console=console, prepare=PREPARE.get(key, []),
                          spec=format_spec(sidecar), fps=fps if fps and fps > 0 else FPS,
                          frames=max(c["frames"] for c in cuts)))
    return dict(version="0.2.0", films=films)


def script_json(data):
    # Even HTML comment openers and mixed-case closing tags stay inert.
    return (json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
            .replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
            .replace("\u2028", "\\u2028").replace("\u2029", "\\u2029"))


PAGE = r"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light">
<title>审片台 · Studio Lab</title>
<style>
:root {
  --paper:#FAF9F5; --card:#FFFFFF; --warm:#F3EFE6; --line:#E5DEC9;
  --ink:#1F1E1C; --muted:#6B655D; --rust:#D97757; --red:#A74729; --sage:#3E6B5C;
  --book:"New York","Iowan Old Style","Songti SC","PingFang SC",Georgia,serif;
  --ui:-apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei",sans-serif;
  --mono:ui-monospace,"SF Mono",Menlo,monospace;
}
*{box-sizing:border-box}
[hidden]{display:none!important}
body{margin:0;background:var(--paper);color:var(--ink);font:15px/1.65 var(--ui)}
main,header,footer{width:min(1220px,92%);margin:auto}
button,select,input,summary,a{font:inherit;color:inherit;cursor:pointer;touch-action:manipulation}
button,select{border:0;background:none;padding:0}
button:disabled,input:disabled{cursor:default;opacity:.46}
button:not(:disabled):hover,summary:hover,a:hover{color:var(--red)}
:focus-visible{outline:3px solid var(--rust);outline-offset:3px}
h1,h2,h3,p,figure{margin:0}
h1,h2,h3{font-family:var(--book);line-height:1.2}
small,.sub{font-size:13px;color:var(--muted)}
code,kbd,time,.num{font:12px/1.5 var(--mono);font-variant-numeric:tabular-nums}
svg{display:block;flex:none}
.ico{width:18px;height:18px;stroke:currentColor;stroke-width:1.65;stroke-linecap:round;stroke-linejoin:round;fill:none}
.inline,header,.brand,.tools,.pill,.segment,.playbar,.picker,.navtitle,summary,.row,.action,.sectionTitle,footer{
  display:flex;align-items:center;gap:8px
}
header,footer,.sectionTitle,.tools{justify-content:space-between}
header{height:78px}
.brand{font:bold 25px/1 var(--book);letter-spacing:-.6px;gap:11px}
.brand svg{color:var(--rust);width:33px}
.brand span{font:600 17px/1.2 var(--ui);letter-spacing:2px;border-left:1px solid #CEC7B6;padding-left:17px;margin-left:5px}
#keys{position:relative;font-size:13px}
summary{list-style:none;user-select:none}
summary::-webkit-details-marker{display:none}
#keys summary{padding:6px 10px;color:var(--muted)}
#keyList{position:absolute;right:0;top:42px;z-index:10;background:white;border:1px solid var(--line);
  padding:16px 20px;width:246px;border-radius:12px;box-shadow:0 10px 34px #3C2D1917}
#keyList p{display:flex;justify-content:space-between;margin:6px 0}
kbd{border:1px solid var(--line);border-radius:5px;padding:2px 7px;background:var(--paper)}
nav{display:grid;grid-template-columns:repeat(6,minmax(0,1fr));border-block:1px solid var(--line);margin-bottom:24px}
nav button{position:relative;display:flex;align-items:center;text-align:left;gap:7px;padding:16px 4%;min-width:0}
nav button+button:before{content:"";position:absolute;left:0;height:54%;border-left:1px solid var(--line)}
nav button[aria-pressed=true]{background:linear-gradient(0deg,#D9775712,transparent);color:var(--red)}
nav button[aria-pressed=true]:after{content:"";position:absolute;bottom:-1px;left:0;right:0;height:3px;background:var(--rust)}
nav button:hover{background:#F6F2EA}
nav .art{width:clamp(38px,3.2vw,48px);height:auto;stroke-width:1.6;stroke-linejoin:round;stroke-linecap:round;fill:none}
.navtitle{font:bold 17px/1.3 var(--book);gap:6px}
.navtitle .num{font-size:11px;color:var(--muted);letter-spacing:.5px}
.question{font:12px/1.4 var(--book);color:var(--muted);margin-top:5px;display:block;text-wrap:balance}
#room{display:grid;grid-template-columns:minmax(0,1.95fr) minmax(325px,1fr);gap:clamp(24px,3.4vw,52px);align-items:start}
.screening,article{min-width:0}
.tools{margin-bottom:13px;flex-wrap:wrap;min-height:38px;font-size:14px}
.segment{gap:5px;flex-wrap:wrap}
.pill,.action,.picker select{padding:6px 13px;border-radius:30px;font-size:14px;font-weight:500}
.pill{background:var(--warm);color:#544F48;gap:7px}
.pill[aria-pressed=true],.pill[aria-pressed=true]:hover{background:var(--ink);color:white}
.pill:hover,.action:hover{background:#EDE5D5}
.action,.picker select{border:1px solid #DCD5C5;background:var(--card);text-decoration:none}
.action[aria-pressed=true]{color:var(--red);background:#FFF5ED;border-color:var(--rust)}
.action{width:max-content;max-width:100%}
#screens{display:grid;gap:14px}
.pane{min-width:0}
.frame{position:relative;border-radius:13px;overflow:hidden;background:#201E1B;aspect-ratio:16/9}
.lotus .frame{aspect-ratio:2/1}
video{display:block;width:100%;height:100%;object-fit:contain}
.cover,.out{position:absolute;inset:0;display:grid;place-items:center;width:100%}
.cover span{display:grid;place-items:center;width:58px;height:58px;background:#201B16AD;color:#fff;
  border:1px solid #FFFFFF90;border-radius:100%;box-shadow:0 2px 20px #201B1620}
.cover:hover span{background:var(--rust)}
.cover .ico{width:26px;height:26px;fill:currentColor;stroke:none}
.out{background:#141311;color:#DED9CA;font:18px var(--book);pointer-events:none}
.playbar{padding:15px 0 12px;gap:12px}
.playbar button{display:grid;place-items:center;flex:none;width:28px;height:32px}
#play{width:39px;height:39px;border-radius:100%;background:var(--rust);color:white}
#play:hover{background:#BE5F42;color:white}
#play svg{stroke:none;fill:currentColor;width:20px;height:20px}
.playbar time{white-space:nowrap;font-size:13px}
input[type=range]{flex:1;width:100%;min-width:42px;margin:0 4px;appearance:none;-webkit-appearance:none;background:transparent;height:28px;--pos:0%}
input[type=range]::-webkit-slider-runnable-track{background:linear-gradient(to right,var(--rust) var(--pos),#E4DDCF var(--pos));height:4px;border-radius:4px}
input[type=range]::-webkit-slider-thumb{appearance:none;-webkit-appearance:none;background:var(--rust);height:13px;width:13px;border-radius:50%;margin-top:-4.5px}
input[type=range]::-moz-range-track{background:#E4DDCF;height:4px}
input[type=range]::-moz-range-progress{background:var(--rust);height:4px}
#loop[aria-pressed=true]{color:var(--red);background:#F6E4D7;border-radius:6px}
#readout{color:var(--muted);min-width:36px}
#summary{color:var(--muted);font:16px/1.65 var(--book);min-height:1.65em}
#summary strong{color:var(--ink);margin-right:10px}
#summary .badge,.tools .badge{display:inline-block;margin-right:8px;font:600 13px/1.8 var(--ui);vertical-align:1px}
.badge.preview{background:#FAE9D9;color:#8B4128}
#preview{margin-top:6px;font-size:13px;color:var(--muted)}
article{padding-top:4px}
h1{font-size:clamp(34px,3.2vw,49px);letter-spacing:1px}
.english{font:italic 20px/1.3 var(--book);color:var(--muted)}
.filmTitle{display:flex;flex-wrap:wrap;align-items:baseline;gap:6px 15px;padding-bottom:16px;border-bottom:1px solid var(--line)}
.filmTitle small{margin-left:auto}
.feature .english{order:1;flex-basis:100%}
.kicker{font:600 13px/1.4 var(--ui);color:var(--muted);letter-spacing:1.4px;margin:21px 0 7px}
article p{font:17px/1.8 var(--book);text-wrap:pretty}
#meaning{font-size:clamp(18px,1.55vw,23px);line-height:1.65;color:#953F26;font-weight:600}
#note{font:13px/1.6 var(--ui);color:var(--muted);margin-top:6px}
#suggest{display:flex;flex-wrap:wrap;gap:8px;margin-top:13px}
#suggest .action{color:var(--sage);font-size:13px;border-color:#CBD8CD;background:transparent}
#suggest .action:hover{background:#E7EEE8}
.dual #room{display:flex;flex-direction:column;gap:12px}
.dual .screening,.dual article{width:100%}
.dual #screens,.dual #summary{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px}
.dual article{display:grid;grid-template-columns:1.15fr 1fr 1fr;gap:0 34px}
.dual .filmTitle{grid-column:1/-1;padding:14px 0}
.dual h1{font-size:30px}
.dual #meaning{font-size:18px}
#pickers{display:grid;grid-template-columns:1fr 1fr;gap:16px;margin-bottom:10px}
.picker{font-size:14px}
.picker select{max-width:85%;padding:5px 10px}
#mix .pill{font-size:13px;padding:5px 10px}
#mix .pill[aria-pressed=true]{background:var(--sage)}
#missing{padding:20px;background:var(--warm);border-radius:12px;overflow-wrap:anywhere}
#missing h3{margin-bottom:8px}
#missing details{margin-top:14px}
#missing summary{color:var(--red)}
pre{white-space:pre-wrap;overflow-wrap:anywhere;user-select:all;font:12px/1.6 var(--mono)}
#timeline{margin:32px 0 22px;border:1px solid var(--line);background:var(--card);border-radius:16px;padding:21px 24px 24px}
h2{font-size:22px}
.sectionTitle{flex-wrap:wrap;gap:7px;margin-bottom:18px}
.sectionTitle .inline{gap:14px;flex-wrap:wrap}
#focus{font-size:13px;color:var(--red);display:flex;align-items:center;gap:7px}
#focus:before{content:"";height:8px;width:8px;border-radius:2px;background:var(--rust)}
#moments{display:grid;grid-template-columns:repeat(var(--count),minmax(0,1fr));margin:4px -11px 22px}
#moments button{display:flex;flex-direction:column;align-items:flex-start;gap:2px;text-align:left;padding:2px 11px;position:relative;line-height:1.5}
#moments button+button{border-left:1px solid #ECE6D9}
#moments button:hover,#moments button.active{color:var(--red);background:#FFF8F2}
#moments time{color:var(--red);font-size:12px;margin-bottom:3px}
#moments small{font-size:12px}
#moments .key span{font-weight:600;color:var(--red)}
.row{gap:0;position:relative;min-height:34px}
.row>strong{width:66px;flex:none;font-size:13px;font-weight:500}
.track{position:relative;flex:1;height:28px;background:repeating-linear-gradient(-45deg,#FCFAF5,#FCFAF5 5px,#F1ECE2 5px,#F1ECE2 6px);border-radius:5px}
.block,.region,.mark,.needle,.pin{position:absolute;top:0;bottom:0}
.block{background:var(--tint);color:var(--tone);font-size:12px;line-height:28px;text-align:center;
  white-space:nowrap;overflow:hidden;box-shadow:inset -1px 0 #FFFFFF90}
.block:first-child{border-radius:5px 0 0 5px}
.region{border:1px solid var(--rust);background:#D977571C;pointer-events:none}
.needle{background:var(--ink);width:1px;pointer-events:none;top:-2px;bottom:-2px}
.mark{width:9px;transform:translateX(-50%);color:#43392666}
.mark:after{content:"";display:block;width:1px;height:100%;border-left:1px dotted currentColor;margin:auto}
.mark:hover:after{border:0;background:var(--red);width:3px}
.latch{margin-top:23px}
.pin{color:#fff;background:#A74729;border-radius:4px;font:11px var(--mono);top:-21px;bottom:30px;transform:translateX(-50%);padding:1px 5px}
.pin:after{content:"";position:absolute;left:50%;top:100%;height:30px;width:1px;background:var(--red);pointer-events:none}
.pin:hover:not(:disabled){color:#fff;background:#80311E}
#tech{border-block:1px solid var(--line);padding:0 4px}
#tech summary{padding:17px 0;font-size:14px;color:var(--muted)}
#tech summary:after,#missing summary:after{content:"＋";margin-left:auto}
#tech[open] summary:after,#missing details[open] summary:after{content:"−"}
.proof{padding:13px 0;display:flex;align-items:center;gap:8px 16px;flex-wrap:wrap;border-top:1px solid var(--line);font-size:13px;overflow-wrap:anywhere}
.proof code:first-child{flex:1;min-width:175px}
.badge{background:#E5F0EA;color:var(--sage);font:12px/1.7 var(--mono);border-radius:5px;padding:1px 6px}
.warn{color:var(--red)}
.hash{font:12px var(--mono);text-decoration:underline;text-underline-offset:3px}
#sheets{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(410px,100%),1fr));gap:18px;margin:18px 0}
#sheets img{width:100%;border-radius:6px;display:block}
figcaption{font-size:13px;margin-top:6px}
footer{padding:19px 0 42px;color:var(--muted);font:14px var(--book)}
#next{font:14px var(--ui)}
#notice{position:fixed;bottom:25px;left:50%;transform:translateX(-50%);color:white;background:#25221FEF;
  border-radius:12px;padding:10px 20px;max-width:94%;width:max-content;font-size:14px;z-index:12}
#notice:empty{display:none}
@media(max-width:1240px){
  nav{grid-template-columns:repeat(3,minmax(0,1fr))}
  nav button{gap:12px;padding:10px 6%}
  nav button:nth-child(4):before{display:none}
  nav .art{width:48px}
  .navtitle{font-size:19px}
  #moments.long{grid-template-columns:repeat(3,1fr);row-gap:12px}
}
@media(max-width:1100px){
  #room{gap:24px}
  article p{font-size:16px;line-height:1.65}
  .kicker{margin-top:15px}
  .pill,.action{font-size:13px;padding:6px 10px}
  #moments{grid-template-columns:repeat(4,1fr);row-gap:14px}
  #moments button:nth-child(4n+1){border:0}
}
@media(max-width:890px){
  main,header,footer{width:94%}
  nav{grid-template-columns:1fr 1fr;margin-bottom:20px}
  nav button{padding:9px 5%}
  nav button:nth-child(4):before{display:block}
  nav button:nth-child(odd):before{display:none}
  nav .art{width:42px}
  .navtitle{font-size:18px}
  .question{margin-top:2px}
  #room,.dual article{display:block}
  article{margin-top:24px}
  .playbar{gap:7px}
  #timeline{padding:18px}
}
@media(max-width:620px){
  header{height:62px}
  .brand{font-size:21px;gap:7px}
  .brand span{font-size:15px;margin-left:3px;padding-left:9px}
  .brand svg{width:26px}
  nav .art{width:33px}
  .navtitle{gap:6px;font-size:16px}
  .question{font-size:11px}
  nav button{padding:10px 2%;gap:5px}
  .tools{gap:9px;margin-bottom:10px}
  .playbar time{font-size:11px}
  #readout{display:none}
  #play{width:33px;height:33px}
  .playbar button{width:22px}
  .playbar{gap:5px}
  #moments,#moments.long{grid-template-columns:1fr 1fr;gap:12px 0;font-size:14px}
  #moments button:nth-child(odd){border:0}
  .row>strong{width:44px;font-size:12px}
  .block{font-size:10px}
  .short{font-size:0}
  .dual #screens,.dual #summary,#pickers{gap:6px}
  .dual .frame{border-radius:7px}
  .dual #summary,.picker,.picker select{font-size:12px}
  .picker{gap:4px}
  .picker select{padding:5px;min-width:0}
  .cover span{width:42px;height:42px}
  #summary strong{display:block}
  .action,.pill{font-size:12px;padding:6px 9px}
  .sectionTitle .inline{gap:6px}
  footer{font-size:12px}
}
@media(max-width:390px){
  .navtitle{font-size:14px;flex-wrap:wrap;gap:3px}
  nav .art{width:25px}
  .playbar{gap:4px}
}
</style>
</head>
<body>
<header>
  <div class="brand">
    <svg viewBox="0 0 36 36" fill="currentColor" aria-hidden="true">
      <path id="blade" d="M19 1a17 17 0 0 1 13.2 7.6H14Z"/>
      <use href="#blade" transform="rotate(60 18 18)"/><use href="#blade" transform="rotate(120 18 18)"/>
      <use href="#blade" transform="rotate(180 18 18)"/><use href="#blade" transform="rotate(240 18 18)"/>
      <use href="#blade" transform="rotate(300 18 18)"/>
    </svg>
    Studio Lab<span>审片台</span>
  </div>
  <details id="keys">
    <summary><svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><rect x="1" y="5" width="22" height="14" rx="3"/>
      <path d="M5 9h.3m4 0h.3m4 0h.3m4 0h.3M5 12h.3m4 0h.3m4 0h.3m4 0h.3M8 15h8"/></svg>快捷键</summary>
    <div id="keyList">
      <p>播放 / 暂停<kbd>Space</kbd></p><p>前后逐帧<kbd>←　→</kbd></p>
      <p>切换版本<kbd>1 – 4</kbd></p><p>并排 / 单片<kbd>C</kbd></p><p>循环播放<kbd>L</kbd></p>
    </div>
  </details>
</header>
<main>
  <nav aria-label="选片">
    <button><svg class="art" viewBox="0 0 72 64" aria-hidden="true" stroke="#805134">
      <path stroke="#698692" d="M10 5l-3 7M29 3l-2 6M50 5l-2 5M65 9l-2 6M6 36l-2 6M69 31l-2 6"/>
      <path fill="#F9DC97" d="M12 25h48v26H12z"/><path fill="#B1C9C6" d="M17 51V31h12v20"/>
      <path fill="#E49B72" d="M13 15h46l6 12H7z"/><path d="M24 15l-3 12m15-12v12m12-12 3 12M7 51h58"/>
      <circle cx="44" cy="38" r="7" fill="#FFF5D8"/><path d="M41 38h6q-1 6-6 0m2-2v-2m3 2v-2"/>
      <path stroke="#698692" d="M12 56h22m5 0h21M26 60h20"/></svg></button>
    <button><svg class="art" viewBox="0 0 72 64" aria-hidden="true" stroke="#4D645F">
      <path fill="#CEDFD8" d="M18 50V13L42 3l14 10v37z"/><path fill="#F8E9CB" d="M42 3v47h14V13z"/>
      <path d="M24 16v30m6-32v32m6-35v35m12-30v28m-30-9 24-4 14 4M18 24l24-7 14 7M13 50h48M8 55h57M22 60h28"/>
      <path d="M12 42v10m-3-6 3-3 4 3" stroke="#8D5138"/><circle cx="12" cy="39" r="2" fill="#8D5138"/>
      <circle cx="17" cy="47" r="2.5" fill="#F4BC63" stroke="#8D5138"/></svg></button>
    <button><svg class="art" viewBox="0 0 72 64" aria-hidden="true" stroke="#8D5138">
      <g transform="rotate(-11 34 32)"><path fill="#F8DFBC" d="M14 7h35v46l-6-2-4 4-6-3-6 2-4-3-9 2z"/>
      <path d="M19 14h18m-18 4h11m-11 8h14m-14 4h9"/></g>
      <g transform="rotate(8 42 36)"><path fill="#FFFAF0" d="M25 12h35v33L49 56H25z"/>
      <path fill="#E89A73" d="M49 56q4-6 0-12 6 3 11 1Z"/>
      <path d="M31 19h18m-18 4h10m-9 9q5 1 9-1t12-1m-21 5q5 1 9-1t12-1m-21 5q5 1 9-1t12-1"/>
      <path fill="#B45635" stroke="none" d="M36 39v-9l8-3v10h-1.4v-7L37.5 32v7z"/>
      <ellipse cx="35" cy="39" rx="2.5" ry="1.65" fill="#B45635" stroke="none"/>
      <ellipse cx="42" cy="37" rx="2.5" ry="1.65" fill="#B45635" stroke="none"/></g>
      <path d="M53 6l3-4m1 7 6-3"/></svg></button>
    <button><svg class="art" viewBox="0 0 72 64" aria-hidden="true" stroke="#8F6127">
      <circle cx="36" cy="32" r="23" fill="#F6E7C2"/><circle cx="36" cy="32" r="19"/>
      <circle cx="36" cy="32" r="10" fill="#EBB761"/>
      <path d="M36 3v12m0 34v12M7 32h12m34 0h12M15 11l9 9m24 24 9 9M15 53l9-9m24-24 9-9"/>
      <path d="M29 15l2 5m10 24 2 5M19 25l5 2m24 10 5 2M19 39l5-2m24-10 5-2M29 49l2-5m10-24 2-5"/>
      <path stroke="#FFFAE8" d="M30 32a6 6 0 0 1 6-6"/></svg></button>
    <button><svg class="art" viewBox="0 0 72 64" aria-hidden="true" stroke="#795C37">
      <g transform="rotate(43 36 32)"><path fill="#EFD4A4" d="M33 25a12 12 0 1 1 6 0v18h8v5h-4v5h-4v6h-6z"/>
      <circle cx="36" cy="14" r="6.8" fill="#FAF9F5"/><path d="M36 30v26m-5-29h10"/></g>
      <path stroke="#BA5842" d="M48 21C39-2 20 9 24 20c3 8 12 3 7-2C23 10 12 22 6 17M48 21c-8-8-8 19 4 22s15 11 7 15"/>
      <path stroke="#BA5842" d="M46 20c-5-3-6 1-2 3s6-1 2-3Z"/></svg></button>
    <button><svg class="art" viewBox="0 0 72 64" aria-hidden="true" stroke="#456B61">
      <path fill="#D5E5DC" d="M36 47Q14 48 8 26q11-1 21 7M36 47q22 1 28-21-11-1-21 7"/>
      <path fill="#F8E9D8" d="M36 47Q17 42 19 15q16 9 17 20 1-11 17-20 2 27-17 32Z"/>
      <path fill="#F2C99D" d="M36 48Q20 29 36 6q16 23 0 42Z"/>
      <path d="M36 22v21m-9-11 7 12m11-12-7 12M16 48h9m22 0h9M6 53h28m5 0h25m-40 5h20"/>
    </svg></button>
  </nav>
  <section id="room" aria-label="放映">
    <div class="screening">
      <div class="tools">
        <div id="versions" class="segment" role="group" aria-label="切换版本"></div>
        <div id="mix" class="segment" role="group" aria-label="声音来源">
          <button class="pill">播左声道</button><button class="pill">播右声道</button><button class="pill">同时</button>
        </div>
        <button id="mode" class="action" aria-keyshortcuts="C"></button>
      </div>
      <div id="pickers">
        <label class="picker">左片<select id="left"></select></label>
        <label class="picker">右片<select id="right"></select></label>
      </div>
      <div id="screens"></div>
      <div id="missing" hidden></div>
      <div class="playbar">
        <button id="play" title="播放 / 暂停（空格）" aria-keyshortcuts="Space"></button>
        <button id="back" title="上一帧（←）" aria-label="上一帧 -1f"></button>
        <button id="forward" title="下一帧（→）" aria-label="下一帧 +1f"></button>
        <input type="range" id="scrub" min="0" value="0" step="1" aria-label="播放进度">
        <time id="clock" datetime="PT0S"></time><code id="readout"></code>
        <button id="loop" title="循环播放（L）" aria-label="循环播放" aria-pressed="false"></button>
      </div>
      <div id="summary"></div>
      <p id="preview" hidden></p>
    </div>
    <article>
      <div class="filmTitle"><h1></h1><span class="english"></span><small id="duration"></small></div>
      <div><h3 class="kicker">画面发生了什么</h3><p id="story"></p><p id="note"></p></div>
      <div><h3 class="kicker">想表达什么</h3><p id="meaning"></p></div>
      <div><h3 class="kicker">对比核心</h3><p id="compare"></p><div id="suggest"></div></div>
    </article>
  </section>
  <section id="timeline" aria-label="剪辑时间线">
    <div class="sectionTitle"><div class="inline"><h2>关键瞬间</h2><small id="jumpHint">点击跳到这一刻</small></div>
      <span id="focus"></span></div>
    <div id="moments"></div><div id="tracks"></div>
  </section>
  <details id="tech">
    <summary>技术信息、收据与画面对照</summary>
    <div id="spec"></div><div id="receipts"></div><small id="evidence"></small><div id="sheets"></div>
  </details>
  <noscript>请在浏览器中启用 JavaScript，重新打开审片台。</noscript>
</main>
<footer><span>Studio Lab　·　v0.2.0</span><button id="next"></button></footer>
<div id="notice" role="status"></div>
<script type="application/json" id="deck-data">__DATA__</script>
<script>
'use strict';
const $ = selector => document.querySelector(selector);
const all = selector => Array.from(document.querySelectorAll(selector));
const films = JSON.parse($('#deck-data').textContent).films;
const pad = n => String(n).padStart(2, '0');
const el = (tag, cls, text) => {
  const item = document.createElement(tag);
  if (cls) item.className = cls;
  if (text != null) item.textContent = text;
  return item;
};
const pressed = (item, on) => item.setAttribute('aria-pressed', String(on));
function action(parent, cls, text, fn) {
  const b = el('button', cls, text);
  b.onclick = fn;
  parent.append(b);
  return b;
}
const paths = {
  play:'M6 3.5v17L21 12z', pause:'M5 4h5v16H5zM14 4h5v16h-5z',
  back:'M5 5v14M19 5v14L8 12Z', forward:'M19 5v14M5 5v14l11-7Z',
  loop:'M17 2l4 4-4 4M21 6H7a4 4 0 0 0-4 4v1m4 11-4-4 4-4m-4 4h14a4 4 0 0 0 4-4v-1',
  double:'M2 5h8v14H2ZM14 5h8v14h-8Z', single:'M2 5h20v14H2Z'
};
function icon(name) {
  const ns='http://www.w3.org/2000/svg', svg=document.createElementNS(ns,'svg');
  const path=document.createElementNS(ns,'path');
  svg.setAttribute('class','ico');
  svg.setAttribute('viewBox','0 0 24 24');
  svg.setAttribute('aria-hidden','true');
  path.setAttribute('d',paths[name]);
  svg.append(path);
  return svg;
}
for (const id of ['back','forward','loop']) $('#'+id).append(icon(id));
let noticeTimer;
function notice(msg) {
  clearTimeout(noticeTimer);
  $('#notice').textContent = msg;
  noticeTimer = setTimeout(() => $('#notice').textContent='', 2800);
}
let current = 0, film, clips, solo, pair, dual, source, pool = [], active = [];
let master, playing = false, looping = false, time = 0, animation, run = 0;
const seconds = n => n / film.fps;
const lengthOf = clip => seconds(clip.frames);
const limit = () => master ? lengthOf(master.clip) : 0;
const frameAt = t => Math.max(0, Math.min(master ? master.clip.frames-1 : 0, Math.floor(t*film.fps+1e-5)));
const selected = () => dual ? pair : [solo];

function makePlayer(clip) {
  if (!clip.available) return null;
  const pane = el('div','pane'), frame = el('div','frame'), video = el('video');
  // Prefer the embedded lossless track in WebKit. Only use a separate clock
  // when the browser cannot play ALAC.
  const audio = clip.audio && !video.canPlayType('audio/mp4; codecs="alac"') ? el('audio') : null;
  const player = {clip, pane, video, audio};
  video.playsInline = true;
  video.setAttribute('aria-label',film.title+' '+clip.label);
  for (const media of [video,audio].filter(Boolean)) {
    media.preload='auto';
    media.muted=true;
    media.src=media===video ? clip.src : clip.audio;
    media.onloadedmetadata=()=>{
      if (active.includes(player) && !playing) align(player,time);
    };
    media.onerror=()=>{
      if (!pool.includes(player)) return;
      if (media===audio) {
        player.audio=null;
        applySound();
        notice('原声文件打不开，已尝试使用影片内的声音。');
      } else {
        if (active.includes(player)) pause();
        frame.replaceChildren(el('div','out','无法播放，请检查影片后重新生成审片台。'));
      }
    };
  }
  video.onended=()=>{ if (playing && master===player && video.ended) finish(); };
  // WebKit can throttle animation frames when the window is obscured.
  video.ontimeupdate=()=>{
    if (playing && master===player && performance.now()-lastTick>100) {
      cancelAnimationFrame(animation);
      tick();
    }
  };
  frame.append(video);
  player.cover=action(frame,'cover','',toggle);
  player.cover.append(el('span'));
  player.cover.firstChild.append(icon('play'));
  player.out=el('div','out',clip.label.split(' · ')[0]+' 版已结束');
  frame.append(player.out);
  pane.append(frame);
  if (audio) pane.append(audio);
  return player;
}

function align(p,t) {
  const end=lengthOf(p.clip);
  const target=t>=end ? seconds(p.clip.frames-1) : t;
  if (p.video.currentTime!==target) p.video.currentTime=target;
  // Some browsers truncate the seek to whole microseconds, landing just
  // before the requested frame's presentation timestamp (e.g. F46 -> F45).
  // Correct only a rounded-down readback, leaving the editorial clock exact.
  const error=target-p.video.currentTime;
  if (error>0 && error<1e-6) p.video.currentTime=Math.ceil(target*1e6)/1e6;
  if (p.audio && p.audio.currentTime!==target) p.audio.currentTime=target;
}
function applySound() {
  all('#mix button').forEach((b,i)=>pressed(b,i===source));
  active.forEach((p,i)=>{
    const on = !dual || source===2 || source===i;
    p.video.muted = !!p.audio || !on;
    if (p.audio) p.audio.muted = !on;
  });
}
function paint() {
  const f=frameAt(time), end=limit();
  const scrub=$('#scrub');
  scrub.value=f;
  scrub.style.setProperty('--pos',(end ? 100*time/end : 0)+'%');
  scrub.setAttribute('aria-valuetext',time.toFixed(2)+' 秒，F'+f);
  $('#clock').textContent=time.toFixed(2)+' / '+end.toFixed(2)+' s';
  $('#clock').dateTime='PT'+time.toFixed(3)+'S';
  $('#readout').textContent='F'+f;
  for (const p of active) {
    p.out.hidden=p===master || time<lengthOf(p.clip);
    p.cover.firstChild.hidden=playing || (time>0 && time<end);
  }
  for (const needle of all('.needle')) needle.style.left=(100*time/lengthOf(film))+'%';
  for (const b of all('#moments button')) b.classList.toggle('active',+b.dataset.frame===f);
}
function playState(on) {
  playing=on;
  $('#play').replaceChildren(icon(on?'pause':'play'));
  for (const b of [$('#play'),...active.map(p=>p.cover)]) b.setAttribute('aria-label',on?'暂停':'播放');
}
function stop() {
  run++;
  cancelAnimationFrame(animation);
  for (const p of active) {
    p.video.pause();
    if (p.audio) p.audio.pause();
  }
  playState(false);
}
function pause() {
  if (playing) time=Math.min(master.video.currentTime,limit());
  stop();
  for (const p of active) align(p,time);
  paint();
}
function finish() {
  stop();
  time=limit();
  paint();
  if (looping) start();
}
let lastTick=0;
function tick() {
  if (!playing) return;
  lastTick=performance.now();
  time=Math.min(limit(),master.video.currentTime);
  if (time>=limit()) return finish();
  for (const p of active) {
    if (time>=lengthOf(p.clip)) {
      if (!p.video.paused) p.video.pause();
      if (p.audio && !p.audio.paused) p.audio.pause();
      continue;
    }
    for (const m of [p.video,p.audio]) {
      if (!m || m===master.video || m.seeking || m.readyState<2) continue;
      if (Math.abs(m.currentTime-time)>seconds(1)) m.currentTime=time;
    }
  }
  paint();
  animation=requestAnimationFrame(tick);
}
function start() {
  if (!master || playing) return;
  if (time>=limit()) time=0;
  const token=++run;
  playState(true);
  for (const p of active) {
    if (time>=lengthOf(p.clip)) continue;
    align(p,time);
    for (const m of [p.video,p.audio].filter(Boolean)) {
      m.play().catch(()=>{
        if (run!==token) return;
        pause();
        notice('播放未能开始，请检查文件或再次点击播放。');
      });
    }
  }
  paint();
  animation=requestAnimationFrame(tick);
}
function toggle() { if (playing) pause(); else start(); }
function seek(frame) {
  if (!master) return;
  stop();
  time=seconds(Math.max(0,Math.min(frame,master.clip.frames-1)));
  for (const p of active) align(p,time);
  paint();
}
function step(delta) {
  if (playing) pause();
  seek(frameAt(time)+delta);
}
function revealScreen() {
  const rect=$('#screens').getBoundingClientRect();
  if (rect.top<0 || rect.bottom>window.innerHeight) $('#screens').scrollIntoView({block:'center'});
}
function jump(f) {
  if (!master || f>=master.clip.frames) {
    const longer=clips.findIndex(c=>c.available && c.frames>f);
    if (longer<0) return;
    stop();
    switchTo(longer);
    notice('已切到 '+clips[longer].label+'。');
  }
  seek(f);
  revealScreen();
}

function recovery() {
  const box=$('#missing');
  box.replaceChildren(el('h3','','本机尚未生成该成片'));
  if (!clips[solo].command) {
    box.append(el('p','','请将原版影片放回 samples/lotus/preview/荷灯.mp4，再重新生成审片台。'));
    return;
  }
  box.append(el('p','','已有底片时，从项目根目录运行以下命令。请先确认要生成的目录为空。'));
  const commands=[clips[solo].command];
  const reveal=film.id==='firstlight' && solo===2;
  if (reveal) commands.unshift(clips[0].command);
  const needed=reveal && clips[0].available && clips[1].available ? commands.slice(1) : commands;
  box.append(el('pre','',needed.join('\n')+'\npython3 -B tools/review_deck.py'));
  const details=el('details');
  details.append(el('summary','','还没有底片？展开查看完整步骤'),
    el('small','','仅用于空工程。需要 Blender 及各片说明中列出的制作工具。'),
    el('pre','',[...film.prepare,...commands,'python3 -B tools/review_deck.py'].join('\n')));
  box.append(details);
}
function choose(duo) {
  const resume=playing;
  const previousEnd=limit();
  if (playing) time=master.video.currentTime;
  stop();
  dual=duo;
  document.body.classList.toggle('dual',dual);
  active=selected().map(i=>pool[i]).filter(Boolean);
  // Run to the longer out regardless of which side it occupies.
  master=active.reduce((a,p)=>!a || p.clip.frames>a.clip.frames ? p : a,null);
  if (!master) time=0;
  else if (time>limit() || (time===limit() && previousEnd>limit())) {
    time=Math.max(0,limit()-.05);
    notice('这版更短，已跳到 '+time.toFixed(2)+' 秒。');
  }
  $('#screens').replaceChildren(...active.map(p=>p.pane));
  $('#duration').textContent=[...new Set(selected().map(i=>lengthOf(clips[i])))].join(' / ')+' 秒';
  $('#missing').hidden=!!master;
  if (!master) recovery();
  $('.playbar').hidden=!master;
  $('#scrub').max=master ? master.clip.frames-1 : 0;
  $('#pickers').hidden=!dual;
  $('#mix').hidden=!dual || !!film.silent;
  $('#versions').hidden=dual;
  $('#mode').hidden=clips.length===1;
  $('#mode').disabled=pool.filter(Boolean).length<2;
  $('#mode').replaceChildren(icon(dual?'single':'double'),dual?'单片瞬切':'并排对比');
  pressed($('#mode'),dual);
  $('#left').value=pair[0];
  $('#right').value=pair[1];
  all('#versions button').forEach((b,i)=>pressed(b,i===solo));
  $('#summary').replaceChildren();
  $('#preview').hidden=!active.some(p=>p.clip.placeholder);
  $('#preview').textContent=film.preview||'';
  for (const i of selected()) {
    const c=clips[i], text=el('p');
    if (c.badge && clips.length>1) text.append(editionBadge(c));
    text.append(el('strong','',c.label+' · '+lengthOf(c)+' 秒'),c.text);
    if (!film.silent && c.available && c.command && !c.audio && !pool[i].video.canPlayType('audio/mp4; codecs="alac"')) {
      text.append(el('small','warn',' 本机缺少单独的原声文件，这个浏览器可能只能播放画面。'));
    }
    $('#summary').append(text);
  }
  for (const p of active) align(p,time);
  applySound();
  playState(false);
  paint();
  if (resume) start();
}
function switchTo(i) {
  if (!clips[i] || (!dual && solo===i)) return;
  solo=i;
  choose(false);
}
function compare(a,b) {
  if (!pool[a] || !pool[b]) return;
  pair=[a,b];
  source=0;
  choose(true);
}
function mode() {
  if (dual) switchTo(pair[0]);
  else if (pool.filter(Boolean).length>=2) compare(...pair);
}
function replaceSide(side,index) {
  if (pair[1-side]===index) pair.reverse();
  else pair[side]=index;
  choose(true);
}
function sound(i) {
  source=i;
  applySound();
}

const colors={
  '暗巷':['#DCE7EC','#405F70','Cam_01_Approach'], '雨窗':['#D5E7E2','#315E58','Cam_02_RainWindow'],
  '热咖啡':['#F7DFC3','#824521','Cam_03_WarmCoffee'], '孤灯':['#E1E3ED','#505474','Cam_04_BeaconPullback'],
  '低位后拉仰拍':['#DCE7EC','#405F70','Cam_LowPullback'], '前景灯杆擦过':['#D5E7E2','#315E58','Cam_PolePass'],
  '窗格竖直升降':['#F7DFC3','#824521','Cam_BayAscend'], '三路同屏':['#E1E3ED','#505474'],
  '机关':['#E2EAE3','#355F50','Cam_Mech'], '日轮':['#F5E6C8','#795327','Cam_Dial'],
  '全景':['#E0E6E9','#475B6A','Cam_Wide'], '手部':['#F1E9D9','#70532C','Cam_Hands'],
  '听者':['#D6E9DF','#305F4C','Cam_Listener'], '揭角':['#E6EAE2','#3B6153'],
  '盖上新海报':['#F5E5CD','#775324'], '鼓起':['#F2DBCE','#874326'],
  '压平':['#E6E4D9','#5D5749'], '回弹':['#F2DBCE','#874326'],
  '游光':['#DDEAE5','#375B53'], '灯明':['#F6E3C3','#785328']
};
function timeline() {
  const moments=$('#moments'), tracks=$('#tracks');
  const percent=f=>(100*f/film.frames)+'%';
  const max=Math.max(0,...clips.filter(c=>c.available).map(c=>c.frames));
  function marker(parent,cls,f,label,caption) {
    const b=action(parent,cls,caption,()=>jump(f));
    b.dataset.frame=f;
    b.title='F'+f+' · '+label;
    b.setAttribute('aria-label',b.title);
    b.disabled=f>=max;
    return b;
  }
  $('#jumpHint').textContent=max?'点击跳到这一刻':'影片生成后即可跳转';
  $('#focus').textContent=film.focus;
  moments.replaceChildren();
  moments.classList.toggle('long',film.moments.length>7);
  moments.style.setProperty('--count',film.moments.length);
  for (const [f,title,note] of film.moments) {
    const b=marker(moments,'',f,title);
    if (film.id==='konbini' && note) b.classList.add('key');
    const stamp=el('time','','F'+f+' · '+seconds(f).toFixed(2)+'s');
    stamp.dateTime='PT'+seconds(f).toFixed(3)+'S';
    b.append(stamp,el('span','',title));
    if (note) b.append(el('small','',note));
  }
  tracks.replaceChildren();
  for (const c of clips) {
    const row=el('div','row'), bar=el('div','track');
    row.append(el('strong','',c.label.split(' · ')[0]),bar);
    tracks.append(row);
    function span(cls,start,end,text) {
      const item=el('span',cls,text);
      item.style.left=percent(start);
      item.style.width=percent(end-start);
      bar.append(item);
      return item;
    }
    c.track.forEach(([start,label],i)=>{
      const end=Math.min(c.frames,c.track[i+1]?.[0] ?? c.frames);
      if (end<=start) return;
      const [tint,tone,camera]=colors[label];
      const block=span(end-start<film.frames*.075?'block short':'block',start,end,label);
      block.style.setProperty('--tint',tint);
      block.style.setProperty('--tone',tone);
      block.title=(camera||label)+' · ['+start+', '+end+')';
    });
    if (film.window) span('region',...film.window);
    for (const [f,title] of film.moments) {
      if (f>=c.frames) continue;
      marker(bar,'mark',f,title).style.left=percent(f);
    }
    if (c.latch!=null) {
      row.classList.add('latch');
      marker(bar,'pin',c.latch,'锁声','锁声 F'+c.latch).style.left=percent(c.latch);
    }
    bar.append(el('span','needle'));
  }
}
async function copyHash(hash) {
  try {
    await navigator.clipboard.writeText(hash);
    notice('已复制完整 SHA-256');
  } catch {
    window.prompt('复制完整 SHA-256',hash);
  }
}
function editionBadge(c) {
  return el('span',c.placeholder===false && !c.warnings.length?'badge':'badge preview',c.badge);
}
function receipts() {
  $('#tech').open=false;
  $('#spec').replaceChildren(el('p','num',[film.fps+' fps',film.spec].filter(Boolean).join(' · ')));
  const box=$('#receipts'), sheets=$('#sheets');
  box.replaceChildren();
  sheets.replaceChildren();
  for (const c of clips) {
    const row=el('div','proof');
    row.append(el('code','',c.name+'.mp4'),el('code','',(c.measured?'':'计划 ')+c.frames+' 帧'));
    if (c.badge) row.append(editionBadge(c));
    if (!c.available) row.append(el('small','','本机尚未生成该成片'));
    if (c.lufs!=null) row.append(el('code','',c.lufs+' LUFS'));
    if (c.true_peak!=null) row.append(el('code','',c.true_peak+' dBTP'));
    if (c.dependencies!=null) row.append(el('code','',c.dependencies+' 个依赖文件'));
    if (c.result) row.append(el('span',c.result==='pass'?'badge':'warn',String(c.result).toUpperCase()));
    if (c.flow) row.append(el('span',c.flow==='watch'?'badge':'num','flow='+c.flow));
    if (c.receipt_sha256) {
      const hash=c.receipt_sha256;
      const b=action(row,'hash','收据 '+hash.slice(0,12)+'… 复制',()=>copyHash(hash));
      b.title=hash;
    }
    if (c.warnings.length) row.append(el('small','warn',c.warnings.join(' · ')));
    box.append(row);
  }
  $('#evidence').textContent=film.id==='lotus'?'本机只读母版 · 画面尺寸以影片为准。':
    '规格来自样片说明。PASS 为收据中的检查结果，watch 表示待人工观看。摘要按本机收据文件计算，未重新校验影片或依赖文件。';
  for (const sheet of film.sheets) {
    if (!sheet.src) continue;
    const fig=el('figure'), a=el('a'), img=el('img');
    a.href=sheet.src;
    a.target='_blank';
    a.rel='noopener';
    img.alt=sheet.caption;
    img.loading='lazy';
    img.src=sheet.src;
    a.append(img);
    fig.append(a,el('figcaption','',sheet.caption));
    sheets.append(fig);
  }
}
function openFilm(index) {
  stop();
  current=index;
  film=films[current];
  clips=film.cuts;
  time=source=0;
  notice('');
  document.body.classList.toggle('lotus',film.id==='lotus');
  all('nav button').forEach((b,i)=>pressed(b,i===index));
  $('h1').textContent=film.title;
  $('.filmTitle').classList.toggle('feature',!!film.preview);
  $('.english').textContent=film.english;
  for (const id of ['story','note','meaning','compare']) $('#'+id).textContent=film[id]||'';
  $('#note').hidden=!film.note;
  const available=clips.map((c,i)=>i).filter(i=>clips[i].available);
  solo=available[0]??0;
  pair=film.pairs.find(([a,b])=>clips[a].available && clips[b].available)?.slice(0,2) || available.slice(0,2);
  pool=clips.map(makePlayer);
  for (const id of ['versions','suggest','left','right']) $('#'+id).replaceChildren();
  clips.forEach((c,i)=>{
    if (clips.length===1 && c.badge) {
      $('#versions').append(editionBadge(c),el('small','',c.frames+' 帧 · '+film.fps+' fps'));
      return;
    }
    const b=action($('#versions'),'pill',c.label,()=>switchTo(i));
    b.title=(i+1)+' · '+c.text;
    for (const id of ['left','right']) {
      const option=new Option(c.label,i);
      option.disabled=!c.available;
      $('#'+id).append(option);
    }
  });
  for (const [a,b,text] of film.pairs) {
    const btn=action($('#suggest'),'action',text+' →',()=>{compare(a,b);revealScreen();});
    btn.disabled=!pool[a] || !pool[b];
  }
  function link(url,label) {
    if (!url) return;
    const a=el('a','action',label+' ↗');
    a.href=url;
    a.target='_blank';
    a.rel='noopener';
    $('#suggest').append(a);
  }
  link(film.console,'打开荷灯调光台');
  if (film.preview) link(film.sheets[0].src,film.id==='konbini'?'四镜八帧':'三机位对照图');
  if (film.id==='konbini') link(clips[0].audio,'听完整母带 WAV');
  $('#next').textContent=(index===films.length-1?'回到开场':'下一部')+'　《'+films[(index+1)%films.length].title+'》 →';
  timeline();
  receipts();
  choose(false);
}
all('nav button').forEach((b,i)=>{
  const f=films[i], label=el('span'), title=el('span','navtitle',f.title);
  title.append(el('span','num',f.frames/f.fps+'s'));
  label.append(title,el('span','question',f.question));
  b.append(label);
  b.onclick=()=>openFilm(i);
});
$('#next').onclick=()=>{openFilm((current+1)%films.length);window.scrollTo(0,0);};
$('#mode').onclick=mode;
$('#play').onclick=toggle;
$('#loop').onclick=()=>{looping=!looping;pressed($('#loop'),looping);};
$('#back').onclick=()=>step(-1);
$('#forward').onclick=()=>step(1);
$('#scrub').oninput=e=>seek(+e.target.value);
$('#left').onchange=e=>replaceSide(0,+e.target.value);
$('#right').onchange=e=>replaceSide(1,+e.target.value);
all('#mix button').forEach((b,i)=>b.onclick=()=>sound(i));
document.addEventListener('click',e=>{
  if (!e.target.closest('#keys')) $('#keys').open=false;
  if (e.detail && e.target.closest('button')) e.target.closest('button').blur();
});
document.addEventListener('keydown',e=>{
  if (e.altKey || e.metaKey || e.ctrlKey || e.isComposing ||
      e.target.closest('button,select,input,textarea,summary,a,[contenteditable]')) return;
  const k=e.key.toLowerCase();
  const fn={' ':toggle,arrowleft:()=>step(-1),arrowright:()=>step(1),c:mode,l:()=>$('#loop').click()}[k];
  if (fn) {
    e.preventDefault();
    if (!e.repeat || k.startsWith('arrow')) fn();
  } else if (/^[1-4]$/.test(k)) switchTo(Number(k)-1);
});
document.addEventListener('visibilitychange',()=>{if (document.hidden && playing) pause();});
openFilm(0);
</script>
</body>
</html>
"""


def build(root, out):
    data = build_data(root, out.parent)
    html = PAGE.replace("__DATA__", script_json(data))
    out.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=out.name + ".", suffix=".tmp", dir=out.parent)
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(html)
        os.chmod(tmp, 0o644)
        tmp.replace(out)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT, help="Studio Lab directory")
    parser.add_argument("--out", type=Path, help="HTML output (default: ROOT/审片台.html)")
    args = parser.parse_args()
    root = args.root.expanduser().resolve()
    raw_out = args.out.expanduser() if args.out else root / "审片台.html"
    if raw_out.is_symlink():
        parser.error("Refusing to write through a symlink destination")
    out = raw_out.resolve()
    if out.is_relative_to((root / ".work").resolve()):
        parser.error("Choose an HTML destination outside the render directory .work/")
    if out.exists() and (out.suffix.lower() not in (".html", ".htm") or out.stat().st_nlink > 1):
        parser.error("Refusing to overwrite a non-HTML or multiply linked file")
    data = build(root, out)
    cuts = [clip for film in data["films"] for clip in film["cuts"]]
    print(f"{out} · {len(data['films'])} 部短片 · {sum(c['available'] for c in cuts)}/{len(cuts)} 支可播放")


if __name__ == "__main__":
    main()
