"""blender -b -P build.py -- output_dir [--pilot]"""
import bpy,json,sys,hashlib
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
import slit
args=sys.argv[sys.argv.index('--')+1:]
out=Path(args[0]).resolve()
out.mkdir(exist_ok=False,parents=True)
for name,hit in [('Early',36),('Late',60)]:
    s,report=slit.build(hit)
    bpy.ops.wm.save_as_mainfile(filepath=str(out/(name+'.blend')),compress=True,copy=True)
    src=Path(__file__).resolve().parent
    kit=src.parents[2]/'collections/lighting'
    report['inputs']={p.name:hashlib.sha256(p.read_bytes()).hexdigest()
                     for p in [src/'build.py',src/'slit.py',kit/'barndoor.py',kit/'lightkit.py',out/(name+'.blend')]}
    (out/(name+'.json')).write_text(json.dumps(report,ensure_ascii=False,indent=2), encoding="utf-8")
    if '--pilot' in args:
        s.render.resolution_percentage=60
        s.cycles.samples=10
        for f in ([36,42,44,48] if hit==36 else [52,54,60]):
            s.frame_set(f)
            s.render.filepath=str(out/f'{name}-{f:02}.png')
            bpy.ops.render.render(write_still=True)
