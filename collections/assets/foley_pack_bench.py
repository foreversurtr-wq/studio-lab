"""Offline W3-B regression. Only synthetic test takes and temporary exports."""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import shutil
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
import wave

import numpy as np

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "collections"), str(ROOT / "collections/audio")]
from assets import foley_pack as pack, rights
import foley
import foley_lib as lib
import mixer
from tools.release_audit import asset_card

RATE = 48000
CC0 = "https://creativecommons.org/publicdomain/zero/1.0/"
BY = "https://creativecommons.org/licenses/by/4.0/"
# Input name, expected consumer key, material, resonance (Hz), contact sample.
TAKES = {
    "key": [
        ("placement", "placement", "glass_over_wood", 1876, 1440),
        ("release", "release", "felt", 410, 579),
        ("thread_cut", "thread_cut", "silk", 2960, 3456),
        ("pickup", "pickup", "brass", 4390, 1607),
        ("Room", "Room", "room", 120, 1440),
        ("Rain", "Rain", "water", 2550, 2111),
    ],
    "konbini": [
        ("chime", "door_chime", "bell", 880, 1440),
        ("footsteps", "footstep", "wet_pavement", 185, 939),
        ("door_slide", "glass_slide", "glass", 2380, 2808),
        ("can_clink", "can_clink", "aluminium", 1292, 1440),
        ("tag", "tag", "paper", 1860, 373),
    ],
}


def metadata(name="placement", material="brass", by=False):
    return dict(asset_id="test-" + name, event_name=name, material=material, action=name,
                author="Studio Lab test fixture", source_url="https://example.org/test/" + name,
                license_id="CC-BY-4.0" if by else "CC0-1.0", license_uri=BY if by else CC0,
                provenance=f"Synthetic regression fixture only / {name}")


