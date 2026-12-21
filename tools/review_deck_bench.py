#!/usr/bin/env python3
"""Offline review deck regression tests. No writes to the checkout or renders."""
import argparse
import hashlib
from html.parser import HTMLParser
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import unquote, urlsplit

sys.dont_write_bytecode = True
import review_deck as deck

ROOT = Path(__file__).resolve().parents[1]
GENERATOR = ROOT / "tools/review_deck.py"
NAMES = {
    "konbini": ["Konbini"],
    "scale_reveal": ["ScaleReveal_LowPullback", "ScaleReveal_PolePass", "ScaleReveal_BayAscend", "ScaleReveal_3Way"],
    "tear": ["CutA_LingerBubble", "CutB_CutFlat"],
    "firstlight": ["CutA_Mechanism", "CutB_MorningLight", "CutC_WithheldCause", "CutB_LateLock7f"],
    "key": ["CutA_Linger", "CutB_Business"],
    "lotus": ["荷灯"],
}
FOLDERS = {
    "konbini": ".work/konbini", "scale_reveal": ".work/scale_reveal",
    "tear": ".work/tear/edits", "firstlight": ".work/firstlight/edits",
    "key": ".work/key/final", "lotus": "samples/lotus/preview",
}
COMMANDS = {
    "konbini": "python3 -B samples/konbini/source/assemble.py --dry-run",
    "scale_reveal": "python3 -B samples/scale_reveal/source/assemble.py --dry-run",
    "tear": "python3 -B .work/tear/source/assemble.py",
    "firstlight": "python3 -B samples/firstlight/source/assemble.py --latch-frame 46",
    "key": "python3 -B samples/key/source/assemble.py",
    "lotus": None,
}
C_COMMAND = "python3 -B samples/firstlight/source/cut_c.py"
SHOTS = {
    "konbini": [24, 120, 168, 252, 288, 360, 408, 432, 552],
    "scale_reveal": [0, 24, 33, 48, 71],
    "tear": [12, 36, 58, 66, 71, 90],
    "firstlight": [20, 34, 46, 53, 54, 76, 92],
    "key": [28, 96, 100, 124, 128, 166],
    "lotus": [51, 88, 128],
}


def movie(root, film, name):
    folder = root / FOLDERS[film]
    if film in ("konbini", "scale_reveal"):
        for stage in ("edits", "final", "dry-run"):
            report = folder / stage / "verification.json"
            if not report.is_file() or type(load(report).get("placeholder")) is not bool:
                continue
            paths = [folder / stage / (n + ".mp4") for n in NAMES[film]]
            if all(p.is_file() and p.stat().st_size for p in paths):
                return folder / stage / (name + ".mp4")
        folder = folder / "dry-run"
    if name == "CutC_WithheldCause":
        folder = folder / "cut_c"
    return folder / (name + ".mp4")


def load(path):
    return json.loads(path.read_bytes())


