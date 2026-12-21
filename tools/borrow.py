#!/usr/bin/env python3
"""Pin a small Studio Lab Python dependency graph in a project (Python 3.9+).

Search first with lab.py or lab_lookup.py. For example, from the Lab checkout:
  python3 tools/borrow.py borrow --entry T29 --dest ../film --note "lock contact"
  python3 tools/borrow.py borrow --module camera.cine --dest ../film
  python3 tools/borrow.py verify --manifest ../film/vendor/studio_lab/BORROW_MANIFEST.json

Paths in the manifest are relative to the Lab and the manifest directory,
respectively. The latter replaces the Lab's collections/ on PYTHONPATH. Static
imports include lazy and conditional branches. Declare required local sources
with COMPANION_FILES = ("native/main.cpp", "config.json", "shader.glsl").
Existing literal relative source names, quoted C/C++ and GLSL includes, and
the adjacent LICENSE are also pinned. Dynamic code, media, runtimes and
external packages are not installed or pinned.
"""
from __future__ import annotations

import argparse
import ast
from datetime import datetime, timezone
import hashlib
from importlib.machinery import PathFinder
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import sysconfig
import tempfile
from urllib.parse import unquote


ROOT = Path(__file__).resolve().parents[1]
COLL = ROOT / "collections"
VENDOR = Path("vendor/studio_lab")
MANIFEST = "BORROW_MANIFEST.json"
NATIVE_SUFFIXES = {".c", ".cc", ".cpp", ".cxx", ".h", ".hh", ".hpp", ".hxx",
                   ".inl", ".glsl", ".vert", ".frag", ".comp"}
LOCAL_INCLUDE = re.compile(rb'(?m)^[ \t]*#[ \t]*include[ \t]*"([^"\r\n]+)"')


def git(*args):
    result = subprocess.run(["git", "--no-optional-locks", *args], cwd=ROOT,
                            capture_output=True)
    if result.returncode:
        raise ValueError(result.stderr.decode(errors="replace").strip())
    return result.stdout


def head():
    return git("rev-parse", "--verify", "HEAD").decode().strip()


def in_commit(revision, names):
    listing = git("--literal-pathspecs", "ls-tree", "-rz", "--name-only", revision, "--", *names)
    return set(os.fsdecode(listing).split("\0"))


def digest(data):
    return hashlib.sha256(data).hexdigest()


def safe_child(base, name):
    """Reject traversal and symlinks, including dangling links before a write."""
    rel = Path(name)
    if (not rel.parts or ".." in rel.parts or rel.as_posix() != name
            or any(Path(part).anchor for part in rel.parts)):
        raise ValueError(f"invalid relative path: {name!r}")
    for part in rel.parts:
        base = base / part
        if base.is_symlink():
            raise ValueError(f"refusing symlink: {base}")
    return base


def module_file(base):
    for path in (base.with_suffix(".py"), base / "__init__.py"):
        if path.is_file():
            return path
    return None


def module_source(name):
    parts = name.removesuffix(".py").replace("/", ".").split(".")
    if parts[0] == "collections":
        parts.pop(0)
    if not parts or not all(p.isidentifier() for p in parts):
        raise ValueError(f"expected a relative collections Python module: {name!r}")
    source = module_file(COLL.joinpath(*parts))
    if not source and len(parts) == 1:
        source = bare_module(parts[0])
    if not source:
        raise ValueError(f"module not found under collections/: {name}")
    return source