def fixture(path, cue, hz, lead):
    """Noisy pre-roll, damped modes and a stronger reflection well after contact."""
    rng = np.random.default_rng(hz)
    bed = cue in ("Room", "Rain")
    n = lead + (9 * RATE if bed else RATE // 2)
    t = np.arange(n - lead) / RATE
    noise = rng.normal(0, .0007, n)
    if bed:
        # A short slate at the start of continuous stereo ambience.
        low, high = (60, 780) if cue == "Room" else (850, 5400)
        noise = rng.normal(0, .00015, (n, 2))
        for channel in noise.T:
            channel[lead:] += .04 * foley.band_noise(len(t), low, high, RATE, rng)
        noise[lead:lead + 3, 0] += [.13, -.12, .08]
    else:
        phase = 2 * np.pi * hz * t
        ring = (.26 * np.sin(phase) + .14 * np.sin(2.13 * phase)) * np.exp(-t / .081)
        brush = rng.normal(size=len(t)) * .035 * np.exp(-t / .012)
        noise[lead:] += ring + brush
        noise[lead + 3800] += .69
        if cue in ("glass_slide", "pickup"):
            noise = np.column_stack((noise, -.91 * noise))
    lib.write_pcm24(path, noise)


def run_mix(root, project, directory):
    script = ROOT / "samples" / project / "source/sound.py"
    if project == "key":
        output = root / "key-mix"
        args = [str(script), str(output)]
    else:
        # Konbini fixes OUT relative to __file__. Run its unchanged CLI in a
        # disposable tree with the actual collections, never the checkout's OUT.
        local = root / script.relative_to(ROOT)
        local.parent.mkdir(parents=True)
        shutil.copyfile(script, local)
        (root / "collections").symlink_to(ROOT / "collections", target_is_directory=True)
        output = root / ".work/konbini/sound"
        args = [str(local)]
    subprocess.run([sys.executable, "-B", *args, "--recorded-dir", str(directory)],
                   cwd=root, check=True, stdout=subprocess.PIPE)
    return output


class PackBench(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory(prefix="foley-pack-")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.wav = self.root / "source.wav"
        fixture(self.wav, "placement", 1876, 1440)

    def test_clearance(self):
        for label, uri, reason in [
            ("CC-BY-NC-4.0", BY.replace("/by/", "/by-nc/"), "noncommercial"),
            ("CC-BY-ND-4.0", BY.replace("/by/", "/by-nd/"), "sync-is-adaptation"),
            ("CC-BY-SA-4.0", BY.replace("/by/", "/by-sa/"), "Unsupported recording license"),
            ("MIT", "LICENSE", "no-recognized-grant"),
            ("CC0-1.0", BY, "license-link-conflict"),
        ]:
            with self.subTest(label=label), self.assertRaisesRegex(ValueError, reason):
                pack.ingest_recorded_take(self.wav, **dict(metadata(), license_id=label, license_uri=uri))
        for key in ("license_id", "provenance"):
            row = metadata()
            del row[key]
            with self.assertRaisesRegex(ValueError, key):
                pack.ingest_recorded_take(self.wav, **row)
            with self.assertRaisesRegex(ValueError, key):
                pack.ingest_recorded_take(self.wav, **row, **{key: "  "})
        for target in ("public_film", "public_repo"):
            review = dict(public_film="yes", public_repo="yes")
            review[target] = "no"
            with self.assertRaisesRegex(ValueError, target):
                pack.ingest_recorded_take(self.wav, clearance=review, **metadata())

    def test_signal_and_marks(self):
        auto = pack.ingest_recorded_take(self.wav, **metadata())
        self.assertLessEqual(abs(auto.contact_offset_samples - 1440), 4)
        for offset in (0, 1431, auto.samples - 1):
            take = pack.ingest_recorded_take(self.wav, contact_offset_samples=offset, **metadata())
            self.assertEqual((take.contact_method, take.contact_offset_samples), ("manual", offset))
        for offset in (-1, False, 1.5, auto.samples):
            with self.assertRaisesRegex(ValueError, "contact_offset_samples"):
                pack.ingest_recorded_take(self.wav, contact_offset_samples=offset, **metadata())
        self.wav.write_bytes(auto.data[:len(auto.data) // 2])
        with self.assertRaisesRegex(ValueError, "Incomplete WAV"):
            pack.ingest_recorded_take(self.wav, **metadata())
        for samples, rate in ((np.zeros(150), RATE), (np.ones(150), 44100)):
            lib.write_pcm24(self.wav, samples, rate)
            with self.assertRaises(ValueError):
                pack.ingest_recorded_take(self.wav, **metadata())
        # IEEE float WAV. Minimal wave rejects the format, SoundFile decodes
        # it and must reject each non-finite value before measuring a level.
        for bad in (float("nan"), float("inf"), -float("inf")):
            fmt = struct.pack("<HHIIHH", 3, 1, RATE, RATE * 4, 4, 32)
            self.wav.write_bytes(b"RIFF" + struct.pack("<I", 44) + b"WAVEfmt " +
                                 struct.pack("<I", 16) + fmt + b"data" + struct.pack("<Iff", 8, .2, bad))
            with self.assertRaises(ValueError):
                pack.ingest_recorded_take(self.wav, **metadata())

    def test_impulse_on_noise(self):
        for width in (2, 4):
            x = np.random.default_rng(2).normal(0, .015, 4096)
            x[1440] = -.6
            with wave.open(str(self.wav), "wb") as w:
                w.setparams((1, width, RATE, 0, "NONE", ""))
                w.writeframes((x * 2**(8 * width - 1)).astype(f"<i{width}").tobytes())
            take = pack.ingest_recorded_take(self.wav, **metadata())
            self.assertEqual(take.contact_offset_samples, 1440)

    def test_pack_integrity(self):
        take = pack.ingest_recorded_take(self.wav, **metadata())
        out = self.root / "pack"
        for other in (metadata(), dict(metadata(), asset_id="second"), metadata("footsteps"),
                      dict(metadata(), event_name="pickup")):
            with self.assertRaises(ValueError):
                pack.build_recorded_pack([take, dict(other, wav_path=self.wav)], out)
            self.assertFalse(out.exists())
        pack.build_recorded_pack([take], out)
        with self.assertRaises(ValueError):
            pack.build_recorded_pack([take], out)
        row = json.loads((out / "recorded_manifest.json").read_text(encoding="utf-8"))["placement"]
        path = out / row["file"]
        data = bytearray(path.read_bytes())
        data[-1] ^= 1
        path.write_bytes(data)
        with self.assertRaisesRegex(ValueError, "digest mismatch"):
            lib.load_recorded(out, row)
        audit = rights.audit_public_package(out, {row["file"]: take.card})
        self.assertEqual(audit.findings, (rights.Finding(row["file"], "digest-mismatch"),))
        self.assertEqual(self.wav.read_bytes(), take.data)

    def build_fixtures(self, project):
        inputs, expected = [], {}
        for index, (name, cue, material, hz, lead) in enumerate(TAKES[project]):
            path = self.root / (name + ".wav")
            fixture(path, cue, hz, lead)
            source = dict(metadata(name, material, index % 2), wav_path=path.name)
            inputs.append(source)
            expected[cue] = (source, lead, path.read_bytes())
        spec = self.root / "takes.json"
        spec.write_text(json.dumps(inputs), encoding="utf-8")
        out = self.root / project
        subprocess.run([sys.executable, "-B", pack.__file__, str(spec), str(out)],
                       check=True, stdout=subprocess.PIPE)
        rows = json.loads((out / "recorded_manifest.json").read_text(encoding="utf-8"))
        cards = {k: asset_card(v) for k, v in json.loads((out / "cards.json").read_text(encoding="utf-8")).items()}
        self.assertEqual(set(rows), set(expected))
        self.assertEqual(set(cards), {row["file"] for row in rows.values()})
        self.assertEqual(rights.audit_public_package(out, cards).findings, ())
        errors = {}
        for cue, row in rows.items():
            source, lead, data = expected[cue]
            card = cards[row["file"]]
            for target in ("public_film", "public_repo"):
                self.assertTrue(rights.check_clearance(card, target, catalog=cards.values()))
            for key in ("asset_id", "author", "source_url", "license_id", "license_uri"):
                self.assertEqual(getattr(card, key), source[key])
            for key in ("asset_id", "material", "action", "license_id", "provenance"):
                self.assertEqual(row[key], source[key])
            self.assertEqual(row["sha256"], hashlib.sha256(data).hexdigest())
            self.assertEqual(card.sha256, row["sha256"])
            self.assertEqual((out / row["file"]).read_bytes(), data)
            self.assertIs(row["cleared"], True)
            self.assertIs(row["verified"], True)
            self.assertEqual(row["contact_method"], "auto")
            x, _ = lib.load_recorded(out, row)
            self.assertEqual((row["rate"], row["samples"], row["nonfinite_samples"]), (RATE, len(x), 0))
            self.assertEqual(row["duration_s"], len(x) / RATE)
            self.assertAlmostEqual(row["peak_dbfs"], 20 * np.log10(np.abs(x).max()))
            self.assertAlmostEqual(row["rms_dbfs"], 10 * np.log10(np.mean(x * x)))
            errors[cue] = row["contact_offset_samples"] - lead
            self.assertLessEqual(abs(errors[cue]), 4, errors)
        print(project, "contact errors (samples)", errors, flush=True)
        return out, rows

    def check_mix(self, project, filename, samples, low, high, limit):
        directory, rows = self.build_fixtures(project)
        out = run_mix(self.root, project, directory)
        report = json.loads((out / "mix_manifest.json").read_text(encoding="utf-8"))
        master = out / filename
        with wave.open(str(master), "rb") as wav:
            self.assertEqual(wav.getparams()[:4], (2, 3, RATE, samples))
        self.assertEqual((report["rate"], report["samples"]), (RATE, samples))
        self.assertEqual(report["files"][filename], hashlib.sha256(master.read_bytes()).hexdigest())
        levels = mixer.measure_loudness(master)
        self.assertEqual(levels, report["ebur128"])
        pcm = lib.decode_wav(master.read_bytes())
        peak = mixer.true_peak_dbtp(pcm)
        self.assertTrue(low <= levels["integrated_lufs"] <= high)
        for value in (peak, levels["true_peak_dbtp"], report["master_true_peak_dbtp"]):
            self.assertLessEqual(value, limit)
        self.assertEqual(np.count_nonzero(abs(pcm) >= 1 - 2**-23), 0)
        events = [(e["cue"], e) for e in report["events"]]
        if project == "key":
            events.extend((bed, report["sources"][bed]) for bed in ("Room", "Rain"))
        self.assertEqual(Counter(cue for cue, _ in events),
                         Counter({cue: 6 if cue == "footstep" else 1 for cue in rows}))
        for cue, event in events:
            self.assertEqual(event["placed_start_sample"] + rows[cue]["contact_offset_samples"],
                             event["anchor_sample"])
            for credit in (event, report["sources"][event["event_id"]]):
                self.assertEqual(credit["source_kind"], "recorded")
                for key in ("sha256", "license_id", "provenance", "file", "contact_offset_samples"):
                    self.assertEqual(credit[key], rows[cue][key])
            # Check pre-roll and contact in the exported dry waveform as well
            # as the manifest. Only a scalar fader and PCM rounding may differ.
            if cue in ("placement", "door_chime"):
                stem, anchor = ("Key", 56000) if project == "key" else ("Chime", 504000)
                self.assertEqual(event["anchor_sample"], anchor)
                x = lib.load_recorded(directory, rows[cue])[0][:2400]
                dry = lib.decode_wav((out / (stem + ".wav")).read_bytes())
                start = anchor - rows[cue]["contact_offset_samples"]
                y = dry[start:start + len(x), 0]
                gain = np.dot(x, y) / np.dot(x, x)
                self.assertGreater(gain, 0)
                np.testing.assert_allclose(y, x * gain, rtol=0, atol=2e-7)
        print(project, f"{len(events)} recorded placements, {samples} samples", levels,
              f"PCM 4x {peak:.9f} dBTP, 0 clipped", flush=True)

    def test_live_key(self):
        self.check_mix("key", "Key_linger.wav", 432000, -19, -17, -3)

    def test_live_konbini(self):
        self.check_mix("konbini", "master.wav", 1152000, -19.5, -16.5, -2)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--test", action="store_true", required=True)
    parser.parse_args()
    unittest.main(argv=[sys.argv[0]], verbosity=2)
