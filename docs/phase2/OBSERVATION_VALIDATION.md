# Phase 2 Step 3 — Observation Validation Spike

**Spike Script**: `prototypes/phase2/observation_spike.py`  
**Domain Dependency**: `rob_run.domain.wheels.GameRuleConfig`  
- **Automated Tests**: `tests/test_phase2_spikes.py` (5 tests) and `tests/test_phase2_e2e.py` (1 full end-to-end test: PNG -> `RapidOCR` -> `ObservationValidator` -> Phase 1 SQLite WAL `raw_observations`, `spin_outcomes`, and `audit_events` with zero schema changes).

---

## 1. Six-Stage Pipeline Distinction

1. **Raw Captured Image**: Identified by `image_digest` (SHA-256 prefix) and frame-stability delta (`np.mean(np.abs(curr - prev))`).
2. **Raw OCR Output**: Preserved verbatim (`raw_ocr_text`, `confidence`).
3. **Normalized Candidate**: Digits-only normalization (`normalize_ocr_candidate`); mixed/non-numeric strings (e.g., `"O0"`, `"1B"`) become `None`.
4. **Validated Observation (`VALIDATED`)**: Settled frame (`delta <= 1.5`), new spin epoch (not a static duplicate), valid symbol in `GameRuleConfig.labels`, and `confidence >= 0.80`.
5. **Rejected / Ambiguous (`REJECTED_AMBIGUOUS`)**: Invalid symbol for the active rule set (e.g., `"00"` on European) or `confidence < 0.80`. Never silently converted to a confirmed outcome.
6. **Manually Corrected (`MANUALLY_CORRECTED`)**: Human override validated against `GameRuleConfig`, preserving `original_raw_ocr`, `corrected_to`, `reason`, and `corrected_at`.

## 2. Duplicate vs. Legitimate Repeat Spins

- **Static Duplicate (`IGNORED_DUPLICATE`)**: Same `image_digest` with no intervening frame change -> ignored.
- **Legitimate Repeat Number (`VALIDATED`)**: Tested `"17"` -> spin animation (`delta > 1.5`, `_spin_epoch_changed = True`) -> new settled frame for `"17"` -> **accepted as a separate legitimate spin**.

## 3. Runnable Command

```powershell
$env:PYTHONPATH = "src"
M:\venvs\rob-run-intelligence\Scripts\python.exe prototypes\phase2\observation_spike.py
```
