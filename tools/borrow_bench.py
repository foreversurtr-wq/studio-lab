#!/usr/bin/env python3
"""Offline CLI regressions. Only the borrowed code needs its own dependencies
(NumPy for the audio, rights and color examples). No assets or installs needed.
"""
import argparse
from datetime import datetime, timedelta
import hashlib
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import textwrap
import unittest


TOOL = Path(__file__).resolve().with_name("borrow.py")
LAB = TOOL.parents[1]


class BorrowTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="borrow-")
        self.addCleanup(tmp.cleanup)
        self.project = Path(tmp.name).resolve()
        self.vendor = self.project / "vendor/studio_lab"
        self.manifest = self.vendor / "BORROW_MANIFEST.json"
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        for key in ("STUDIO_LAB_ROOT", "PYTHONPATH", "PYTHONOPTIMIZE"):
            self.env.pop(key, None)
        self.tool = TOOL

    def cli(self, *args, fail=False):
        # -S excludes site packages from the borrower itself on both runtimes.
        result = subprocess.run([sys.executable, "-I", "-X", "utf8", "-B", "-S", self.tool, *args],
                                env=self.env, cwd=self.project, capture_output=True, encoding="utf-8")
        output = result.stdout + result.stderr
        self.assertEqual(result.returncode != 0, fail, output)
        self.assertNotIn("Traceback", output)
        return output

    def pin(self, module, *options):
        self.cli("borrow", "--module", module, "--dest", self.project, *options)
        return self.read()

    def read(self):
        return json.loads(self.manifest.read_text(encoding="utf-8"))

    def verify(self, *options, fail=False):
        return self.cli("verify", "--manifest", self.manifest, *options, fail=fail)

    def isolated(self, code):
        # Use only the project vendor directory, even for bare cross-folder imports.
        prelude = """
import os, sys
from pathlib import Path
lab = Path(sys.argv[1])
vendor = Path(os.environ["PYTHONPATH"])
def check_paths():
    assert "STUDIO_LAB_ROOT" not in os.environ
    assert vendor == Path.cwd() / "vendor/studio_lab"
    assert str(vendor) in sys.path
    assert not any(Path(p).resolve().is_relative_to(lab) for p in sys.path), sys.path
check_paths()
"""
        code = prelude + textwrap.dedent(code) + "\ncheck_paths()\n"
        result = subprocess.run([sys.executable, "-B", "-c", code, LAB],
                                cwd=self.project, env=dict(self.env, PYTHONPATH=str(self.vendor)),
                                capture_output=True, encoding="utf-8")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_foley(self):
        data = self.pin("collections/audio/foley.py", "--note", "锁声 F24")
        self.assertEqual(data["note"], "锁声 F24")
        self.assertEqual(data["requested"], {"module": "collections/audio/foley.py"})
        self.assertEqual(data["external_requirements"], ["numpy", "soundfile"])
        self.assertEqual(data["studio_lab_commit"], subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=LAB, env=self.env, text=True).strip())
        self.assertIs(type(data["dirty"]), bool)
        self.assertEqual(datetime.fromisoformat(data["borrowed_at"]).utcoffset(), timedelta(0))
        self.assertNotIn(str(LAB), data["usage_hint"])
        self.assertNotIn("STUDIO_LAB_ROOT", data["usage_hint"])
        self.assertIn("import audio.foley", data["usage_hint"])
        self.assertEqual({p.relative_to(self.vendor).as_posix() for p in self.vendor.rglob("*")
                          if p.is_file()}, {"audio/foley.py", "edit/cuts.py", self.manifest.name})
        self.assertEqual(len(data["files"]), 2)
        for f in data["files"]:
            original = (LAB / f["source_relpath"]).read_bytes()
            self.assertEqual(original, (self.vendor / f["dest_relpath"]).read_bytes())
            self.assertEqual((f["sha256"], f["bytes"]), (hashlib.sha256(original).hexdigest(), len(original)))
        self.isolated("""
            from audio import foley
            assert Path(foley.__file__) == vendor / "audio/foley.py"
            assert Path(foley.cuts_mod.__file__) == vendor / "edit/cuts.py"
            anchor = foley.event_sample(24)
            assert anchor == 48000
            track = foley.pan_buffer(1.1)
            result = foley.place_take(track, anchor, [0.0] * 1440 + [1.0], 1440)
            assert result["placed_start_sample"] == 46560
            assert track[:, 0].argmax() == 48000
        """)

    def test_preprod(self):
        data = self.pin("collections/directing/preprod.py")
        self.assertEqual(data["external_requirements"], [])
        self.assertEqual(set(data["pinned"]), {"directing/" + name + ".py" for name in
                                               ("__init__", "preprod", "casebook", "staging")})
        self.isolated("""
            from directing import preprod
            assert Path(preprod.__file__) == vendor / "directing/preprod.py"
            for order, pickup in [("linger", 166), ("take_first", 104)]:
                fact = preprod.ActionTimelineFactChecker(order=order)
                assert (fact.release, fact.thread_cut, fact.pickup) == (96, 128, pickup)
                assert fact.state_at(pickup - 1)["key_holder"] == "counter"
                assert fact.state_at(pickup)["keeper_holds_key"]
                assert fact.query("after_release_before_cut_keeper_holds_key") == (pickup == 104)
                assert fact.query("keeper_knows_train_time") == "unknown"
            audit = preprod.fcpxml_beat_rounding_audit()
            assert (audit["per_board_total_frames"], audit["true_total_frames"]) == (64, 60)
            assert audit["drift_frames"] == 4 and audit["cumulative_boundaries"][-1] == 60
        """)

    def test_rights(self):
        self.pin("collections/assets/rights.py")
        self.isolated("""
            from assets import rights as r
            from dataclasses import replace
            import hashlib
            assert Path(r.__file__) == vendor / "assets/rights.py"
            card = r.AssetCard(
                asset_id="fixture", original_title="tone", author="Lab", institution="Lab",
                source_url="https://example.invalid/tone", object_id="1", representation="original",
                acquired_via="fixture", verified_date="2026-12-18", license_id="CC0",
                license_uri="https://creativecommons.org/publicdomain/zero/1.0/",
                attribution_line="Lab", changes_line="none", source_bytes_acquired=True,
                sha256=hashlib.sha256(b"tone").hexdigest(),
                clearance=r.DeliverableClearance(local_edit="yes", public_repo="yes"))
            assert r.check_clearance(card, "public_repo").allowed
            restricted = replace(card, clearance=replace(card.clearance, public_repo="no"))
            assert r.check_clearance(restricted, "local_edit").allowed
            assert not r.check_clearance(restricted, "public_repo").allowed
            lead = replace(card, source_bytes_acquired=False, sha256=None)
            assert "bytes-not-acquired" in r.check_clearance(lead, "public_repo").reasons
        """)

    def test_color(self):
        data = self.pin("collections/post/color_audit.py")
        self.assertEqual(data["external_requirements"], ["ffmpeg", "numpy"])
        self.isolated("""
            from post import color_audit as color
            assert Path(color.__file__) == vendor / "post/color_audit.py"
            assert abs(color.srgb_decode_error(0.5) - 0.21404114048223255) < 1e-14
            over = color.premult_over_check(0.8, 0.25, 0.1)
            assert over == dict(correct=0.275, double_premultiplied=0.125, dark_edge=True)
            alias = color.spatial_aliasing_rms()
            assert 0 < alias["box_rms"] < alias["point_rms"] / 4
        """)

    def test_t29_primary_link(self):
        self.cli("borrow", "--entry", "T29", "--dest", self.project)
        data = self.read()
        self.assertEqual(data["requested"], {"entry": "T29"})
        self.assertEqual(data["pinned"], ["audio/foley.py", "edit/cuts.py"])
        self.assertIn("import audio.foley", data["usage_hint"])

    def test_dotted_transitive_and_additive(self):
        mixer = self.pin("collections.audio.mixer")
        self.assertEqual(mixer["pinned"], ["audio/duck.py", "audio/foley.py",
                                         "audio/mixer.py", "edit/cuts.py"])
        self.assertEqual(mixer["external_requirements"], ["ffmpeg", "numpy", "soundfile"])
        cine = self.pin("camera.cine")
        self.assertEqual(cine["pinned"], ["camera/cine.py"])
        self.assertEqual(len(cine["files"]), 5)
        self.assertTrue({"bpy", "mathutils"}.issubset(cine["external_requirements"]))
        self.assertEqual(cine["previous_borrows"][0]["requested"], mixer["requested"])
        self.assertIn("PASS: 5 pinned files", self.verify())
        self.isolated("""
            from audio import mixer
            from camera import cine
            assert Path(mixer.__file__) == vendor / "audio/mixer.py"
            assert Path(cine.__file__) == vendor / "camera/cine.py"
            world = cine.look_at((0, 0, 0), (0, 1, 0))
            focus = cine.pull_focus(12, 0, 24, world, (0, 2, 0), (0, 6, 0))
            assert abs(focus - 3) < 1e-12
        """)

    def test_drift_refusal_and_force(self):
        self.pin("audio.foley")
        self.assertIn("PASS", self.verify())
        before = self.manifest.read_bytes()
        target = self.vendor / "edit/cuts.py"
        original = target.read_bytes()
        changed = bytes([original[0] ^ 1]) + original[1:]
        target.write_bytes(changed)
        output = self.verify(fail=True)
        self.assertIn(f"MODIFIED: {target}", output)
        self.assertNotIn("foley.py", output)
        failure = self.cli("borrow", "--entry", "T30", "--dest", self.project, fail=True)
        self.assertIn("edit/cuts.py", failure)
        self.assertIn("--force", failure)
        self.assertEqual(self.manifest.read_bytes(), before)
        self.assertEqual(target.read_bytes(), changed)
        self.assertFalse((self.vendor / "audio/duck.py").exists())
        self.pin("audio.foley", "--force")
        self.assertEqual(target.read_bytes(), original)
        self.assertIn("PASS", self.verify())

    def test_missing(self):
        self.pin("audio.foley")
        target = self.vendor / "edit/cuts.py"
        target.unlink()
        output = self.verify(fail=True)
        self.assertIn("MISSING", output)
        self.assertIn(str(target), output)
        self.assertFalse(target.exists())

    def test_paths(self):
        self.cli("borrow", "--module", "../lab.py", "--dest", self.project, fail=True)
        self.cli("borrow", "--entry", "T43", "--dest", self.project, fail=True)
        self.assertFalse(self.vendor.exists())
        data = self.pin("camera.cine")
        target = self.vendor / "camera/cine.py"
        outside = self.project / "outside.py"
        outside.write_bytes(b"# unrelated project file\n")
        target.unlink()
        target.symlink_to(outside)
        self.assertIn("symlink", self.verify(fail=True))
        self.assertIn("symlink", self.cli("borrow", "--module", "camera.cine", "--force",
                                          "--dest", self.project, fail=True))
        self.assertEqual(outside.read_bytes(), b"# unrelated project file\n")
        data["files"][0]["dest_relpath"] = "../outside.py"
        self.manifest.write_text(json.dumps(data), encoding="utf-8")
        self.assertIn("invalid", self.verify(fail=True))

    def fixture(self):
        lab = self.project / "fixture"
        self.tool = lab / "tools/borrow.py"
        self.tool.parent.mkdir(parents=True)
        self.tool.write_bytes(TOOL.read_bytes())

        def git(*args):
            subprocess.run(["git", "-c", "user.name=Fixture", "-c", "user.email=test@example.invalid",
                            "-c", "commit.gpgsign=false", "-c", "core.autocrlf=false",
                            "-c", "core.hooksPath=" + os.devnull, *args],
                           cwd=lab, env=self.env, capture_output=True, check=True)

        git("init", "-q")
        return lab, git

    def test_catalog_and_upstream(self):
        # Two commits in a disposable Lab distinguish HEAD from both working trees.
        lab, git = self.fixture()
        src = lab / "collections/example/demo.py"
        src.parent.mkdir(parents=True)
        src.write_text("value = 1\n", encoding="utf-8", newline="\n")
        (lab / "catalog.md").write_text(
            "- [T42 Demo](index#T42) · collections/example/demo.py\n", encoding="utf-8")
        git("add", "tools", "collections", "catalog.md")
        git("commit", "-qm", "fixture")
        self.cli("borrow", "--entry", "T42", "--dest", self.project)
        self.assertFalse(self.read()["dirty"])
        before = self.manifest.read_bytes()
        src.write_text("value = 2\n", encoding="utf-8")
        self.assertIn("Upstream MATCH", self.verify("--check-upstream"))
        git("commit", "-qam", "upstream change")
        src.write_text("value = 1\n", encoding="utf-8", newline="\n")
        output = self.verify("--check-upstream")
        self.assertIn("changed from", output)
        self.assertIn("Upstream DIFFERS FROM PIN: collections/example/demo.py", output)
        self.assertEqual(before, self.manifest.read_bytes())
        self.assertEqual((self.vendor / "example/demo.py").read_bytes(), b"value = 1\n")

    def test_companion_sources(self):
        lab, git = self.fixture()
        src = lab / "collections/example"
        (src / "native").mkdir(parents=True)
        files = {
            "demo.py": "from . import setup\nsource = 'native/render.cpp'\n",
            "setup.py": "COMPANION_FILES: tuple = ('preset.json', 'film.glsl')\nraise RuntimeError\n",
            "native/render.cpp": '#include <cmath>\n#include "math.h"\n',
            "native/math.h": '# include "shared.hpp"\n',
            "native/shared.hpp": '#include "math.h"\n',
            "film.glsl": "void main() {}\n",
            "preset.json": '{"gain": 1.0}\n',
            "LICENSE": "Fixture license\n",
        }
        for name, text in files.items():
            (src / name).write_text(text, encoding="utf-8")
        (src / "unrelated.json").write_text("{}", encoding="utf-8")
        git("add", "tools", "collections")
        git("commit", "-qm", "fixture")
        data = self.pin("example.demo")
        self.assertEqual(data["pinned"], sorted("example/" + name for name in files))
        self.assertIn("Upstream MATCH: collections/example/native/shared.hpp",
                      self.verify("--check-upstream"))
        target = self.vendor / "example/native/shared.hpp"
        target.write_bytes(b"changed")
        self.assertIn(f"MODIFIED: {target}", self.verify(fail=True))
        self.assertIn("--force", self.cli("borrow", "--module", "example.demo",
                                          "--dest", self.project, fail=True))
        self.pin("example.demo", "--force")
        self.assertIn("PASS", self.verify())

    def test_reject_unsafe_or_incomplete_companions(self):
        lab, git = self.fixture()
        src = lab / "collections/example"
        src.mkdir(parents=True)
        (src / "link.json").symlink_to(self.tool)
        (src / "demo.cpp").write_bytes(b'#include "missing.h"\n')
        git("add", "tools")
        git("commit", "-qm", "fixture")
        for value, reason in (("['../escape.json']", "invalid relative path"),
                              ("['link.json']", "symlink"),
                              ("['demo.cpp']", "missing companion"),
                              ("['missing.json']", "missing companion"),
                              ("['film.mp4']", "unsupported companion"),
                              ("get_paths()", "COMPANION_FILES")):
            with self.subTest(value=value):
                (src / "demo.py").write_text(f"COMPANION_FILES = {value}\n", encoding="utf-8")
                self.assertIn(reason, self.cli("borrow", "--module", "example.demo",
                                               "--dest", self.project, fail=True))
                self.assertFalse(self.vendor.exists())

    def test_t17_private_replay(self):
        # Mirror the private T17 layout without requiring private material.
        lab, git = self.fixture()
        prefix = "studies/private/experiments/M09/"
        src = lab / prefix
        (lab / "collections").mkdir()
        (lab / "collections/README.md").write_text(
            f"## T17 Test\n[replay](../{prefix}replay.py)\n", encoding="utf-8")
        (src / "503").mkdir(parents=True)
        (src / "replay.py").write_bytes(b"build(here/'503/main.cpp')\n")
        (src / "503/main.cpp").write_bytes(b'#include "film.hpp"\n')
        (src / "503/film.hpp").write_bytes(b"#pragma once\n")
        git("add", "tools", "collections")
        git("commit", "-qm", "fixture")
        args = ("borrow", "--entry", "T17", "--dest", self.project)
        self.assertIn("--allow-private", self.cli(*args, fail=True))
        self.cli(*args, "--allow-private")
        names = [prefix + p for p in ("503/film.hpp", "503/main.cpp", "replay.py")]
        self.assertEqual(self.read()["not_in_commit"], names)
        self.assertEqual(self.read()["pinned"], names)
        self.assertIn("PASS: 3 pinned files", self.verify())

    def test_film_receipt_sources(self):
        code = """
import sys
sys.path.insert(0, sys.argv[1])
from borrow import ROOT, COLL, native_sources
for film in ("firstlight", "key"):
    folder = ROOT / "samples" / film / "source"
    paths = native_sources(folder)
    assert paths == sorted(set(paths))
    assert all(p.is_absolute() and p.is_file() and p.name != "flow.py" for p in paths)
    required = {ROOT / "tools/borrow.py", ROOT / "tools/job_guard.py", COLL / "lighting/microsurface.py",
                COLL / "lighting/slopes.py", COLL / "edit/timeline.py", COLL / "music/phrase.py"}
    required.update(folder / name for name in ("scene.py", "render.py", "assemble.py", "sound.py"))
    required.update((COLL / "audio").rglob("*.py"))
    assert not required.difference(paths), required.difference(paths)
"""
        result = subprocess.run([sys.executable, "-I", "-X", "utf8", "-B", "-S", "-c", code, TOOL.parent],
                                env=self.env, cwd=self.project, capture_output=True, encoding="utf-8")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_private_borrow_requires_explicit_opt_in(self):
        lab, git = self.fixture()
        src = lab / "studies/private/probe.py"
        src.parent.mkdir(parents=True)
        # The privacy check must run before parsing even a malformed script.
        src.write_text("invalid syntax !\n", encoding="utf-8")
        (lab / "catalog.md").write_text(
            "- [T16 Script](index#T16) · studies/private/probe.py\n", encoding="utf-8")
        git("add", "tools", "catalog.md")
        git("commit", "-qm", "fixture")
        for options in ((), ("--force",)):
            with self.subTest(options=options):
                output = self.cli("borrow", "--entry", "T16", "--dest", self.project,
                                  *options, fail=True)
                self.assertIn("--allow-private", output)
                self.assertFalse(self.vendor.exists())

    def test_ignored_script_provenance(self):
        lab, git = self.fixture()
        (lab / "collections").mkdir()
        (lab / "collections/README.md").write_text(
            "## T16 Script\n[inspect](../studies/private/probe.py)\n", encoding="utf-8")
        (lab / ".gitignore").write_text("/studies/private/\n", encoding="utf-8")
        name = "studies/private/probe.py"
        (lab / name).parent.mkdir(parents=True)
        (lab / name).write_text("raise RuntimeError('must never run')\n", encoding="utf-8")
        git("add", "tools", "collections", ".gitignore")
        git("commit", "-qm", "fixture")
        self.cli("borrow", "--entry", "T16", "--dest", self.project, "--allow-priv", fail=True)
        self.assertFalse(self.vendor.exists())
        output = self.cli("borrow", "--entry", "T16", "--dest", self.project, "--allow-private")
        self.assertIn("Local only", output)
        self.assertEqual((self.vendor / name).read_bytes(), (lab / name).read_bytes())
        data = self.read()
        self.assertFalse(data["dirty"])
        self.assertEqual(data["not_in_commit"], [name])
        self.assertIn(f"Upstream NOT IN HEAD: {name}", self.verify("--check-upstream"))
        env, _, flag, code = shlex.split(data["usage_hint"])
        subprocess.run([sys.executable, "-B", flag, code], cwd=self.project,
                       env=dict(self.env, PYTHONPATH=env.split("=", 1)[1]), capture_output=True, check=True)

    def test_bridge(self):
        self.env["STUDIO_LAB_ROOT"] = str(LAB)
        output = self.cli("check-bridge")
        script = Path(self.env.pop("VIDEO_STUDIO_LOOKUP", "")).expanduser()
        self.assertIn("PASS:" if script.is_file() else "SKIP:", output)
        self.env.pop("STUDIO_LAB_ROOT")
        self.env["HOME"] = str(self.project)
        self.env["USERPROFILE"] = str(self.project)
        self.assertIn("SKIP:", self.cli("check-bridge"))
        self.assertEqual(list(self.project.iterdir()), [])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--test", action="store_true", required=True)
    parser.parse_args()
    unittest.main(argv=[sys.argv[0]])
