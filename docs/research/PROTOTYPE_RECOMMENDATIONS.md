# Prototype Recommendations — ROB RUN Intelligence

Before committing to full-scale UI and ML integration, two small, isolated technical spikes are recommended during **Phase 2** (after Phase 1 foundation is in place) to de-risk the most uncertain components: **Windows ROI screen capture** and **small-digit OCR**.

---

## Prototype 1: `mss` DPI-Aware ROI Capture & Frame-Stability Trigger
- **Goal**: Verify that `mss` accurately captures a user-selected screen region on Windows 10 (including 100%/125%/150% DPI scaling and multi-monitor setups) without freezing the Qt event loop.
- **Minimal Scope (~50–80 lines)**:
  - Capture a fixed bounding box at 2–5 FPS in a background `QThreadPool` worker.
  - Compute a lightweight frame-difference metric (e.g., mean absolute pixel delta) to detect when a visual change settles.
- **Success Criteria**:
  - < 15 ms per ROI capture on i7-11800H.
  - Exact pixel alignment with Windows display scaling.
  - Zero UI thread blocking.

## Prototype 2: `RapidOCR` Small-Digit Accuracy Benchmark
- **Goal**: Measure `rapidocr` (`3.10.0`) accuracy and confidence calibration on small, stylized 1–2 digit roulette numbers (`0`, `00`, `1`–`36`) under varying backgrounds (red, black, green, anti-aliased fonts).
- **Minimal Scope (~60–100 lines + synthetic/offline test images)**:
  - Generate or load a small set of offline cropped number badges (no live game interaction).
  - Test OpenCV preprocessing variants: raw crop vs. 2x–3x bicubic upscaling + border padding + CLAHE contrast normalization.
  - Log recognition rate, `0` vs `O` / `8` vs `B` / `6` vs `9` confusion, and confidence distribution.
- **Success Criteria**:
  - >= 98% exact match on clean offline test badges after preprocessing, with ambiguous cases cleanly scoring below the review threshold so they route to the **Human Review Queue**.
  - Inference latency < 50 ms per ROI on CPU.

## Prototype 3: Synthetic Fair-Wheel Null-Hypothesis Check (Phase 3)
- **Goal**: Validate that our statistical and ML evaluation pipeline never reports false "discovered patterns" on true IID uniform random spins.
- **Minimal Scope**: Run 1,000-spin and 10,000-spin synthetic European/American uniform sequences through `stats/` and `backtesting/`.
- **Success Criteria**: Uniform baseline achieves the lowest (or statistically tied) out-of-sample log-loss; FDR-corrected bias alerts stay within expected false-discovery bounds.
