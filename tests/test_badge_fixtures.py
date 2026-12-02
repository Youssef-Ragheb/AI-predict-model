"""M1: badge fixtures are consistent, private and reproduce the recorded reading table."""

import hashlib
import json
from pathlib import Path
import subprocess
import sys

import numpy as np
import pytest

from rob_run.domain.wheels import GameRuleConfig

ROOT = Path(__file__).resolve().parents[1]
BADGES = ROOT / "tests" / "fixtures" / "badges"
ROWS = json.loads((BADGES / "labels.json").read_text(encoding="utf-8"))
sys.path.insert(0, str(ROOT / "prototypes" / "phase2"))


def test_labels_match_wheel_colours_and_hashes():
    rules = GameRuleConfig.default_european()
    colours = dict(zip(rules.labels, rules.colours))
    for row in ROWS:
        assert colours[row["label"]] == row["colour"]
        assert hashlib.sha256((BADGES / row["file"]).read_bytes()).hexdigest() == row["sha256"]
        assert row["split"] in {"train", "held_out"}
    assert {p.name for p in BADGES.glob("*.png")} == {r["file"] for r in ROWS}


def test_only_badge_sized_images_can_be_tracked():
    cv2 = pytest.importorskip("cv2")
    listed = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard", "*.png", "*.jpg", "*.jpeg"],
        cwd=ROOT, capture_output=True, text=True, check=True,
    ).stdout.split("\0")
    paths = [ROOT / name for name in listed if name]
    assert paths
    for path in paths:
        image = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR)
        assert max(image.shape[:2]) <= 200, path


def test_colour_vote_is_correct_on_every_badge():
    cv2 = pytest.importorskip("cv2")
    from real_screens_eval import colour_vote

    for row in ROWS:
        badge = cv2.imdecode(np.fromfile(BADGES / row["file"], np.uint8), cv2.IMREAD_COLOR)
        assert colour_vote(badge) == row["colour"], row["label"]


def test_evaluation_reproduces_recorded_table():
    pytest.importorskip("rapidocr")
    from real_screens_eval import evaluate

    table = evaluate()
    correct = {}
    for row in table:
        correct[row["method"]] = correct.get(row["method"], 0) + (row["read"] == row["label"])
        assert row["read"] in (None, row["label"]), row
    assert correct == {
        "badge/pre/full": 3, "badge/pre/rec": 3, "badge/raw/full": 3, "badge/raw/rec": 3,
        "digits/pre/full": 4, "digits/pre/rec": 4, "digits/raw/full": 3, "digits/raw/rec": 4,
    }
