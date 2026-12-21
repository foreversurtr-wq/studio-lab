"""Deterministic, offline R08 controls. Run from a Studio Lab checkout."""

import argparse
from dataclasses import FrozenInstanceError, asdict, replace
import gzip
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools import release_audit as gate
from assets import rights as r
YES = r.DeliverableClearance(**dict.fromkeys(r.TARGETS, "yes"))
ZERO_URI = "https://creativecommons.org/publicdomain/zero/1.0/"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def empty_inventory():
    return dict(packed_images={}, packed_sounds={}, packed_fonts={}, packed_volumes={},
                packed_libraries={}, external_libraries=[])


def fixture(data=b"synthetic", license_id="CC0", **changes):
    """Only synthetic test bytes have affirmative fixture cards."""
    uri = ZERO_URI if license_id == "CC0" else "https://example.invalid/grant"
    card = r.AssetCard(
        asset_id="test-original", original_title="试验", author="Test", institution="Lab",
        source_url="https://example.invalid/object/1", object_id="test-object",
        representation="original", acquired_via="fixture", verified_date="2026-12-18",
        license_id=license_id, license_uri=uri, attribution_line="Test / Lab",
        changes_line="unchanged", source_bytes_acquired=True, sha256=digest(data), clearance=YES,
    )
    return replace(card, **changes)


def audit_tracked():
    """Use the live candidate policy. Keep fixed failure expectations in fixtures."""
    result = subprocess.run([sys.executable, "-B", "tools/release_audit.py", "--json"],
                            cwd=ROOT, capture_output=True, text=True)
    report = json.loads(result.stdout)
    print(f"Git tracked candidate {report['status']}, {report.get('checked', 0)} checked")
    for issue in report["errors"]:
        print(f"  {issue['path']}  {issue['code']}")
    return result.returncode == 0 and report["status"] == "PASS" and not report["errors"]


