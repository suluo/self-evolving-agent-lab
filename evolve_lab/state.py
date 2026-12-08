"""Active-policy state, adoption history and rollback.

The active policy is *state*, not source: it lives under ``.lab/state/`` and is
never committed. Candidate policies live in ``policies/`` so a winning
experiment can be reviewed like any other code change.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from . import paths
from .policy import Policy
from .util import now_iso


def _read_json(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def active_path() -> Path:
    return paths.state_dir() / "active.json"


def previous_path() -> Path:
    return paths.state_dir() / "previous.json"


def read_active() -> dict[str, Any] | None:
    return _read_json(active_path())


def read_previous() -> dict[str, Any] | None:
    return _read_json(previous_path())


def _write(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def adopt(policy: Policy, *, report: str | None = None, note: str = "") -> dict[str, Any]:
    current = read_active()
    if current:
        _write(previous_path(), current)
    record = {
        "version": policy.version,
        "checksum": policy.checksum,
        "adopted_at": now_iso(),
        "report": report,
        "note": note,
        "previous": current,
    }
    _write(active_path(), record)
    append_history({"action": "adopt", **record})
    return record


def rollback() -> dict[str, Any] | None:
    current = read_active()
    previous = read_previous()
    if not previous:
        return None
    _write(active_path(), previous)
    _write(previous_path(), current or {})
    append_history(
        {
            "action": "rollback",
            "at": now_iso(),
            "to": previous.get("version"),
            "from": (current or {}).get("version"),
        }
    )
    return previous


def append_history(record: dict[str, Any]) -> None:
    path = paths.state_dir() / "history.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")


def read_history(limit: int = 20) -> list[dict[str, Any]]:
    path = paths.state_dir() / "history.jsonl"
    if not path.is_file():
        return []
    lines = path.read_text(encoding="utf-8").splitlines()
    records = []
    for line in lines[-limit:]:
        try:
            records.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return records
