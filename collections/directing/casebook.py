"""D02/D06. Local choices, observable changes and limits of transfer."""
from dataclasses import dataclass


def _require_text(*values):
    if not all(isinstance(v, str) and v.strip() for v in values):
        raise ValueError("Case evidence must be nonempty text")


@dataclass(frozen=True)
class CounterfactualVariant:
    """An alternative and a condition under which the comparison fails."""

    staging_choice: str
    observable_difference: str
    failure_mode: str

    def __post_init__(self):
        _require_text(self.staging_choice, self.observable_difference, self.failure_mode)


# A closed problem index. Neither record accepts style tags or numerical ratings.
TOPICS = ("reveal", "continuity", "reaction", "relight")


@dataclass(frozen=True)
class DirectorCase:
    case_id: str
    problem: str
    staging_choice: str
    counterfactual: CounterfactualVariant
    provenance: str
    verified_scope: str
    topic: str

    def __post_init__(self):
        _require_text(self.case_id, self.problem, self.staging_choice,
                      self.provenance, self.verified_scope)
        if self.topic not in TOPICS:
            raise ValueError("Expected a problem topic from TOPICS")
        if not isinstance(self.counterfactual, CounterfactualVariant):
            raise TypeError("Expected an alternative with evidence and a failure mode")


CASES = (
    DirectorCase(
        case_id="firstlight_reveal_order", topic="reveal",
        problem="Reveal the mechanism or the receiving surface first? 启明 · 揭示顺序，机关与晨光",
        staging_choice="CutA_Mechanism opens on the drive and cuts to the dial at F54.",
        counterfactual=CounterfactualVariant(
            "CutB_MorningLight opens on the dial, then shows the drive over [34,62).",
            "Camera selection changes over [0,34) and [54,62). Both latch sounds hit F46.",
            "If the brief requires the cause up front, the dial alone could read as a lamp switching on.",
        ),
        provenance="samples/firstlight/README.md and samples/firstlight/source/assemble.py",
        verified_scope="24 fps, [0,120). V1 and decoded hard cuts. First recognition is untested.",
    ),
    DirectorCase(
        case_id="key_action_order", topic="continuity",
        problem="Who holds the key before the thread is cut? Pickup order and knowledge · 钥匙，动作顺序，交接",
        staging_choice="linger releases at F96, cuts the thread at F128 and picks up at F166.",
        counterfactual=CounterfactualVariant(
            "take_first moves pickup to F104. The offer starts at F108 instead of F100.",
            "The keeper holds the key only in take_first over [104,166). Train time remains undisclosed.",
            "An early pickup contradicts a later shot of the loose key on the counter before the bite.",
        ),
        provenance="R06 §43, samples/key/README.md and samples/key/source/scene.py",
        verified_scope="24 fps, [0,216). Two staged action schedules. Motive remains open.",
    ),
    DirectorCase(
        case_id="key_reaction_roll", topic="reaction",
        problem="How long is the listener visible after release? Reaction hold · 钥匙，听者，反应镜",
        staging_choice="CutA_Linger shows the listener over [100,130).",
        counterfactual=CounterfactualVariant(
            "CutB_Business rolls the reaction entry +24 frames to F124, keeping the exit at F130.",
            "Hands replace the listener over [100,124). The hold drops from 30 to 6 frames. Bite stays at F128.",
            "The short hold omits the start of the offer. Neither edit can demonstrate an earlier pickup.",
        ),
        provenance="samples/key/README.md and samples/key/source/assemble.py",
        verified_scope="24 fps, [0,216). Same linger action and dialogue-free master. Proxy QC verifies timing only.",
    ),
    DirectorCase(
        case_id="lotus_quiet_water", topic="relight",
        problem="How to dim water while preserving the wick highlight? 荷灯 · 压暗水面，保留灯芯亮度",
        staging_choice="Fit four light groups with the porcelain shade as the wick proxy. Keep Blade and Drift fixed.",
        counterfactual=CounterfactualVariant(
            "Lower the whole linear image by 1.5 EV.",
            "Fit changes left water by −1.50218 EV and shade by −0.00001 EV. Uniform gain changes both by −1.5 EV.",
            "Global exposure loses the shade target. Four regions cannot uniquely determine six free gains.",
        ),
        provenance="collections/README.md T02, collections/lighting/README.md, samples/lotus/source/quiet.json and samples/lotus/plates/0128.exr",
        verified_scope="F128 mean scene-linear region luminance only. No isolated wick or moving-region measurement.",
    ),
)


def query_cases(problem="", *, topic=None):
    """Return whole cards, including counterexamples, in registry order."""
    words = problem.casefold().split()
    matches = []
    for case in CASES:
        if topic is not None and case.topic != topic.casefold():
            continue
        index = f"{case.problem} {case.case_id} {case.topic}".casefold()
        if all(word in index for word in words):
            matches.append(case)
    return matches