def entry_source(entry):
    if not re.fullmatch(r"T(?:0[1-9]|[1-3]\d|4[0-2])", entry):
        raise ValueError("expected an entry from T01 to T42")
    # Match the entry itself, never a related ID, code example or adjacent entry.
    found = False
    readme = COLL / "README.md"
    catalog = ROOT / "catalog.md"
    links = []
    if readme.is_file():
        sections = re.split(r"(?m)^##\s+", readme.read_text(encoding="utf-8"))
        for section in sections[1:]:
            if section.split(maxsplit=1)[:1] == [entry]:
                found = True
                links = re.findall(r"\]\(([^\s()]+\.py)(?:#[^)]*)?\)", section)
                break
    candidates = [Path(os.path.normpath(COLL / unquote(link))) for link in links]
    if catalog.is_file() and not any(p.is_file() for p in candidates if ROOT in p.parents):
        for line in catalog.read_text(encoding="utf-8").splitlines():
            if re.match(rf"^[-*] \[{entry}\b", line):
                found = True
                for link in re.findall(r"(?:collections|samples|studies/private)/[\w./-]+\.py\b", line):
                    candidates.append(Path(os.path.normpath(ROOT / link)))
                break
    # Prefer the primary reusable implementation, not every linked bench.
    # Some entries explicitly identify only a sample or research script.
    for folder in (COLL, ROOT / "samples", ROOT / "studies/private"):
        for path in candidates:
            if folder in path.parents and path.is_file():
                return path
    why = "no available Python source link" if found else "not indexed"
    raise ValueError(f"{entry}: {why} in collections/README.md or catalog.md")


def is_stdlib(name):
    if hasattr(sys, "stdlib_module_names"):
        return name in sys.stdlib_module_names
    # 3.9: search only the interpreter's own directories, never site-packages.
    lib = sysconfig.get_path("stdlib")
    return name in sys.builtin_module_names or PathFinder.find_spec(
        name, [lib, os.path.join(lib, "lib-dynload")]) is not None


def bare_module(name):
    # Several scripts put another collection on sys.path, e.g. foley -> cuts.
    matches = [p for p in COLL.glob(f"*/{name}.py") if p.is_file()]
    if len(matches) > 1:
        raise ValueError(f"ambiguous bare module {name}: {matches}")
    return next(iter(matches), None)


def imports(tree):
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield 0, alias.name, ()
        elif isinstance(node, ast.ImportFrom):
            yield node.level, node.module or "", [a.name for a in node.names]


def companion_type(path):
    return path.name == "LICENSE" or path.suffix.lower() in NATIVE_SUFFIXES | {".json"}


def required_companion(base, name):
    path = safe_child(base, name)
    if not companion_type(path):
        raise ValueError(f"unsupported companion source: {path}")
    if not path.is_file():
        raise ValueError(f"missing companion source: {path}")
    return path


def companions(path, tree):
    """Resolve module-relative sources without importing code or globbing assets."""
    names = set()
    for node in tree.body:
        if not isinstance(node, (ast.Assign, ast.AnnAssign)):
            continue
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        if not any(isinstance(t, ast.Name) and t.id == "COMPANION_FILES" for t in targets):
            continue
        try:
            items = ast.literal_eval(node.value)
        except (ValueError, TypeError):
            items = None
        if not isinstance(items, (list, tuple, set)) or not all(isinstance(s, str) for s in items):
            raise ValueError(f"{path}: COMPANION_FILES requires a literal list or tuple of paths")
        names.update(items)
    # A string may also denote an output (e.g. mix_manifest.json). Only
    # declarations and quoted includes require the file to exist.
    for node in ast.walk(tree):
        if not isinstance(node, ast.Constant) or not isinstance(node.value, str):
            continue
        name = node.value
        if not re.fullmatch(r"[\w./ -]+", name):
            continue
        rel = Path(name)
        if (not rel.is_absolute() and ".." not in rel.parts and companion_type(rel)
                and safe_child(path.parent, rel.as_posix()).is_file()):
            names.add(rel.as_posix())
    if names and (path.parent / "LICENSE").is_file():
        names.add("LICENSE")
    for name in sorted(names):
        yield required_companion(path.parent, name)


