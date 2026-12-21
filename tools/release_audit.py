#!/usr/bin/env python3
"""Audit Git-tracked files and public bundles (R08 and P05).

Default PASS checks the candidate and a temporary public bundle. --strict
alone requires clearance of the entire checkout. --stage-public DIR writes
only a strictly audited public subset to a new directory. Add --from-head
to stage the committed tree instead of working-tree bytes.
Each cards/*.json maps repo-relative paths or .blend::datablock keys to R08
records. Recheck the registered SHA-bound inventories with background Blender
(set BLENDER_BIN if needed). No auto-execution, unpacking or scene saves.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import zlib
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "collections"))
from runtime import find_blender, find_blender_python, find_tool
from assets import rights
from post.color_audit import inspect_exr_header

CARD_DIR = Path("collections/assets/cards")
ORIGINALS = CARD_DIR / "studio_lab_originals.json"
MASTERS = {"samples/lotus/rig/LOTUS.blend", "samples/lotus/preview/荷灯.mp4"}
PENDING = "LicenseRef-StudioLab-Pending"
LICENSE = Path("LICENSE")
# SHA-256 of the v0.1.0 MIT notice including the copyright line, whitespace folded.
MIT_NOTICE = "49de51b3b8d74db2df71ccad78c5a3753b933510fd00318036d497b4f9ff3438"
CATALOGS = {"catalog.md", "图书馆.html", "审片台.html"}
METADATA = {".json", ".jsonl", ".yaml", ".yml", ".csv", ".toml", ".xml"}


NONPUBLIC = MASTERS | CATALOGS | {
    "AGENTS.md", "studies/更新01-02.md", "studies/生产复审.md",
    "tools/ingest.py", "tools/catalog.py", "tools/demos.py", "tools/demos.js",
    "tools/reader.html.in", "tools/skill_bridge_bench.py", "samples/lotus/荷灯调光台.html",
}
TEXT = {".md", ".py", ".html", ".js", ".json", ".yml", ".yaml", ".toml", ".txt"}
HOME_PATH = re.compile(rb"/(?:Users|home)/[A-Za-z0-9._-]+|(?i:[A-Za-z]:\\Users\\[A-Za-z0-9._-]+)")
PERSONAL = re.compile(
    HOME_PATH.pattern.decode("ascii") + r"|(?i:@(?:gmail|outlook|qq|163|icloud)\.com)|[.]agents/skills"
)
# Inline links, images and reference definitions. Ignore quoted examples in code.
LINK = re.compile(
    r"(?:\]\(\s*|^ {0,3}\[[^\]\n]+\]:\s*)(?:<([^>\n]+)>|((?:[^\s()]|\([^()\n]*\))+))", re.M)
CODE = re.compile(r"^ {0,3}(`{3,}|~{3,})[^\n]*\n.*?^ {0,3}\1[ \t]*$|`[^`\n]*`", re.M | re.S)


def markdown_targets(text):
    for match in LINK.finditer(CODE.sub("", text)):
        url = match[1] or match[2]
        if url.startswith("//") or re.match(r"^(?:https?|mailto|tel|ftp):", url, re.I):
            continue
        path = unquote(re.split(r"[?#]", url, 1)[0]).replace("\\", "/")
        if path:
            yield path


def valid_link(source, target, files, directories):
    # Resolve against the export inventory only, never the parent checkout.
    if target.startswith("/") or re.match(r"^[\w+.-]+:", target):
        return False
    parts = list(Path(source).parent.parts)
    for part in target.split("/"):
        if part == "..":
            if not parts:
                return False
            parts.pop()
        elif part and part != ".":
            parts.append(part)
    name = "/".join(parts) or "."
    return name in directories or (not target.endswith("/") and name in files)


def extra_denylist():
    """Read optional external rules without exposing their contents in reports."""
    value = os.getenv("STUDIO_LAB_EXTRA_DENYLIST")
    if value is None:
        return ()
    lines = Path(value).expanduser().read_text(encoding="utf-8").splitlines()
    try:
        return tuple(re.compile(rule) for line in lines
                     if (rule := line.strip()) and not rule.startswith("#"))
    except (re.error, OverflowError, RecursionError):
        raise ValueError("Invalid STUDIO_LAB_EXTRA_DENYLIST") from None


class ZstdUnavailable(OSError):
    """No decoder was found in the current environment."""


def _zstd_frames(data):
    # Blender can concatenate frames. A single decompress() can miss later ones.
    import zstandard
    decoder = zstandard.ZstdDecompressor()
    chunks = []
    while data:
        frame = decoder.decompressobj()
        try:
            chunks.append(frame.decompress(data))
        except zstandard.ZstdError as exc:
            raise OSError("Invalid zstd frame") from exc
        if not frame.eof:
            raise OSError("Incomplete zstd frame")
        data = frame.unused_data
    return b"".join(chunks)


def _unzstd(data):
    try:
        return _zstd_frames(data)
    except ImportError:
        pass
    binary = shutil.which("zstd") or find_tool("zstd")
    if shutil.which(binary):
        command = [binary, "-dc"]
    elif python := find_blender_python():
        # Use the same multi-frame decoder in Blender's isolated Python.
        script = (
            "import sys\n"
            "try: import zstandard\n"
            "except ImportError: sys.exit(3)\n"
            "sys.path.insert(0, sys.argv[1])\n"
            "from release_audit import _zstd_frames\n"
            "sys.stdout.buffer.write(_zstd_frames(sys.stdin.buffer.read()))"
        )
        command = [python, "-I", "-B", "-c", script, str(ROOT / "tools")]
    else:
        raise ZstdUnavailable("No zstd decoder")
    try:
        return subprocess.check_output(command, input=data, stderr=subprocess.PIPE, timeout=60)
    except subprocess.CalledProcessError as exc:
        if command[1] == "-I" and exc.returncode == 3:
            raise ZstdUnavailable("No zstd decoder") from None
        raise OSError("Cannot decompress zstd") from exc
    except subprocess.TimeoutExpired as exc:
        raise OSError("zstd decoder timed out") from exc


def _blend_bytes(path):
    data = path.read_bytes()
    if data.startswith(b"\x1f\x8b"):
        try:
            data = gzip.decompress(data)
        except (EOFError, zlib.error) as exc:
            raise OSError("Invalid gzip stream") from exc
    elif data.startswith(b"\x28\xb5\x2f\xfd"):
        data = _unzstd(data)
    if not data.startswith(b"BLENDER"):
        raise OSError("Unknown Blender format")
    return data


def hygiene(paths, unsafe):
    try:
        patterns = (PERSONAL, *extra_denylist())
    except (OSError, ValueError):
        yield rights.Finding(".", "invalid-extra-denylist")
        return
    files = set(paths) - unsafe
    directories = {p.as_posix() for name in files for p in Path(name).parents}
    for name in files:
        if not public_path(name):
            yield rights.Finding(name, "non-public-path")
            continue
        path = Path(name)
        suffix = path.suffix.lower()
        if suffix == ".blend":
            try:
                raw = _blend_bytes(path)
            except OSError:
                yield rights.Finding(name, "blend-decompression-failed")
                continue
            if HOME_PATH.search(raw):
                yield rights.Finding(name, "private-home-path")
            text = raw.decode("utf-8", errors="replace")
        elif suffix in TEXT:
            try:
                text = path.read_text(encoding="utf-8")
            except (ValueError, OSError):
                yield rights.Finding(name, "unreadable-text")
                continue
        else:
            continue
        if any(pattern.search(text) for pattern in patterns):
            yield rights.Finding(name, "personal-trace")
        if suffix == ".md" and any(
                not valid_link(name, target, files, directories) for target in markdown_targets(text)):
            yield rights.Finding(name, "broken-local-link")


def unique_object(pairs):
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError("Duplicate JSON key")
    return data


def asset_card(record):
    fields = dict(record)
    fields["clearance"] = rights.DeliverableClearance(**fields["clearance"])
    fields["derivation"] = tuple(
        rights.DerivationStep(asset_card(step["source"]), step["operation"])
        for step in fields.get("derivation", ())
    )
    return rights.AssetCard(**fields)


def inspect_blend(path):
    """Open only a digest-verified file. Never publish Blender output or paths."""
    binary = find_blender() or "blender"
    marker = "R08_INVENTORY="
    expr = ("import sys,bpy,json; sys.dont_write_bytecode=True; "
            f"sys.path.insert(0, {str(ROOT / 'collections/assets')!r}); import rights; "
            f"print({marker!r} + json.dumps(rights.packed_data_inventory(bpy.data)))")
    output = subprocess.check_output(
        [binary, "--factory-startup", "--disable-autoexec", "-b", str(path.resolve()),
         "--python-exit-code", "1", "--python-expr", expr],
        stderr=subprocess.PIPE, timeout=60, text=True)
    line, = [s for s in output.splitlines() if s.startswith(marker)]
    return json.loads(line[len(marker):], object_pairs_hook=unique_object)


def load_cards(sources, tracked, findings):
    cards, inventories, withheld, embedded, mit = {}, {}, set(), set(), set()
    notice_ok = (str(LICENSE) in tracked and not LICENSE.is_symlink() and LICENSE.is_file()
                 and hashlib.sha256(b" ".join(LICENSE.read_bytes().split())).hexdigest() == MIT_NOTICE)
    if ORIGINALS in sources and not notice_ok:
        findings.add(rights.Finding(str(LICENSE), "missing-or-invalid-mit-notice"))
    for path in sources:
        try:
            records = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_object)
            if not isinstance(records, dict):
                raise ValueError
        except (OSError, ValueError, RecursionError):
            findings.add(rights.Finding(str(path), "invalid-card-manifest"))
            continue
        for name, fields in records.items():
            # Avoid echoing untrusted labels from malformed manifests.
            label = name if name in tracked else str(path)
            if name in cards:
                findings.add(rights.Finding(label, "duplicate-card"))
                continue
            if not isinstance(fields, dict):
                findings.add(rights.Finding(label, "invalid-card"))
                continue
            master = name in MASTERS
            if fields.pop("protected_master", False) is not master:
                findings.add(rights.Finding(label, "incorrect-master-flag"))
            if name.lower().endswith(".blend") and name in tracked:
                inventory = {k: fields.pop(k, None) for k in (*rights.PACKED_KINDS, "external_libraries")}
                try:
                    entries = list(rights.packed_entries(inventory))
                except ValueError:
                    findings.add(rights.Finding(name, "missing-packed-inventory"))
                else:
                    inventories[name] = inventory
                    embedded.update(name + "::" + key for key, _, _ in entries)
            try:
                card = cards[name] = asset_card(fields)
            except (KeyError, TypeError, ValueError, RecursionError):
                findings.add(rights.Finding(label, "invalid-card"))
                continue
            review = card.clearance
            if master and (review.local_edit, review.client_sources, review.public_repo) != ("no",) * 3:
                findings.add(rights.Finding(name, "invalid-master-clearance"))
            if path == ORIGINALS:
                original = (name in tracked and card.object_id == name and card.source_bytes_acquired
                            and card.institution == "Studio Lab" and not card.derivation)
                if (original and master and card.license_id == PENDING and not card.license_uri
                        and review.public_repo == "no" and (review.condition_ref or "").strip()):
                    withheld.add(name)
                elif (original and not master and notice_ok and card.license_id == "MIT"
                      and card.license_uri == str(LICENSE) and card.attribution_line.strip()
                      and card.changes_line.strip() and all(getattr(review, t) == "yes" for t in rights.TARGETS)):
                    mit.add(name)
                else:
                    findings.add(rights.Finding(label, "invalid-original-grant"))
    for name in cards.keys() - tracked - embedded:
        findings.add(rights.Finding(str(CARD_DIR), "orphan-card"))
        del cards[name]
    return cards, inventories, withheld, mit


# R08 also checks home paths, provider tokens, API keys and authorization headers.
_CREDENTIAL = re.compile(
    r"""(?ix)(?:\b|_)(?:password|passwd|credentials?|authorization|(?:client[-_ ]?)?secret|
        (?:api|secret|private)[-_ ]?key|(?:(?:api|auth|access|refresh|bearer)[-_ ]?)?token)
        ["']?\s*[:=]\s*(?:["']\s*)?[^\s"',}\]]+
        |://[^/\s:@]+:[^/\s@]+@|-----BEGIN [A-Z ]*PRIVATE KEY-----"""
)
_PRIVATE_REF = re.compile(
    r"(?<![\w.])(?:(?:\.work|(?:studies/)?private)/|studio-lab-(?:[a-z]+-)?handoff\.md\b)", re.I)


