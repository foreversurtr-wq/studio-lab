"""Discovery shared by standalone scripts, Blender and borrowed modules."""
from __future__ import annotations

import os
from pathlib import Path
import re
import shutil
import sys

_GPU_ORDER = ("OPTIX", "CUDA", "METAL", "HIP", "ONEAPI")
VALID_CYCLES_DEVICES = {*_GPU_ORDER, "CPU"}


def find_python() -> str:
    """Find a host interpreter even when sys.executable is Blender."""
    if override := os.getenv("STUDIO_LAB_PYTHON"):
        return override
    if "bpy" not in sys.modules:
        return sys.executable
    return shutil.which("python3") or shutil.which("python") or "python"


def _version(path):
    return tuple(map(int, re.findall(r"\d+", path.name)))


def find_blender() -> str | None:
    if binary := os.getenv("BLENDER_BIN") or shutil.which("blender"):
        return binary
    if base := os.getenv("PROGRAMFILES"):
        installs = (Path(base) / "Blender Foundation").glob("Blender*/blender.exe")
        for exe in sorted(installs, key=lambda p: _version(p.parent), reverse=True):
            if exe.is_file():
                return str(exe)
    mac = Path("/Applications/Blender.app/Contents/MacOS/Blender")
    return str(mac) if mac.is_file() else None


def _blender_versions():
    if binary := find_blender():
        base = Path(binary).resolve().parent
        versions = [p for root in (base.parent / "Resources", base)
                    for p in root.glob("[0-9]*") if p.is_dir()]
        yield from sorted(versions, key=_version, reverse=True)


def find_blender_colormanagement() -> Path | None:
    for version in _blender_versions():
        folder = version / "datafiles/colormanagement"
        if folder.is_dir():
            return folder
    return None


def find_blender_python() -> str | None:
    if override := os.getenv("BLENDER_PYTHON"):
        return override
    for version in _blender_versions():
        folder = version / "python/bin"
        for path in sorted(folder.glob("python*")):
            if re.fullmatch(r"python(?:3(?:\.\d+)?|\.exe)", path.name) and path.is_file():
                return str(path)
    return None


def find_tool(name: str) -> str:
    brew = Path("/opt/homebrew/bin") / name
    return (os.getenv(name.upper() + "_BIN") or shutil.which(name)
            or (str(brew) if brew.is_file() else name))


def requested_device(requested=None):
    choice = (requested or os.getenv("STUDIO_LAB_DEVICE") or "AUTO").upper()
    if choice != "AUTO" and choice not in VALID_CYCLES_DEVICES:
        raise ValueError(f"Unknown Cycles device {choice!r}")
    return choice


def select_cycles_device(prefs, requested=None) -> str:
    """Enable only matching devices. Callers set the scene to CPU on fallback."""
    choice = requested_device(requested)
    for backend in (_GPU_ORDER if choice == "AUTO" else (choice,)):
        if backend == "CPU":
            break
        try:
            prefs.compute_device_type = backend
            prefs.refresh_devices()
        except (TypeError, ValueError, RuntimeError):
            continue
        if any(d.type == backend for d in prefs.devices):
            for device in prefs.devices:
                device.use = device.type == backend
            return backend
    if choice not in ("AUTO", "CPU"):
        raise RuntimeError(f"{choice} unavailable. No implicit CPU fallback.")
    for device in getattr(prefs, "devices", ()):
        device.use = device.type == "CPU"
    return "CPU"


def cycles_hardware(prefs, requested=None):
    backend = select_cycles_device(prefs, requested)
    if backend == "CPU":
        return backend, ["CPU"]
    names = [d.name for d in prefs.devices if d.use and d.type == backend]
    return backend, names


def add_flow_options(parser):
    parser.add_argument("--flow", type=Path, help="External flow.py (default VIDEO_STUDIO_FLOW)")
    parser.add_argument("--skip-flow", action="store_true", help="Run local checks only")


def resolve_flow(args):
    value = args.flow or os.getenv("VIDEO_STUDIO_FLOW")
    if args.skip_flow or not value:
        print("External flow verification skipped", "(--skip-flow)" if args.skip_flow
              else "(no external flow script)")
        return None
    path = Path(value).expanduser().resolve()
    if not path.is_file():
        raise FileNotFoundError(f"External flow script not found: {path}")
    return path


def sheet_font(preferred, size, index=0):
    """Use the reference typeface when installed, otherwise a portable fallback."""
    from PIL import ImageFont
    for face in (preferred, os.getenv("STUDIO_LAB_CJK_FONT"), "NotoSansCJK-Regular.ttc",
                 "NotoSansSC-Regular.otf", "wqy-zenhei.ttc", "msyh.ttc", "simhei.ttf",
                 "DejaVuSans.ttf", "arial.ttf"):
        if not face:
            continue
        try:
            return ImageFont.truetype(str(face), size, index=index if face == preferred else 0)
        except OSError:
            pass
    return ImageFont.load_default()