def closure(source, *, allow_private=False, extra_sources=()):
    """Read each reachable source once. Never execute borrowed code."""
    pending = [source, *extra_sources]
    files = {}
    external = set()
    search = set()
    while pending:
        path = pending.pop()
        if path in files:
            continue
        rel = path.relative_to(ROOT).as_posix()
        safe_child(ROOT, rel)
        if not allow_private and ROOT / "studies/private" in path.parents:
            raise ValueError("studies/private/ sources require --allow-private for local use only")
        files[path] = path.read_bytes()
        if path.suffix.lower() in NATIVE_SUFFIXES:
            for name in LOCAL_INCLUDE.findall(files[path]):
                pending.append(required_companion(path.parent, name.decode("utf-8")))
            continue
        if path.suffix != ".py":
            continue
        tree = ast.parse(files[path], filename=rel)
        pending.extend(companions(path, tree))
        if COLL in path.parents:
            for parent in path.parents:
                if parent == COLL:
                    break
                init = parent / "__init__.py"
                if init.is_file():
                    pending.append(init)

        for level, name, members in imports(tree):
            parts = name.split(".") if name else []
            if level:
                if level >= len(path.relative_to(COLL).parts):
                    raise ValueError(f"{rel}: relative import beyond collections/")
                base = path.parents[level - 1].joinpath(*parts)
            else:
                if is_stdlib(parts[0]):
                    continue
                base = COLL.joinpath(*parts)
                if len(parts) == 1 and not base.is_dir():
                    local = None
                    if ROOT / "studies/private" not in path.parents:
                        local = module_file(path.parent / name)
                    local = local or module_file(base) or bare_module(name)
                    if local:
                        pending.append(local)
                        search.add(local.parent)
                        continue
            dependency = module_file(base)
            if dependency:
                pending.append(dependency)
            if base.is_dir():
                for member in members:
                    if member != "*":
                        child = module_file(base / member)
                        if child:
                            pending.append(child)
            elif not dependency:
                if level or (COLL / parts[0]).is_dir():
                    raise ValueError(f"{rel}: unresolved local import {'.' * level}{name}")
                external.add(parts[0])

        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                tool = node.value.rsplit("/", 1)[-1]
                if tool in {"ffmpeg", "ffprobe", "c++", "git", "flow.py"}:
                    external.add(tool)
    return files, sorted(external), search


def native_sources(source_dir):
    """Absolute receipt inputs for both film pipelines, including shared audio."""
    folder = Path(source_dir).resolve()
    roots = [folder / name for name in ("scene.py", "render.py", "sound.py", "assemble.py")]
    roots.extend((ROOT / "tools/borrow.py", ROOT / "tools/job_guard.py"))
    roots.extend((COLL / "audio").rglob("*.py"))
    files, _, _ = closure(roots[0], extra_sources=roots[1:])
    return sorted(files)


def destination(source):
    return source.relative_to(COLL if COLL in source.parents else ROOT)


def hint(source, search):
    paths = [VENDOR] + sorted({VENDOR / destination(p) for p in search if p != COLL},
                              key=lambda p: p.as_posix())
    env = shlex.quote(os.pathsep.join(map(str, paths)))
    module = destination(source).with_suffix("").parts
    if module[-1] == "__init__":
        module = module[:-1]
    if COLL in source.parents:
        code = "import " + ".".join(module)
    else:
        # A scene generator may reset the current Blender scene at import time.
        path = json.dumps(str(VENDOR / destination(source)), ensure_ascii=False)
        code = ("from importlib.util import spec_from_file_location; "
                f'print(spec_from_file_location("borrowed_script", {path}))')
    return f"PYTHONPATH={env} python3 -c {shlex.quote(code)}"


