# Phase 2 Recommendation — ROB RUN Intelligence

---

## 1. Decision Summary

- **Screen Capture**: Use **`mss==10.2.0`** (`mss.MSS()`) with `CaptureRegion` bounds validation (`validate_capture_region`) and graceful `ScreenShotError` handling. Start with offline screenshots; keep live capture optional and strictly user-triggered in an unlocked interactive desktop session.
- **OCR**: Use **`rapidocr==3.10.0` + `onnxruntime==1.32.0`** on CPU with **`opencv-python-headless==5.1.0.95`**.
- **Preprocessing**: **Necessary and justified** — A/B testing on 114 synthetic badges proved 3× bicubic + padding + CLAHE reduced False Acceptance Rate from `1.75%` (`2/114`) to `0.00%` (`0/114`) for `+3.3 ms` CPU overhead.
- **Review vs. Auto-Reject**:
  - *Auto-reject / ignore*: Unstable transition frames (`delta > 1.5`), static repeated frames (`IGNORED_DUPLICATE`).
  - *Route to Manual Review*: Any symbol not in `GameRuleConfig.labels` (e.g., `"00"` on European), non-numeric/ambiguous OCR (`"O"`, `"1B"`), or `confidence < 0.80`.
- **Database Schema**: **No changes required.** Phase 1 tables (`raw_observations`, `spin_outcomes`, `audit_events`) already support Phase 2.
- **Phase 2 Readiness**: **Ready for full Phase 2 integration** once approved, with `26/26` automated `pytest` tests passing (including end-to-end image -> OCR -> Phase 1 SQLite WAL persistence).

## 2. Remaining Risks & Unresolved Questions

1. **Real-World Game Screenshots**: Synthetic OCR accuracy (`98.25%`, `0.00%` FAR) must be re-validated on actual offline screenshots supplied by the Product Owner before trusting auto-accept on a live UI theme.
2. **Interactive `mss` Latency Benchmark**: Headless shell blocked `BitBlt` (`WinError 5`). Run `prototypes/phase2/capture_spike.py` in an interactive Windows 10 session to record live `mss` latency.
3. **Phase 1 Storage Test Additions**: Add `alembic downgrade base -> upgrade head`, `UniqueConstraint("session_id", "sequence_index")`, and `ondelete="RESTRICT"` tests to `test_storage.py` during Phase 2 integration.
