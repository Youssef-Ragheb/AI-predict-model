# Phase 2 Step 2 — OCR Validation Spike (`RapidOCR` + `ONNX Runtime`)

**Spike Script**: `prototypes/phase2/ocr_spike.py`  
**Dependencies**: `rapidocr==3.10.0`, `onnxruntime==1.32.0`, `opencv-python-headless==5.1.0.95`  
**Models Used**: `PP-OCRv6_det_small.onnx`, `ch_ppocr_mobile_v2.0_cls_mobile.onnx`, `PP-OCRv6_rec_small.onnx` (CPU-only)

---

## 1. Test Dataset & Methodology

- **Dataset**: **114** reproducible synthetic offline roulette badge images (`38` American symbols `0, 00, 1–36` × `3` quality tiers: `clean`, `low_contrast`, `noisy_small`) saved to `%TEMP%\rob_run_ocr_dataset\` with full A/B audit metadata in `ocr_ab_results.json`.
- **A/B Comparison**:
  - **Mode A (Raw Crop)**: Unmodified badge image passed directly to `RapidOCR`.
  - **Mode B (Preprocessed Crop)**: 3× bicubic upscale + 24px `BORDER_REPLICATE` padding + LAB-space CLAHE contrast normalization.
- **Validation Gate**: Normalized digits must exist in `GameRuleConfig.default_american().labels` AND `confidence >= 0.80` to auto-accept; non-numeric/mixed characters are rejected as ambiguous (`normalize_ocr_candidate`).

> [!IMPORTANT]
> **Dataset Caveat**: This spike used a synthetic offline proxy dataset because no real game screenshots exist in the workspace and live game interaction is prohibited. Production accuracy must be re-measured on real offline game screenshots before enabling auto-accept in production.

---

## 2. Measured A/B Results (114 Images, CPU)

| Metric | Mode A: Raw Crop | Mode B: Preprocessed Crop |
| :--- | :---: | :---: |
| **Total Images** | `114` | `114` |
| **Accepted Correct (`conf >= 0.80`)** | `110` (`96.49%`) | `112` (`98.25%`) |
| **False Accepted (FAR)** | `2` (`1.75%`) | **`0` (`0.00%`)** |
| **Rejected (FRR)** | `2` (`1.75%`) | `2` (`1.75%`) |
| **Ambiguous Rate** | `0.00%` | `0.00%` |
| **Mean Confidence** | `0.9798` | `0.9802` |
| **Mean Latency (CPU)** | `291.89 ms` | `295.21 ms` |
| **P50 / P95 Latency (CPU)** | `286.32 ms` / `359.52 ms` | `294.20 ms` / `362.93 ms` |

- **Peak Python Traced Memory (`tracemalloc`)**: `36.63 MB`.
- **Conclusion**: OpenCV preprocessing (upscale + padding + CLAHE) eliminated **100% of false acceptances** (`2` -> `0`) at a negligible `+3.3 ms` latency cost.

### Exact Failure Examples (from `ocr_ab_results.json`)

- **Mode A (Raw Crop — 4 non-accepted/wrong)**:
  - `clean_7.png` (truth `'7'`): misread as `'1'`, `confidence = 0.9327` (**False Accept**)
  - `clean_9.png` (truth `'9'`): misread as `'6'`, `confidence = 0.9998` (**False Accept**)
  - `low_contrast_7.png` (truth `'7'`): `raw_ocr_text = None`, `confidence = 0.0` (Rejected)
  - `noisy_small_9.png` (truth `'9'`): `raw_ocr_text = None`, `confidence = 0.0` (Rejected)
- **Mode B (Preprocessed Crop — 2 rejected, 0 false accepts)**:
  - `noisy_small_0.png` (truth `'0'`): `raw_ocr_text = None`, `confidence = 0.0` (Rejected — empty detection)
  - `noisy_small_3.png` (truth `'3'`): `raw_ocr_text = None`, `confidence = 0.0` (Rejected — empty detection)

## 3. Runnable Command

```powershell
$env:PYTHONPATH = "src"
M:\venvs\rob-run-intelligence\Scripts\python.exe prototypes\phase2\ocr_spike.py
```
