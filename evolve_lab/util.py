"""Small, dependency-free helpers shared by the lab."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from typing import Any


def now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


def canonical_json(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def sha256_json(payload: Any) -> str:
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()


def slug(value: str, *, limit: int = 64) -> str:
    keep = [ch if (ch.isalnum() or ch in "-_") else "-" for ch in value.strip().lower()]
    text = "".join(keep).strip("-")
    return (text or "candidate")[:limit]


def fmt(value: Any) -> str:
    if isinstance(value, float):
        return f"{value:.2f}"
    return str(value)
