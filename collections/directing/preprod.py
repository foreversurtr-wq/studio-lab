"""R06. Narrow checks on the Key action, board timing and plain-text drafts."""
from dataclasses import dataclass, field
from fractions import Fraction
from functools import lru_cache
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import re
import sys


@lru_cache(maxsize=1)
def _key_action():
    """Bind to this checkout's Key, even when another sample imported 'scene'."""
    root = Path(__file__).resolve().parent.parent.parent
    path = root / "samples/key/source/scene.py"
    if not path.is_file() and not (root / "tools/check_studio.py").is_file():
        return None  # Standalone copy of the directing collection.
    spec = spec_from_file_location("_studio_key_scene", path)
    scene = module_from_spec(spec)
    # The sample configures imports for its own Blender scripts.
    search_path, no_bytecode = sys.path[:], sys.dont_write_bytecode
    try:
        spec.loader.exec_module(scene)
    finally:
        sys.path[:] = search_path
        sys.dont_write_bytecode = no_bytecode
    return scene.Action


@dataclass(frozen=True)
class ActionTimelineFactChecker:
    """The two 216-frame performances in samples/key. Queries can seek freely."""

    order: str = "linger"
    release: int = field(init=False)
    thread_cut: int = field(init=False)
    pickup: int = field(init=False)

    def __post_init__(self):
        if self.order not in ("linger", "take_first"):
            raise ValueError("Expected linger or take_first")

        Action = _key_action()
        if Action is None:
            anchors = (96, 128, 166 if self.order == "linger" else 104)
        else:
            action = Action(self.order)
            anchors = (action.release, action.thread_cut, action.pickup)
        for name, value in zip(("release", "thread_cut", "pickup"), anchors):
            object.__setattr__(self, name, value)

    def state_at(self, frame):
        """Release is the last finger contact. No event discloses the train time."""
        if type(frame) is not int or not 0 <= frame < 216:
            raise ValueError("Expected a frame in [0,216)")
        holder = "visitor"
        if frame > self.release:
            holder = "counter"
        if frame >= self.pickup:
            holder = "keeper"
        return dict(key_holder=holder, keeper_holds_key=holder == "keeper",
                    thread_cut=frame >= self.thread_cut, keeper_knows_train_time="unknown")

    def query(self, fact):
        """The window question means 'ever held strictly between the two events?'"""
        if fact == "at_release_keeper_holds_key":
            return self.state_at(self.release)["keeper_holds_key"]
        if fact == "after_release_before_cut_keeper_holds_key":
            return any(self.state_at(f)["keeper_holds_key"]
                       for f in range(self.release + 1, self.thread_cut))
        if fact == "after_release_keeper_not_yet_taken":
            return not self.query("after_release_before_cut_keeper_holds_key")
        if fact == "keeper_knows_train_time":
            return self.state_at(215)[fact]
        raise KeyError(fact)


def fcpxml_beat_rounding_audit(bpm=96.0, fps=24.0, subdivision=4, count=16):
    """Compare positive half-up rounding per board and at absolute boundaries."""
    bpm, fps = Fraction(str(bpm)), Fraction(str(fps))
    if bpm <= 0 or fps <= 0 or any(type(n) is not int or n <= 0 for n in (subdivision, count)):
        raise ValueError("Expected positive BPM, frame rate, integer subdivision and board count")
    seconds = 60 / (bpm * subdivision)
    frames = seconds * fps
    # Math.round for nonnegative values, including ties such as F22.5.
    boundaries = [int(i * frames + Fraction(1, 2)) for i in range(count + 1)]
    per_board_total = boundaries[1] * count
    true_total = frames * count
    drift = per_board_total - true_total
    return dict(board_ms=float(seconds * 1000), board_frames=float(frames),
                rounded_board_frames=boundaries[1], per_board_total_frames=per_board_total,
                true_total_frames=float(true_total), drift_frames=float(drift),
                drift_ms=float(drift * 1000 / fps), cumulative_boundaries=boundaries)


def _draft_lines(script_text):
    """Retain source line indices for the cue audit, including redacted lines."""
    text = script_text.removeprefix("\ufeff")
    pairs = {"[[": "]]", "/*": "*/"}
    expected = []
    public = []
    cursor = 0
    for mark in re.finditer(r"\[\[|\]\]|/\*|\*/", text):
        if not expected:
            public.append(text[cursor:mark.start()])
            start = mark.start()
        token = mark.group()
        if token in pairs:
            expected.append(pairs[token])
        elif not expected or token != expected.pop():
            raise ValueError("Mismatched private markup")
        if not expected:
            cursor = mark.end()
            public.extend(re.findall(r"\r\n?|\n", text[start:cursor]))
    if expected:
        raise ValueError("Unclosed private markup")
    public.append(text[cursor:])
    # Pasting a second draft can leave a BOM or zero-width space before a marker.
    for line in "".join(public).splitlines(keepends=True):
        private = re.match(r"^[\s\ufeff\u200b]*[#=]", line) and line.strip() != "==="
        yield "" if private else line


def strip_private_notes(script_text):
    """Drop notes, boneyards, sections and synopses. Reject mismatched blocks
    without including draft text in the error. Preserve public line endings.
    """
    return "".join(_draft_lines(script_text))


# Fountain.js 0.1.10, fcfa86a, regex.dialogue through the optional dual marker.
# The original requires a newline immediately after this entire cue.
_DIALOGUE_CUE = re.compile(r"^([A-Z*_]+[0-9A-Z (._\-')]*)\^?")


def fountain_cjk_audit(script_text):
    """Probe the pinned cue rule on blank-separated cue + dialogue blocks."""
    lines = list(_draft_lines(script_text))
    results = []
    for i, line in enumerate(lines[:-1]):
        if (i and lines[i - 1].strip()) or not lines[i + 1].strip():
            continue
        cue = line.strip()
        if not cue or cue.startswith("."):
            continue
        passes = _DIALOGUE_CUE.fullmatch(cue)
        results.append(dict(line=i + 1, cue=cue, classification="character" if passes else "action"))
    return results
