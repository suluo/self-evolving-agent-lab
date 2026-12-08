"""Filesystem layout for the lab.

Committed:      policies/            versioned candidate policies
Generated:      .lab/reports/        one JSON + one Markdown report per run
                .lab/state/          active policy + adoption history
                .lab/tmp/            throw-away runtime state for an evaluation
"""

from __future__ import annotations

import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
POLICIES_DIR = PROJECT_ROOT / "policies"


def lab_home() -> Path:
    raw = os.environ.get("EVOLVE_LAB_HOME")
    return Path(raw).expanduser().resolve() if raw else PROJECT_ROOT / ".lab"


def reports_dir() -> Path:
    return lab_home() / "reports"


def state_dir() -> Path:
    return lab_home() / "state"


def tmp_dir() -> Path:
    return lab_home() / "tmp"


def ensure_layout() -> None:
    for directory in (POLICIES_DIR, reports_dir(), state_dir(), tmp_dir()):
        directory.mkdir(parents=True, exist_ok=True)
