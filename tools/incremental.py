"""Single-writer, content-addressed production revisions (Python 3.9+).

    def conform(inputs, out):
        take = inputs.files["take.pcm"].read_bytes()
        out.write_bytes(take[inputs.params["trim_samples"] * 2:])

    cut = Stage("cut", "cut.pcm", conform, input_files=("take.pcm",),
                params={"trim_samples": 6000})  # signed 16-bit mono
    graph = ProductionGraph(work, [cut])
    plan = plan_revision(graph)          # read only
    report = execute_plan(graph, plan)   # validates the snapshot before running

A stage owns one artifact relative to work. Runners read only their Inputs and
write the supplied temporary path. Declare recipe scripts and assets as input
files, and tool versions, seeds and ordering as JSON params. Material names map
to shader files. Include all shots affected by reflections or bounce (T15).
The graph cannot discover undeclared dependencies. Use job_guard for admission
if multiple processes can write the same project.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from graphlib import TopologicalSorter
import hashlib
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Callable

CACHE = 'cache_state.json'
REPORT = 'build_plan.json'
SCOPE = 'shot_full_rerender'


@dataclass(frozen=True)
class Inputs:
    params: dict
    files: dict[str, Path]
    materials: dict[str, Path]
    upstream: dict[str, Path]


@dataclass(frozen=True)
class Stage:
    name: str
    output: str
    run: Callable[[Inputs, Path], None]
    deps: tuple[str, ...] = ()
    input_files: tuple[str, ...] = ()
    params: dict = field(default_factory=dict)
    material_deps: tuple[str, ...] = ()


def _encode(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False,
                      separators=(',', ':')).encode('utf-8')


def _digest(path):
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def _output(root, name):
    rel = Path(name)
    if rel.is_absolute() or not rel.parts or '..' in rel.parts:
        raise ValueError(f'Unsafe output: {name}')
    path = root
    for part in rel.parts:
        if path.exists() and not path.is_dir():
            raise ValueError(f'Expected an output directory: {path}')
        path = path / part
        if path.is_symlink():
            raise ValueError(f'Symlink in output: {name}')
    if path.exists() and not path.is_file():
        raise ValueError(f'Expected a regular file: {name}')
    return path


class ProductionGraph:
    """One cache namespace per work directory. Dependencies refer to stage names."""

    def __init__(self, root, stages, *, materials=None):
        self.root = Path(root).resolve()
        self.materials = {k: str(v) for k, v in (materials or {}).items()}
        self.stages = {}
        for stage in stages:
            if not stage.name or stage.name in self.stages or not callable(stage.run):
                raise ValueError(f'Invalid or duplicate stage: {stage.name}')
            self.stages[stage.name] = stage
        sorter = TopologicalSorter()
        for stage in self.stages.values():
            unknown = set(stage.deps) - self.stages.keys()
            if unknown:
                raise ValueError(f'{stage.name}: unknown dependencies {sorted(unknown)}')
            missing = set(stage.material_deps) - self.materials.keys()
            if missing:
                raise ValueError(f'{stage.name}: unknown materials {sorted(missing)}')
            sorter.add(stage.name, *stage.deps)
        self.order = tuple(sorter.static_order())  # raises CycleError before any work

    def snapshot(self):
        """Preflight every input and output. Hash a shared file only once per pass."""
        root = self.root
        outputs = {}
        occupied = set()
        directories = set()
        for name in (CACHE, REPORT, *(s.output for s in self.stages.values())):
            path = _output(root, name)
            key = path.as_posix().casefold()
            parents = {p.as_posix().casefold() for p in path.parents}
            if key in occupied or key in directories or parents & occupied:
                raise ValueError(f'Conflicting output: {name}')
            occupied.add(key)
            directories.update(parents)
        digests = {}
        for key in self.order:
            s = self.stages[key]
            materials = {m: self.materials[m] for m in sorted(s.material_deps)}
            files = {}
            for name in sorted(set(map(str, s.input_files)) | set(materials.values())):
                path = (root / name).resolve()
                if path.as_posix().casefold() in occupied:
                    raise ValueError(f'{key}: declare generated inputs as dependencies: {name}')
                if not path.is_file():
                    raise FileNotFoundError(f'{key}: missing input {name}')
                if path not in digests:
                    digests[path] = _digest(path)
                files[name] = digests[path]
            if not isinstance(s.params, dict):
                raise TypeError('Stage params must be a JSON object')
            params = json.loads(_encode(s.params))  # detach from caller-owned mutable values
            out = root / s.output
            outputs[key] = dict(output=str(s.output), params=params, files=files,
                                material_deps=materials, disk_sha256=_digest(out) if out.exists() else None)
        return outputs


def _changed(before, after):
    return sorted(k for k in before.keys() | after.keys()
                  if k not in before or k not in after or _encode(before[k]) != _encode(after[k]))


def _reasons(old, spec, disk, cache_key):
    if old is None:
        return {'cache_miss': True}
    if cache_key == old['cache_key'] and disk == old['output_sha256']:
        return {}
    reasons = {}
    for key, label in (('params', 'changed_params'), ('files', 'changed_files'),
                       ('upstream', 'upstream_changed'), ('material_deps', 'changed_materials')):
        changed = _changed(old[key], spec[key])
        if changed:
            reasons[label] = changed
    if old['output'] != spec['output']:
        reasons['output_moved'] = True
    if disk is None:
        reasons['output_missing'] = True
    elif disk != old['output_sha256']:
        reasons['output_modified'] = True
    return reasons


def _cache_key(spec):
    return hashlib.sha256(_encode(spec)).hexdigest()


def _load(graph):
    path = graph.root / CACHE
    if not path.exists():
        return {}
    data = json.loads(path.read_bytes())
    if data['version'] != 1:
        raise ValueError('Unknown cache version')
    for name, entry in data['stages'].items():
        spec = {k: v for k, v in entry.items() if k not in ('cache_key', 'output_sha256')}
        if _cache_key(spec) != entry['cache_key']:
            raise ValueError(f'Inconsistent cache key: {name}')
    return data['stages']


def _walk(graph, snapshot, previous, work=None):
    """A pending output digest is unknown until its producer has run."""
    records, paths = {}, {}
    report = dict(version=1, skipped=[], recomputed=[], stages={})
    for name in graph.order:
        stage = graph.stages[name]
        spec = snapshot[name].copy()
        disk = spec.pop('disk_sha256')
        spec['upstream'] = {dep: records[dep]['output_sha256'] for dep in sorted(stage.deps)}
        old = previous.get(name)
        pending = None in spec['upstream'].values()
        cache_key = None if pending else _cache_key(spec)
        reasons = _reasons(old, spec, disk, cache_key)
        output = graph.root / stage.output
        detail = dict(reasons=reasons, before_sha256=disk)
        if stage.material_deps or (old and old['material_deps']):
            # No spatial ROI inference, including for indirect-only dependencies.
            detail['indirect_lighting_scope'] = SCOPE
            if old:
                affected = set(reasons.get('changed_materials', ()))
                affected.update(m for m, path in spec['material_deps'].items()
                                if path in reasons.get('changed_files', ()))
                if affected:
                    reasons['changed_materials'] = sorted(affected)
                    report['indirect_lighting_scope'] = SCOPE

        if reasons:
            report['recomputed'].append(name)
            digest = None
            if work is not None:
                output = work / stage.output
                output.parent.mkdir(parents=True, exist_ok=True)
                inputs = Inputs(json.loads(_encode(spec['params'])),
                                {k: graph.root / k for k in spec['files']},
                                {m: graph.root / p for m, p in spec['material_deps'].items()},
                                {k: paths[k] for k in spec['upstream']})
                stage.run(inputs, output)
                if output.is_symlink() or not output.is_file():
                    raise ValueError(f'{name}: runner did not produce a regular file')
                digest = _digest(output)
        else:
            report['skipped'].append(name)
            digest = disk
        paths[name] = output
        records[name] = dict(**spec, cache_key=cache_key, output_sha256=digest)
        report['stages'][name] = dict(**detail, **records[name])
    return report, records


def plan_revision(graph):
    """Return a JSON-ready plan. Unknown upstream bytes provisionally invalidate users."""
    snapshot = graph.snapshot()
    return _walk(graph, snapshot, _load(graph))[0]


def execute_plan(graph, plan):
    """Execute a fresh plan in dependency order and publish the measured report.

    If a rebuilt producer restores identical bytes, downstream cache hits stay
    untouched. 'pruned' lists these provisional invalidations. A failed runner
    publishes neither its partial artifacts nor a new cache manifest.
    """
    snapshot = graph.snapshot()
    previous = _load(graph)
    expected, _ = _walk(graph, snapshot, previous)
    if _encode(plan) != _encode(expected):
        raise ValueError('Stale or modified build plan, call plan_revision again')
    graph.root.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix='.revision-', dir=graph.root) as folder:
        work = Path(folder)
        report, state = _walk(graph, snapshot, previous, work)
        report['pruned'] = [k for k in plan['recomputed'] if k in report['skipped']]
        if report['recomputed'] and graph.snapshot() != snapshot:
            raise ValueError('Inputs or cached outputs changed during execution')
        (work / CACHE).write_bytes(_encode(dict(version=1, stages=state)) + b'\n')
        (work / REPORT).write_bytes(json.dumps(report, indent=2, ensure_ascii=False).encode() + b'\n')
        outputs = [graph.stages[name].output for name in report['recomputed']]
        for output in outputs:
            (graph.root / output).parent.mkdir(parents=True, exist_ok=True)
        for output in outputs:
            os.replace(work / output, graph.root / output)
        os.replace(work / CACHE, graph.root / CACHE)
        os.replace(work / REPORT, graph.root / REPORT)
    return report
