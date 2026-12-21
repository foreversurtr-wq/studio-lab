"""Offline R08 records, conservative release checks and preprocessing controls."""

import codecs
from dataclasses import dataclass, fields, replace
from datetime import date
import hashlib
import os
from pathlib import Path
import re
from typing import Mapping, NamedTuple, Optional, Tuple
from urllib.parse import unquote, urlsplit

import numpy as np


TARGETS = ("local_edit", "archive", "public_film", "client_sources", "public_repo")
_SHA = re.compile(r"[0-9a-fA-F]{64}")


@dataclass(frozen=True)
class DeliverableClearance:
    """A conditional review remains pending until explicitly revised to yes."""

    local_edit: str = "unknown"
    archive: str = "unknown"
    public_film: str = "unknown"
    client_sources: str = "unknown"
    public_repo: str = "unknown"
    condition_ref: Optional[str] = None

    def __post_init__(self):
        if self.condition_ref is not None and not isinstance(self.condition_ref, str):
            raise ValueError("condition_ref must be a public text reference")
        for target in TARGETS:
            status = getattr(self, target)
            if status not in ("yes", "conditional", "no", "unknown"):
                raise ValueError("Invalid clearance for " + target)
            if status == "conditional" and not (self.condition_ref or "").strip():
                raise ValueError("Conditional clearance needs condition_ref")


@dataclass(frozen=True)
class DerivationStep:
    """An edge into a new asset. Keep the complete, immutable input record."""

    source: "AssetCard"
    operation: str

    def __post_init__(self):
        if not isinstance(self.source, AssetCard) or not self.source.source_bytes_acquired:
            raise ValueError("Derivation needs an acquired source card")
        if not isinstance(self.operation, str) or not self.operation.strip():
            raise ValueError("Describe the operation, including any source range")


@dataclass(frozen=True)
class AssetCard:
    """One ID per representation. For a derivative, sha256 identifies its own bytes."""

    asset_id: str
    original_title: str
    author: str
    institution: str
    source_url: str
    object_id: str
    representation: str
    acquired_via: str
    verified_date: str
    license_id: str
    license_uri: str
    attribution_line: str
    changes_line: str
    source_bytes_acquired: bool
    sha256: Optional[str] = None
    clearance: DeliverableClearance = DeliverableClearance()
    derivation: Tuple[DerivationStep, ...] = ()
    version: Optional[str] = None
    # For extractable OFL fonts, name the bundled copyright/license notice
    # and record a human check of any Reserved Font Names.
    font_notice: Optional[str] = None
    reserved_font_names_checked: bool = False

    def __post_init__(self):
        for key in ("version", "font_notice"):
            value = getattr(self, key)
            if value is not None and (not isinstance(value, str) or not value.strip()):
                raise ValueError("Expected nonempty text for " + key)
        if type(self.reserved_font_names_checked) is not bool:
            raise ValueError("reserved_font_names_checked must be a bool")
        if type(self.source_bytes_acquired) is not bool:
            raise ValueError("source_bytes_acquired must be a bool")
        if self.source_bytes_acquired:
            if not isinstance(self.sha256, str) or not _SHA.fullmatch(self.sha256):
                raise ValueError("Acquired bytes require a 64-hex SHA-256")
        elif self.sha256 is not None:
            raise ValueError("A discovery record cannot have a SHA-256")
        if not isinstance(self.clearance, DeliverableClearance):
            raise ValueError("Expected a clearance matrix")
        for key in ("asset_id", "original_title", "author", "institution", "source_url",
                    "object_id", "representation", "acquired_via", "verified_date",
                    "license_id", "license_uri", "attribution_line", "changes_line"):
            value = getattr(self, key)
            if not isinstance(value, str):
                raise ValueError("Expected text for " + key)
        for key in ("asset_id", "object_id", "representation", "license_id"):
            if not getattr(self, key).strip():
                raise ValueError("Missing " + key)
        date.fromisoformat(self.verified_date)
        if not isinstance(self.derivation, tuple) or not all(
                isinstance(step, DerivationStep) for step in self.derivation):
            raise ValueError("derivation must be a tuple of DerivationStep")
        if any(self.asset_id == parent.asset_id for step in self.derivation
               for parent in step.source.lineage()):
            raise ValueError("A derivative must have its own asset_id")

    def lineage(self):
        yield self
        for step in self.derivation:
            yield from step.source.lineage()

    def derive(self, asset_id, representation, operation, sha256, *,
               clearance=DeliverableClearance()):
        """Preserve the source license, start a new review and record a single input."""
        return replace(self, asset_id=asset_id, representation=representation,
                       acquired_via="derived", changes_line=operation, sha256=sha256,
                       reserved_font_names_checked=False,
                       clearance=clearance, derivation=(DerivationStep(self, operation),))