def check_metadata(path):
    text = path.read_text(encoding="utf-8")
    if path.suffix.lower() == ".json":
        # Decode escaped keys and values before checking credential assignments.
        text = json.dumps(json.loads(text, object_pairs_hook=unique_object), ensure_ascii=False)
    text = unquote(text)
    if path.parent == Path(".github/workflows") and path.suffix in {".yaml", ".yml"}:
        # These literal Actions settings never carry credential values.
        text = re.sub(r"(?m)^[ \t]*(?:persist-credentials: false|id-token: write)[ \t]*$", "", text)
    if _CREDENTIAL.search(text):
        return "possible-credential"
    if _PRIVATE_REF.search(text.replace("\\", "/")):
        return "private-reference"
    return None


def check_exr(path):
    header = inspect_exr_header(path)
    channels = [kind for part in header["parts"] for kind in part["channels"].values()]
    if header["deep"]:
        raise ValueError("Deep EXR")
    if not channels or set(channels) != {"FLOAT"}:
        raise ValueError("Expected FLOAT channels in every part")
    return len(channels)


def repo_paths():
    raw = subprocess.check_output(["git", "ls-files", "-z"], stderr=subprocess.PIPE)
    paths = [os.fsdecode(p) for p in raw.split(b"\0") if p]
    if not paths or len(paths) != len(set(paths)):
        raise ValueError("Empty or unmerged index")
    return paths


