"""Locate the ``alwayson`` runtime without requiring an install.

Preferred setups, in order:

1. ``alwayson`` is importable (``pip install -e ../always-on-agent``);
2. ``ALWAYS_ON_HOME`` points at the runtime checkout;
3. the runtime sits next to this project (``../always-on-agent``).

The lab deliberately imports the runtime as a dependency instead of copying it:
two copies of the runtime would drift, and the whole point is to evaluate the
real thing.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path


def _runtime_checkout_candidates() -> list[Path]:
    candidates: list[Path] = []
    env = os.environ.get("ALWAYS_ON_HOME")
    if env:
        candidates.append(Path(env).expanduser())
    here = Path(__file__).resolve()
    for parent in here.parents:
        candidates.append(parent / "always-on-agent")
    return candidates


def ensure_alwayson() -> str:
    """Make ``import alwayson`` work, returning the import path used."""
    try:
        import alwayson  # noqa: F401

        return str(Path(alwayson.__file__).resolve().parent)
    except ImportError:
        pass

    for candidate in _runtime_checkout_candidates():
        if (candidate / "alwayson" / "__init__.py").is_file():
            sys.path.insert(0, str(candidate.resolve()))
            import alwayson  # noqa: F401

            return str(Path(alwayson.__file__).resolve().parent)

    raise ImportError(
        "evolve-lab needs the alwayson runtime. Either install it "
        "(`pip install -e ../always-on-agent`) or point ALWAYS_ON_HOME at the "
        "checkout that contains the `alwayson/` package."
    )
