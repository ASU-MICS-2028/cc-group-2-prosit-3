"""A small model registry: every trained model is saved with its version, its
test results and a short "model card", and one version of each model is marked
``production`` (used for decisions) and optionally one ``shadow`` (runs
alongside, its predictions recorded but never shown to officers).

This is the same idea as MLflow's model registry, kept to plain files so it
runs anywhere:

    ml/artifacts/
      registry.json                 {"flood": {"production": "flood-2", "shadow": "flood-1"}, ...}
      flood/flood-2/model.joblib    the model
      flood/flood-2/metrics.json    how it scored on data it never saw
      flood/flood-2/card.md         what it is for, how it was trained, its limits
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import joblib

ROOT = Path(os.environ.get("SCA_MODELS", Path(__file__).resolve().parents[1] / "artifacts"))


def save(name: str, version: str, model: Any, metrics: dict, card: str, root: Path = ROOT) -> Path:
    d = root / name / version
    d.mkdir(parents=True, exist_ok=True)
    joblib.dump(model, d / "model.joblib", compress=3)
    meta = {"name": name, "version": version, "trainedAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "metrics": metrics}
    (d / "metrics.json").write_text(json.dumps(meta, indent=2, default=str))
    (d / "card.md").write_text(card)
    return d


def set_roles(name: str, production: str, shadow: str | None = None, root: Path = ROOT) -> None:
    path = root / "registry.json"
    reg = json.loads(path.read_text()) if path.exists() else {}
    reg[name] = {"production": production, "shadow": shadow}
    path.write_text(json.dumps(reg, indent=2))


def roles(root: Path = ROOT) -> dict[str, dict[str, str | None]]:
    path = root / "registry.json"
    return json.loads(path.read_text()) if path.exists() else {}


def load(name: str, role: str = "production", root: Path = ROOT) -> Any | None:
    version = roles(root).get(name, {}).get(role)
    if not version:
        return None
    return joblib.load(root / name / version / "model.joblib")


def metrics(name: str, version: str, root: Path = ROOT) -> dict:
    return json.loads((root / name / version / "metrics.json").read_text())


def publish_to_db(conn, root: Path = ROOT) -> None:
    """Copy versions, roles and test results into the database so the API can show them."""
    from psycopg.types.json import Jsonb

    for name, r in roles(root).items():
        for role in ("production", "shadow"):
            version = r.get(role)
            if not version:
                continue
            m = metrics(name, version, root)
            conn.execute(
                """INSERT INTO models (name, version, role, metrics, trained_at)
                   VALUES (%s, %s, %s, %s, %s)
                   ON CONFLICT (name, version) DO UPDATE SET role = EXCLUDED.role, metrics = EXCLUDED.metrics,
                     trained_at = EXCLUDED.trained_at""",
                (name, version, role, Jsonb(m["metrics"]), m["trainedAt"]),
            )
        conn.execute("UPDATE models SET role = 'retired' WHERE name = %s AND version <> ALL(%s)",
                     (name, [v for v in (r.get("production"), r.get("shadow")) if v]))
