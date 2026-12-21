"""Search Studio Lab offline using the local reader or the public checkout."""
import argparse
import json
from pathlib import Path
import re
import sys
import unicodedata

ROOT = Path(__file__).resolve().parent

# Alternatives are scored once per concept. Require both words in "齿 相位"
# so anti-aliasing (抗锯齿) and a lamp's phase alone cannot stand in for gears.
CRAFT = {
    '错牙': ('齿轮', '啮合', '传动相位', '齿 相位'),
    '门': ('闸', '机构', '机关'),
    '高光': ('反光', '镜面'),
    '穿模': ('碰撞', '间隙'),
    '漏光': ('遮挡', '遮扉'),
}


def load(public=False):
    reader = ROOT/'图书馆.html'
    if public or not reader.is_file():
        # Isolated Python (-I) omits the script directory from the import path.
        sys.path.insert(0, str(ROOT/'tools'))
        try:
            from public_index import build_public_db
        finally:
            sys.path.pop(0)
        return build_public_db(ROOT)
    html = reader.read_text(encoding='utf8')
    return json.loads(html.split('<script id="catalog" type="application/json">',1)[1].split('</script>',1)[0])


def norm(s):
    return unicodedata.normalize('NFKC',s).lower()


def partial(term, weight):
    """Score an unsegmented CJK phrase. Isolated common characters are weak evidence."""
    if not re.fullmatch(r'[\u3400-\u9fff]+',term):
        return 0
    aliases = 0
    context = 0
    for stem, alternatives in CRAFT.items():
        if stem not in term:
            continue
        best = max(min(weight(word) for word in phrase.split()) for phrase in alternatives)
        if len(stem)==1 and len(term)>1:
            context += best
        else:
            aliases += best

    pairs = [weight(g) for g in dict.fromkeys(term[i:i+2] for i in range(len(term)-1))]
    chars = [weight(c) for c in dict.fromkeys(term)]
    # Require coverage as the phrase grows. Two unrelated pairs in a long
    # article or one common stem like 门 should not explain a whole sentence.
    covered = sum(map(bool,pairs)) >= max(2,len(pairs)/2)
    short = len(term)<=4 and any(pairs) and sum(map(bool,chars))>=3
    if not (aliases or covered or short):
        return 0
    return 2*aliases + .5*context + 3*sum(pairs)/max(1,len(pairs)) + sum(chars)/len(chars)


def score(row, query):
    if not query:
        return 1
    if query == row['id'].lower():
        return 10000
    fields = [(norm(row[k]),weight) for k,weight in [('title',22),('name',18),('lead',9),
                                                       ('limit',5),('raw',2),('extra',2)]]
    fields.append((norm(row.get('hints','')),16))
    fields.append((norm(row['group']+' '+' '.join(row['topics'])),8))
    def weight(word):
        return max((w for f,w in fields if word in f),default=0)

    terms = query.split()
    total = 0
    literal = True
    for term in terms:
        exact = weight(term)
        if exact:
            total += 5*exact
            continue
        literal = False
        match = partial(term,weight)
        if not match:
            return 0
        total += match
    # Every space-separated term is required. Keep literal AND hits ahead
    # of all expanded matches, even if the literal words occur only in body text.
    if not literal and len(terms)>1:
        return total/(1+total)
    return total


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('terms',nargs='*',help='ID or text. Separate required words with spaces.')
    p.add_argument('--kind', choices=['实作','选型','光影图谱','研究','原件'])
    p.add_argument('--topic')
    p.add_argument('--public',action='store_true',help='Search only public Markdown and sample records')
    p.add_argument('--source',action='store_true',help='Look up pinned GitHub paths, revisions and associated records')
    p.add_argument('--read',metavar='ID',help='Print one entry, including local source and links')
    p.add_argument('--lines',metavar='A-B',help='Line numbers in the original source')
    p.add_argument('--json',action='store_true')
    p.add_argument('--limit',type=int,default=6)
    args = p.parse_args()
    data = load(args.public)
    if args.topic and args.topic not in data['topics']:
        p.error('Choose one of '+' '.join(data['topics']))
    if args.limit < 1:
        p.error('Expected a positive result count')
    rows = data['docs']
    if args.read and not any(r['id']==args.read.upper() for r in rows):
        p.error('Unknown record '+args.read.upper())
    if args.source:
        if args.lines:
            p.error('--lines is for reading text')
        selected = {r['id'] for r in rows if (not args.read or r['id']==args.read.upper())
                    and (not args.topic or args.topic in r['topics']) and (not args.kind or r['kind']==args.kind)}
        titles = {r['id']: r['title'] for r in rows}
        results = []
        for entry in data['sources']:
            if not selected.intersection(entry['items']):
                continue
            path = norm(entry['url']+' '+entry['file']+' '+' '.join(entry['items']))
            words = norm(' '.join(titles[k] for k in entry['items']))
            terms = norm(' '.join(args.terms)).split()
            if all(t in path or t in words for t in terms):
                results.append((sum(t in path for t in terms),entry))
        hits = [r for _,r in sorted(results,key=lambda v:-v[0])[:args.limit]]
        if args.json:
            print(json.dumps(hits,ensure_ascii=False))
        else:
            for r in hits:
                print(' '.join(r['items']),r['repo'],r['sha'][:10],r['file'])
                print('  '+r['url'])
            print('共',len(results),'条固定修订链接')
        return
    if args.read:
        key = args.read.upper()
        r = next(r for r in rows if r['id']==key)
        body = r['raw']
        if key in ('H04','H07','H08','H20'):
            body = (ROOT/r['path']).read_text(encoding="utf-8")
        lines = body.splitlines()
        a = r['first']
        b = a + len(lines)-1
        if args.lines:
            span = re.fullmatch(r'(\d+)(?:-(\d+))?',args.lines)
            if not span:
                p.error('Expected start-end')
            lo,hi = int(span[1]),int(span[2] or span[1])
            if not a <= lo <= hi <= b:
                p.error(f'Request lines within {a}–{b}')
            lines = lines[lo-a:hi-a+1]
            a = lo
        item = {**r,'first':a,'raw':'\n'.join(lines)}
        item.pop('html',None)
        if args.json:
            print(json.dumps(item,ensure_ascii=False))
        else:
            print(key,r['title'],'·',r['state'],'\n',ROOT/r['path'])
            print('关联',' '.join(r['related']))
            if r['kind']=='研究':
                print(r['lead'],r['limit'],sep='\n')
            for i,line in enumerate(lines,a):
                print(f'{i:4}  {line}')
        return
    if args.lines:
        p.error('--lines requires --read')
    query = norm(' '.join(args.terms).strip())
    hits = []
    for row in rows:
        if (args.topic and args.topic not in row['topics']) or (args.kind and args.kind != row['kind']):
            continue
        s = score(row, query)
        if s:
            hits.append((s,row))
    rank = ['实作','选型','研究','光影图谱','原件']
    hits.sort(key=lambda pair:(-pair[0],rank.index(pair[1]['kind']),pair[1]['id']))
    items = [{k:r[k] for k in ('id','title','kind','topics','state','path','first','focus','related','lead')}
             for _,r in hits[:args.limit]]
    if args.json:
        print(json.dumps(items,ensure_ascii=False))
    elif not items:
        print('无匹配。可拆成两个短词，或放宽方向筛选。')
    else:
        for r in items:
            print(f"{r['id']}  {r['title']}  ·  {r['state']}")
            print(f"     {r['path']}:{(r['focus'] or [r['first']])[0]}")
            print(f"     {r['lead'][:108]}")


if __name__ == '__main__':
    main()
