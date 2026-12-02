# Phase 2 Recommendation — ROB RUN Intelligence

---

## 1. Decision Summary

- **Update (M1)**: capture is verified on a local test window (`SCREEN_CAPTURE_SPIKE.md` section 4). The next line is the earlier status.
- **Screen Capture**: `mss==10.2.0` (`mss.MSS()`) with `CaptureRegion` validation is recommended, **but** actual `BitBlt` screenshot capture (`WinError 5`) and interactive latency are **NOT VERIFIED / NOT MEASURED** yet. Start with offline screenshots; keep live capture optional.
- **OCR**: `rapidocr==3.10.0` + `onnxruntime==1.32.0` + `opencv-python-headless==5.1.0.95` on CPU.
- **Preprocessing**: Recommended based on synthetic A/B evidence (3× bicubic + 24px pad + LAB CLAHE eliminated the `2` raw-crop false accepts on the 114-image synthetic set for `+3.3 ms`), **but** real-world UI validation is still required.
- **Latency Target Gap**: Measured `295.21 ms` mean CPU latency (`362.93 ms` p95) **does NOT meet** the original `<50 ms` target. In Phase 2 integration, run OCR only on settled frames after stability detection and evaluate disabling `use_cls` (text orientation classifier) or cropping directly to recognition.
- **Review vs. Auto-Reject**:
  - *Ignore*: Unstable transition frames (`delta > 1.5`), static repeated frames (`IGNORED_DUPLICATE`).
  - *Manual Review*: Symbol not in `GameRuleConfig.labels`, non-numeric/ambiguous OCR, or `confidence < 0.80`.
- **Database Schema**: **No changes required.**
- **Reproducibility Note**: Phase 2 spike packages (`mss`, `rapidocr`, `onnxruntime`, `opencv-python-headless`) are not yet declared in `pyproject.toml` / `uv.lock` (see `docs/project/TESTING.md`).

## 2. Remaining Risks & Unresolved Questions

1. **Real-World Game Screenshots**: Synthetic benchmark results do not prove real-world precision/FAR. Calibrate on real offline screenshots before trusting auto-accept.
2. **Interactive `mss` Capture**: Must be verified by running `prototypes/phase2/capture_spike.py` in an unlocked interactive Windows 10 session.
3. **OCR Latency (`295.21 ms` vs `<50 ms` target)**: Investigate `use_cls=False` / recognition-only path during Phase 2 integration.
4. **Phase 1 Storage Test Additions**: Add `alembic downgrade base -> upgrade head`, `UniqueConstraint("session_id", "sequence_index")`, and `ondelete="RESTRICT"` tests to `test_storage.py`.
