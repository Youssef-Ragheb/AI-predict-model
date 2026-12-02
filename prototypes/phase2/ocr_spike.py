"""Phase 2 Step 2 Spike: Offline RapidOCR A/B benchmark (raw vs preprocessed)."""

from __future__ import annotations

import json
from pathlib import Path
import re
import tempfile
import time
import tracemalloc

import cv2
import numpy as np
from rapidocr import RapidOCR

from rob_run.domain.wheels import GameRuleConfig

_RED = {"1", "3", "5", "7", "9", "12", "14", "16", "18", "19", "21", "23", "25", "27", "30", "32", "34", "36"}


def _badge_bgr(label: str) -> tuple[int, int, int]:
    if label in {"0", "00"}:
        return (34, 139, 34)
    return (30, 30, 200) if label in _RED else (25, 25, 25)


def _render_badge(label: str, tier: str, rng: np.random.Generator) -> np.ndarray:
    img = np.full((64, 80, 3), _badge_bgr(label), dtype=np.uint8)
    font = cv2.FONT_HERSHEY_SIMPLEX
    scale = 1.1 if len(label) == 1 else 0.95
    thickness = 2
    (tw, th), _ = cv2.getTextSize(label, font, scale, thickness)
    org = ((80 - tw) // 2, (64 + th) // 2)

    if tier == "clean":
        cv2.putText(img, label, org, font, scale, (255, 255, 255), thickness, cv2.LINE_AA)
    elif tier == "low_contrast":
        cv2.putText(img, label, org, font, scale, (195, 195, 195), thickness, cv2.LINE_AA)
        img = cv2.GaussianBlur(img, (3, 3), 0.7)
    elif tier == "noisy_small":
        cv2.putText(img, label, org, font, scale, (240, 240, 240), thickness, cv2.LINE_AA)
        noise = rng.normal(0, 12, img.shape).astype(np.int16)
        img = np.clip(img.astype(np.int16) + noise, 0, 255).astype(np.uint8)
        img = cv2.resize(img, (40, 32), interpolation=cv2.INTER_AREA)
    return img


def preprocess_for_ocr(img: np.ndarray) -> np.ndarray:
    """Upscale, pad, and apply LAB-space CLAHE contrast normalization."""
    upscaled = cv2.resize(img, None, fx=3.0, fy=3.0, interpolation=cv2.INTER_CUBIC)
    padded = cv2.copyMakeBorder(upscaled, 24, 24, 24, 24, cv2.BORDER_REPLICATE)
    lab = cv2.cvtColor(padded, cv2.COLOR_BGR2LAB)
    l_chan, a_chan, b_chan = cv2.split(lab)
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(4, 4))
    l_eq = clahe.apply(l_chan)
    return cv2.cvtColor(cv2.merge((l_eq, a_chan, b_chan)), cv2.COLOR_LAB2BGR)


def normalize_ocr_candidate(raw_text: str | None) -> str | None:
    """Normalize raw OCR text into digits only, returning None if ambiguous/empty."""
    if not raw_text:
        return None
    stripped = raw_text.strip()
    # Reject mixed alphabetic/non-numeric strings (e.g. 'O0', '1B') as ambiguous
    if not re.fullmatch(r"[0-9]+", stripped):
        return None
    return stripped


def _eval_mode(
    engine: RapidOCR,
    samples: list[tuple[str, str, Path, np.ndarray]],
    valid_labels: set[str],
    confidence_threshold: float,
    use_preprocessing: bool,
) -> dict[str, object]:
    records: list[dict[str, object]] = []
    latencies_ms: list[float] = []

    for tier, label, img_path, img in samples:
        target = preprocess_for_ocr(img) if use_preprocessing else img
        t0 = time.perf_counter()
        res = engine(target)
        t1 = time.perf_counter()
        latencies_ms.append((t1 - t0) * 1000.0)

        raw_text = None
        conf = 0.0
        if res is not None and getattr(res, "txts", None):
            raw_text = str(res.txts[0])
            conf = float(res.scores[0]) if getattr(res, "scores", None) else 0.0

        candidate = normalize_ocr_candidate(raw_text)
        is_valid = candidate in valid_labels
        accepted = is_valid and conf >= confidence_threshold
        exact = candidate == label
        records.append(
            {
                "image_path": str(img_path),
                "ground_truth": label,
                "tier": tier,
                "raw_ocr_text": raw_text,
                "normalized_candidate": candidate,
                "confidence": round(conf, 4),
                "accepted": accepted,
                "exact_match": exact,
            }
        )

    total = len(records)
    lats = np.asarray(latencies_ms, dtype=float)
    confs = np.asarray([r["confidence"] for r in records], dtype=float)
    accepted_correct = sum(1 for r in records if r["accepted"] and r["exact_match"])
    false_accepted = sum(1 for r in records if r["accepted"] and not r["exact_match"])
    rejected = sum(1 for r in records if not r["accepted"])
    ambiguous = sum(1 for r in records if r["raw_ocr_text"] is not None and r["normalized_candidate"] is None)

    return {
        "total_images": total,
        "accepted_correct": accepted_correct,
        "exact_accuracy": round(accepted_correct / total, 4),
        "false_accepted": false_accepted,
        "false_acceptance_rate": round(false_accepted / total, 4),
        "rejected": rejected,
        "rejection_rate": round(rejected / total, 4),
        "ambiguous_rate": round(ambiguous / total, 4),
        "confidence_mean": round(float(confs.mean()), 4),
        "latency_ms": {
            "mean": round(float(lats.mean()), 2),
            "p50": round(float(np.percentile(lats, 50)), 2),
            "p95": round(float(np.percentile(lats, 95)), 2),
        },
        "records": records,
    }


def run_ocr_ab_spike(confidence_threshold: float = 0.80) -> dict[str, object]:
    rules = GameRuleConfig.default_american()
    valid_labels = set(rules.labels)
    rng = np.random.default_rng(42)
    out_dir = Path(tempfile.gettempdir()) / "rob_run_ocr_dataset"
    out_dir.mkdir(parents=True, exist_ok=True)

    samples: list[tuple[str, str, Path, np.ndarray]] = []
    for tier in ("clean", "low_contrast", "noisy_small"):
        for label in rules.labels:
            img = _render_badge(label, tier, rng)
            img_path = out_dir / f"{tier}_{label}.png"
            cv2.imwrite(str(img_path), img)
            samples.append((tier, label, img_path, img))

    tracemalloc.start()
    engine = RapidOCR()
    raw_res = _eval_mode(engine, samples, valid_labels, confidence_threshold, use_preprocessing=False)
    pre_res = _eval_mode(engine, samples, valid_labels, confidence_threshold, use_preprocessing=True)
    _, peak_bytes = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    (out_dir / "ocr_ab_results.json").write_text(
        json.dumps({"raw": raw_res["records"], "preprocessed": pre_res["records"]}, indent=2),
        encoding="utf-8",
    )

    raw_summary = {k: v for k, v in raw_res.items() if k != "records"}
    pre_summary = {k: v for k, v in pre_res.items() if k != "records"}
    return {
        "dataset_dir": str(out_dir),
        "peak_python_traced_mb": round(peak_bytes / (1024 * 1024), 2),
        "raw_crop": raw_summary,
        "preprocessed_crop": pre_summary,
    }


if __name__ == "__main__":
    print(json.dumps(run_ocr_ab_spike(), indent=2))