class R08Tests(unittest.TestCase):
    def test_version(self):
        self.assertIsNone(fixture().version)
        card = fixture(version="edition-2")
        self.assertEqual(gate.asset_card(asdict(card)), card)
        self.assertEqual(card.derive("edit", "preview", "crop", digest(b"x")).version, "edition-2")
        for invalid in (2, False, "", " "):
            with self.assertRaises(ValueError):
                fixture(version=invalid)

    def test_derivative_obligations(self):
        for parent, child in (("BY-SA", "CC BY 4.0"), ("BY-SA", "CC0"), ("BY-SA", "MIT"),
                              ("BY-NC", "BY"), ("BY-NC-SA", "BY-SA"), ("BY-NC-SA", "BY-NC"),
                              ("BY-ND", "BY"), ("BY-ND", "BY-SA"), ("BY-NC-ND", "BY-NC"),
                              ("OFL-1.1", "CC0")):
            with self.subTest(parent=parent, child=child):
                source = fixture(license_id=parent)
                edit = source.derive("edit", "copy", "crop", digest(b"crop"), clearance=YES)
                # No link mismatch, NC commercial or ND sharing rule can mask the check.
                wrong = replace(edit, license_id=child, license_uri=fixture(license_id=child).license_uri)
                decision = r.check_clearance(wrong, "local_edit", commercial=False)
                self.assertIn("upstream-license-conflict", decision.reasons)
                grandchild = wrong.derive("again", "copy", "trim", digest(b"trim"), clearance=YES)
                self.assertIn("upstream-license-conflict", r.check_clearance(grandchild, "public_repo").reasons)
        same = fixture(license_id="BY-SA").derive("same", "clip", "trim", digest(b"clip"), clearance=YES)
        self.assertTrue(r.check_clearance(replace(same, license_id="CC BY-SA 4.0"), "public_repo"))

    def test_preprocessing(self):
        a = r.clap_repeatpad_equivalence()
        self.assertEqual(a, dict(original_counts=(1, 40), padded_counts=(40, 40),
                                 samples=480000, diff_samples=0, max_abs_diff=0.0))
        print(f"\nA  pulses {a['original_counts']} -> {a['padded_counts']}, "
              f"diff {a['diff_samples']}/{a['samples']}, max_abs_diff {a['max_abs_diff']}")
        b = r.window_miss_probability()
        self.assertEqual(b, dict(event=936000, hits=24000, starts=480001,
                                 hit_probability=24000 / 480001, miss_probability=456001 / 480001))
        print(f"B  sample {b['event']}, hit {b['hits']}/{b['starts']} "
              f"= {b['hit_probability']:.9%}, miss {b['miss_probability']:.9%}")
        c = r.grayscale_phash_collision()
        self.assertEqual(c, dict(pixels=1024, rgb_diff_pixels=253, gray_diff_pixels=0, red_luma=76))
        print(f"C  RGB diff {c['rgb_diff_pixels']}/{c['pixels']}, "
              f"L diff {c['gray_diff_pixels']}/{c['pixels']}, red L {c['red_luma']}")

    def test_acquisition(self):
        acquired = fixture()
        lead = replace(acquired, source_bytes_acquired=False, sha256=None)
        self.assertIn("bytes-not-acquired", r.check_clearance(lead, "public_repo").reasons)
        for flag, sha in ((False, ""), (False, acquired.sha256), (True, None), (True, "z"*64),
                          (True, "f"*63), (True, "f"*65), (1, acquired.sha256)):
            with self.assertRaises(ValueError):
                replace(acquired, source_bytes_acquired=flag, sha256=sha)
        with self.assertRaises(ValueError):
            r.DerivationStep(lead, "trim[0:10]")
        self.assertTrue(r.check_clearance(replace(acquired, sha256=acquired.sha256.upper()),
                                          "archive"))

    def test_independent_matrix(self):
        for target in r.TARGETS:
            for status in ("unknown", "conditional", "no"):
                matrix = replace(YES, **{target: status}, condition_ref="clause 3")
                card = fixture(clearance=matrix)
                for other in r.TARGETS:
                    self.assertEqual(r.check_clearance(card, other).allowed, other != target)
        for bad in ("maybe", "conditional"):
            with self.assertRaises(ValueError):
                r.DeliverableClearance(public_repo=bad)
        with self.assertRaises(ValueError):
            r.check_clearance(fixture(), "anywhere")
        private_voice = fixture(clearance=r.DeliverableClearance(local_edit="yes", archive="no"))
        self.assertTrue(r.check_clearance(private_voice, "local_edit"))
        for target in r.TARGETS[1:]:
            self.assertFalse(r.check_clearance(private_voice, target))

    def test_policy_overrides(self):
        for tag in ("BY-NC", "CC-BY-NC-SA-4.0", "CC BY-NC 4.0"):
            card = fixture(license_id=tag)
            self.assertFalse(r.check_clearance(card, "public_film", commercial=True))
            self.assertFalse(r.check_clearance(card, "public_repo", commercial=False))
            self.assertTrue(r.check_clearance(card, "public_film", commercial=False))
        for tag in ("In Copyright", "NoC-OKLR", "unknown", "PDM", "not CC0"):
            card = fixture(license_id=tag)
            for target in ("public_film", "public_repo"):
                self.assertIn("no-recognized-grant", r.check_clearance(card, target).reasons)
            self.assertEqual(card.license_id, tag)
        for tag in ("Pixabay Content License", "stock"):
            card = fixture(license_id=tag)
            self.assertTrue(r.check_clearance(card, "public_film"))
            for target in ("client_sources", "public_repo"):
                self.assertIn("stock-standalone", r.check_clearance(card, target).reasons)
        music = fixture(license_id="BY-ND")
        self.assertTrue(r.check_clearance(music, "local_edit"))
        self.assertIn("sync-is-adaptation", r.check_clearance(
            music, "public_film", commercial=False).reasons)
        cut = music.derive("excerpt", "16 samples", "trim[0:16]", digest(b"cut"), clearance=YES)
        self.assertTrue(r.check_clearance(cut, "local_edit"))
        self.assertFalse(r.check_clearance(cut, "client_sources"))
        for tag in ("CC BY 4.0", "CC-BY-SA-4.0"):
            by = fixture(license_id=tag)
            self.assertTrue(r.check_clearance(by, "public_repo"))
            for key in ("license_uri", "attribution_line", "changes_line"):
                self.assertFalse(r.check_clearance(replace(by, **{key: ""}), "public_film"))

    def test_representation_and_license(self):
        by = fixture(b"synthetic 6MP", "CC BY 4.0", asset_id="medium", representation="6MP",
                     license_uri="https://creativecommons.org/licenses/by/4.0/")
        low = fixture(b"synthetic 1MP", asset_id="low", representation="1MP")
        self.assertTrue(r.check_clearance(low, "public_repo", catalog=[by]))
        self.assertFalse(r.check_clearance(replace(low, asset_id=by.asset_id), "public_repo",
                                           catalog=[by]))
        with self.assertRaises(ValueError):
            by.derive("medium", "1MP", "resize", digest(b"downscaled"))
        resized = by.derive("reduced", "1MP", "resize", digest(b"downscaled"), clearance=YES)
        self.assertTrue(r.check_clearance(resized, "public_repo"))
        fake = replace(resized, license_id="CC0", license_uri=ZERO_URI)
        self.assertIn("upstream-license-conflict", r.check_clearance(fake, "public_repo").reasons)
        self.assertIn("license-link-conflict", r.check_clearance(
            replace(by, license_id="CC0"), "public_repo").reasons)
        self.assertFalse(r.check_clearance(replace(low, license_uri=ZERO_URI.replace("zero", "mark")),
                                           "public_repo"))
        for statement in ("NoC-OKLR", "InC"):
            link = f"https://rightsstatements.org/vocab/{statement}/1.0/"
            self.assertIn("license-link-conflict", r.check_clearance(
                replace(low, license_uri=link), "public_repo").reasons)

    def test_stem_provenance(self):
        source = fixture(license_id="CC BY 4.0", representation="WAV")
        trim = source.derive("trim", "clip", "trim[2400:12000]", digest(b"clip"))
        self.assertFalse(r.check_clearance(trim, "public_repo"))
        eq = replace(trim, clearance=YES).derive("eq", "EQ", "HP 60 Hz", digest(b"eq"), clearance=YES)
        stem = eq.derive("stem", "stem", "render", digest(b"stem"), clearance=YES)
        self.assertEqual([c.asset_id for c in stem.lineage()], ["stem", "eq", "trim", "test-original"])
        self.assertTrue(r.check_clearance(stem, "public_repo"))
        with self.assertRaises(FrozenInstanceError):
            source.license_id = "CC0"
        stock = fixture(license_id="Pixabay", asset_id="stock")
        mix = replace(stem, derivation=stem.derivation + (r.DerivationStep(stock, "mix"),))
        self.assertTrue(r.check_clearance(mix, "public_film"))
        self.assertFalse(r.check_clearance(mix, "public_repo"))


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="studio-assets-")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_metadata_and_forbidden_paths(self):
        for folder in (".work", "studies/private"):
            (self.root / folder).mkdir(parents=True)
            (self.root / folder / "note.txt").write_text("private", encoding="utf-8")
        home = "/" + "Users" + "/tester/a.wav"
        secret = "secret" + "-fixture"
        fields = {"path": home, "api" + "_key": secret}
        (self.root / "info.json").write_text(json.dumps(fields), encoding="utf-8")
        (self.root / "link").symlink_to("info.json")
        audit = r.audit_public_package(self.root)
        self.assertEqual(audit.files_checked, 1)
        self.assertEqual(set(audit.findings), {
            (".work", "forbidden-path"), ("studies/private", "forbidden-path"),
            ("link", "symlink"), ("info.json", "private-home-path"),
            ("info.json", "possible-api-key"),
        })
        self.assertNotIn(secret, repr(audit))
        self.assertNotIn(home, repr(audit))
        card = fixture(source_url=home)
        self.assertIn(("a.wav", "private-home-path"),
                      r.audit_public_package([], {"a.wav": card}).findings)

    def test_metadata_keys_and_boundaries(self):
        note = self.root / "source.json"
        url = "https://example.invalid/users/one"
        note.write_text(json.dumps({"source_url": url}), encoding="utf-8")
        self.assertTrue(r.audit_public_package(note))
        escaped_home = r"\u002f".join(("", "Users", "tester", "file"))
        note.write_text('{"source":"' + escaped_home + '"}', encoding="utf-8")
        self.assertEqual(r.audit_public_package(note).findings,
                         (("source.json", "private-home-path"),))
        for local in (".work/scratch", "studies/private/notes"):
            note.write_text(json.dumps({"source": local}), encoding="utf-8")
            self.assertEqual(r.audit_public_package(note).findings,
                             (("source.json", "private-reference"),))
        for provider in ("FREESOUND", "PIXABAY"):
            key = provider + "_API_KEY"
            note.write_text(" " * 65530 + json.dumps({key: "opaque"}), encoding="utf-8")
            self.assertEqual(r.audit_public_package(note).findings,
                             (("source.json", "possible-api-key"),))
        secret_url = url + "?key" + "=opaque"
        lead = fixture(source_url=secret_url)
        child = lead.derive("copy", "clip", "trim[0:8]", digest(b"clip"), clearance=YES)
        self.assertIn(("clip.wav", "possible-api-key"),
                      r.audit_public_package([], {"clip.wav": child}).findings)

    def test_media_inventory(self):
        data = b"RIFF\x00test"
        path = self.root / "take.wav"
        path.write_bytes(data)
        (self.root / "opaque").write_bytes(b"\x00opaque")
        self.assertEqual(set(r.audit_public_package(self.root).findings),
                         {("take.wav", "missing-card"), ("opaque", "missing-card")})
        self.assertTrue(r.audit_public_package(path, {"take.wav": fixture(data)}).ok)
        self.assertFalse(r.audit_public_package(path, {"take.wav": fixture(data, "BY-NC")}).ok)
        self.assertIn(("take.wav", "digest-mismatch"),
                      r.audit_public_package(path, {"take.wav": fixture()}).findings)
        cards = {"take.wav": fixture(data), "opaque": fixture(b"\x00opaque")}
        self.assertIn("asset-id-conflict", [f.code for f in r.audit_public_package(self.root, cards).findings])
        path.write_bytes(b"version https://git-lfs.github.com/spec/v1\n")
        pointer = fixture(path.read_bytes())
        self.assertIn(("take.wav", "lfs-content-unverified"),
                      r.audit_public_package(path, {"take.wav": pointer}).findings)

    def test_packed_images(self):
        blend = self.root / "demo.blend"
        blend.write_bytes(b"synthetic project")
        cards = {blend.name: fixture(blend.read_bytes())}
        self.assertIn((blend.name, "missing-packed-inventory"),
                      r.audit_public_package(self.root, cards).findings)

        def inspect(path):
            self.assertEqual(path, blend)
            entry = SimpleNamespace(packed_file=SimpleNamespace(data=b"red"))
            image = SimpleNamespace(name_full="lamp", packed_files=[entry])
            return r.packed_data_inventory(SimpleNamespace(images=[image], sounds=[], fonts=[],
                                                           volumes=[], libraries=[]))

        def audit():
            return r.audit_public_package(self.root, cards, packed_inventory=inspect)

        key = "demo.blend::lamp[0]"
        self.assertIn((key, "missing-card"), audit().findings)
        cards[key] = fixture(b"red", "Pixabay", asset_id="lamp")
        self.assertIn((key, "stock-standalone"), audit().findings)
        cards[key] = fixture(b"red", asset_id="lamp")
        self.assertTrue(audit().ok)
        self.assertFalse(r.audit_public_package(self.root, cards, packed_inventory=lambda p: None).ok)
        private = "/" + "Users" + "/tester/texture.png"
        inventory = dict(inspect(blend), packed_images={private: digest(b"x")})
        report = r.audit_public_package(self.root, cards, packed_inventory=lambda p: inventory)
        self.assertEqual(report.findings, ((blend.name, "private-home-path"),))
        self.assertNotIn(private, repr(report))

    def test_packed_datablocks(self):
        blend = self.root / "demo.blend"
        blend.write_bytes(b"scene")
        cards = {blend.name: fixture(b"scene")}
        data = SimpleNamespace(images=[], sounds=[], fonts=[], volumes=[], libraries=[])
        for kind in ("sounds", "fonts", "volumes"):
            block = SimpleNamespace(name_full="A", packed_file=SimpleNamespace(data=kind.encode()))
            getattr(data, kind).append(block)
        inventory = r.packed_data_inventory(data)

        def check(snapshot):
            return r.audit_public_package(self.root, cards, packed_inventory=lambda _: snapshot)

        self.assertFalse(check({}))
        for field in empty_inventory():
            self.assertFalse(check({k: v for k, v in inventory.items() if k != field}))
        for kind in ("sound", "font", "volume"):
            label = "demo.blend::" + kind + ":A"
            self.assertIn((label, "missing-card"), check(inventory).findings)
            cards[label] = fixture(kind.encode(), asset_id=kind)
            self.assertIn((label, "digest-mismatch"), check(inventory).findings)
            cards[label] = fixture((kind + "s").encode(), asset_id=kind)
        self.assertTrue(check(inventory))
        data.libraries.append(SimpleNamespace(name_full="linked", packed_file=None))
        self.assertIn((blend.name, "unverified-external-libraries"), check(r.packed_data_inventory(data)).findings)
        data.libraries[0].packed_file = SimpleNamespace(data=b"nested")
        self.assertIn((blend.name, "unverified-packed-library"), check(r.packed_data_inventory(data)).findings)

    def test_opaque_packed_data(self):
        data = SimpleNamespace(images=[], sounds=[], fonts=[], volumes=[], libraries=[])
        data.all_ids = [SimpleNamespace(is_linked_packed=True)]
        with self.assertRaisesRegex(ValueError, "linked ID"):
            r.packed_data_inventory(data)
        data.all_ids = []
        bake = SimpleNamespace(bake_target="INHERIT")
        modifier = SimpleNamespace(type="NODES", bake_target="PACKED", bakes=[bake])
        data.objects = [SimpleNamespace(modifiers=[modifier])]
        with self.assertRaisesRegex(ValueError, "bake"):
            r.packed_data_inventory(data)
        bake.bake_target = "DISK"
        self.assertEqual(r.packed_data_inventory(data), empty_inventory())

    def test_ofl_font_redistribution(self):
        font = fixture(b"font", "OFL-1.1", asset_id="title")
        self.assertTrue(r.check_clearance(font, "public_film"))
        self.assertIn("missing-ofl-notice", r.check_clearance(font, "client_sources").reasons)
        inventory = dict(empty_inventory(), packed_fonts={"Title": font.sha256})
        (self.root / "scene.blend").write_bytes(b"scene")
        key = "scene.blend::font:Title"

        def check(card):
            cards = {"scene.blend": fixture(b"scene"), key: card}
            return r.audit_public_package(self.root, cards, packed_inventory=lambda _: inventory)

        reviewed = replace(font, font_notice="OFL.txt", reserved_font_names_checked=True)
        self.assertIn((key, "missing-ofl-notice"), check(reviewed).findings)
        notice = self.root / "OFL.txt"
        notice.write_text("Copyright Test. SIL Open Font License 1.1\nPREAMBLE\nFixture.", encoding="utf-8")
        self.assertIn((key, "missing-ofl-notice"), check(reviewed).findings)
        # Exercise the matching path without vendoring any license text.
        with patch.object(r, "_OFL_BODY_SHA256", digest(b"preamble fixture")):
            self.assertTrue(check(reviewed))
            modified = reviewed.derive("modified", "subset", "subset glyphs", digest(b"subset"), clearance=YES)
            inventory["packed_fonts"]["Title"] = modified.sha256
            self.assertIn((key, "ofl-reserved-name-unchecked"), check(modified).findings)
            self.assertTrue(check(replace(modified, reserved_font_names_checked=True)))

    def test_gate_rechecks_declarations_and_privacy(self):
        original = Path.cwd()
        self.addCleanup(os.chdir, original)
        os.chdir(self.root)
        gate.CARD_DIR.mkdir(parents=True)
        path = Path("demo.blend")
        path.write_bytes(b"scene")
        agents = Path("AGENTS.md")
        agents.write_text("Public instructions", encoding="utf-8")
        record = dict(asdict(fixture(b"scene")), **empty_inventory())
        manifest = gate.CARD_DIR / "test.json"
        names = [path, agents, manifest]

        def run(actual):
            manifest.write_text(json.dumps({str(path): record}), encoding="utf-8")
            output = b"\0".join(os.fsencode(name.as_posix()) for name in names) + b"\0"
            with patch.object(gate.subprocess, "check_output", return_value=output):
                report = gate.audit(inspector=lambda _: actual)
            return {e["code"] for e in report["errors"]}

        self.assertEqual(run(empty_inventory()), set())
        for field in r.PACKED_KINDS:
            actual = empty_inventory()
            actual[field]["unexpected"] = digest(b"hidden")
            self.assertIn(field.replace("_", "-") + "-mismatch", run(actual))
            saved = record.pop(field)
            self.assertIn("missing-packed-inventory", run(empty_inventory()))
            record[field] = saved
        self.assertIn("blend-inspection-failed", run(None))
        for ref in ("STUDIO-LAB-" + "HANDOFF.md:68", "studies/private/note.md", "private/note.md"):
            record["clearance"]["condition_ref"] = ref
            self.assertIn("private-reference", run(empty_inventory()))
        record["clearance"]["condition_ref"] = None
        agents.write_text("/" + "Users" + "/tester/studio", encoding="utf-8")
        self.assertEqual(run(empty_inventory()), {"private-home-path"})

    def test_public_hygiene(self):
        self.addCleanup(os.chdir, Path.cwd())
        os.chdir(self.root)
        Path("docs").mkdir()
        page = Path("docs/index.html")
        page.write_text("public", encoding="utf-8")
        guide = Path("README.md")
        paths = [guide.as_posix(), page.as_posix()]
        guide.write_text("[page](docs/index.html#work) [dir](docs/) [here](#setup) "
                         "[web](https://example.invalid/) `[example](missing)`", encoding="utf-8")
        self.assertFalse(list(gate.hygiene(paths, set())))
        for bad in ("../README.md", "%2e%2e/README.md", "docs/missing", "docs/index.html/"):
            guide.write_text(f"![image]({bad})", encoding="utf-8")
            self.assertIn(("README.md", "broken-local-link"), gate.hygiene(paths, set()))
        guide.write_text("[reference]: <docs/not here.jpg>", encoding="utf-8")
        page.write_text("@" + "gmail.com", encoding="utf-8")
        self.assertEqual(set(gate.hygiene(paths, set())),
                         {("README.md", "broken-local-link"), ("docs/index.html", "personal-trace")})
        self.assertTrue(gate.public_path("docs/.nojekyll"))
        self.assertFalse(gate.public_path("tools/ingest.py"))
        self.assertFalse(gate.public_path("samples/lotus/荷灯调光台.html"))

    def test_audit_scans_itself(self):
        self.addCleanup(os.chdir, Path.cwd())
        os.chdir(ROOT)
        self.assertFalse(list(gate.hygiene(["tools/release_audit.py"], set())))

    def test_blend_home_paths(self):
        self.addCleanup(os.chdir, Path.cwd())
        os.chdir(self.root)
        path = Path("shot.blend")
        header = b"BLENDER-v500\x00\xff"

        def zstd_frame(data):
            # A single-segment frame containing one uncompressed final block.
            return (b"\x28\xb5\x2f\xfd\x20" + bytes([len(data)])
                    + (len(data) * 8 + 1).to_bytes(3, "little") + data)

        for encoding, home in (("raw", "/" + "home/tester"), ("gzip", "/" + "Users/tester"),
                               ("zstd", "C:" + "\\uSeRs\\tester")):
            with self.subTest(encoding=encoding):
                tail = home.encode() + b"\x00"
                data = header + tail
                if encoding == "gzip":
                    data = gzip.compress(data)
                elif encoding == "zstd":
                    data = zstd_frame(header) + zstd_frame(tail)
                path.write_bytes(data)
                try:
                    self.assertEqual(gate._blend_bytes(path), header + tail)
                except gate.ZstdUnavailable:
                    self.skipTest("No zstd decoder available")
                self.assertEqual(set(gate.hygiene([path.name], set())), {
                    (path.name, "private-home-path"), (path.name, "personal-trace")})

    def test_blend_invalid_stream_fails_closed(self):
        self.addCleanup(os.chdir, Path.cwd())
        os.chdir(self.root)
        path = Path("bad.blend")
        for data in (b"unknown", b"\x1f\x8b", b"\x28\xb5\x2f\xfd"):
            with self.subTest(data=data):
                path.write_bytes(data)
                self.assertEqual(list(gate.hygiene([path.name], set())),
                                 [(path.name, "blend-decompression-failed")])

    def test_external_denylist(self):
        self.addCleanup(os.chdir, Path.cwd())
        os.chdir(self.root)
        names = ["note.md", "scene.blend"]
        Path(names[0]).write_text("测试甲42", encoding="utf-8")
        Path(names[1]).write_bytes(b"BLENDER\xff\x00" + "测试乙03".encode())
        rules = self.root / "rules"
        with patch.dict(os.environ, STUDIO_LAB_EXTRA_DENYLIST=str(rules)):
            with self.assertRaises(OSError):
                gate.extra_denylist()
            self.assertIn((".", "invalid-extra-denylist"), gate.hygiene(names, set()))
            rules.write_text("[", encoding="utf-8")
            self.assertIn((".", "invalid-extra-denylist"), gate.hygiene(names, set()))
            rules.write_text("  # ignored\n\n  测试[甲乙]\\d+  \n", encoding="utf-8")
            self.assertEqual(len(gate.extra_denylist()), 1)
            self.assertEqual(set(gate.hygiene(names, set())), {(n, "personal-trace") for n in names})

    def test_workflow_permissions(self):
        self.addCleanup(os.chdir, Path.cwd())
        os.chdir(self.root)
        path = Path(".github/workflows/check.yml")
        path.parent.mkdir(parents=True)
        path.write_text("  id-token: write\n  persist-credentials: false\n", encoding="utf-8")
        self.assertIsNone(gate.check_metadata(path))
        path.write_text("  id-token: unexpected\n", encoding="utf-8")
        self.assertEqual(gate.check_metadata(path), "possible-credential")

    def test_real_tracked_inventory(self):
        self.assertTrue(audit_tracked())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--test", action="store_true", help="run all regression controls")
    action.add_argument("--audit-tracked", action="store_true", help="exit 1 for any tracked finding")
    args = parser.parse_args()
    if args.audit_tracked:
        raise SystemExit(0 if audit_tracked() else 1)
    unittest.main(argv=[__file__])
