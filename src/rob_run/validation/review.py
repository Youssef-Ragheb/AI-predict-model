"""Observation ledger and review queue (decisions R6, R8 and R9).

Every detected result is stored first, with its evidence. It becomes a spin only when it is
accepted, and spins are created strictly in the order the results were observed. While one waits,
no later result is recorded and no prediction is made.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import hashlib
import json
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session as OrmSession, sessionmaker

from rob_run.capture.permission import require_live_capture
from rob_run.sessions.observations import is_open, open_observations
from rob_run.sessions.service import SessionService
from rob_run.storage.orm import (
    CaptureSessionRow,
    OcrValidationRunRow,
    RawObservationRow,
    ReviewEventRow,
    RoiProfileRow,
    SessionRow,
    SpinOutcomeRow,
    WheelIdentityRow,
)
from rob_run.storage.repositories import SqlAlchemyUnitOfWork
from rob_run.validation.acceptance import PRIORITY, VALIDATION_IMAGES, decide
from rob_run.validation.round_state import IMAGE, OUTAGE, Candidate

SOURCES = ("image", "folder", "recording", "live")
PNG = b"\x89PNG\r\n\x1a\n"


@dataclass(frozen=True, slots=True)
class Submitted:
    """What happened to a candidate: recorded (outcome_id), or waiting with a reason."""

    observation_id: int
    reason: str | None
    outcome_id: int | None


@dataclass(frozen=True, slots=True)
class ReviewItem:
    """One observation that needs a person."""

    id: int
    session_id: int
    kind: str
    reason: str
    label: str | None
    confidence: float | None
    crop: str | None
    details: dict[str, Any]
    captured_at: datetime


def auto_accept_allowed(db: OrmSession, roi_profile_id: int | None) -> bool:
    """Return whether the latest validation of this ROI profile allows unattended reading."""
    if roi_profile_id is None:
        return False
    latest = db.scalar(
        select(OcrValidationRunRow)
        .where(OcrValidationRunRow.roi_profile_id == roi_profile_id)
        .order_by(OcrValidationRunRow.id.desc())
        .limit(1)
    )
    return latest is not None and latest.images >= VALIDATION_IMAGES and latest.false_accepts == 0


class ObservationService:
    """Stores candidates, keeps the review queue and applies the user's decisions."""

    def __init__(
        self, session_factory: sessionmaker[OrmSession], sessions: SessionService, evidence_dir: Path | None = None
    ) -> None:
        self._factory = session_factory
        self._sessions = sessions
        self._evidence = evidence_dir

    def save_roi_profile(self, name: str, game_name: str, params: dict[str, Any]) -> int:
        """Store a badge position; an identical profile is reused, an edited one is a new row."""
        if not name.strip() or not game_name.strip():
            raise ValueError("Profile and game names are required.")
        digest = hashlib.sha256(json.dumps(params, sort_keys=True).encode()).hexdigest()
        with SqlAlchemyUnitOfWork(self._factory) as uow:
            existing = uow.db.scalar(
                select(RoiProfileRow.id).where(
                    RoiProfileRow.name == name.strip(),
                    RoiProfileRow.game_name == game_name.strip(),
                    RoiProfileRow.sha256 == digest,
                )
            )
            if existing:
                return existing
            row = RoiProfileRow(name=name.strip(), game_name=game_name.strip(), params_json=params, sha256=digest)
            uow.db.add(row)
            uow.commit()
            return row.id

    def roi_profiles(self) -> list[tuple[int, str, str]]:
        """Return (id, name, game) of every stored badge position, newest first."""
        with SqlAlchemyUnitOfWork(self._factory, read_only=True) as uow:
            rows = uow.db.scalars(select(RoiProfileRow).order_by(RoiProfileRow.id.desc()))
            return [(row.id, row.name, row.game_name) for row in rows]

    def roi_profile(self, roi_profile_id: int) -> dict[str, Any]:
        """Return the stored parameters of a badge position."""
        with SqlAlchemyUnitOfWork(self._factory, read_only=True) as uow:
            row = uow.db.get(RoiProfileRow, roi_profile_id)
            if row is None:
                raise LookupError(f"Badge position {roi_profile_id} not found.")
            return dict(row.params_json)

    def latest_validation(self, roi_profile_id: int) -> tuple[int, int, bool] | None:
        """Return (images, wrongly accepted, unattended reading allowed) of the latest validation."""
        with SqlAlchemyUnitOfWork(self._factory, read_only=True) as uow:
            latest = uow.db.scalar(
                select(OcrValidationRunRow)
                .where(OcrValidationRunRow.roi_profile_id == roi_profile_id)
                .order_by(OcrValidationRunRow.id.desc())
                .limit(1)
            )
            if latest is None:
                return None
            return latest.images, latest.false_accepts, auto_accept_allowed(uow.db, roi_profile_id)

    def record_validation(
        self,
        roi_profile_id: int,
        *,
        images: int,
        accepted: int,
        false_accepts: int,
        correct: int,
        dataset_sha256: str,
        details: dict[str, Any] | None = None,
    ) -> int:
        """Store the result of reading unseen, labelled images with a profile."""
        if not 0 <= false_accepts <= accepted <= images or not 0 <= correct <= images:
            raise ValueError("The validation counts do not add up.")
        with SqlAlchemyUnitOfWork(self._factory) as uow:
            row = OcrValidationRunRow(
                roi_profile_id=roi_profile_id,
                images=images,
                accepted=accepted,
                false_accepts=false_accepts,
                correct=correct,
                dataset_sha256=dataset_sha256,
                details_json=details or {},
            )
            uow.db.add(row)
            uow.db.flush()
            uow.audit_events.append(
                "roi_profile", roi_profile_id, "ocr_validation_recorded",
                {"run_id": row.id, "images": images, "false_accepts": false_accepts},
            )
            uow.commit()
            return row.id

    def start_capture(
        self, session_id: int, source_kind: str, *, roi_profile_id: int | None = None, description: str = ""
    ) -> int:
        """Open a frame source for a session. The live source needs a recorded permission."""
        if source_kind not in SOURCES:
            raise ValueError(f"Unknown source '{source_kind}'.")
        with SqlAlchemyUnitOfWork(self._factory) as uow:
            session = uow.db.get(SessionRow, session_id)
            if session is None:
                raise LookupError(f"Session {session_id} not found.")
            if source_kind == "live":
                wheel = uow.db.get(WheelIdentityRow, session.wheel_identity_id)
                require_live_capture(uow.db, wheel.game_name if wheel else "")
            row = CaptureSessionRow(
                session_id=session_id,
                roi_profile_id=roi_profile_id,
                source_kind=source_kind,
                description=description[:256],
            )
            uow.db.add(row)
            uow.db.flush()
            uow.audit_events.append(
                "session", session_id, "capture_started", {"capture_session_id": row.id, "source": source_kind}
            )
            uow.commit()
            return row.id

    def auto_accept_enabled(self, capture_session_id: int) -> bool:
        """Return whether results of this capture may be recorded without confirmation."""
        with SqlAlchemyUnitOfWork(self._factory, read_only=True) as uow:
            capture = uow.db.get(CaptureSessionRow, capture_session_id)
            return capture is not None and auto_accept_allowed(uow.db, capture.roi_profile_id)

    def _store_crop(self, crop_png: bytes | None) -> tuple[str | None, str | None]:
        if crop_png is None:
            return None, None
        if not crop_png.startswith(PNG):
            raise ValueError("The crop must be a PNG image.")
        digest = hashlib.sha256(crop_png).hexdigest()
        if self._evidence is None:
            return digest, None
        self._evidence.mkdir(parents=True, exist_ok=True)
        target = self._evidence / f"{digest}.png"
        if not target.exists():
            partial = target.with_suffix(".tmp")
            partial.write_bytes(crop_png)
            partial.replace(target)
        return digest, target.name

    def submit(self, capture_session_id: int, candidate: Candidate, *, crop_png: bytes | None = None) -> Submitted:
        """Store a candidate. It is recorded at once only if nothing needs a person."""
        digest, file_name = self._store_crop(crop_png)
        with SqlAlchemyUnitOfWork(self._factory) as uow:
            db = uow.db
            capture = db.get(CaptureSessionRow, capture_session_id)
            if capture is None:
                raise LookupError(f"Capture session {capture_session_id} not found.")
            config = self._sessions._active_rules(uow, capture.session_id)
            seen_before = (
                candidate.kind == IMAGE
                and digest is not None
                and db.scalar(
                    select(RawObservationRow.id).where(
                        RawObservationRow.session_id == capture.session_id, RawObservationRow.crop_sha256 == digest
                    ).limit(1)
                )
                is not None
            )
            if seen_before:
                candidate = Candidate(**{**_fields(candidate), "suspected_duplicate": True})
            auto = capture.source_kind != "image" and auto_accept_allowed(db, capture.roi_profile_id)
            reason = decide(candidate, config, auto_accept=auto)
            row = RawObservationRow(
                session_id=capture.session_id,
                source_type="outage" if candidate.kind == OUTAGE else capture.source_kind,
                image_path=file_name,
                raw_ocr_text=candidate.label,
                confidence=candidate.confidence if candidate.kind != OUTAGE else None,
                review_status="auto_accepted" if reason is None else "pending",
                capture_session_id=capture.id,
                crop_sha256=digest,
                reason_code=reason,
                details_json=_fields(candidate),
            )
            db.add(row)
            db.flush()
            uow.audit_events.append(
                "session", capture.session_id, "observation_stored",
                {"observation_id": row.id, "kind": candidate.kind, "reason": reason},
            )
            self._sessions.advance_in(uow, capture.session_id)
            outcome_id = self._outcome_of(db, row.id)
            uow.commit()
            return Submitted(row.id, reason, outcome_id)

    @staticmethod
    def _outcome_of(db: OrmSession, observation_id: int) -> int | None:
        return db.scalar(select(SpinOutcomeRow.id).where(SpinOutcomeRow.raw_observation_id == observation_id))

    def queue(self, session_id: int) -> list[ReviewItem]:
        """Return the observations that need a person: most serious reason first, then oldest."""
        with SqlAlchemyUnitOfWork(self._factory, read_only=True) as uow:
            reviewed = set(
                uow.db.scalars(
                    select(ReviewEventRow.observation_id)
                    .join(RawObservationRow, RawObservationRow.id == ReviewEventRow.observation_id)
                    .where(RawObservationRow.session_id == session_id)
                )
            )
            rows = [
                r for r in open_observations(uow.db, session_id) if r.reason_code is not None and r.id not in reviewed
            ]
            rows.sort(key=lambda r: (PRIORITY.get(r.reason_code or "", 9), r.id))
            return [
                ReviewItem(
                    id=r.id,
                    session_id=r.session_id,
                    kind=(r.details_json or {}).get("kind", ""),
                    reason=r.reason_code or "",
                    label=r.raw_ocr_text,
                    confidence=r.confidence,
                    crop=r.image_path,
                    details=dict(r.details_json or {}),
                    captured_at=r.captured_at,
                )
                for r in rows
            ]

    def waiting(self, session_id: int) -> int:
        """Return how many observations are not yet recorded or dismissed."""
        with SqlAlchemyUnitOfWork(self._factory, read_only=True) as uow:
            return len(open_observations(uow.db, session_id))

    def confirm(self, observation_id: int, label: str, *, author: str) -> None:
        """Say what the badge showed. The original reading is kept beside the answer."""
        self._review(observation_id, "LABEL", author=author, label=label)

    def mark_missed(self, observation_id: int, *, author: str, reason: str = "unreadable") -> None:
        """Say that a result was shown but cannot be told any more: one missed spin."""
        self._review(observation_id, "MISSED", author=author, reason=reason)

    def dismiss(self, observation_id: int, *, author: str, reason: str = "not a new result") -> None:
        """Say that this was no new result (a duplicate or a false detection)."""
        self._review(observation_id, "NOT_A_RESULT", author=author, reason=reason)

    def answer_outage(self, observation_id: int, missed: int | None, *, author: str) -> None:
        """Say how many spins an outage hid; None means unknown and records a gap."""
        if missed is not None and not 0 <= missed <= 1000:
            raise ValueError("missed must lie between 0 and 1000.")
        action = "GAP" if missed is None else "MISSED_N" if missed else "NO_MISS"
        self._review(observation_id, action, author=author, count=missed or None, reason="capture outage")

    def _review(
        self,
        observation_id: int,
        action: str,
        *,
        author: str,
        label: str | None = None,
        count: int | None = None,
        reason: str | None = None,
    ) -> None:
        if not author.strip():
            raise ValueError("A name is required.")
        with SqlAlchemyUnitOfWork(self._factory) as uow:
            db = uow.db
            row = db.get(RawObservationRow, observation_id)
            if row is None or row.capture_session_id is None:
                raise LookupError(f"Observation {observation_id} not found.")
            if not is_open(db, row) or db.scalar(
                select(ReviewEventRow.id).where(ReviewEventRow.observation_id == observation_id)
            ):
                raise ValueError(f"Observation {observation_id} was already reviewed.")
            config = self._sessions._active_rules(uow, row.session_id)
            outage = (row.details_json or {}).get("kind") == OUTAGE
            if outage != (action in ("GAP", "MISSED_N", "NO_MISS")):
                raise ValueError("This answer does not fit this kind of observation.")
            if action == "LABEL":
                assert label is not None
                self._sessions._check_label(config, label)
                action = "CONFIRMED" if label == row.raw_ocr_text else "CORRECTED"
            db.add(
                ReviewEventRow(
                    observation_id=observation_id,
                    action=action,
                    label=label,
                    count=count,
                    author=author.strip(),
                    reason=reason,
                )
            )
            db.flush()
            uow.audit_events.append(
                "raw_observation", observation_id, "observation_reviewed",
                {"action": action, "label": label, "read": row.raw_ocr_text, "author": author.strip()},
            )
            self._sessions.advance_in(uow, row.session_id)
            uow.commit()


def _fields(candidate: Candidate) -> dict[str, Any]:
    return {name: getattr(candidate, name) for name in candidate.__slots__}
