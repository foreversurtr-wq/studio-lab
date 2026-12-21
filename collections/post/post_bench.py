"""P05 numeric controls and handoff gates. No media files are written."""

import argparse
from pathlib import Path
import struct
import subprocess
import unittest

import numpy as np

if __package__:
    from . import color_audit as audit
else:
    import color_audit as audit


ROOT = Path(__file__).resolve().parents[2]
MAGIC = b"\x76\x2f\x31\x01"


def _attr(name, kind, data):
    return name.encode() + b"\0" + kind.encode() + b"\0" + struct.pack("<I", len(data)) + data


def _header(channels, compression=0, extra=b""):
    chlist = b"".join(name.encode() + b"\0" + struct.pack("<i4xii", kind, 1, 1)
                      for name, kind in channels)
    window = struct.pack("<4i", 0, 0, 3, 0)
    return b"".join([
        _attr("channels", "chlist", chlist + b"\0"),
        _attr("compression", "compression", bytes([compression])),
        _attr("dataWindow", "box2i", window),
        _attr("displayWindow", "box2i", window),
        _attr("lineOrder", "lineOrder", b"\0"),
        _attr("pixelAspectRatio", "float", struct.pack("<f", 1)),
        _attr("screenWindowCenter", "v2f", struct.pack("<ff", 0, 0)),
        _attr("screenWindowWidth", "float", struct.pack("<f", 1)),
        extra, b"\0",
    ])


def _exr(header, flags=0):
    return MAGIC + struct.pack("<I", 2 | flags) + header


def _float_plate():
    # The published examples do not specify all 16 components or the Blender attributes.
    rgba = np.array([[0.18, 0.30, 0.18, 1], [-0.25, 0.25, 0.125, 0.25],
                     [4, 0, 0.5, 1], [16, 0, 0, 0.25]], dtype=np.float64)
    header = _exr(_header([(c, 2) for c in "ABGR"], extra=_attr("writer", "string", b"StudioLab P05")))
    pixels = rgba[:, ::-1].T.astype("<f4").tobytes()
    return header + struct.pack("<Qii", len(header) + 8, 0, len(pixels)) + pixels, rgba


class ColorBench(unittest.TestCase):
    def test_over_and_roughness(self):
        roughness = audit.srgb_decode_error(0.5)
        self.assertAlmostEqual(roughness, 0.21404114048223255, places=14)
        self.assertAlmostEqual(audit.srgb_decode_error(0.02), 0.02 / 12.92)
        result = audit.premult_over_check(0.8, 0.25, 0.1)
        self.assertEqual(result, dict(correct=0.275, double_premultiplied=0.125, dark_edge=True))
        self.assertEqual(result, audit.premult_over_check(0.2, 0.25, 0.1, premultiplied=True))
        opaque = audit.premult_over_check([4, 0, -0.25], 1, [0.1] * 3)
        self.assertEqual(opaque["correct"], [4, 0, -0.25])
        self.assertFalse(opaque["dark_edge"])
        with self.assertRaises(ValueError):
            audit.premult_over_check(0.8, 1.01, 0.1)
        print(f"Roughness 0.5 -> {roughness:.12f}, over {result['correct']} vs {result['double_premultiplied']}")

    def test_aliasing(self):
        rms = audit.spatial_aliasing_rms()
        self.assertAlmostEqual(rms["point_rms"], 0.6073, places=4)
        self.assertAlmostEqual(rms["box_rms"], 0.1420, places=4)
        self.assertEqual(audit.spatial_aliasing_rms(speed_px=0), dict(point_rms=0, box_rms=0))
        print(f"Temporal RMS (119 differences) {rms['point_rms']:.10f} -> {rms['box_rms']:.10f}")

    def test_crypto(self):
        result = audit.crypto_half_truncation_audit()
        self.assertEqual(result["original_bits"], 0x3F812345)
        self.assertEqual(result["roundtrip_bits"], 0x3F812000)
        self.assertTrue(result["corrupted"])
        self.assertFalse(audit.crypto_half_truncation_audit(0x3F800000)["corrupted"])
        with self.assertRaisesRegex(ValueError, "FLOAT"):
            audit.crypto_half_truncation_audit(channels={"CryptoAsset00.r": "HALF"})
        print(f"Crypto ID {result['original_bits']:#010x} -> {result['roundtrip_bits']:#010x}")

    def test_live_chroma(self):
        checks = [audit.check_thin_graphics_chroma_safety(stripe_width=w, phase=p)
                  for w, p in [(1, 0), (2, 0), (2, 1)]]
        self.assertEqual([c["passes_probe"] for c in checks], [False, True, False])
        one, aligned, shifted = [c["probe"] for c in checks]
        self.assertAlmostEqual(one["luma"][0], 79.1184)
        self.assertAlmostEqual(one["luma"][1], 79.1246)
        brew = Path("/opt/homebrew/bin/ffmpeg")
        if brew.is_file():
            self.assertEqual(one["ffmpeg_bin"], str(brew))
        print(f"Live {one['ffmpeg_bin']} bilinear BT.709, R-B contrast (P05 aligned 2px 420 = 401 ±2)")
        for p in (one, aligned, shifted):
            print(f"  {p['stripe_width']}px phase {p['phase']}  RGB {p['original']:g}"
                  f"  444 {p['yuv444p']:g}  420 {p['yuv420p']:g}")
            self.assertEqual(p["original"], 399)
            self.assertAlmostEqual(p["yuv444p"], 400, delta=2)
        self.assertEqual(one["yuv420p"], 0)
        self.assertEqual(one["means"]["yuv420p"][0], one["means"]["yuv420p"][1])
        self.assertAlmostEqual(aligned["yuv420p"], 401, delta=2)
        self.assertEqual(shifted["yuv420p"], 0)
        gray = audit.check_thin_graphics_chroma_safety((0, 0, 0), (255, 255, 255))
        self.assertTrue(gray["passes_probe"])
        self.assertEqual(gray["probe"]["yuv420p"], 0)  # R-B alone is ambiguous.


