#!/usr/bin/env python3
"""Build lab.py's offline index directly from the public Markdown and sidecars."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[1]
TOPICS = '光影 摄影 声音 音乐 剪辑 动画 导演 表演 剧作 美术 后期 审片 素材 机械 工程'.split()

# Match existing reader bookmarks, including samples with only a sidecar.
# Each sample's first T number is its worked example.
COMPANIONS = {
    'collections/lighting': ('H09', '光影 后期', 'T01 T02 T21 T22 T23 T24 T25 T26 T27 T28'),
    'collections/audio': ('H22', '声音 音乐', 'T29 T30 T31 T37 T45 T52 T55 T59'),
    'collections/camera': ('H23', '摄影 动画 机械', 'T32 T33 T34 T37 T38 T51'),
    'collections/edit': ('H24', '剪辑 声音 审片', 'T35 T36 T37 T38 T42'),
    'collections/assets': ('H33', '素材 工程 审片', 'T39'),
    'collections/post': ('H34', '后期 审片', 'T40 T56 T60'),
    'collections/directing': ('H35', '导演 表演 剧作 剪辑', 'T41 T37 T38 T44 T53 T54 T62'),
    'collections/art': ('H-ART', '美术 动画 光影', 'T46 T50 T58 T61 T17 T33 T40'),
    'samples/lotus': ('H10', '光影 声音 美术', 'T03 T13'),
    'samples/firstlight': ('H25', '机械 光影 摄影 动画 声音 音乐 剪辑 审片', 'T37 T40 T41 T42'),
    'samples/key': ('H26', '导演 表演 摄影 动画 剪辑 声音 审片', 'T38 T40 T41 T42'),
    'samples/glint': ('H36', '光影 美术', 'T25'),
    'samples/halo': ('H37', '光影 后期', 'T24'),
    'samples/shaft': ('H38', '光影 摄影', 'T23'),
    'samples/slit': ('H39', '光影 摄影', 'T22'),
    'samples/caustic': ('H40', '光影 美术', 'T26'),
    'samples/tear': ('H41', '导演 表演 美术 剪辑 声音 工程', 'T43 T40 T42'),
    'samples/konbini': ('H42', '导演 摄影 美术 动画 声音 音乐 剪辑 审片', 'T48 T44 T45 T46 T47 H22 H24'),
    'samples/scale_reveal': ('H43', '导演 摄影 美术 光影', 'T49 T44 T46 H23 H35'),
    'samples/pavilion': ('H44', '动画 机械 导演 声音 美术', 'T57 T50 T51 T52 T53 H22 H23'),
}
# Vocabulary a director might use before knowing the name of a technique.
INTENT = {
    'T05': '建筑 巨大 尺度感 空间压缩 运镜 推拉变焦 dolly zoom',
    'T06': '石门 动作太轻 重量感 缓动',
    'T15': '材质改色 间接照明 局部重渲 ROI',
    'T32': '建筑 低角度 机位 构图 透视',
    'T34': '齿轮 啮合 错牙 机关 门闸 齿隙',
    'T39': '版权 授权 来源 归档 分发',
    'T44': '建筑 巨大 尺度感 压迫感 运镜 遮挡揭示 注意力 图形匹配 scale_reveal_architecture',
    'T45': '玻璃 拟音 材质 力度 距离 实录 跨镜雨声 配乐 留白 recorded-dir',
    'T46': '建筑 陈设 预备 过冲 回稳 生活痕迹 表演 动画 参考曲线',
    'T47': '增量 返修 DAG 依赖图 缓存 重算 独立索引 lab.py --public',
    'T48': '雨夜 便利店 夜灯商店 雨珠 门铃 热咖啡 圆标 构图匹配 J-cut konbini',
    'T49': '巨构 提灯人 低位后拉 前景灯杆 窗格 三路同屏 scale_reveal',
    'T50': '自然环境 风场 枝叶 摆动 雨丝 涟漪 水洼 分层雾 天气过渡 nature WindField RainField',
    'T51': '万象神宫 多部件 机械 编排 节奏 质量 耦合 混合弹簧 锁止 零穿透 choreography',
    'T52': '空间 声场 混响 脉冲响应 IR RT60 Eyring 镜像反射 早期反射 spatial_ir',
    'T53': '推拉变焦 希区柯克 环绕翻转 穿门 门框净空 动作匹配 越轴 dolly_zoom orbit threshold',
    'T54': '分镜 预演 镜头表 统一技法 10卡 storyboard EDL OTIO FCPXML L-cut J-cut',
    'T55': '三维声场 声景 门窗遮挡 玻璃门 声学滤波 自动混音 scene_mix AcousticBarrier',
    'T56': '色彩脚本 OKLab 色带条 调色 连续性 暖冷占比 color_script barcode',
    'T57': '万象神宫 机械展翼 莲穹 CAD 匀速 电影表现力 双版对照 pavilion CAD_Uniform Cinema_Choreo',
    'T58': 'LOD 细节层级 实例化 预算审计 视锥裁剪 滞回 投影像素 lod_bench',
    'T59': '自适应配乐 节拍 命中点 变速求解 动机变奏 MIDI adaptive_score hit_point',
    'T60': 'EXR 灯组 水面暗一档 零重渲 增量重合成 线性合成 exr_relight_dag',
    'T61': '工业金属 阳极氧化 材质太光滑 塑料感 喷砂 激光铭牌 拉丝 剖切面 刀痕 跨物件AO industrial_pbr',
    'T62': '商业产品 爆炸动画 拆装 重叠 切镜重影 居中动态模糊 动作匹配 扫光 机械拟音 product_film',
    'H-ART': '雨夜便利店 建筑 店面 橱窗 货架 陈设 色彩脚本 湿路面',
}
LINK = re.compile(r'\[([^\]\n]*)\]\(([^)\n]+)\)')
HANDOFF = re.compile(r'studio-lab-(?:[a-z]+-)?handoff\.md', re.I)
PRIVATE = re.compile(r'private/+|\.work/+|图书馆\.html|catalog\.md', re.I)
MASTER = re.compile(r'LOTUS\.blend|荷灯\.mp4', re.I)
MASTER_REF = re.compile(r'(?:(?:samples/lotus/)?(?:preview/荷灯\.mp4|rig/LOTUS\.blend)|荷灯\.mp4|LOTUS\.blend)', re.I)
PIN = re.compile(r'https?://github\.com/([^/]+/[^/]+)/(?:blob|tree)/([0-9a-f]{40})(?:/(.*))?')


def _public_value(value):
    """Sanitize embedded sidecar values without breaking JSON structure."""
    if isinstance(value, str):
        return public_text(MASTER_REF.sub('〔受限母版未随公开包提供〕', value))
    if isinstance(value, list):
        return [_public_value(v) for v in value]
    if isinstance(value, dict):
        return {k: _public_value(v) for k, v in value.items()}
    return value


def public_text(text):
    """Remove unavailable targets, keeping one output line per source line."""
    def replace(match):
        label, url = match.groups()
        target = unquote(url).replace('\\', '/')
        if not (PRIVATE.search(target) or MASTER.search(target)):
            return match[0]
        return label if '#' in url else label + '〔未随包提供〕'

    lines = []
    for line in text.splitlines():
        line = HANDOFF.sub('本机交接记录', LINK.sub(replace, line))
        line = line.replace('.work/', '〈本机输出目录〉/')
        decoded = unquote(line).replace('\\', '/')
        if PRIVATE.search(decoded) or MASTER.search(decoded):
            line = '〔本行引用未随包提供的文件，详见原文〕'
        lines.append(line)
    return '\n'.join(lines)


def plain(text):
    return ' '.join(LINK.sub(r'\1', text).replace('`', '').replace('*', '').split())


def record(key, kind, title, topics, links, path, first, state, raw, lead):
    return dict(id=key, kind=kind, title=title, topics=topics.split(), related=links.split(),
                path=path, first=first, focus=None, state=state, group=state, lead=plain(lead),
                hints=INTENT.get(key, ''), raw=raw, name='', extra='', limit='')


def worked_entries(text):
    """The heading and metadata precede the numbered body in collections/README.md."""
    lines = public_text(text).splitlines()
    headings = [i for i, line in enumerate(lines) if re.match(r'^## T\d{2} ', line)]
    for i, end in zip(headings, headings[1:] + [len(lines)]):
        _, key, title = lines[i].split(' ', 2)
        topics, state, links = lines[i + 2].split(' · ')
        start = i + 4
        raw = '\n'.join(lines[start:end]).rstrip()
        paragraphs = raw.split('\n\n')
        lead = paragraphs[1] if len(paragraphs) > 1 else paragraphs[0]
        yield record(key, '实作', title, topics.strip('*'), links, 'collections/README.md',
                     start + 1, state, raw, lead)


def read(path):
    if path.is_symlink():
        raise ValueError('Symlink in index inputs')
    return path.read_text(encoding='utf-8')


def companions(root, docs):
    for area in ('collections', 'samples'):
        base = root / area
        if base.is_symlink():
            raise ValueError('Symlink in index inputs')
        if not base.is_dir():
            continue
        for folder in sorted(base.iterdir()):
            if folder.is_symlink() or not folder.is_dir():
                continue
            md, meta = folder / 'README.md', folder / 'sidecar.json'
            rel = folder.relative_to(root).as_posix()
            key, topics, links = COMPANIONS.get(rel, ('H-' + rel.upper().replace('/', '-'), '工程', ''))
            sidecar = None
            if area == 'samples' and not meta.is_symlink() and meta.is_file():
                metadata = read(meta)
                sidecar = json.loads(metadata)
            if not md.is_symlink() and md.is_file():
                source = md
                raw = public_text(read(md))
                title = raw.splitlines()[0].lstrip('# ')
                lead = next((p for p in raw.split('\n\n')[1:] if not p.startswith(('[', '#', '```'))), title)
                state = '工程说明'
            elif sidecar is not None:
                source = meta
                raw = public_text(metadata)
                title = docs.get(links.split(' ')[0], {}).get('title', folder.name) + ' · 镜头记录'
                lead = _public_value(sidecar.get('verification_state', title))
                state = '镜头记录'
            else:
                continue
            row = record(key, '原件', title, topics, links, source.relative_to(root).as_posix(),
                         1, state, raw, lead[:180])
            row['name'] = folder.name
            if sidecar is not None:
                clean_sidecar = _public_value(sidecar)
                row['sidecar'] = clean_sidecar
                row['extra'] = json.dumps(clean_sidecar, ensure_ascii=False)
            yield row


def problems(text, docs):
    """Use LAB table questions as search terms. G entries expose just the public row."""
    by_path = {row['path']: key for key, row in docs.items() if row['kind'] == '原件'}
    for number, line in enumerate(text.splitlines(), 1):
        if not line.startswith('|') or line.count('|') != 4:
            continue
        question, answer, source = (s.strip() for s in line.strip('|').split('|'))
        refs = re.findall(r'\b[TH]\d\d\b', plain(question + ' ' + answer + ' ' + source))
        refs.extend(by_path[url.split('#')[0]] for _, url in LINK.findall(line) if url.split('#')[0] in by_path)
        keys = list(dict.fromkeys(k for k in refs if k in docs))
        problem = re.fullmatch(r'(G\d\d) (.+)', question)
        if problem:
            key, title = problem.groups()
            yield record(key, '选型', title, '光影', ' '.join(keys), 'LAB.md', number,
                         '公开问题表', public_text(line), plain(answer))
        if keys:
            # The first worked example is the primary answer, later IDs are cross-references.
            primary = next((k for k in keys if k.startswith('T')), keys[0])
            docs[primary]['hints'] += ' ' + plain(public_text(question + ' ' + source))


def pinned_sources(rows):
    sources = {}
    for row in rows:
        for _, url in LINK.findall(row['raw']):
            match = PIN.fullmatch(url)
            if match:
                item = sources.setdefault(url, dict(repo=match[1], sha=match[2],
                                          file=unquote(match[3] or '/'), url=url, items=[]))
                if row['id'] not in item['items']:
                    item['items'].append(row['id'])
    return sorted(sources.values(), key=lambda s: (s['repo'].lower(), s['file'], s['sha']))


def build_public_db(root):
    """Read a fixed set of public inputs. Never traverse a Markdown link."""
    root = Path(root)
    if (root / 'collections').is_symlink():
        raise ValueError('Symlink in index inputs')
    docs = {}

    def add(rows):
        for row in rows:
            if row['id'] in docs:
                raise ValueError('Duplicate record ' + row['id'])
            docs[row['id']] = row

    add(worked_entries(read(root / 'collections/README.md')))
    add(companions(root, docs))
    add(problems(read(root / 'LAB.md'), docs))
    for row in docs.values():
        row['hints'] = row['hints'].strip()
        row['related'] = [k for k in row['related'] if k in docs]
        if row['kind'] == '原件':
            for k in row['related']:
                if row['id'] not in docs[k]['related']:
                    docs[k]['related'].append(row['id'])
    rows = list(docs.values())
    db = dict(topics=TOPICS, docs=rows, sources=pinned_sources(rows))
    # Fail closed on unexpected paths, including embedded sidecar values and withheld masters.
    serialized = unquote(json.dumps(db, ensure_ascii=False)).replace('\\', '/')
    if PRIVATE.search(serialized) or HANDOFF.search(serialized) or MASTER.search(serialized):
        raise ValueError('Non-public reference in index')
    return db


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, help='Write the complete public index to this file')
    parser.add_argument('--json', action='store_true', help='Print summary as JSON')
    args = parser.parse_args()
    db = build_public_db(ROOT)
    if args.out:
        args.out.write_text(json.dumps(db, ensure_ascii=False, separators=(',', ':')) + '\n', encoding='utf-8')
    summary = dict(records=len(db['docs']), kinds=Counter(r['kind'] for r in db['docs']),
                   sidecars=sum('sidecar' in r for r in db['docs']), sources=len(db['sources']))
    print(json.dumps(summary, ensure_ascii=False) if args.json else
          '{records} public records, {sidecars} sidecars, {sources} pinned sources'.format(**summary))


if __name__ == '__main__':
    main()