@dataclass(frozen=True)
class ClearanceDecision:
    reasons: Tuple[str, ...]

    @property
    def allowed(self):
        return not self.reasons

    def __bool__(self):
        return self.allowed


def _license(label):
    # Deliberately narrow vocabulary. Never infer a grant from a website or marker.
    tag = re.sub(r"[-_\s]+", "-", label.strip().upper())
    if tag in ("CC0", "CC0-1.0"):
        return "CC0"
    if tag in ("OFL", "OFL-1.1", "SIL-OFL-1.1", "SIL-OPEN-FONT-LICENSE-1.1"):
        return "OFL"
    match = re.fullmatch(r"(?:CC-)?(BY(?:-NC)?(?:-ND|-SA)?)(?:-4\.0)?", tag)
    if match:
        return match.group(1)
    if tag in ("PIXABAY", "PIXABAY-CONTENT-LICENSE", "STOCK", "STOCK-LICENSE"):
        return "STOCK"
    return None


def _conflicts(parent, child):
    """Compare one edge. check_clearance visits every edge of every input."""
    if child == "CC0":
        return parent != "CC0"
    if parent == "OFL":
        return child != parent
    if not parent or not parent.startswith("BY"):
        return False
    # Keep SA and ND variants intact. BY and BY-NC must retain their terms.
    if parent.endswith(("-SA", "-ND")):
        return child != parent
    return not set(parent.split("-")).issubset((child or "").split("-"))


def _policy(card, target, commercial, adapted):
    status = getattr(card.clearance, target)
    if status != "yes":
        yield "clearance-" + status
    if not card.source_bytes_acquired:
        yield "bytes-not-acquired"

    license_id = _license(card.license_id)
    if any(_conflicts(_license(step.source.license_id), license_id)
           for step in card.derivation):
        yield "upstream-license-conflict"
    if not license_id:
        yield "no-recognized-grant"
        return
    # Check recognizable CC links too, including the public domain mark.
    try:
        uri = urlsplit(card.license_uri.strip().lower())
    except ValueError:
        yield "license-link-conflict"
        return
    host = (uri.hostname or "").removeprefix("www.")
    if host == "rightsstatements.org":
        yield "license-link-conflict"
    if host == "creativecommons.org":
        path = unquote(uri.path).strip("/")
        grant = re.match(r"licenses/([^/]+)/4\.0(?:/|$)", path)
        linked = _license(grant.group(1)) if grant else None
        if re.match(r"publicdomain/zero/1\.0(?:/|$)", path):
            linked = "CC0"
        if linked != license_id:
            yield "license-link-conflict"
    if license_id == "STOCK":
        if target in ("client_sources", "public_repo"):
            yield "stock-standalone"
        return
    if license_id == "CC0":
        return
    if license_id == "OFL":
        # Rasterized titles do not distribute the font software. Packed font
        # bytes are extractable, just like a standalone source font.
        if target in ("client_sources", "public_repo"):
            if not card.font_notice or not card.attribution_line.strip():
                yield "missing-ofl-notice"
            if not card.reserved_font_names_checked:
                yield "ofl-reserved-name-unchecked"
        return
    if "NC" in license_id and (commercial or target == "public_repo"):
        yield "noncommercial"
    if "ND" in license_id:
        if target == "public_film":
            yield "sync-is-adaptation"
        elif target in ("client_sources", "public_repo") and adapted:
            yield "shared-adaptation"
    if target in ("public_film", "client_sources", "public_repo"):
        if not all(s.strip() for s in (card.attribution_line, card.license_uri,
                                       card.changes_line)):
            yield "incomplete-credit"


