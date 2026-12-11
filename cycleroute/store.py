"""SQLite persistence for analysis history (no ORM, no migration framework)."""

from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime, timezone

from .config import DB_PATH

SCHEMA = """
CREATE TABLE IF NOT EXISTS analyses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    source TEXT NOT NULL,
    filename TEXT,
    material TEXT NOT NULL,
    confidence REAL NOT NULL,
    contamination_pct REAL NOT NULL,
    risk_band TEXT NOT NULL,
    co2e_saved_g REAL NOT NULL,
    weight_kg REAL NOT NULL,
    action_codes TEXT NOT NULL,
    thumb_b64 TEXT,
    features_json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_analyses_created ON analyses(created_at DESC);
"""


def _connect() -> sqlite3.Connection:
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    with _connect() as conn:
        conn.executescript(SCHEMA)


def save_analysis(result: dict, source: str = "sample", filename: str | None = None) -> int:
    init_db()
    payload = (
        datetime.now(timezone.utc).isoformat(timespec="seconds"),
        source,
        filename,
        result["material"],
        float(result["confidence"]),
        float(result["contamination_pct"]),
        result["risk_band"],
        float(result["co2e_saved_g"]),
        float(result["weight_kg"]),
        ",".join(a["code"] for a in result["actions"]),
        result.get("thumb_png_b64"),
        json.dumps(result.get("features", {})),
    )
    with _connect() as conn:
        cur = conn.execute(
            "INSERT INTO analyses (created_at, source, filename, material, confidence,"
            " contamination_pct, risk_band, co2e_saved_g, weight_kg, action_codes,"
            " thumb_b64, features_json) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", payload)
        return int(cur.lastrowid)


def list_analyses(limit: int = 20) -> list[dict]:
    init_db()
    limit = max(1, min(int(limit), 200))
    with _connect() as conn:
        rows = conn.execute(
            "SELECT id, created_at, source, filename, material, confidence,"
            " contamination_pct, risk_band, co2e_saved_g, weight_kg, action_codes,"
            " thumb_b64 FROM analyses ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["action_codes"] = [c for c in d["action_codes"].split(",") if c]
        out.append(d)
    return out


def summary() -> dict:
    init_db()
    with _connect() as conn:
        row = conn.execute(
            "SELECT COUNT(*) AS n, COALESCE(SUM(co2e_saved_g),0) AS co2,"
            " COALESCE(AVG(contamination_pct),0) AS avg_risk FROM analyses").fetchone()
        by = conn.execute(
            "SELECT material, COUNT(*) AS n FROM analyses GROUP BY material ORDER BY n DESC"
        ).fetchall()
    return {
        "analyses": int(row["n"]),
        "co2e_saved_g_total": round(float(row["co2"]), 1),
        "avg_contamination_pct": round(float(row["avg_risk"]), 1),
        "by_material": {r["material"]: int(r["n"]) for r in by},
    }
