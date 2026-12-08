"""evolve-lab: a falsifiable policy-evolution lab for an always-on agent.

The lab sits *on top of* the ``alwayson`` runtime. It does not modify the
runtime's code, tools, approvals or sandbox. It only varies the operating
policy (inbox thresholds, step budget, batching, timings and long-term
instructions), scores the result against a frozen benchmark, and lets a human
adopt a candidate that provably improves the baseline.

See ``docs/design.md`` for the loop and the safety boundary.
"""

from ._bootstrap import ensure_alwayson

ensure_alwayson()

__version__ = "0.1.0"