def check_clearance(card, target, *, commercial=True, catalog=()):
    """Decide actual use. 'public_film' includes sync, source packages are extractable.

    catalog can include earlier records to detect ID reuse outside the input chain.
    An explicit yes is necessary on every input but cannot override policy.
    """
    if target not in TARGETS or type(commercial) is not bool:
        raise ValueError("Expected a known target and boolean commercial flag")
    reasons = []
    seen = {}
    for record in (*catalog, card):
        for item in record.lineage():
            if seen.setdefault(item.asset_id, item) != item:
                reasons.append("asset-id-conflict")
    for item in card.lineage():
        reasons.extend(_policy(item, target, commercial, bool(card.derivation)))
    return ClearanceDecision(tuple(dict.fromkeys(reasons)))


class Finding(NamedTuple):
    path: str
    code: str


@dataclass(frozen=True)
class PackageAudit:
    files_checked: int
    findings: Tuple[Finding, ...]

    @property
    def ok(self):
        return not self.findings

    def __bool__(self):
        return self.ok


# Paths in the candidate tree are distinct from, e.g., instructions mentioning
# a scratch directory. Never echo the contents of the offending metadata field.
_HOME = re.compile(r"(?:/(?:users|home)/|[a-z]:/+users/+)[^/\s]+", re.I)
_SECRET = re.compile(
    r"""(?ix)
    (?:(?:\b|_)(?:api[-_ ]?key|access[-_ ]?token|secret[-_ ]?key|client[-_ ]?secret|
         auth[-_ ]?token|authorization)["']?\s*[:=]\s*["']?[^\s"',}]+
    |\bbearer\s+[a-z0-9._~+/-]{8,}
    |\b(?:sk-[\w-]{12,}|gh[pousr]_\w{16,}|github_pat_\w{16,}|AKIA[A-Z0-9]{16}|AIza[\w-]{35}))
    """)
_MEDIA = frozenset("""
    .wav .mp3 .flac .aiff .aif .ogg .opus .m4a .aac .mid .midi .wma .caf .mka
    .mp4 .mov .webm .mkv .avi .mxf .m4v .mts .r3d .braw .mpg .mpeg
    .png .jpg .jpeg .gif .svg .tga .tif .tiff .exr .hdr .webp .heic .avif .bmp .dng
    .blend .psd .ai .pdf .glb .gltf .obj .fbx .abc .usd .usda .usdc .usdz .ply
    .ttf .otf .ttc .otc .woff .woff2 .cube .zip .tar .gz .7z .rar
""".split())


def _leaks(text, *, metadata=True):
    text = re.sub(r"\\u([0-9a-fA-F]{4})", lambda m: chr(int(m[1], 16)), text)
    text = unquote(text).replace("\\/", "/").replace("\\", "/")
    # Source pages can legitimately have a /users/ route. Keep checking URL
    # query parameters and file URIs, which can carry local paths.
    local = re.sub(r"""https?://[^\s"'<>?]+""", "", text, flags=re.I)
    if _HOME.search(local):
        yield "private-home-path"
    if metadata and re.search(r"""(?:^|[\s/"'=])(?:\.work|studies/private)/""", local, re.I):
        yield "private-reference"
    if _SECRET.search(text) or re.search(r"[?&]key=[^\s&]+", text, re.I):
        yield "possible-api-key"