class HeaderBench(unittest.TestCase):
    def test_float_scanline(self):
        data, original = _float_plate()
        self.assertEqual(len(data), 442)
        header = audit.inspect_exr_header(data)
        self.assertEqual(header["channels"], {name: "FLOAT" for name in "ABGR"})
        self.assertEqual(header["compression"], "NONE")
        self.assertEqual(header["dataWindow"], (0, 0, 3, 0))
        # Decode this known one-row, uncompressed fixture only. No generalized pixel reader.
        offset, = struct.unpack_from("<Q", data, len(data) - (8 + 8 + 64))
        self.assertEqual(struct.unpack_from("<ii", data, offset), (0, 64))
        planes = np.frombuffer(data, "<f4", offset=offset + 8).reshape(4, 4)
        actual = planes[::-1].T.astype(np.float64)
        self.assertEqual(actual[1:, 0].tolist(), [-0.25, 4, 16])
        self.assertEqual(actual[1, 3], 0.25)
        error = float(np.abs(actual - original).max())
        self.assertAlmostEqual(error, 1.19e-8, delta=0.005e-8)
        # Independent EXR decoder verifies that this byte stream is a readable image.
        cmd = [audit._ffmpeg_program(), "-v", "error", "-f", "image2pipe", "-c:v", "exr",
               "-frame_size", str(len(data)), "-i", "pipe:0", "-frames:v", "1",
               "-f", "rawvideo", "-pix_fmt", "gbrapf32le", "pipe:1"]
        decoded = subprocess.run(cmd, input=data, stdout=subprocess.PIPE, check=True, timeout=15)
        gbra = np.frombuffer(decoded.stdout, "<f4").reshape(4, 4)
        np.testing.assert_array_equal(gbra[[2, 0, 1, 3]].T, actual)
        print(f"Synthetic EXR + FFmpeg {len(data)} B 4x1 FLOAT RGBA, max error {error:.12g}")

    def test_real_plate(self):
        header = audit.inspect_exr_header(ROOT / "samples/lotus/plates/0128.exr")
        self.assertFalse(header["multipart"] or header["tiled"] or header["deep"])
        self.assertEqual(header["dataWindow"], (0, 0, 1119, 559))
        self.assertEqual(header["displayWindow"], header["dataWindow"])
        self.assertEqual(header["compression"], "ZIP")
        self.assertEqual(header["colorInteropID"], "lin_rec709_scene")
        channels = header["channels"]
        self.assertEqual(len(channels), 24)
        self.assertEqual(set(channels.values()), {"FLOAT"})
        self.assertEqual({k.split(".")[-1] for k in channels}, set("RGB"))
        self.assertIn("ViewLayer.Combined.R", channels)
        print("0128.exr single scanline part, 1120x560 ZIP, 24 FLOAT channels, RGB only, lin_rec709_scene")

    def test_multipart_and_tiles(self):
        def part(name, kind, channels, extra=b""):
            return _header(channels, extra=_attr("name", "string", name)
                           + _attr("type", "string", kind)
                           + _attr("chunkCount", "int", struct.pack("<i", 1)) + extra)

        tile = _attr("tiles", "tiledesc", struct.pack("<IIB", 4, 1, 0))
        first = part(b"beauty", b"scanlineimage", [("R", 1)])
        second = part(b"data", b"tiledimage", [("CryptoObject00.R", 2), ("Z", 0)], tile)
        result = audit.inspect_exr_header(_exr(first + second + b"\0", 0x1000))
        self.assertTrue(result["multipart"] and result["tiled"])
        self.assertEqual(result["parts"][0]["channels"], {"R": "HALF"})
        self.assertEqual(result["parts"][1]["channels"], {"CryptoObject00.R": "FLOAT", "Z": "UINT"})
        self.assertTrue(audit.inspect_exr_header(_exr(second, 0x200))["tiled"])
        bad = part(b"data", b"scanlineimage", [("ViewLayer.CryptoMaterial00.R", 1)])
        with self.assertRaisesRegex(ValueError, "FLOAT"):
            audit.inspect_exr_header(_exr(first + bad + b"\0", 0x1000))
        # Part names can carry the entire layer identity, leaving only R/G/B/A on disk.
        custom = _attr("cryptomatte/1234567/name", "string", b"IDs")
        declared = part(b"beauty", b"scanlineimage", [("R", 1)], custom)
        for label in (b"CryptoObject00", b"IDs00"):
            bad = part(label, b"scanlineimage", [(c, 1) for c in "ABGR"])
            with self.subTest(label=label), self.assertRaisesRegex(ValueError, "FLOAT"):
                audit.inspect_exr_header(_exr(declared + bad + b"\0", 0x1000))
        qualified = _attr("cryptomatte/1234567/name", "string", b"ViewLayer.IDs")
        split = part(b"ViewLayer", b"scanlineimage", [("IDs00.R", 1)], qualified)
        with self.assertRaisesRegex(ValueError, "FLOAT"):
            audit.inspect_exr_header(_exr(first + split + b"\0", 0x1000))
        with self.assertRaisesRegex(ValueError, "Deep"):
            deep = part(b"smoke", b"deepscanline", [("Z", 2)])
            audit.inspect_exr_header(_exr(first + deep + b"\0", 0x1000))

    def test_rejected_headers(self):
        valid = _header([("R", 2)])
        custom = _attr("cryptomatte/1234567/name", "string", b"IDs")
        invalid = [b"xxxx" + _exr(valid)[4:], _exr(valid, 0x800), _exr(valid)[:-1],
                   _exr(valid, 0x100), _exr(valid, 0x1000), _exr(_header([("R", 3)])),
                   _exr(_header([("R", 1), ("R", 2)])), _exr(_header([("IDs00.r", 1)], extra=custom)),
                   _exr(_header([("Crypto00.B", 0)])), _exr(_header([("Crypto00.G", 2)], 5)),
                   _exr(b"channels\0chlist\0\xff\xff\xff\x7f")]
        for i, data in enumerate(invalid):
            with self.subTest(case=i), self.assertRaises(ValueError):
                audit.inspect_exr_header(data)


