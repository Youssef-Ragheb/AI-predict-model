# Reuse vs. Build Analysis — ROB RUN Intelligence

This document separates off-the-shelf capabilities we should **reuse**, concepts we should **adapt**, and domain-critical logic we must **build ourselves**.

---

## 1. Reuse Directly (Via Verified Dependencies)

- **Screen Capture (`mss`)**: Low-level Windows GDI monitor/ROI bitmap capture and multi-monitor coordinate handling.
- **Image Processing (`opencv-python`)**: Color-space conversion, CLAHE contrast normalization, resizing/padding, and frame-difference hashing.
- **OCR Inference (`rapidocr` + `onnxruntime`)**: Neural text detection and recognition returning text, bounding boxes, and confidence scores.
- **Statistical Primitives (`scipy.stats`, `numpy`)**: Binomial exact tests, chi-square goodness-of-fit, confidence intervals, Shannon entropy, and Benjamini-Hochberg FDR (`scipy.stats.false_discovery_control`).
- **ML & Calibration (`scikit-learn`)**: Logistic regression, regularized linear/tree models, `CalibratedClassifierCV`, `log_loss`, `brier_score_loss`.
- **Database & Migrations (`SQLAlchemy`, `alembic`)**: Connection pooling, transactional unit-of-work, schema versioning.
- **Desktop UI & Plotting (`PySide6`, `pyqtgraph`)**: Windowing, worker thread pool (`QThreadPool`), real-time histograms, and calibration plots.

---

## 2. Adapt / Reference (Concepts Only)

- **Wheel & Sector Layout Patterns** *(inspired by `Theoneee001/Roulette-Analytics-Lab` `wheels.py`)*:
  - Adapt the concept of representing European (`0–36`) and American (`0–36, 00`) wheel pocket sequences as explicit, validated data structures rather than hardcoded magic arrays.
  - Extend it so rules, pocket sequences, and sectors are **user-configurable** via Pydantic schemas (`GameRuleConfig`).
- **Selection-Aware Bias Testing**:
  - Reference standard statistical caution against post-hoc data snooping ("looking at 37 numbers and picking the hottest one without multiple-testing correction").

---

## 3. Build Ourselves (Core ROB RUN Intellectual Property & Safety)

1. **Read-Only Observation & Deduplication State Machine (`capture/` + `validation/`)**
   - Frame-change stability detection (wait until a new spin badge settles before running OCR).
   - Temporal deduplication so a static result on screen is never recorded twice.
   - Confidence routing into the **Human Review Queue** with immutable raw-OCR + human-correction audit trail.
2. **Configurable Domain Engine (`domain/`)**
   - Explicit handling of `0`/`00` parity (neither Odd nor Even), custom wheel layouts, and arbitrary sector definitions.
3. **Zero-Leakage Temporal Prediction & Evaluation Ledger (`learning/` + `modeling/`)**
   - Every prediction is persisted **before** the outcome is known, stamped with `cutoff_outcome_id` and `model_version_id`.
   - Training pipelines strictly enforce `outcome.id <= cutoff_outcome_id`.
4. **Scientific Honesty & Hypothesis Guardrails (`stats/`)**
   - Minimum sample-size gates, multiple-testing correction (FDR), and mandatory comparison against the **Theoretical Uniform Prior**.
   - Explicit reporting when data is consistent with an independent uniform process.
5. **Walk-Forward Backtester & Synthetic Fair-Wheel Simulator (`backtesting/`)**
   - Expanding/sliding walk-forward replay over historical sessions.
   - Synthetic IID fair-wheel generator used in `pytest` to prove models do not hallucinate predictive edge on random data.
6. **Champion vs. Challenger & Drift Governance (`learning/`)**
   - Shadow-scoring challengers, paired statistical significance tests on out-of-sample log-loss/Brier score before promotion, and rolling calibration/drift alerts.