def _metadata(card):
    for item in card.lineage():
        for field in fields(item):
            value = getattr(item, field.name)
            if isinstance(value, str):
                yield value
        yield item.clearance.condition_ref or ""
        for step in item.derivation:
            yield step.operation


def _scan_file(path):
    """Bind media to its bytes. Inspect text across chunk boundaries."""
    digest = hashlib.sha256()
    media = path.suffix.lower() in _MEDIA
    metadata = path.suffix.lower() in (".json", ".jsonl", ".yaml", ".yml", ".toml", ".csv", ".xml")
    decoder = codecs.getincrementaldecoder("utf-8")("surrogateescape")
    tail = ""
    codes = set()
    with path.open("rb") as stream:
        first = stream.read(65536)
        if first.startswith(b"version https://git-lfs.github.com/spec/"):
            codes.add("lfs-content-unverified")
        block = first
        while block:
            digest.update(block)
            text = decoder.decode(block)
            if re.search(r"[\x00-\x08\x0e-\x1f\udc80-\udcff]", text):
                media = True
                # Continue hashing opaque data, including unknown extensions.
                for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                    digest.update(chunk)
                break
            codes.update(_leaks(tail + text, metadata=metadata))
            tail = text[-512:]
            block = stream.read(65536)
        if decoder.decode(b"", final=True):
            media = True
    return media, digest.hexdigest(), codes


def _forbidden(path):
    parts = path.as_posix().lower().replace("\\", "/").split("/")
    return (".work" in parts or ".git" in parts or ".." in parts
            or any(a == "studies" and b == "private" for a, b in zip(parts, parts[1:])))


def packed_image_inventory(images):
    """Run on bpy.data.images in the host. Hash packed bytes, including each tile."""
    result = {}
    for image in images:
        for index, entry in enumerate(image.packed_files):
            name = f"{image.name_full}[{index}]"
            if name in result:
                raise ValueError("Ambiguous packed image name")
            result[name] = hashlib.sha256(entry.packed_file.data).hexdigest()
    return result


# Keep existing image card keys. Prefix other datablocks so a sound and a
# font with the same Blender name cannot satisfy each other's clearance.
PACKED_KINDS = {"packed_images": "", "packed_sounds": "sound:", "packed_fonts": "font:",
                "packed_volumes": "volume:", "packed_libraries": "library:"}
FONT_TYPES = {".ttf", ".otf", ".woff", ".woff2", ".ttc", ".otc"}
# https://openfontlicense.org/documents/OFL.txt, from PREAMBLE through the
# end of the disclaimer. Ignore punctuation, wrapping and capitalization.
_OFL_BODY_SHA256 = "e6d29e57fcc003cf1c181b5091bd3ee17dce2b2418414bbf11e7df8790adc053"


def _ofl_notice(text):
    header, _, terms = text.casefold().partition("preamble")
    if ("sil open font license" not in header or "1.1" not in header
            or not re.search(r"(?:copyright|©)\s+\S", header) or "<copyright holder>" in header):
        return False
    words = " ".join(re.findall(r"[a-z0-9]+", "preamble " + terms))
    return hashlib.sha256(words.encode("ascii")).hexdigest() == _OFL_BODY_SHA256


