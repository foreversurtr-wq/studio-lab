#!/usr/bin/env python3
"""Exercise both routes into the public catalog, without site packages or a build."""
import argparse
import json
import re
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.dont_write_bytecode = True
if __package__:
    from .public_index import build_public_db
else:
    from public_index import build_public_db

ROOT = Path(__file__).resolve().parents[1]
QUERIES = {
    '门快合上错牙': 'T34', '焦散': 'T26', '金属细纹': 'T25', '声音 锁扣': 'T29',
    '滚切 剪辑': 'T35', '启明': 'T37', '钥匙': 'T38', '撕不干净': 'T43',
    '摄影 焦距': 'T32', '素材 许可': 'T39',
    '建筑 巨大': 'T44', '雨夜 便利店': 'T48', '玻璃 拟音': 'T45',
    '预备 过冲': 'T46', '增量 返修': 'T47', '巨构 尺度揭示': 'T49',
    '雨丝 涟漪': 'T50', '万象神宫 编排': 'T51', '空间 混响 IR': 'T52', '希区柯克 推拉变焦': 'T53',
    '分镜 预演 镜头表': 'T54', '玻璃门 声学遮挡': 'T55', '色彩脚本 OKLab 色带条': 'T56', '机械展翼 莲穹': 'T57',
    '细节层级 LOD 预算审计': 'T58', '节拍 命中点 动机变奏': 'T59', 'EXR 灯组 水面暗一档': 'T60',
    '工业金属 激光铭牌 剖切面': 'T61', '商业产品 爆炸动画 切镜重影': 'T62',
}
WORKED = {f'T{i:02}' for i in range(1, 63)}
SIDECARS = 12
FIELDS = set('id kind title topics related path first state lead hints raw'.split())
# Isolated mode ignores PYTHONUTF8 even when launched from CI.
PYTHON = [sys.executable, '-I', '-X', 'utf8', '-B', '-S']


def check(ok, detail):
    if not ok:
        raise AssertionError(detail)


def inputs(root):
    paths = {'LAB.md', 'collections/README.md'}
    for area in ('collections', 'samples'):
        base = root / area
        check(not base.is_symlink(), area)
        for folder in base.iterdir():
            if folder.is_symlink() or not folder.is_dir():
                continue
            for name in (['README.md', 'sidecar.json'] if area == 'samples' else ['README.md']):
                file = folder / name
                if not file.is_symlink() and file.is_file():
                    paths.add(file.relative_to(root).as_posix())
    return paths


def isolated_copy(root, public):
    # A minimal allowlist also excludes Git, generated indexes, render outputs,
    # asset masters, and even tools/catalog.py and its optional dependencies.
    for name in public | {'LICENSE', 'lab.py', 'tools/public_index.py'}:
        check(not (ROOT / name).is_symlink(), name)
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / name, path)


def validate(root, public):
    opened = set()
    original = Path.open

    def guarded(path, *args, **kwargs):
        name = path.relative_to(root).as_posix()
        check(name in public, f'unexpected read: {name}')
        opened.add(name)
        return original(path, *args, **kwargs)

    with patch.object(Path, 'open', guarded):
        db = build_public_db(root)
    check(opened == public, opened ^ public)
    rows = {r['id']: r for r in db['docs']}
    check(len(rows) == len(db['docs']), 'duplicate ID')
    check({k for k in rows if k.startswith('T')} == WORKED, 'T coverage')
    check({k for k in rows if k.startswith('G')} == {f'G{i:02}' for i in range(1, 17)}, 'LAB problems')
    serialized = json.dumps(db, ensure_ascii=False).casefold()
    check(not any(s in serialized for s in ('studies/private', '图书馆.html', 'catalog.md', '.work/',
              'studio-lab-handoff.md', '荷灯.mp4', 'lotus.blend')),
          'non-public data')
    check(not re.search(r'studio-lab-[a-z]+-handoff\.md', serialized), 'handoff reference')
    sidecars = set()
    for key, row in rows.items():
        check(FIELDS <= row.keys() and row['path'] in public, key)
        check(set(row['related']) <= rows.keys(), f'{key} dangling relation')
        source = root / row['path']
        if key in WORKED:
            lines = source.read_text(encoding='utf-8').splitlines()
            check(lines[row['first'] - 5] == f"## {key} {row['title']}", key)
        if 'sidecar' in row:
            filename = source.with_name('sidecar.json')
            raw_meta = json.loads(filename.read_text(encoding='utf-8'))
            if key == 'H10':
                check(row['sidecar']['shot'] == 'lotus'
                      and 'plates/0128.exr' in row['sidecar']['verification_state']
                      and '荷灯.mp4' not in json.dumps(row['sidecar'], ensure_ascii=False), key)
            else:
                check(row['sidecar'] == raw_meta, key)
            sidecars.add(filename.relative_to(root).as_posix())
    check(sidecars == {p for p in public if p.endswith('sidecar.json')}, 'missing sidecar')
    check(len(sidecars) == SIDECARS, sidecars)
    check('锁扣拟音怎样对齐' in rows['T29']['hints'], 'missing LAB question')
    return db


