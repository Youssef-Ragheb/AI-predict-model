# Phase 2 Step 2 — OCR Validation Spike (`RapidOCR` + `ONNX Runtime`)

**Spike Script**: `prototypes/phase2/ocr_spike.py`  
**Dependencies**: `rapidocr==3.10.0`, `onnxruntime==1.32.0`, `opencv-python-headless==5.1.0.95`  
**Models Used**: `PP-OCRv6_det_small.onnx`, `ch_ppocr_mobile_v2.0_cls_mobile.onnx`, `PP-OCRv6_rec_small.onnx` (CPU-only)

---

## 1. Test Dataset & Methodology

- **Dataset (Synthetic Proxy)**: **114** synthetic offline roulette badge images (`38` American symbols `0, 00, 1–36` × `3` quality tiers: `clean`, `low_contrast`, `noisy_small`) generated locally to `%TEMP%\rob_run_ocr_dataset\` with full A/B output in `ocr_ab_results.json` (ephemeral local artifact, not committed).
- **A/B Comparison**:
  - **Mode A (Raw Crop)**: Unmodified badge image passed directly to `RapidOCR`.
  - **Mode B (Preprocessed Crop)**: 3× bicubic upscale + 24px `BORDER_REPLICATE` padding + LAB-space CLAHE contrast normalization.
- **Validation Gate**: Normalized digits must exist in `GameRuleConfig.default_american().labels` AND `confidence >= 0.80` to auto-accept; non-numeric/mixed characters are rejected (`normalize_ocr_candidate`).

> [!IMPORTANT]
> **Synthetic Dataset & Latency Caveats**:
> 1. This benchmark used a **synthetic** 114-image proxy dataset. Zero observed false accepts on this synthetic dataset does **not** prove a zero real-world false acceptance rate. Real offline game screenshots have not been tested yet.
> 2. Measured CPU latency (`295.21 ms` mean, `362.93 ms` p95) **does NOT meet** the original `<50 ms` target in `docs/research/PROTOTYPE_RECOMMENDATIONS.md`.

---

## 2. Measured A/B Results (114 Synthetic Images, CPU — REPORTED)

| Metric | Mode A: Raw Crop | Mode B: Preprocessed Crop |
| :--- | :---: | :---: |
| **Total Images** | `114` | `114` |
| **Accepted-Correct Readings** | `110` (`96.49%` of total) | `112` (`98.25%` of total) |
| **Incorrect Auto-Accepts (False Accepts)** | `2` (`1.75%` of total) | `0` (`0.00%` on synthetic proxy) |
| **Rejected Readings** | `2` (`1.75%` of total) | `2` (`1.75%` of total) |
| **Coverage (Accepted / Total)** | `112 / 114` (`98.25%`) | `112 / 114` (`98.25%`) |
| **Accepted Prediction Precision (Correct / Accepted)** | `110 / 112` (`98.21%`) | `112 / 112` (`100.00%` on synthetic proxy) |
| **Ambiguous-Format Rate** | `0.00%` | `0.00%` |
| **Mean Confidence** | `0.9798` | `0.9802` |
| **Mean Latency (CPU)** | `291.89 ms` | `295.21 ms` *(exceeds `<50 ms` target)* |
| **P50 / P95 Latency (CPU)** | `286.32 ms` / `359.52 ms` | `294.20 ms` / `362.93 ms` |

- **Peak Python Traced Memory (`tracemalloc`)**: `36.63 MB`.

### Per-Quality-Tier Breakdown (`114` Synthetic Images)

| Tier (`N=38` each) | Mode A (Raw): Correct / False-Acc / Rej | Mode B (Preprocessed): Correct / False-Acc / Rej |
| :--- | :---: | :---: |
| `clean` | `36 / 2 / 0` | `38 / 0 / 0` |
| `low_contrast` | `37 / 0 / 1` | `38 / 0 / 0` |
| `noisy_small` | `37 / 0 / 1` | `36 / 0 / 2` |

### Per-Number-Type Breakdown (`114` Synthetic Images)

| Number Type | Mode A (Raw): Correct / False-Acc / Rej | Mode B (Preprocessed): Correct / False-Acc / Rej |
| :--- | :---: | :---: |
| `single_digit` (`0, 1–9`, `N=30`) | `26 / 2 / 2` | `28 / 0 / 2` |
| `double_zero` (`00`, `N=3`) | `3 / 0 / 0` | `3 / 0 / 0` |
| `two_digit` (`10–36`, `N=81`) | `81 / 0 / 0` | `81 / 0 / 0` |

### Exact Failure Examples (from `ocr_ab_results.json`)

- **Mode A (Raw Crop — 4 non-accepted/wrong)**:
  - `clean_7.png` (truth `'7'`): misread as `'1'`, `confidence = 0.9327` (**Incorrect Auto-Accept**)
  - `clean_9.png` (truth `'9'`): misread as `'6'`, `confidence = 0.9998` (**Incorrect Auto-Accept**)
  - `low_contrast_7.png` (truth `'7'`): `raw_ocr_text = None`, `confidence = 0.0` (Rejected)
  - `noisy_small_9.png` (truth `'9'`): `raw_ocr_text = None`, `confidence = 0.0` (Rejected)
- **Mode B (Preprocessed Crop — 2 rejected)**:
  - `noisy_small_0.png` (truth `'0'`): `raw_ocr_text = None`, `confidence = 0.0` (Rejected — empty detection)
  - `noisy_small_3.png` (truth `'3'`): `raw_ocr_text = None`, `confidence = 0.0` (Rejected — empty detection)

## 3. Runnable Command

```powershell
$env:PYTHONPATH = "src"
M:\venvs\rob-run-intelligence\Scripts\python.exe prototypes\phase2\ocr_spike.py
```

## 4. Real badge crops (M1, 2026-12-02): insufficient images

Four real badge crops (0, 13, 22, 36) at 1920x1080. All four were used to choose the crop areas, so they are **training** images. No held-out image exists, so these rows are not a real-world accuracy estimate. Commands: `python prototypes/phase2/real_screens_eval.py crop "<folder>"`, then `... eval`.

| Area / preprocessing / mode | Correct | Wrong | Rejected | Accuracy, Wilson 95% | Warm median / max (one run) |
| :--- | --: | --: | --: | :--- | --: |
| digits / raw / recognition only | 4/4 | 0 | 0 | 0.51-1.00 | 14 / 17 ms |
| digits / preprocessed / recognition only | 4/4 | 0 | 0 | 0.51-1.00 | 65 / 69 ms |
| digits / preprocessed / full | 4/4 | 0 | 0 | 0.51-1.00 | 263 / 284 ms |
| digits / raw / full | 3/4 | 0 | 1 | 0.30-0.95 | 267 / 331 ms |
| badge / raw / recognition only | 3/4 | 0 | 1 | 0.30-0.95 | 12 / 23 ms |
| badge / preprocessed / recognition only | 3/4 | 0 | 1 | 0.30-0.95 | 23 / 33 ms |
| badge / raw / full | 3/4 | 0 | 1 | 0.30-0.95 | 284 / 308 ms |
| badge / preprocessed / full | 3/4 | 0 | 1 | 0.30-0.95 | 232 / 315 ms |

- Confusion (digits / preprocessed / recognition only): 0->0, 13->13, 22->22, 36->36. Colour vote: 4/4.
- Latency varied between runs (the same row was 18 ms in an earlier run), so no p95 is claimed.
- **Template matching: not measurable.** Each number has one image, so there is no second image to match.
- **Badge signal (present, fade, pulse): not measurable.** No recordings were supplied.
- **Numbers without any image (33)**: 1-12, 14-21, 23-35.
- **Choice for M5**: recognition only on the digit crop, colour vote from the fill, human confirmation for every reading.