def packed_data_inventory(data):
    """Run on bpy.data in Blender. No unpacking, saving or external file reads."""
    result = {"packed_images": packed_image_inventory(data.images), "external_libraries": []}
    for kind in ("sounds", "fonts", "volumes", "libraries"):
        entries = result["packed_" + kind] = {}
        for block in getattr(data, kind):
            packed = block.packed_file
            if packed is None:
                if kind == "libraries":
                    result["external_libraries"].append(block.name_full)
                continue
            if block.name_full in entries:
                raise ValueError("Ambiguous packed datablock")
            entries[block.name_full] = hashlib.sha256(packed.data).hexdigest()
    # Blender can pack linked IDs independently of a library's PackedFile.
    # Opaque linked data and bake caches need separate inspection.
    for block in getattr(data, "all_ids", ()):
        if getattr(block, "is_linked_packed", False):
            raise ValueError("Packed linked ID requires inspection")
        if block.id_type not in {"IMAGE", "SOUND", "FONT", "VOLUME", "LIBRARY"} and (
                getattr(block, "packed_file", None) or getattr(block, "packed_files", None)):
            raise ValueError("Unsupported packed data")
    for obj in getattr(data, "objects", ()):
        for mod in obj.modifiers:
            if mod.type == "NODES":
                for bake in mod.bakes:
                    target = mod.bake_target if bake.bake_target == "INHERIT" else bake.bake_target
                    if target != "DISK":
                        raise ValueError("Packed geometry bake requires inspection")
    return result


def packed_entries(inventory):
    """Validate a complete snapshot and yield (card suffix, digest, category)."""
    if not isinstance(inventory, Mapping) or set(inventory) != set(PACKED_KINDS) | {"external_libraries"}:
        raise ValueError("Incomplete packed inventory")
    if not isinstance(inventory["external_libraries"], list):
        raise ValueError("Invalid library inventory")
    seen = set()
    for kind, prefix in PACKED_KINDS.items():
        entries = inventory[kind]
        if not isinstance(entries, Mapping):
            raise ValueError("Invalid packed inventory")
        for name, digest in entries.items():
            if (not isinstance(name, str) or not name.strip() or not isinstance(digest, str)
                    or not _SHA.fullmatch(digest) or prefix + name in seen):
                raise ValueError("Invalid or ambiguous packed entry")
            seen.add(prefix + name)
            yield prefix + name, digest.lower(), kind


def audit_public_package(root_or_paths, cards=None, *, packed_inventory=None):
    """Inspect a release directory, one file or explicit file paths, without Blender.

    Card keys are root-relative names (explicit list: paths as supplied).
    packed_inventory(path) must return a full packed_data_inventory snapshot.
    Card examples: project.blend::lamp[0], project.blend::sound:Bell,
    project.blend::font:Title and project.blend::volume:Fog.
    """
    cards = {os.fspath(name): card for name, card in (cards or {}).items()}
    findings = set()
    records = {}
    checked = 0
    notice_names = {item.font_notice for card in cards.values() for item in card.lineage()
                    if item.font_notice}
    notices = set()
    required = set()

    def verify(label, digest, *, font=False):
        card = cards.get(label)
        if not card:
            findings.add(Finding(label, "missing-card"))
            return
        for item in card.lineage():
            if records.setdefault(item.asset_id, item) != item:
                findings.add(Finding(label, "asset-id-conflict"))
            if _license(item.license_id) == "OFL":
                if not font:
                    findings.add(Finding(label, "ofl-non-font"))
                if item.font_notice:
                    required.add((label, item.font_notice))
        if not card.sha256 or card.sha256.lower() != digest:
            findings.add(Finding(label, "digest-mismatch"))
        for code in check_clearance(card, "public_repo").reasons:
            findings.add(Finding(label, code))

    def packed(path, label):
        if packed_inventory is None:
            findings.add(Finding(label, "missing-packed-inventory"))
            return
        try:
            inventory = packed_inventory(path)
            for name, digest, kind in packed_entries(inventory):
                leaks = list(_leaks(name))
                if leaks:
                    findings.update(Finding(label, code) for code in leaks)
                    continue
                verify(label + "::" + name, digest, font=kind == "packed_fonts")
            if inventory["external_libraries"]:
                findings.add(Finding(label, "unverified-external-libraries"))
            if inventory["packed_libraries"]:
                findings.add(Finding(label, "unverified-packed-library"))
        except Exception:
            # Untrusted inspector output or a failed subprocess must block release.
            findings.add(Finding(label, "invalid-packed-inventory"))

    def visit(path, label, *, tree=False):
        nonlocal checked
        if _forbidden(path):
            findings.add(Finding(label, "forbidden-path"))
            return
        # Tree walks check each component on descent. Explicit paths can skip
        # a symlinked parent, so inspect their ancestors as well.
        if path.is_symlink() or (not tree and any(p.is_symlink() for p in path.parents)):
            findings.add(Finding(label, "symlink"))
            return
        try:
            if path.is_dir():
                for child in sorted(path.iterdir()):
                    visit(child, (Path(label) / child.name).as_posix(), tree=tree)
                return
            if not path.is_file():
                findings.add(Finding(label, "unreadable"))
                return
            media, digest, codes = _scan_file(path)
            if label in notice_names and not media:
                # Only inspect notice files visited inside the candidate package.
                if _ofl_notice(path.read_text(encoding="utf-8")):
                    notices.add(label)
        except OSError:
            findings.add(Finding(label, "unreadable"))
            return
        checked += 1
        findings.update(Finding(label, code) for code in codes)
        if media or label in cards:
            verify(label, digest, font=path.suffix.lower() in FONT_TYPES)
        if path.suffix.lower() == ".blend":
            packed(path, label)

    for name, card in cards.items():
        for field in _metadata(card):
            findings.update(Finding(name, code) for code in _leaks(field))
    if isinstance(root_or_paths, (str, os.PathLike)):
        root = Path(root_or_paths)
        visit(root, "." if root.is_dir() else root.name, tree=True)
    else:
        for path in root_or_paths:
            visit(Path(path), os.fspath(path))
    for label, notice in required:
        if notice not in notices:
            findings.add(Finding(label, "missing-ofl-notice"))
    return PackageAudit(checked, tuple(sorted(findings)))