def read_manifest(path):
    if path.is_symlink():
        raise ValueError(f"refusing symlink: {path}")
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("files"), list) or not data["files"]:
        raise ValueError(f"invalid or empty manifest: {path}")
    seen = set()
    for f in data["files"]:
        if (not isinstance(f, dict) or not isinstance(f.get("source_relpath"), str)
                or not isinstance(f.get("dest_relpath"), str)
                or not isinstance(f.get("sha256"), str) or not re.fullmatch("[a-f0-9]{64}", f["sha256"])
                or type(f.get("bytes")) is not int or f["bytes"] < 0):
            raise ValueError(f"invalid manifest record: {f!r}")
        src, dst = f["source_relpath"], f["dest_relpath"]
        if (not src.startswith(("collections/", "samples/", "studies/private/"))
                or src.removeprefix("collections/") != dst
                or not (dst.endswith(".py") or companion_type(Path(dst)))
                or dst.casefold() == MANIFEST.casefold()
                or dst in seen):
            raise ValueError(f"invalid or duplicate pin: {dst!r}")
        safe_child(path.parent, dst)
        seen.add(dst)
    return data


def publish(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        try:
            tmp.write(content)
            tmp.close()
            os.replace(tmp.name, path)
        finally:
            Path(tmp.name).unlink(missing_ok=True)


def borrow(args):
    source = entry_source(args.entry) if args.entry else module_source(args.module)
    vendor = safe_child(args.dest.expanduser().resolve(), VENDOR.as_posix())
    manifest = safe_child(vendor, MANIFEST)
    revision = head()
    files, external, search = closure(source, allow_private=args.allow_private)
    records = {}
    history = []
    if manifest.exists():
        old = read_manifest(manifest)
        records = {f["dest_relpath"]: f for f in old["files"]}
        history = old.get("previous_borrows", [])
        history.append({k: v for k, v in old.items()
                        if k not in ("files", "previous_borrows", "external_requirements")})
        external = sorted(set(external).union(old["external_requirements"]))

    # Preflight the complete graph before replacing even one dependency.
    writes = {}
    pinned = []
    for src, content in sorted(files.items(), key=lambda item: destination(item[0]).as_posix()):
        name = destination(src).as_posix()
        if name.casefold() == MANIFEST.casefold():
            raise ValueError(f"reserved destination: {name}")
        target = safe_child(vendor, name)
        if target.exists() and not target.is_file():
            raise ValueError(f"not a regular file: {target}")
        if not target.exists() or target.read_bytes() != content:
            if target.exists() and not args.force:
                raise ValueError(f"refusing to overwrite modified {name} without --force")
            writes[target] = content
        pinned.append(name)
        records[name] = dict(source_relpath=src.relative_to(ROOT).as_posix(),
                             dest_relpath=name, sha256=digest(content), bytes=len(content))
    names = {records[p]["source_relpath"] for p in pinned}
    uncommitted = sorted(names - in_commit(revision, names))
    warnings = []
    if any(p.startswith("studies/private/") for p in records):
        warnings.append("Local only: studies/private scripts must stay out of releases and Git.")
    if COLL not in source.parents:
        warnings.append("Script may run on import. Hint inspects only. Host, media and dynamic inputs are not pinned.")
    if uncommitted:
        warnings.append("Not in source commit: " + ", ".join(uncommitted))
    data = dict(studio_lab_commit=revision, dirty=bool(git("status", "--porcelain")),
                borrowed_at=datetime.now(timezone.utc).isoformat(),
                requested={"entry": args.entry} if args.entry else {"module": args.module},
                note=args.note, pinned=pinned, previous_borrows=history,
                not_in_commit=uncommitted, warnings=warnings,
                files=[records[k] for k in sorted(records)],
                external_requirements=external, usage_hint=hint(source, search))
    encoded = (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode()
    for target, content in writes.items():
        publish(target, content)
    publish(manifest, encoded)
    print(f"Pinned {source.relative_to(ROOT)} ({len(files)} files, {len(records)} in project)")
    print(manifest)
    for warning in warnings:
        print("WARNING:", warning)
    print("External (including optional):", ", ".join(external) or "none detected")
    print(data["usage_hint"])
    return 0


def verify(args):
    manifest = args.manifest.expanduser()
    data = read_manifest(manifest)
    errors = 0
    for f in data["files"]:
        path = manifest.parent / f["dest_relpath"]
        try:
            content = path.read_bytes()
        except OSError as exc:
            print(f"MISSING or unreadable: {path} ({exc.strerror})")
        else:
            if digest(content) == f["sha256"] and len(content) == f["bytes"]:
                continue
            print(f"MODIFIED: {path}")
        errors += 1
    print(f"{'FAIL' if errors else 'PASS'}: {len(data['files'])} pinned files, {errors} errors")
    if args.check_upstream:
        # Compare to committed blobs even when this checkout has local edits.
        current = head()
        previous = data["studio_lab_commit"]
        change = "unchanged" if previous == current else f"changed from {previous}"
        print(f"Upstream HEAD {current} ({change}), last borrow dirty={data['dirty']}")
        tracked = in_commit(current, [f["source_relpath"] for f in data["files"]])
        for f in data["files"]:
            src = f["source_relpath"]
            if src not in tracked:
                state = "NOT IN HEAD"
            elif digest(git("cat-file", "blob", f"{current}:{src}")) != f["sha256"]:
                state = "DIFFERS FROM PIN"
            else:
                state = "MATCH"
            print(f"Upstream {state}: {src}")
    return int(bool(errors))


def check_bridge(_args):
    if not (lookup := os.getenv("VIDEO_STUDIO_LOOKUP")):
        print("SKIP: optional VIDEO_STUDIO_LOOKUP is unset")
        return 0
    script = Path(lookup).expanduser()
    configured = os.environ.get("STUDIO_LAB_ROOT")
    root = Path(configured).expanduser().resolve() if configured else ROOT
    print(f"STUDIO_LAB_ROOT={configured or '(unset)'}  probe={root}")
    if not script.is_file():
        print(f"SKIP: optional Video Studio lab_lookup.py absent: {script}")
        return 0
    if not (root / "collections/README.md").is_file():
        raise ValueError(f"missing Studio Lab collections/README.md under {root}")
    result = subprocess.run([sys.executable, "-I", "-X", "utf8", "-B", "-S", str(script),
                             "Studio Lab", "--limit", "1"], capture_output=True,
                            env=dict(os.environ, STUDIO_LAB_ROOT=str(root)), timeout=15)
    if result.returncode:
        raise ValueError(result.stderr.decode(errors="replace").strip())
    reply = json.loads(result.stdout)
    if reply.get("status") != "found" or len(reply.get("hits", [])) != 1:
        raise ValueError("lab_lookup.py did not return a Studio Lab index hit")
    match = reply["hits"][0]
    print(f"PASS: lab_lookup.py found {match['file']}:{match['line']}")
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(required=True)
    pin = commands.add_parser("borrow", allow_abbrev=False,
                              help="pin a module or an entry's first Python implementation")
    which = pin.add_mutually_exclusive_group(required=True)
    which.add_argument("--module", help="collections/audio/foley.py or audio.foley")
    which.add_argument("--entry", type=str.upper, help="T01..T42, as indexed")
    pin.add_argument("--dest", required=True, type=Path, help="project directory")
    pin.add_argument("--note", default="")
    pin.add_argument("--force", action="store_true", help="replace conflicting files in this closure")
    pin.add_argument("--allow-private", action="store_true",
                     help="permit studies/private/ sources for local use only, outside Git and releases")
    pin.set_defaults(run=borrow)
    check = commands.add_parser("verify", help="validate pinned files without modifying them")
    check.add_argument("--manifest", type=Path, required=True)
    check.add_argument("--check-upstream", action="store_true", help="also compare to Git HEAD (informational)")
    check.set_defaults(run=verify)
    bridge = commands.add_parser("check-bridge", help="probe optional Video Studio lookup read-only")
    bridge.set_defaults(run=check_bridge)
    args = parser.parse_args()
    try:
        return args.run(args)
    except (OSError, ValueError, SyntaxError, KeyError, subprocess.TimeoutExpired) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