def save(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")


class Page(HTMLParser):
    """Check nesting, unique IDs, local references and script boundaries."""
    def __init__(self, case, html, path):
        super().__init__()
        self.case, self.path = case, path
        self.ids, self.links, self.stack, self.scripts = set(), [], [], []
        self.tabs = 0
        self.feed(html)
        self.close()
        case.assertTrue(html.lower().startswith("<!doctype html>"))
        case.assertEqual(self.stack, [])
        case.assertEqual(len(self.scripts), 2)
        (attrs, payload), (code_attrs, code) = self.scripts
        case.assertEqual(attrs, {"type": "application/json", "id": "deck-data"})
        case.assertEqual(code_attrs, {})
        case.assertNotIn("<", payload)
        case.assertNotRegex(code, r"(?i)\b(fetch|XMLHttpRequest|WebSocket|eval)\s*\(|\.innerHTML\b")
        case.assertNotRegex(html, r"""(?i)@import\b|\burl\(\s*['"]?(?:https?:)?//""")
        case.assertTrue({"play", "scrub", "left", "right", "mix", "mode", "loop", "tech",
                         "moments", "tracks", "screens", "missing"}.issubset(self.ids))
        for link in self.links:
            if link.startswith("#"):
                case.assertIn(link[1:], self.ids)
            else:
                self.resolve(link)
        self.data = json.loads(payload)
        self.films = self.data["films"]
        case.assertEqual([f["id"] for f in self.films], list(NAMES))
        case.assertEqual(self.tabs, len(NAMES))
        case.assertEqual([f["title"] for f in self.films], ["雨夜便利店", "巨构尺度揭示", "撕不干净", "启明", "钥匙", "荷灯"])
        self.by_id = {f["id"]: f for f in self.films}
        self.clips = [c for film in self.films for c in film["cuts"]]
        case.assertEqual(len(self.clips), 14)
        for film in self.films:
            case.assertEqual([c["name"] for c in film["cuts"]], NAMES[film["id"]])
            for clip in film["cuts"]:
                case.assertEqual(clip["available"], bool(clip["src"]))
                expected = C_COMMAND if clip["name"] == "CutC_WithheldCause" else COMMANDS[film["id"]]
                case.assertEqual(clip["command"], expected)
            for link in [film["console"], *(sheet["src"] for sheet in film["sheets"]),
                         *(c[k] for c in film["cuts"] for k in ("src", "audio"))]:
                if link is not None:
                    self.resolve(link)

    def resolve(self, url):
        parsed = urlsplit(url)
        self.case.assertFalse(parsed.scheme or parsed.netloc or parsed.query or parsed.fragment)
        self.case.assertRegex(url, r"^(?:[-A-Za-z0-9._~/]|%[a-fA-F0-9]{2})+$")
        path = Path(unquote(parsed.path, errors="strict"))
        self.case.assertFalse(path.is_absolute())
        resolved = (self.path.parent / path).resolve()
        self.case.assertTrue(resolved.is_file(), f"broken link {url!r} in {self.path}")
        return resolved

    def handle_starttag(self, tag, attrs):
        props = dict(attrs)
        if tag == "button" and "nav" in self.stack:
            self.tabs += 1
        self.case.assertEqual(len(props), len(attrs))
        if "id" in props:
            self.case.assertNotIn(props["id"], self.ids)
            self.ids.add(props["id"])
        for key in ("src", "href"):
            if key in props:
                self.links.append(props[key])
        if tag == "script":
            self.scripts.append([props, ""])
        if tag not in ("meta", "input", "br", "img", "link", "hr"):
            self.stack.append(tag)

    def handle_endtag(self, tag):
        self.case.assertTrue(self.stack)
        self.case.assertEqual(self.stack.pop(), tag)

    def handle_data(self, data):
        if self.stack and self.stack[-1] == "script":
            self.scripts[-1][1] += data


class DeckTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="studio-review-")
        self.addCleanup(temp.cleanup)
        self.tmp = Path(temp.name).resolve()
        self.root = self.tmp / "空工程 #1 & 100%"
        self.root.mkdir()

    def build(self, root=None, out=None):
        args = [sys.executable, "-B", str(GENERATOR)]
        if root:
            args += ["--root", str(root)]
        if out:
            args += ["--out", str(out)]
        else:
            self.assertEqual(root, self.root)
            out = root / "审片台.html"
        result = subprocess.run(args, cwd=self.tmp, capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(str(out.resolve()), result.stdout)
        return Page(self, out.read_text(encoding="utf-8"), out)

    def test_live_checkout(self):
        required = [movie(ROOT, k, n) for k, ns in NAMES.items() for n in ns]
        required.append(ROOT / "samples/lotus/荷灯调光台.html")
        if not all(p.is_file() for p in required):
            self.skipTest("local rendered media or Lotus console absent")
        page = self.build(out=self.tmp / "live.html")
        self.assertEqual(page.data["version"], "0.2.0")
        self.assertEqual([c["frames"] for c in page.clips],
                         [576, 72, 72, 72, 72, 96, 72, 120, 120, 120, 120, 216, 216, 192])
        for film in page.films:
            key = film["id"]
            self.assertEqual(film["fps"], 24)
            for sheet in film["sheets"]:
                self.assertIsNotNone(sheet["src"])
            if key in ("konbini", "scale_reveal"):
                jpg = "smoke-contact.jpg" if key == "konbini" else "comparison_3variants.jpg"
                self.assertEqual(page.resolve(film["sheets"][0]["src"]), ROOT / FOLDERS[key] / jpg)
            for c in film["cuts"]:
                with self.subTest(clip=c["name"]):
                    mp4 = movie(ROOT, key, c["name"])
                    self.assertTrue(c["available"], mp4)
                    self.assertEqual(page.resolve(c["src"]), mp4)
                    self.assertTrue(c["measured"])
                    if key == "lotus":
                        self.assertIn("%E8%8D%B7%E7%81%AF.mp4", c["src"])
                        self.assertEqual(page.resolve(film["console"]), ROOT / "samples/lotus/荷灯调光台.html")
                        self.assertIsNone(c["receipt_sha256"])
                        self.assertIsNone(c["flow"])
                        continue
                    self.assertEqual(film["spec"], "High 4.1 · yuv420p · sRGB 1-13-1")
                    path = mp4.with_suffix(".receipt.json")
                    receipt = load(path)
                    digest = hashlib.sha256(path.read_bytes()).hexdigest()
                    self.assertEqual(c["receipt_sha256"], digest)
                    self.assertEqual(c["candidate_sha256"], receipt["candidate_sha256"])
                    self.assertEqual(c["dependencies"], len(receipt["files"]))
                    self.assertEqual(c["result"], "pass")
                    self.assertEqual(c["warnings"], [])
                    qc = load(mp4.with_suffix(".qc.json"))
                    if key == "key":
                        result = av = load(mp4.parent / "report.json")["cuts"][mp4.stem]
                        frames = qc["frames"]
                    else:
                        report = load(mp4.parent / "verification.json")
                        result = report["results"][mp4.stem]
                        av = qc.get("av")
                        frames = qc["decoded" if key in ("firstlight", "konbini") else "scan"]["frames"]
                        if key in ("konbini", "scale_reveal"):
                            self.assertIs(c["placeholder"], report["placeholder"])
                            self.assertEqual(c["badge"], "冒烟定帧试剪" if report["placeholder"] else "高清全帧正片")
                    self.assertEqual(c["frames"], frames)
                    self.assertEqual(digest, result["receipt_sha256"])
                    self.assertEqual(c["flow"], result["flow"])
                    self.assertEqual(c["flow"], "watch")
                    if key == "scale_reveal":
                        self.assertTrue(film["silent"])
                        self.assertIsNone(c["audio"])
                        self.assertIsNone(c["lufs"])
                        self.assertIsNone(c["true_peak"])
                        continue
                    self.assertEqual(c["lufs"], av["integrated_lufs"])
                    self.assertEqual(c["true_peak"], av["true_peak_dbfs"])
                    wav = page.resolve(c["audio"])
                    self.assertIn(wav, [(path.parent / f).resolve() for f in receipt["files"] if f.endswith(".wav")])
                    if key == "konbini":
                        self.assertEqual(wav, ROOT / ".work/konbini/sound/master.wav")
                        self.assertEqual(result["cuts"], [144, 288, 432])
                    if key == "firstlight":
                        self.assertEqual(wav.parent.name, "F" + str(qc["latch_frame"]))

    def test_sidecars_only(self):
        for key in NAMES:
            folder = self.root / "samples" / key
            folder.mkdir(parents=True)
            shutil.copyfile(ROOT / "samples" / key / "sidecar.json", folder / "sidecar.json")
        page = self.build(self.root)
        self.assertFalse((self.root / ".work").exists())
        self.assertNotRegex(page.path.read_text(encoding="utf-8"), r"(?i)<(?:video|audio|img|a)\b")
        for f in page.films:
            self.assertFalse(f["console"])
            self.assertTrue(all(s["src"] is None for s in f["sheets"]))
            self.assertTrue(f["story"] and f["meaning"] and f["compare"])
            if f["id"] != "lotus":
                self.assertTrue(f["prepare"])
                self.assertIn("High 4.1", f["spec"])
            for c in f["cuts"]:
                self.assertFalse(c["available"])
                self.assertEqual(c["flow"], "unbuilt")
                for k in ("src", "audio", "badge", "placeholder", "dependencies", "lufs", "true_peak", "receipt_sha256", "result"):
                    self.assertIsNone(c[k])
        self.assertIn("本机尚未生成该成片", page.scripts[1][1])

    def test_edition_switch(self):
        for key in ("konbini", "scale_reveal"):
            folder = self.root / FOLDERS[key]

            def publish(stage, names, placeholder, *, with_receipt=True):
                target = folder / stage
                target.mkdir(parents=True, exist_ok=True)
                results = {}
                for name in names:
                    mp4 = target / (name + ".mp4")
                    mp4.write_bytes(b"movie")
                    if with_receipt and placeholder is not None:
                        rec = target / (name + ".receipt.json")
                        save(rec, {
                            "result": "pass",
                            "candidate_sha256": hashlib.sha256(b"movie").hexdigest(),
                            "files": {},
                            "metadata": {"placeholder": placeholder} if isinstance(placeholder, bool) else {},
                        })
                        results[name] = {
                            "receipt_sha256": hashlib.sha256(rec.read_bytes()).hexdigest(),
                            "flow": "watch",
                        }
                if placeholder is not None:
                    save(target / "verification.json", {"placeholder": placeholder, "results": results})

            def expect(stage, label):
                page = self.build(self.root)
                for clip in page.by_id[key]["cuts"]:
                    self.assertEqual(page.resolve(clip["src"]).parent, folder / stage)
                    self.assertEqual(clip["badge"], label)

            publish("dry-run", NAMES[key], True)
            publish("edits", NAMES[key][:-1], None)
            expect("dry-run", "冒烟定帧试剪")
            # A movie may be visible while the assembler is still encoding it.
            publish("edits", NAMES[key], None)
            expect("dry-run", "冒烟定帧试剪")
            save(folder / "edits/verification.json", {"placeholder": False})
            (folder / "edits" / (NAMES[key][-1] + ".mp4")).write_bytes(b"")
            expect("dry-run", "冒烟定帧试剪")
            publish("final", NAMES[key], False)
            expect("final", "高清全帧正片")
            publish("edits", NAMES[key], False)
            expect("edits", "高清全帧正片")
            # The label follows metadata, never just the name of the directory.
            publish("edits", NAMES[key], True)
            expect("edits", "冒烟定帧试剪")
            publish("edits", NAMES[key], "false")
            expect("final", "高清全帧正片")

    def test_uncertain_edition(self):
        path = self.root / ".work/konbini/edits/Konbini.mp4"
        save(path.parent / "verification.json", {"placeholder": "false"})
        path.write_bytes(b"movie")
        self.assertEqual(self.build(self.root).clips[0]["badge"], "版本待核实")
        # Even with placeholder=False, a missing receipt cannot earn the full-release badge.
        save(path.parent / "verification.json", {"placeholder": False, "results": {"Konbini": {}}})
        self.assertEqual(self.build(self.root).clips[0]["badge"], "版本待核实")
        # A tampered MP4 whose digest diverges from the receipt must also downgrade.
        rec = path.with_suffix(".receipt.json")
        save(rec, {"result": "pass", "candidate_sha256": hashlib.sha256(b"movie").hexdigest(),
                   "files": {}, "metadata": {"placeholder": False}})
        save(path.parent / "verification.json", {"placeholder": False, "results": {
            "Konbini": {"receipt_sha256": hashlib.sha256(rec.read_bytes()).hexdigest(), "flow": "watch"}
        }})
        self.assertEqual(self.build(self.root).clips[0]["badge"], "高清全帧正片")
        path.write_bytes(b"tampered")
        self.assertEqual(self.build(self.root).clips[0]["badge"], "版本待核实")
        path.write_bytes(b"movie")
        save(path.with_suffix(".qc.json"), {"placeholder": True})
        c = self.build(self.root).clips[0]
        self.assertIn("定帧标记不一致", c["warnings"])
        self.assertNotEqual(c["badge"], "高清全帧正片")

    def test_tmp_output(self):
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / "审片台.html"
            self.build(self.root, out)
            self.assertEqual(list(out.parent.iterdir()), [out])

    def test_nested_output_and_url_encoding(self):
        out = self.tmp / "外部" / "screenings" / "nested" / "审片 #2.html"
        if all(movie(ROOT, k, n).is_file() for k, ns in NAMES.items() for n in ns):
            page = self.build(ROOT, out)
            for f in page.films:
                for c in f["cuts"]:
                    self.assertEqual(page.resolve(c["src"]), movie(ROOT, f["id"], c["name"]))
        fake = movie(self.root, "lotus", "荷灯")
        fake.parent.mkdir(parents=True)
        fake.touch()
        nested = self.build(self.root, out)
        encoded = nested.clips[-1]["src"]
        self.assertEqual(nested.resolve(encoded), fake.resolve())
        for esc in ("%23", "%20", "%25", "%26"):
            self.assertIn(esc, encoded)
        # A question mark needs escaping but cannot appear in a Windows filename.
        with patch.object(Path, "is_file", return_value=True):
            self.assertEqual(deck.local_url(self.tmp / "a?b", self.tmp), "a%3Fb")
        self.assertEqual(self.build(self.root).clips[-1]["src"], "samples/lotus/preview/%E8%8D%B7%E7%81%AF.mp4")

    def test_moments_and_shot_boundaries(self):
        films = self.build(self.root).films
        self.assertEqual([f["window"] for f in films], [[252, 288], [48, 72], [72, 96], [46, 53], [100, 124], None])
        self.assertEqual([f["pairs"][0][:2] for f in films if f["pairs"]], [[0, 1], [0, 1], [0, 2], [0, 1]])
        self.assertEqual([f["frames"] / f["fps"] for f in films], [24, 3, 4, 5, 9, 8])
        self.assertEqual([s[0] for s in films[0]["cuts"][0]["track"]], [0, 144, 288, 432])
        for film in films:
            self.assertEqual([m[0] for m in film["moments"]], SHOTS[film["id"]])
            for c in film["cuts"]:
                starts = [s[0] for s in c["track"]]
                self.assertEqual(starts[0], 0)
                self.assertEqual(starts, sorted(set(starts)))
                self.assertLess(starts[-1], c["frames"])
        a, b, c, late = films[3]["cuts"]
        self.assertEqual([x["latch"] for x in (a, b, c, late)], [46, 46, 46, 53])
        self.assertEqual(a["track"], [[0, "机关"], [54, "日轮"]])
        self.assertEqual(b["track"], [[0, "日轮"], [34, "机关"], [62, "日轮"]])
        self.assertEqual(b["track"], late["track"])
        self.assertEqual(c["track"], [[0, "日轮"], [76, "机关"]])
        for x, n in zip(films[4]["cuts"], (100, 124)):
            self.assertEqual([s[0] for s in x["track"]], [0, 18, n, 130, 186])

    def test_script_breakout(self):
        attack = '</ScRiPt ><script>alert("test")</script><!-- <img src=x>&\u2028\u2029'
        save(self.root / "samples/lotus/sidecar.json", {"display": attack})
        page = self.build(self.root)
        self.assertEqual(page.films[-1]["spec"], attack)
        self.assertNotIn("<img", page.scripts[0][1])
        self.assertIn(r"\u003c/ScRiPt", page.scripts[0][1])
        self.assertEqual(json.loads(deck.script_json(attack)), attack)

    def test_output_safety(self):
        fake = movie(self.root, "lotus", "荷灯")
        fake.parent.mkdir(parents=True)
        fake.write_bytes(b"master")
        victim = self.tmp / "victim.html"
        victim.write_text("keep", encoding="utf-8")
        alias = self.tmp / "alias.html"
        alias.symlink_to(fake)
        html_link = self.tmp / "link.html"
        html_link.symlink_to(victim)
        for out in (fake, alias, html_link, self.root / ".work" / "wrong.html"):
            result = subprocess.run([sys.executable, "-B", str(GENERATOR), "--root", str(self.root),
                                     "--out", str(out)], cwd=self.tmp, capture_output=True, timeout=20)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(fake.read_bytes(), b"master")
            self.assertEqual(victim.read_text(encoding="utf-8"), "keep")
            self.assertFalse((self.root / ".work").exists())

    def test_partial_stale_and_skipped(self):
        path = movie(self.root, "tear", "CutB_CutFlat")
        path.parent.mkdir(parents=True)
        path.touch()
        receipt = path.with_suffix(".receipt.json")
        save(receipt, {"files": {"one": "1"}, "result": "pass", "metadata": {"frames": [0, 72]}})
        save(path.parent / "verification.json", {"results": {path.stem: {
            "flow": "skipped", "receipt_sha256": hashlib.sha256(receipt.read_bytes()).hexdigest()}}})
        save(path.with_suffix(".qc.json"), {"av": {"integrated_lufs": -11.5, "true_peak_dbfs": 0}})
        page = self.build(self.root)
        a, b = page.by_id["tear"]["cuts"]
        self.assertEqual((a["available"], b["available"]), (False, True))
        self.assertEqual((b["flow"], b["frames"], b["dependencies"]), ("skipped", 72, 1))
        self.assertEqual((b["lufs"], b["true_peak"]), (-11.5, 0))
        save(receipt, {"files": {}, "result": "pass"})
        save(path.with_suffix(".qc.json"), {"scan": {"frames": 68}})
        stale = self.build(self.root).by_id["tear"]["cuts"][1]
        self.assertEqual(stale["frames"], 68)
        self.assertTrue(stale["warnings"])
        self.assertIsNone(stale["result"])
        self.assertIsNone(stale["flow"])
        receipt.write_bytes(b"{")
        broken = self.build(self.root).by_id["tear"]["cuts"][1]
        self.assertTrue(broken["warnings"])
        self.assertIsNone(broken["dependencies"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--test", action="store_true", required=True)
    parser.parse_args()
    unittest.main(argv=[sys.argv[0]], verbosity=2)
