"""End-to-end Phase 2 integration test: real PNG -> RapidOCR -> Validator -> Phase 1 SQLite DB."""

from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys

import cv2
import numpy as np
from rapidocr import RapidOCR
from sqlalchemy import select

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "prototypes" / "phase2"))

from observation_spike import ObservationValidator  # noqa: E402
from ocr_spike import _render_badge, normalize_ocr_candidate, preprocess_for_ocr  # noqa: E402
from rob_run.domain.wheels import GameRuleConfig, classify_parity  # noqa: E402
from rob_run.sessions.service import SessionService  # noqa: E402
from rob_run.storage.database import (  # noqa: E402
    DatabaseConfig,
    create_db_engine,
    create_session_factory,
    run_migrations,
)
from rob_run.storage.orm import AuditEventRow, RawObservationRow, SpinOutcomeRow  # noqa: E402


def _ocr_image(engine: RapidOCR, img_path: Path) -> tuple[str | None, str | None, float]:
    img = cv2.imread(str(img_path))
    assert img is not None, f"Failed to read {img_path}"
    pre = preprocess_for_ocr(img)
    res = engine(pre)
    raw_text = None
    conf = 0.0
    if res is not None and getattr(res, "txts", None):
        raw_text = str(res.txts[0])
        conf = float(res.scores[0]) if getattr(res, "scores", None) else 0.0
    return raw_text, normalize_ocr_candidate(raw_text), conf