def clap_repeatpad_equivalence():
    """R08 §5 A. Compare the samples entering the encoder, without a model."""
    impulse = np.zeros(12000, dtype=np.int16)
    impulse[2400] = 16384
    repeated = np.concatenate([impulse] * 40)

    def repeatpad(samples, size=480000):
        copies, pad = divmod(size, len(samples))
        return np.pad(np.tile(samples, copies), (0, pad))

    a, b = repeatpad(impulse), repeatpad(repeated)
    diff = np.abs(a.astype(np.int32) - b)
    return dict(original_counts=(int(np.count_nonzero(impulse)), int(np.count_nonzero(repeated))),
                padded_counts=(int(np.count_nonzero(a)), int(np.count_nonzero(b))),
                samples=len(a), diff_samples=int(np.count_nonzero(diff)),
                max_abs_diff=float(diff.max()))


def window_miss_probability():
    """R08 §5 B. Enumerate uniform integer starts for half-open windows."""
    total, window, event = 20 * 48000, 10 * 48000, int(19.5 * 48000)
    starts = np.arange(total - window + 1)
    hits = int(np.count_nonzero((starts <= event) & (event < starts + window)))
    n = len(starts)
    return dict(event=event, hits=hits, starts=n, hit_probability=hits / n,
                miss_probability=(n - hits) / n)


def grayscale_phash_collision():
    """R08 §5 C. Compare the 8-bit L inputs before any resizing or DCT."""
    y, x = np.ogrid[:32, :32]
    disk = (x - 16)**2 + (y - 16)**2 <= 9**2
    a = np.full((32, 32, 3), 30, dtype=np.uint8)
    b = a.copy()
    a[disk], b[disk] = (255, 0, 0), (76, 76, 76)

    def grayscale(rgb):
        # Pillow RGB -> L fixed-point Rec.601 coefficients and nearest rounding.
        return (rgb.astype(np.int32) @ [19595, 38470, 7471] + 32768) >> 16

    return dict(pixels=disk.size, rgb_diff_pixels=int(np.any(a != b, axis=-1).sum()),
                gray_diff_pixels=int(np.count_nonzero(grayscale(a) != grayscale(b))),
                red_luma=int(grayscale(a)[16, 16]))