class SidecarBench(unittest.TestCase):
    def test_contract(self):
        case = dict(shot="wood-A", frame=0, fps="24000/1001", resolution=[128, 64],
                    camera="A", world_unit="m", material_model="Principled v2",
                    texture_roles={"grain.exr": "roughness / data"}, alpha_mode="none",
                    color_space="Linear Rec.709", ocio_config="demo config",
                    display="sRGB", view="AgX", passes=["Combined"], verification_state="pending")
        self.assertTrue(audit.validate_shot_sidecar(case))
        self.assertTrue(audit.validate_shot_sidecar(dict(case, fps=24, texture_roles={})))
        for key in case:
            missing = case.copy()
            del missing[key]
            with self.subTest(missing=key), self.assertRaisesRegex(ValueError, key):
                audit.validate_shot_sidecar(missing)
        for key, value in (("frame", False), ("fps", float("nan")), ("fps", "1/0"), ("fps", 0),
                           ("resolution", [128, -1]), ("texture_roles", {"a": ""}), ("passes", []),
                           ("passes", ["Z", "Z"]), ("view", " "), ("verification_state", None)):
            with self.subTest(invalid=key), self.assertRaisesRegex(ValueError, key):
                audit.validate_shot_sidecar(dict(case, **{key: value}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--test", action="store_true", required=True, help="run all tests, including FFmpeg")
    parser.parse_args()
    unittest.main(argv=["post_bench"])