def test_end_to_end_image_to_phase1_storage(tmp_path: Path) -> None:
    # 1. Initialize Phase 1 DB (no schema changes)
    db_path = tmp_path / "e2e_phase2.db"
    cfg = DatabaseConfig.for_sqlite_path(db_path)
    run_migrations(cfg)
    engine_db = create_db_engine(cfg)
    factory = create_session_factory(engine_db)

    try:
        rules = GameRuleConfig.default_european()
        svc = SessionService(factory)
        session = svc.create_session("E2E Phase 2", rules)
        svc.start_session(session.id)

        # 2. Generate real PNG screenshots on disk
        rng = np.random.default_rng(42)
        img_dir = tmp_path / "screens"
        img_dir.mkdir()
        p_17_a = img_dir / "clean_17.png"
        p_17_b = img_dir / "low_contrast_17.png"
        p_00 = img_dir / "clean_00.png"
        p_3_bad = img_dir / "noisy_small_3.png"
        p_blur = img_dir / "blur.png"

        cv2.imwrite(str(p_17_a), _render_badge("17", "clean", rng))
        cv2.imwrite(str(p_17_b), _render_badge("17", "low_contrast", rng))
        cv2.imwrite(str(p_00), _render_badge("00", "clean", rng))
        # Render an unreadable heavily blurred/occluded badge for deterministic rejection
        ambig_img = np.full((64, 80, 3), 30, dtype=np.uint8)
        cv2.putText(ambig_img, "?", (25, 45), cv2.FONT_HERSHEY_SIMPLEX, 1.1, (90, 90, 90), 2)
        cv2.imwrite(str(p_3_bad), cv2.GaussianBlur(ambig_img, (9, 9), 3.0))
        cv2.imwrite(str(p_blur), np.full((64, 80, 3), 180, dtype=np.uint8))

        ocr = RapidOCR()
        validator = ObservationValidator(rules, stability_delta_threshold=1.5, confidence_threshold=0.80)
        t0 = datetime(2026, 12, 2, 20, 10, 0, tzinfo=timezone.utc)

        # Helper to settle a frame (2 identical consecutive frames)
        def process_settled(idx: int, path: Path) -> tuple[object, str | None, float]:
            img = cv2.imread(str(path))
            raw, norm, conf = _ocr_image(ocr, path)
            validator.process_frame(idx, img, raw, norm, conf, t0 + timedelta(seconds=idx))
            rec = validator.process_frame(idx + 1, img, raw, norm, conf, t0 + timedelta(seconds=idx + 1))
            return rec, raw, conf

        # A. Valid "17" -> VALIDATED & persisted
        rec1, raw1, conf1 = process_settled(0, p_17_a)
        assert rec1.status == "VALIDATED"
        assert rec1.validated_label == "17"

        # B. Repeat exact same screenshot -> IGNORED_DUPLICATE
        dup = validator.process_frame(2, cv2.imread(str(p_17_a)), raw1, "17", conf1, t0 + timedelta(seconds=2))
        assert dup.status == "IGNORED_DUPLICATE"

        # C. Transition blur -> IGNORED_UNSTABLE, then legitimate second spin "17" (different image)
        blur_img = cv2.imread(str(p_blur))
        assert validator.process_frame(3, blur_img, None, None, 0.0, t0 + timedelta(seconds=3)).status == "IGNORED_UNSTABLE"
        rec2, raw2, conf2 = process_settled(4, p_17_b)
        assert rec2.status == "VALIDATED"
        assert rec2.validated_label == "17"

        # D. Invalid "00" for European wheel -> REJECTED_AMBIGUOUS
        rec_00, raw_00, conf_00 = process_settled(6, p_00)
        assert rec_00.status == "REJECTED_AMBIGUOUS"

        # E. Noisy small "3" rejected by RapidOCR -> REJECTED_AMBIGUOUS -> manual correction "3"
        rec_3, raw_3, conf_3 = process_settled(8, p_3_bad)
        assert rec_3.status == "REJECTED_AMBIGUOUS"
        corrected_3 = validator.apply_manual_correction(rec_3, "3", "noisy_small_empty_det")
        assert corrected_3.status == "MANUALLY_CORRECTED"

        # 3. Persist observations & outcomes into Phase 1 SQLite tables and verify integrity
        with factory() as db:
            # Persist accepted spin 1 ("17")
            obs1 = RawObservationRow(
                session_id=session.id,
                source_type="offline_image",
                image_path=str(p_17_a),
                raw_ocr_text=raw1,
                confidence=conf1,
                review_status="auto_accepted",
            )
            db.add(obs1)
            db.flush()
            db.add(
                SpinOutcomeRow(
                    session_id=session.id,
                    raw_observation_id=obs1.id,
                    sequence_index=1,
                    label="17",
                    parity=classify_parity("17").value,
                    source="ocr_auto",
                )
            )

            # Persist legitimate repeat spin 2 ("17")
            obs2 = RawObservationRow(
                session_id=session.id,
                source_type="offline_image",
                image_path=str(p_17_b),
                raw_ocr_text=raw2,
                confidence=conf2,
                review_status="auto_accepted",
            )
            db.add(obs2)
            db.flush()
            db.add(
                SpinOutcomeRow(
                    session_id=session.id,
                    raw_observation_id=obs2.id,
                    sequence_index=2,
                    label="17",
                    parity=classify_parity("17").value,
                    source="ocr_auto",
                )
            )

            # Persist rejected "00" (no SpinOutcomeRow created)
            obs_00 = RawObservationRow(
                session_id=session.id,
                source_type="offline_image",
                image_path=str(p_00),
                raw_ocr_text=raw_00,
                confidence=conf_00,
                review_status="rejected_invalid_rule",
            )
            db.add(obs_00)

            # Persist manually corrected "3" preserving original raw_ocr_text=None
            obs_3 = RawObservationRow(
                session_id=session.id,
                source_type="offline_image",
                image_path=str(p_3_bad),
                raw_ocr_text=raw_3,
                confidence=conf_3,
                review_status="manually_corrected",
            )
            db.add(obs_3)
            db.flush()
            db.add(
                SpinOutcomeRow(
                    session_id=session.id,
                    raw_observation_id=obs_3.id,
                    sequence_index=3,
                    label="3",
                    parity=classify_parity("3").value,
                    source="manual_review",
                )
            )
            db.add(
                AuditEventRow(
                    entity_type="raw_observation",
                    entity_id=obs_3.id,
                    action="observation_manually_corrected",
                    payload_json=corrected_3.correction_metadata,
                )
            )
            db.commit()

        # 4. Query back and verify data integrity
        with factory() as db:
            outcomes = list(
                db.scalars(
                    select(SpinOutcomeRow)
                    .where(SpinOutcomeRow.session_id == session.id)
                    .order_by(SpinOutcomeRow.sequence_index.asc())
                )
            )
            assert [o.label for o in outcomes] == ["17", "17", "3"]
            assert [o.source for o in outcomes] == ["ocr_auto", "ocr_auto", "manual_review"]

            raw_rows = list(db.scalars(select(RawObservationRow).where(RawObservationRow.session_id == session.id)))
            assert len(raw_rows) == 4
            corrected_raw = [r for r in raw_rows if r.review_status == "manually_corrected"][0]
            assert corrected_raw.image_path == str(p_3_bad)
            assert corrected_raw.raw_ocr_text == raw_3  # original raw OCR preserved

            audits = list(
                db.scalars(
                    select(AuditEventRow).where(
                        AuditEventRow.entity_type == "raw_observation",
                        AuditEventRow.entity_id == corrected_raw.id,
                    )
                )
            )
            assert len(audits) == 1
            assert audits[0].payload_json["corrected_to"] == "3"
    finally:
        engine_db.dispose()
