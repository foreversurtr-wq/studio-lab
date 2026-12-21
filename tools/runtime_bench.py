"""CPU-only checks for tool discovery and optional external verification."""
import argparse
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "collections"))
import runtime


class RuntimeTests(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {}, clear=True)
        env.start()
        self.addCleanup(env.stop)

    def test_find_python(self):
        with patch.dict(sys.modules):
            sys.modules.pop("bpy", None)
            self.assertEqual(runtime.find_python(), sys.executable)
            sys.modules["bpy"] = object()
            with patch("shutil.which", side_effect=[None, "python.exe"]):
                self.assertEqual(runtime.find_python(), "python.exe")
            with patch("shutil.which", return_value=None):
                self.assertEqual(runtime.find_python(), "python")
            with patch("shutil.which", return_value="host/python3"):
                self.assertEqual(runtime.find_python(), "host/python3")
            os.environ["STUDIO_LAB_PYTHON"] = "configured"
            self.assertEqual(runtime.find_python(), "configured")

    def test_sheet_font(self):
        fonts = Mock()
        with patch.dict(sys.modules, {"PIL": SimpleNamespace(ImageFont=fonts)}):
            fonts.truetype.side_effect = OSError
            self.assertIs(runtime.sheet_font("missing.ttc", 18, 2), fonts.load_default.return_value)
            fonts.load_default.assert_called_once_with()
            self.assertEqual(fonts.truetype.call_args_list[0].kwargs, {"index": 2})
            fonts.truetype.side_effect = None
            os.environ["STUDIO_LAB_CJK_FONT"] = "custom.otf"
            runtime.sheet_font(None, 18)
            fonts.truetype.assert_called_with("custom.otf", 18, index=0)

    def test_colormanagement(self):
        for program, resources in (("MacOS/Blender", "Resources"), ("blender", "."), ("blender.exe", ".")):
            with self.subTest(program), tempfile.TemporaryDirectory() as tmp:
                base = Path(tmp).resolve()
                os.environ["BLENDER_BIN"] = str(base / program)
                self.assertIsNone(runtime.find_blender_colormanagement())
                for version in ("4.9", "4.10"):
                    folder = base / resources / version / "datafiles/colormanagement"
                    folder.mkdir(parents=True)
                self.assertEqual(runtime.find_blender_colormanagement(), folder)

    def test_binaries(self):
        with patch("shutil.which", side_effect=lambda name: "/test/bin/" + name):
            self.assertEqual(runtime.find_tool("ffmpeg"), "/test/bin/ffmpeg")
            self.assertEqual(runtime.find_blender(), "/test/bin/blender")
            os.environ.update(FFMPEG_BIN="custom", BLENDER_BIN="editor", BLENDER_PYTHON="python")
            self.assertEqual(runtime.find_tool("ffmpeg"), "custom")
            self.assertEqual(runtime.find_blender(), "editor")
            self.assertEqual(runtime.find_blender_python(), "python")

    def test_windows_install_order(self):
        with tempfile.TemporaryDirectory() as tmp, patch("shutil.which", return_value=None):
            os.environ["PROGRAMFILES"] = tmp
            for version in ("4.9", "4.10"):
                exe = Path(tmp) / "Blender Foundation" / f"Blender {version}" / "blender.exe"
                exe.parent.mkdir(parents=True)
                exe.touch()
            self.assertEqual(runtime.find_blender(), str(exe))

    def test_bundled_python(self):
        for program, relative in (("MacOS/Blender", "Resources/5.2/python/bin/python3.13"),
                                  ("blender", "5.2/python/bin/python3"),
                                  ("blender.exe", "5.2/python/bin/python.exe")):
            with self.subTest(program), tempfile.TemporaryDirectory() as tmp:
                base = Path(tmp).resolve()
                os.environ["BLENDER_BIN"] = str(base / program)
                self.assertIsNone(runtime.find_blender_python())
                python = base / relative
                python.parent.mkdir(parents=True)
                python.touch()
                self.assertEqual(runtime.find_blender_python(), str(python))

    def test_device_order_and_fallback(self):
        probes = []

        def refresh():
            probes.append(prefs.compute_device_type)
            if prefs.compute_device_type == "OPTIX":
                raise TypeError("unsupported")

        prefs = SimpleNamespace(refresh_devices=refresh, devices=[
            SimpleNamespace(type=k, use=False) for k in ("HIP", "CPU", "ONEAPI")])
        self.assertEqual(runtime.select_cycles_device(prefs), "HIP")
        self.assertEqual(probes, ["OPTIX", "CUDA", "METAL", "HIP"])
        with self.assertRaisesRegex(RuntimeError, "METAL unavailable"):
            runtime.select_cycles_device(prefs, "METAL")
        os.environ["STUDIO_LAB_DEVICE"] = "ONEAPI"
        self.assertEqual(runtime.select_cycles_device(prefs, None), "ONEAPI")
        self.assertEqual(runtime.select_cycles_device(prefs, "AUTO"), "HIP")
        self.assertEqual(runtime.select_cycles_device(prefs, "CPU"), "CPU")
        self.assertEqual([d.type for d in prefs.devices if d.use], ["CPU"])
        prefs.devices = [SimpleNamespace(type="CPU", use=False)]
        self.assertEqual(runtime.cycles_hardware(prefs, "AUTO"), ("CPU", ["CPU"]))
        self.assertTrue(prefs.devices[0].use)

    def test_lightkit_backend(self):
        class Scene(dict):
            render = SimpleNamespace()
            cycles = SimpleNamespace()

        bpy = MagicMock()
        prefs = bpy.context.preferences.addons["cycles"].preferences
        devices = sorted(runtime.VALID_CYCLES_DEVICES)
        prefs.devices = [SimpleNamespace(type=k, name=k + " card", use=False) for k in devices]
        with patch.dict(sys.modules, {"bpy": bpy, "mathutils": Mock()}):
            from lighting import lightkit
            scene = Scene()
            self.assertEqual(lightkit.device_backend(scene), "CPU")
            for backend in devices:
                with self.subTest(backend):
                    label = lightkit.device(scene, requested=backend)
                    self.assertEqual(label, "CPU" if backend == "CPU" else backend + " card")
                    self.assertEqual(scene.cycles.device, "CPU" if backend == "CPU" else "GPU")
                    self.assertEqual(lightkit.device_backend(scene), backend)
            self.assertEqual(lightkit.configure_device(scene, use_metal=False), ("CPU", "CPU"))
            self.assertEqual(lightkit.device_backend(scene), "CPU")

    def test_flow_opt_in(self):
        parser = argparse.ArgumentParser()
        runtime.add_flow_options(parser)
        self.assertIsNone(runtime.resolve_flow(parser.parse_args([])))
        os.environ["VIDEO_STUDIO_FLOW"] = __file__ + ".missing"
        with self.assertRaises(FileNotFoundError):
            runtime.resolve_flow(parser.parse_args([]))
        self.assertIsNone(runtime.resolve_flow(parser.parse_args(["--skip-flow"])))
        self.assertEqual(runtime.resolve_flow(parser.parse_args(["--flow", __file__])),
                         Path(__file__).resolve())


if __name__ == "__main__":
    unittest.main()