def head_blobs():
    """Pin paths, modes and blob IDs together, even if HEAD moves during export."""
    raw = subprocess.check_output(["git", "ls-tree", "-r", "-z", "HEAD"], stderr=subprocess.PIPE)
    blobs = {}
    for entry in raw.split(b"\0"):
        if not entry:
            continue
        header, path = entry.split(b"\t", 1)
        mode, kind, oid = header.split()
        name = os.fsdecode(path)
        if public_path(name) and (kind != b"blob" or mode not in (b"100644", b"100755")):
            raise ValueError("Expected regular files in public tree")
        blobs[name] = (mode, oid)
    return blobs


def audit(*, inspector=inspect_blend, paths=None, strict=False):
    if paths is None:
        paths = repo_paths()
    else:
        paths = list(paths)
    tracked = set(paths)
    sources = sorted(CARD_DIR.glob("*.json"))
    if any(not p.is_file() or p.is_symlink() or any(parent.is_symlink() for parent in p.parents)
           for p in sources):
        raise ValueError("Invalid card source")
    findings = set()
    cards, inventories, withheld, mit = load_cards(sources, tracked, findings)

    # Never let directory entries (e.g. submodules) trigger a recursive scan
    # of files outside the index. R08 rejects symlinks and forbidden paths.
    if any(Path(name).is_dir() for name in paths):
        raise ValueError("Expected tracked files")
    report = rights.audit_public_package(
        paths, cards, packed_inventory=lambda path: inventories[path.as_posix()])
    # Include new card manifests in privacy checks even before git add.
    extra = [p.as_posix() for p in sources if p.as_posix() not in tracked]
    findings.update(report.findings)
    if extra:
        findings.update(rights.audit_public_package(extra).findings)
    if report.files_checked != len(paths):
        findings.add(rights.Finding(".", "incomplete-scan"))

    private = {prefix: sum(name.startswith(prefix) for name in paths)
               for prefix in ("studies/private/", ".work/")}
    exrs = {}
    unsafe = {f.path for f in findings if f.code in ("symlink", "forbidden-path", "unreadable")}
    if strict:
        findings.update(hygiene(paths, unsafe))
    unverified = unsafe | {f.path for f in findings if f.code in ("digest-mismatch", "lfs-content-unverified")}
    # Compare each category independently so even a plausible empty declaration
    # cannot hide packed data. A missing or failed inspector blocks the gate.
    for name, declared in inventories.items():
        if name in unverified or name not in cards:
            continue
        try:
            actual = inspector(Path(name))
            list(rights.packed_entries(actual))
        except (OSError, subprocess.SubprocessError, ValueError):
            findings.add(rights.Finding(name, "blend-inspection-failed"))
            continue
        for kind in declared:
            if declared[kind] != actual[kind]:
                findings.add(rights.Finding(name, kind.replace("_", "-") + "-mismatch"))
    for name in paths + extra:
        if name in unsafe:
            continue
        path = Path(name)
        suffix = path.suffix.lower()
        if suffix == ".exr":
            try:
                exrs[name] = check_exr(path)
            except (OSError, ValueError) as exc:
                code = "deep-exr" if str(exc).startswith("Deep EXR") else "invalid-or-nonfloat-exr"
                findings.add(rights.Finding(name, code))
        elif suffix in METADATA or "manifest" in path.stem.lower():
            try:
                code = check_metadata(path)
            except (OSError, ValueError, RecursionError):
                code = "invalid-metadata"
            if code:
                findings.add(rights.Finding(name, code))

    # Only expected rights decisions for withheld originals are exclusions.
    exclusions, errors = {}, []
    for name, code in sorted(findings):
        # The generic R08 vocabulary has no MIT entry. Resolve only that
        # decision for validated originals. All byte and lineage checks stand.
        if name in mit and code == "no-recognized-grant":
            continue
        if name in withheld and code in ("clearance-no", "no-recognized-grant"):
            exclusions.setdefault(name, []).append(code)
        else:
            errors.append({"path": name, "code": code})
    counts = {kind: {k: len(v[kind]) for k, v in inventories.items()}
              for kind in (*rights.PACKED_KINDS, "external_libraries")}
    pending = sum(card.clearance.public_repo == "conditional" for card in cards.values())
    return dict(tracked=len(paths), checked=report.files_checked, private_tracked=private,
                cards=len(cards), **counts,
                exr_float_channels=exrs, protected_masters=sorted(MASTERS & tracked),
                mit_originals=len(mit), pending=pending,
                exclusions=exclusions, errors=errors, release_ready=not (errors or exclusions))


