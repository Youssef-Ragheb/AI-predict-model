"""Model versions and trained artifacts. Artifacts are JSON text, never pickles."""

from __future__ import annotations

import hashlib
import json
from typing import Any

import numpy as np
import scipy
from sqlalchemy import select
from sqlalchemy.orm import Session as OrmSession

import rob_run
from rob_run.domain.wheels import WheelSpec
from rob_run.prediction.contracts import Predictor
from rob_run.prediction.logistic import MultinomialLogistic
from rob_run.prediction.predictors import build_predictor
from rob_run.prediction.scoring import NUMBER
from rob_run.storage.orm import ModelArtifactRow, ModelVersionRow


class ArtifactRefused(ValueError):
    """Raised when a trained artifact is altered, missing or from other library versions."""


def library_versions() -> dict[str, str]:
    """Return the versions that trained artifacts depend on."""
    return {"numpy": np.__version__, "scipy": scipy.__version__}


def save_artifact(db: OrmSession, content: dict[str, Any]) -> str:
    """Store trained content once and return its SHA-256."""
    payload = json.dumps({**content, "libraries": library_versions()}, sort_keys=True)
    digest = hashlib.sha256(payload.encode()).hexdigest()
    if db.scalar(select(ModelArtifactRow.id).where(ModelArtifactRow.sha256 == digest)) is None:
        db.add(ModelArtifactRow(sha256=digest, payload=payload))
        db.flush()
    return digest


def load_artifact(db: OrmSession, digest: str) -> dict[str, Any]:
    """Load content after checking its hash and library versions."""
    row = db.scalar(select(ModelArtifactRow).where(ModelArtifactRow.sha256 == digest))
    if row is None:
        raise ArtifactRefused(f"Artifact {digest[:12]} is missing.")
    if hashlib.sha256(row.payload.encode()).hexdigest() != digest:
        raise ArtifactRefused(f"Artifact {digest[:12]} does not match its hash.")
    content = json.loads(row.payload)
    if content.get("libraries") != library_versions():
        raise ArtifactRefused(
            f"Artifact {digest[:12]} was trained with {content.get('libraries')}; retrain it with this version."
        )
    return content


def register(db: OrmSession, predictor: Predictor) -> ModelVersionRow:
    """Return the version row of a predictor, creating it the first time."""
    for row in db.scalars(
        select(ModelVersionRow).where(
            ModelVersionRow.name == predictor.name, ModelVersionRow.version_tag == predictor.version
        )
    ):
        if row.metadata_json.get("params") == predictor.params:
            return row
    row = ModelVersionRow(
        name=predictor.name,
        version_tag=predictor.version,
        target_type=NUMBER,
        artifact_sha256=predictor.params.get("artifact_sha256"),
        metadata_json={
            "params": predictor.params,
            "code_version": rob_run.__version__,
            "libraries": library_versions(),
        },
    )
    db.add(row)
    db.flush()
    return row


def load_model(db: OrmSession, model: ModelVersionRow, wheel: WheelSpec) -> Predictor:
    """Rebuild a registered model for a wheel, with verified weights if it was trained."""
    params = dict(model.metadata_json["params"])
    digest = params.get("artifact_sha256")
    if digest is None:
        return build_predictor(model.name, model.version_tag, params, wheel)
    if model.name != MultinomialLogistic.name or model.version_tag != MultinomialLogistic.version:
        raise LookupError(f"Unknown model '{model.name}' version '{model.version_tag}'.")
    content = load_artifact(db, digest)
    if tuple(content["labels"]) != wheel.labels or tuple(content["clockwise_order"]) != wheel.clockwise_order:
        raise ArtifactRefused("The artifact was trained for another wheel layout.")
    return MultinomialLogistic(wheel, weights=np.array(content["weights"], dtype=float), **params)
