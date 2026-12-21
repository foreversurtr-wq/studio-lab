"""Make a Key or Konbini --recorded-dir from producer-reviewed local takes.

Run with TAKES.json OUTPUT. Each list entry supplies wav_path (relative to
the JSON file) and the keyword arguments to ingest_recorded_take.
"""
from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass, field
from datetime import date
import hashlib
import json
import math
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import wave

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE.parent / "audio")]
from assets import rights
import foley_lib as lib

RATE = lib.RATE
KEY = {"placement", "release", "thread_cut", "pickup", "Room", "Rain"}
KONBINI = {"door_chime", "footstep", "glass_slide", "can_clink", "tag"}
ALIASES = {"chime": "door_chime", "footsteps": "footstep", "door_slide": "glass_slide"}


def _text(name, value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Missing {name}")
    return value.strip()


def _contact(signal):
    """Find the leading edge of the first strong attack, even before a louder ring."""
    level = np.abs(signal)
    if signal.ndim == 2:
        level = level.max(axis=1)  # do not cancel opposite-polarity channels
    # At every sample compare the coming 1 ms to the preceding 4 ms.
    # Padding the energy integral keeps short takes and end transients valid.
    w = RATE // 1000
    energy = np.cumsum(np.pad(level * level, (4 * w + 1, w - 1)))
    split = energy[4 * w:-w]
    ahead = np.sqrt((energy[5 * w:] - split) / w)
    behind = np.sqrt((split - energy[:-5 * w]) / (4 * w))
    # Keep a peak path for very short clicks that the 1 ms RMS dilutes.
    attack = np.maximum(ahead, .5 * level) - 4 * behind
    # A rising window sees an attack up to w-1 samples early. Refine the
    # envelope peak against the local noise floor on the original waveform.
    first = int(np.argmax(attack >= .25 * attack.max()))
    peak = first + int(attack[first:first + w].argmax())
    threshold = max(6 * behind[first], .04 * ahead[peak])
    edges = np.flatnonzero(level[first:peak + w] > threshold)
    return first + int(edges[0]) if len(edges) else peak


@dataclass(frozen=True)
class RecordedTake:
    """Keep the actual measured bytes until packing, even if the source changes."""

    card: rights.AssetCard
    event_name: str
    material: str
    action: str
    contact_offset_samples: int
    contact_method: str
    samples: int
    channels: int
    peak_dbfs: float
    rms_dbfs: float
    data: bytes = field(repr=False)

    def manifest_row(self):
        return dict(file=f"take-{self.event_name}.wav", asset_id=self.card.asset_id,
                    source_kind="recorded", cleared=True, verified=True,
                    license_id=self.card.license_id, provenance=self.card.acquired_via,
                    sha256=self.card.sha256, material=self.material, action=self.action,
                    contact_offset_samples=self.contact_offset_samples,
                    contact_method=self.contact_method, rate=RATE, samples=self.samples,
                    channels=self.channels, duration_s=self.samples / RATE,
                    peak_dbfs=self.peak_dbfs, rms_dbfs=self.rms_dbfs, nonfinite_samples=0)


def _check_card(card):
    for target in ("public_film", "public_repo"):
        decision = rights.check_clearance(card, target)
        if not decision:
            raise ValueError(f"{target}: {', '.join(decision.reasons)}")


def ingest_recorded_take(wav_path, *, asset_id, event_name, material, action, author,
                         source_url, license_uri, license_id=None, provenance=None,
                         contact_offset_samples=None, clearance=None, original_title=None,
                         verified_date=None) -> RecordedTake:
    """Ingest one unchanged WAV. By default submission declares producer approval
    for public_film and public_repo only. An explicit R08 matrix takes precedence.
    """
    asset_id = _text("asset_id", asset_id)
    name = _text("event_name", event_name)
    cue = ALIASES.get(name, name)
    if cue not in KEY | KONBINI:
        raise ValueError("Unknown recorded event_name")
    author = _text("author", author)
    material = _text("material", material)
    action = _text("action", action)
    provenance = _text("provenance", provenance)
    source_url = _text("source_url", source_url)
    license_id = _text("license_id", license_id)
    license_uri = _text("license_uri", license_uri)
    title = asset_id if original_title is None else _text("original_title", original_title)
    if clearance is None:
        clearance = rights.DeliverableClearance(public_film="yes", public_repo="yes")
    elif isinstance(clearance, dict):
        clearance = rights.DeliverableClearance(**clearance)

    path = Path(wav_path)
    if path.suffix.lower() != ".wav" or not path.is_file():
        raise ValueError("Expected a local WAV file")
    data = path.read_bytes()
    card = rights.AssetCard(
        asset_id=asset_id, original_title=title, author=author, institution="",
        source_url=source_url, object_id=asset_id, representation="WAV",
        acquired_via=provenance,
        verified_date=date.today().isoformat() if verified_date is None else verified_date,
        license_id=license_id, license_uri=license_uri,
        attribution_line=f"{title} — {author} ({source_url}), {license_id} {license_uri}",
        changes_line="Unmodified WAV", source_bytes_acquired=True,
        sha256=hashlib.sha256(data).hexdigest(), clearance=clearance)
    _check_card(card)
    # The audio consumers accept a narrower set of grants than R08 (e.g. no SA).
    lib.recorded_credit(dict(license_id=license_id, provenance=provenance, sha256=card.sha256,
                             cleared=True, verified=True))
    # SoundFile may silently shorten a take to the available frames.
    if len(data) < 12 or int.from_bytes(data[4:8], "little") + 8 > len(data):
        raise ValueError("Incomplete WAV")
    try:
        signal = lib.decode_wav(data, RATE)  # checks rate, channels, length and finiteness
    except (wave.Error, EOFError, RuntimeError) as exc:
        raise ValueError("Cannot decode recorded WAV") from exc
    peak = float(np.max(np.abs(signal)))
    if not peak:
        raise ValueError("Silent recording")
    auto = contact_offset_samples is None
    offset = _contact(signal) if auto else contact_offset_samples
    if type(offset) is not int or not 0 <= offset < len(signal):
        raise ValueError("Invalid contact_offset_samples")
    if cue in ("Room", "Rain") and not np.any(signal[offset:offset + 9 * RATE]):
        raise ValueError("Silent Key ambience after contact")
    return RecordedTake(card, cue, material, action, offset, "auto" if auto else "manual",
                        len(signal), 1 if signal.ndim == 1 else signal.shape[1],
                        20 * math.log10(peak), 10 * math.log10(float(np.mean(signal**2))), data)


def build_recorded_pack(takes, output_dir) -> Path:
    """Publish one nonempty project map, cards and exact WAVs together."""
    output = Path(output_dir)
    if output.is_symlink() or (output.exists() and (not output.is_dir() or any(output.iterdir()))):
        raise ValueError("Expected a new or empty output directory")
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as tmp:
        stage = Path(tmp) / "pack"
        stage.mkdir()
        manifest, cards, ids = {}, {}, set()
        for take in takes:
            if isinstance(take, dict):
                take = ingest_recorded_take(**take)
            if not isinstance(take, RecordedTake):
                raise ValueError("Expected recorded takes or input records")
            cue, card = take.event_name, take.card
            if cue in manifest or card.asset_id in ids:
                raise ValueError("Duplicate event_name or asset_id")
            cues = manifest.keys() | {cue}
            if not (cues <= KEY or cues <= KONBINI):
                raise ValueError("Supply Key and Konbini takes in separate directories")
            _check_card(card)
            row = take.manifest_row()
            (stage / row["file"]).write_bytes(take.data)
            lib.load_recorded(stage, row)  # verify the staged WAV with the real consumer
            manifest[cue] = row
            ids.add(card.asset_id)
            cards[row["file"]] = asdict(card)
        if not manifest:
            raise ValueError("Empty recorded pack")
        for name, rows in (("cards.json", cards), ("recorded_manifest.json", manifest)):
            (stage / name).write_text(json.dumps(rows, ensure_ascii=False, allow_nan=False,
                                                 indent=2) + "\n", encoding="utf-8")
        stage.rename(output)
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("takes", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    try:
        rows = json.loads(args.takes.read_text(encoding="utf-8"))
        if not isinstance(rows, list):
            raise ValueError("Expected a JSON list of takes")
        for row in rows:
            row["wav_path"] = args.takes.parent / row["wav_path"]
        print(build_recorded_pack(rows, args.output))
    except (KeyError, TypeError, ValueError, OSError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