def public_path(name):
    path = Path(name)
    return (not path.is_absolute() and ".." not in path.parts
            and path.as_posix() not in NONPUBLIC and path.name not in CATALOGS
            and path.parts[:2] != ("studies", "private")
            and not {".git", ".work", "candidates"}.intersection(path.parts))


def bundle_files(root):
    """Enumerate the actual output, including hidden and unexpected files."""
    for child in root.iterdir():
        if child.is_symlink() or not public_path(child.as_posix()):
            raise ValueError("Forbidden bundle entry")
        if child.is_dir():
            yield from bundle_files(child)
        else:
            yield child.as_posix()


def stage_public(paths=None, destination=None, *, from_head=False):
    """Export only eligible files. Publish after a fresh disk audit."""
    if destination is not None:
        if destination.exists() or destination.is_symlink():
            raise FileExistsError
        destination.parent.mkdir(parents=True, exist_ok=True)
    blobs = head_blobs() if from_head else None
    if blobs is not None:
        paths = list(blobs)
    elif paths is None:
        paths = repo_paths()
    expected = {name for name in paths if public_path(name)}
    if not {str(LICENSE), ORIGINALS.as_posix()} <= expected:
        raise ValueError("Incomplete public inputs")
    with tempfile.TemporaryDirectory(dir=destination.parent if destination else None) as scratch:
        tree = Path(scratch) / "public"
        tree.mkdir()
        for name in sorted(expected):
            src = Path(name)
            if src.is_absolute() or ".." in src.parts:
                raise ValueError("Unsafe source path")
            target = tree / src
            target.parent.mkdir(parents=True, exist_ok=True)
            if blobs is not None:
                mode, oid = blobs[name]
                try:
                    out = target.open("xb")
                except FileExistsError as exc:
                    raise ValueError(f"Case-colliding path in HEAD: {name}") from exc
                with out:
                    subprocess.run(["git", "cat-file", "blob", oid], stdout=out,
                                   stderr=subprocess.PIPE, check=True)
                if mode == b"100755":
                    target.chmod(0o755)
            else:
                if src.is_symlink() or any(p.is_symlink() for p in src.parents) or not src.is_file():
                    raise ValueError("Unsafe source path")
                if src == ORIGINALS:
                    shutil.copyfile(src, target)
                else:
                    shutil.copy(src, target)
            if src == ORIGINALS:
                records = json.loads(target.read_text(encoding="utf-8"), object_pairs_hook=unique_object)
                if not isinstance(records, dict):
                    raise ValueError("Invalid originals")
                for master in MASTERS:
                    records.pop(master, None)
                target.write_text(json.dumps(records, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

        # R08 keys are relative to the package root. Do not consult the
        # checkout index or its card files when checking the resulting bytes.
        previous = Path.cwd()
        os.chdir(tree)
        try:
            actual = sorted(bundle_files(Path(".")))
            if set(actual) != expected:
                raise ValueError("Bundle inventory mismatch")
            result = audit(paths=actual, strict=True)
            result["repo_masters_excluded"] = len(MASTERS.intersection(paths).difference(actual))
        finally:
            os.chdir(previous)
        if destination is not None and result["release_ready"]:
            tree.rename(destination)
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="include per-file results")
    parser.add_argument("--strict", action="store_true", help="fail on any exclusion too")
    parser.add_argument("--stage-public", type=Path, metavar="DIR",
                        help="strictly audit and export a public bundle to a new directory")
    parser.add_argument("--from-head", action="store_true",
                        help="stage committed HEAD bytes, ignoring the index and working tree")
    args = parser.parse_args()
    if args.from_head and args.stage_public is None:
        parser.error("--from-head requires --stage-public DIR")
    destination = args.stage_public.absolute() if args.stage_public is not None else None
    strict = args.strict or destination is not None
    # Preserve a relative external rules path when the audit enters the bundle.
    if rules := os.getenv("STUDIO_LAB_EXTRA_DENYLIST"):
        os.environ["STUDIO_LAB_EXTRA_DENYLIST"] = str(Path(rules).expanduser().absolute())
    os.chdir(ROOT)
    try:
        if destination is not None:
            result = stage_public(destination=destination, from_head=args.from_head)
            result["public_bundle_ready"] = result["release_ready"]
        else:
            archive = not Path(".git").exists()
            paths = sorted(bundle_files(Path("."))) if archive else repo_paths()
            result = audit(paths=paths, strict=strict or archive)
            result["public_bundle_ready"] = False
            result["repo_masters_excluded"] = len(MASTERS.intersection(result["exclusions"]))
            if archive:
                result["public_bundle_ready"] = result["release_ready"]
            elif not result["errors"]:
                bundle = stage_public(paths)
                result["public_bundle_ready"] = bundle["release_ready"]
                if not bundle["release_ready"]:
                    result["errors"].extend(bundle["errors"])
                    result["release_ready"] = False
    except FileExistsError:
        result = dict(release_ready=False, public_bundle_ready=False,
                      errors=[dict(path=".", code="stage-destination-exists")])
    except (OSError, subprocess.CalledProcessError, ValueError, RecursionError):
        # Do not echo untrusted metadata or absolute checkout paths on failure.
        result = dict(release_ready=False, public_bundle_ready=False,
                      errors=[dict(path=".", code="invalid-index-card-or-bundle-path")])
    ok = result["public_bundle_ready"] and (result["release_ready"] if strict else not result["errors"])
    status = "PASS" if ok else "FAIL"
    if args.json:
        print(json.dumps(dict(status=status, strict=strict, **result), ensure_ascii=False, sort_keys=True))
    else:
        if strict:
            for name, reasons in result.get("exclusions", {}).items():
                print(f"EXCLUDE {name}  {','.join(reasons)}")
        for finding in result["errors"]:
            print(f"{finding['path']}  {finding['code']}")
        if "tracked" in result:
            scope = "public strict" if destination else ("strict" if strict else "candidate")
            print(f"{status} {scope} checked={result['checked']}/{result['tracked']} cards={result['cards']} "
                  f"flat_FLOAT_EXR={len(result['exr_float_channels'])} private={sum(result['private_tracked'].values())} "
                  f"pending={result['pending']} masters={len(result['protected_masters'])} "
                  f"excluded={len(result['exclusions'])} errors={len(result['errors'])} "
                  f"mit_originals={result['mit_originals']} repo_masters_excluded={result['repo_masters_excluded']} "
                  f"public_bundle_ready={str(result['public_bundle_ready']).lower()} "
                  f"release_ready={str(result['release_ready']).lower()}")
        else:
            print(status)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