def exercise(root, *flags):
    def lab(*args):
        return subprocess.check_output([*PYTHON, 'lab.py', *flags, *args], cwd=root,
                                       encoding='utf-8', timeout=15)

    def query(*args):
        return json.loads(lab('--json', *args))

    for words, expected in QUERIES.items():
        hits = query('--limit', '1', *words.split())
        check([r['id'] for r in hits] == [expected], (words, hits))
    worked = query('--kind', '实作', '--limit', '100')
    check({row['id'] for row in worked} == WORKED, 'CLI coverage')
    sound = query('--topic', '声音', '--kind', '实作', '--limit', '3')
    check(len(sound) == 3 and all('声音' in r['topics'] and r['kind'] == '实作' for r in sound), sound)
    item = query('--read', 'T29')
    check('contact_offset_samples' in item['raw'] and item['id'] == 'T29', 'read T29')
    first = item['first']
    excerpt = query('--read', 't29', '--lines', f'{first}-{first + 2}')
    original = (root / item['path']).read_text(encoding='utf-8').splitlines()
    check(excerpt['raw'].splitlines() == original[first - 1:first + 2], 'source lines')
    text = lab('--read', 'T43')
    check('撕不干净' in text and 'BORROW_MANIFEST' in text, 'read T43')
    check('studies/private' not in lab('--read', 'T15'), 'read T15')
    for key, sample, worked_id in [('H41', 'tear', 'T43'), ('H42', 'konbini', 'T48'),
                                   ('H43', 'scale_reveal', 'T49'), ('H44', 'pavilion', 'T57')]:
        guide = query('--read', key)
        check(guide['sidecar']['shot'] == sample and guide['path'] == f'samples/{sample}/README.md', key)
        check(guide['related'][0] == worked_id and key in query('--read', worked_id)['related'], key)
    check(query('--source', 'LumiFlow')[0]['items'] == ['H09'], 'pinned GitHub source')
    print(f"PASS {'--public' if flags else 'stripped'} top-1={len(QUERIES)}/{len(QUERIES)} "
          f"worked={len(worked)}/{len(WORKED)} reads=T29,T43,H41–H44 filters/lines/source=OK")


def test():
    public = inputs(ROOT)
    db = validate(ROOT, public)
    exercise(ROOT, '--public')
    with TemporaryDirectory(prefix='studio-public-') as tmp:
        root = Path(tmp) / 'MIT'
        isolated_copy(root, public)
        check(validate(root, public) == db, 'different isolated records')
        exercise(root)
        catalog = root / 'public_catalog.json'
        summary = json.loads(subprocess.check_output(
            [*PYTHON, root / 'tools/public_index.py', '--json', '--out', catalog], cwd=tmp))
        check(json.loads(catalog.read_text(encoding='utf-8')) == db, 'different exported records')
        check(summary['records'] == len(db['docs']) and summary['kinds']['实作'] == len(WORKED)
              and summary['sidecars'] == SIDECARS, summary)
        print(f"PASS inputs={len(public)} records={summary['records']} sidecars={summary['sidecars']} "
              f"sources={summary['sources']} private_leaks=0 export={catalog.stat().st_size} bytes")


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--test', action='store_true', required=True)
    parser.parse_args()
    test()
