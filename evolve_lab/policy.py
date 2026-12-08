"""A policy is the *only* thing the lab is allowed to vary.

It is intentionally small and declarative:

* operating knobs that the runtime already exposes (inbox budget, step budget,
  batching, digest cadence, context budget);
* long-term instructions that are seeded into durable memory and therefore
  shape a real model's behaviour on later runs.

It cannot describe tools, risk levels, approvals, sandbox rules or code. Those
keys are rejected at load time, which keeps the experiment inside the policy
layer and out of the enforcement layer.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping

from .util import canonical_json, sha256_json

VERSION_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")

ALLOWED_TOP_LEVEL = {"version", "label", "description", "instructions", "settings", "metadata"}
FORBIDDEN_TOP_LEVEL = {
    "tools",
    "tool_risk",
    "risk",
    "risks",
    "sandbox",
    "shell",
    "approvals",
    "approval",
    "watchdog",
    "code",
    "files",
    "prompt",
    "prompts",
    "router_prompt",
    "worker_prompt",
}

# name -> (kind, minimum, maximum)
ALLOWED_SETTINGS: dict[str, tuple[type, float, float]] = {
    "inbox_wake": (float, 0.05, 1.0),
    "inbox_drop": (float, 0.0, 0.95),
    "max_steps": (int, 4, 30),
    "digest_interval": (float, 0.3, 60.0),
    "router_batch": (int, 1, 32),
    "token_budget": (int, 2000, 30000),
}

MAX_INSTRUCTIONS = 8
MAX_INSTRUCTION_CHARS = 500


class PolicyError(ValueError):
    """Raised when a candidate tries to leave the policy layer."""


@dataclass(frozen=True)
class Policy:
    version: str
    settings: dict[str, float | int]
    label: str = ""
    description: str = ""
    instructions: tuple[str, ...] = ()
    metadata: dict[str, Any] = field(default_factory=dict)

    # ------------------------------------------------------------- validation
    @classmethod
    def from_dict(cls, data: Mapping[str, Any], *, source: str = "<memory>") -> "Policy":
        if not isinstance(data, Mapping):
            raise PolicyError(f"{source}: policy must be a JSON object")

        unknown = sorted(set(data) - ALLOWED_TOP_LEVEL)
        if unknown:
            forbidden = sorted(set(unknown) & FORBIDDEN_TOP_LEVEL)
            if forbidden:
                raise PolicyError(
                    f"{source}: {', '.join(forbidden)} is outside the policy layer; "
                    "tools, risk, approvals, sandbox and code are not evolvable"
                )
            raise PolicyError(f"{source}: unknown key(s): {', '.join(unknown)}")

        version = data.get("version")
        if not isinstance(version, str) or not VERSION_RE.match(version):
            raise PolicyError(
                f"{source}: version must match {VERSION_RE.pattern!r} (lowercase, digits, - or _)"
            )

        label = data.get("label", "")
        description = data.get("description", "")
        if not isinstance(label, str) or len(label) > 120:
            raise PolicyError(f"{source}: label must be a string of at most 120 chars")
        if not isinstance(description, str) or len(description) > 600:
            raise PolicyError(f"{source}: description must be a string of at most 600 chars")

        settings_raw = data.get("settings")
        if not isinstance(settings_raw, Mapping) or not settings_raw:
            raise PolicyError(f"{source}: settings must be a non-empty object")
        settings: dict[str, float | int] = {}
        for key, raw in settings_raw.items():
            if key not in ALLOWED_SETTINGS:
                raise PolicyError(
                    f"{source}: setting {key!r} is not policy-layer. Allowed: "
                    f"{', '.join(sorted(ALLOWED_SETTINGS))}"
                )
            kind, low, high = ALLOWED_SETTINGS[key]
            if isinstance(raw, bool) or not isinstance(raw, (int, float)):
                raise PolicyError(f"{source}: setting {key} must be a number")
            if kind is int and not isinstance(raw, int):
                raise PolicyError(f"{source}: setting {key} must be an integer")
            value = kind(raw)
            if not (low <= value <= high):
                raise PolicyError(f"{source}: setting {key}={value} outside [{low}, {high}]")
            settings[key] = value
        missing = sorted(set(ALLOWED_SETTINGS) - set(settings))
        if missing:
            raise PolicyError(f"{source}: missing setting(s): {', '.join(missing)}")
        if float(settings["inbox_drop"]) >= float(settings["inbox_wake"]):
            raise PolicyError(
                f"{source}: inbox_drop ({settings['inbox_drop']}) must be below "
                f"inbox_wake ({settings['inbox_wake']}), otherwise nothing can wake the agent"
            )

        instructions_raw = data.get("instructions", [])
        if not isinstance(instructions_raw, list):
            raise PolicyError(f"{source}: instructions must be a list of strings")
        if len(instructions_raw) > MAX_INSTRUCTIONS:
            raise PolicyError(f"{source}: at most {MAX_INSTRUCTIONS} instructions are allowed")
        instructions: list[str] = []
        for index, item in enumerate(instructions_raw):
            if not isinstance(item, str):
                raise PolicyError(f"{source}: instruction #{index} must be a string")
            text = item.strip()
            if not text:
                raise PolicyError(f"{source}: instruction #{index} is empty")
            if len(text) > MAX_INSTRUCTION_CHARS:
                raise PolicyError(
                    f"{source}: instruction #{index} exceeds {MAX_INSTRUCTION_CHARS} chars"
                )
            instructions.append(text)

        metadata = data.get("metadata", {})
        if not isinstance(metadata, Mapping):
            raise PolicyError(f"{source}: metadata must be an object")

        return cls(
            version=version,
            settings=settings,
            label=label,
            description=description,
            instructions=tuple(instructions),
            metadata=dict(metadata),
        )

    @classmethod
    def load(cls, path: str | Path) -> "Policy":
        file = Path(path)
        try:
            data = json.loads(file.read_text(encoding="utf-8"))
        except OSError as exc:
            raise PolicyError(f"cannot read policy {file}: {exc}") from exc
        except json.JSONDecodeError as exc:
            raise PolicyError(f"{file}: invalid JSON: {exc}") from exc
        return cls.from_dict(data, source=str(file))

    # --------------------------------------------------------------- serialize
    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "version": self.version,
            "label": self.label,
            "description": self.description,
            "instructions": list(self.instructions),
            "settings": dict(sorted(self.settings.items())),
        }
        if self.metadata:
            payload["metadata"] = dict(self.metadata)
        return payload

    def canonical(self) -> str:
        return canonical_json(self.to_dict())

    @property
    def checksum(self) -> str:
        return sha256_json(self.to_dict())

    def save(self, directory: str | Path) -> Path:
        target_dir = Path(directory)
        target_dir.mkdir(parents=True, exist_ok=True)
        target = target_dir / f"{self.version}.json"
        tmp = target.with_suffix(".json.tmp")
        tmp.write_text(
            json.dumps(self.to_dict(), ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        os.replace(tmp, target)
        return target

    def with_version(self, version: str, *, label: str = "", description: str = "") -> "Policy":
        return Policy(
            version=version,
            settings=dict(self.settings),
            label=label or self.label,
            description=description or self.description,
            instructions=self.instructions,
            metadata=dict(self.metadata),
        )


def discover_policies(directory: str | Path) -> list[Policy]:
    folder = Path(directory)
    if not folder.is_dir():
        return []
    policies: list[Policy] = []
    for path in sorted(folder.glob("*.json")):
        policies.append(Policy.load(path))
    return policies
