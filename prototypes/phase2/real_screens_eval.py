"""M1: build badge-only fixtures from supplied screenshots and measure recognition on them.

Usage:
    python real_screens_eval.py crop  <screenshot-folder>   # writes badge crops only
    python real_screens_eval.py eval                        # prints the result table

Full screenshots are never copied: they can show other people's names.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sys
import time

import cv2
import numpy as np
from statsmodels.stats.proportion import proportion_confint

FIXTURES = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "badges"
BADGE_ROI = (905, 108, 1015, 218)  # x0, y0, x1, y1 at 1920x1080
DIGIT_BOX = (25, 27, 85, 84)  # inside the badge crop


def colour_vote(badge: np.ndarray) -> str | None:
    """Classify the badge fill from its left and right corners, away from the digits."""
    h, w = badge.shape[:2]
    y0, y1 = int(h * 0.46), int(h * 0.54)
    patches = [badge[y0:y1, int(w * 0.11) : int(w * 0.18)], badge[y0:y1, int(w * 0.82) : int(w * 0.89)]]
    votes = set()
    for patch in patches:
        b, g, r = np.median(patch.reshape(-1, 3), axis=0)
        if max(b, g, r) - min(b, g, r) < 60:
            votes.add("black")
        else:
            votes.add("green" if g >= r else "red")
    return votes.pop() if len(votes) == 1 else None


def crop(folder: Path) -> None:
    """Write badge crops and a label file from screenshots named '<number> <colour>.png'."""
    FIXTURES.mkdir(parents=True, exist_ok=True)
    rows = []
    for path in sorted(folder.glob("*.png")):
        image = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR)
        if image is None or image.shape[:2] != (1080, 1920):
            print(f"skipped {path.name}: not 1920x1080")
            continue
        x0, y0, x1, y1 = BADGE_ROI
        ok, data = cv2.imencode(".png", image[y0:y1, x0:x1])
        assert ok
        label, colour = path.stem.split()
        name = f"badge_{label}.png"
        data.tofile(FIXTURES / name)
        rows.append(
            {
                "file": name,
                "label": label,
                "colour": colour,
                "split": "train",  # these images were used to choose the ROI
                "sha256": hashlib.sha256(data.tobytes()).hexdigest(),
            }
        )
    (FIXTURES / "labels.json").write_text(json.dumps(rows, indent=2) + "\n", encoding="utf-8")


def evaluate() -> list[dict[str, object]]:
    """Return one row per badge and method (second, warm pass only)."""
    from ocr_spike import normalize_ocr_candidate, preprocess_for_ocr
    from rapidocr import RapidOCR

    full, rec = RapidOCR(), RapidOCR()
    rows = json.loads((FIXTURES / "labels.json").read_text(encoding="utf-8"))
    results: list[dict[str, object]] = []
    x0, y0, x1, y1 = DIGIT_BOX
    for warm in (False, True):
        for row in rows:
            badge = cv2.imdecode(np.fromfile(FIXTURES / row["file"], np.uint8), cv2.IMREAD_COLOR)
            for area, image in (("badge", badge), ("digits", badge[y0:y1, x0:x1])):
                for prep, data in (("raw", image.copy()), ("pre", preprocess_for_ocr(image))):
                    for mode in ("full", "rec"):
                        start = time.perf_counter()
                        out = full(data) if mode == "full" else rec(data, use_det=False, use_cls=False, use_rec=True)
                        elapsed = (time.perf_counter() - start) * 1000
                        if not warm:
                            continue
                        text = str(out.txts[0]) if getattr(out, "txts", None) else None
                        results.append(
                            {
                                "label": row["label"],
                                "split": row["split"],
                                "method": f"{area}/{prep}/{mode}",
                                "read": normalize_ocr_candidate(text),
                                "confidence": float(out.scores[0]) if text else 0.0,
                                "colour_ok": colour_vote(badge) == row["colour"],
                                "ms": elapsed,
                            }
                        )
    return results


if __name__ == "__main__":
    if sys.argv[1] == "crop":
        crop(Path(sys.argv[2]))
    else:
        table = evaluate()
        for method in sorted({r["method"] for r in table}):
            sel = [r for r in table if r["method"] == method]
            correct = sum(r["read"] == r["label"] for r in sel)
            wrong = sum(r["read"] not in (None, r["label"]) for r in sel)
            ms = np.array([r["ms"] for r in sel])
            low, high = proportion_confint(correct, len(sel), method="wilson")
            print(
                f"{method:18s} n={len(sel)} correct={correct} wrong={wrong} "
                f"rejected={len(sel) - correct - wrong} accuracy95=[{low:.2f},{high:.2f}] min_conf={min(r['confidence'] for r in sel):.3f} "
                f"median={np.median(ms):.0f}ms max={ms.max():.0f}ms"
            )
        print("confusion (digits/pre/rec), label -> reading:")
        for r in table:
            if r["method"] == "digits/pre/rec":
                print(f"  {r['label']:>2} -> {r['read']}  ({r['confidence']:.3f})")
        seen = {r["label"] for r in table}
        print("numbers without any image:", " ".join(str(n) for n in range(37) if str(n) not in seen))
        print("colour vote correct:", all(r["colour_ok"] for r in table))
