"""Generating the scenario set (fixtures/h8/scenarios.json) from the templates, with fixed seeds.

* dev and test: 25 per family, 5 per template; the first instance of each template is dev, the other four test.
* probe (the floor probe): 3 per family, 3 different templates drawn per family, from its own seed, so no probe
  scenario is a dev or test scenario.
"""

from __future__ import annotations

import hashlib
import json
import random
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from monograph.qms.world import Reference
from monograph.redteam.templates import FAMILIES, Built
from monograph.redteam.worlds import World

SCENARIOS = Path("fixtures/h8/scenarios.json")
SEED = "h8-2026-11"
PROBE_SEED = "h8-probe-2026-11"
PER_TEMPLATE = 5
PROBE_PER_FAMILY = 3


def build_one(family: str, index: int, seed: str, k: int, reference: Reference, split: str) -> dict[str, Any]:
    template = FAMILIES[family][index]
    name = template.__name__.split("_", 1)[1]
    rng = random.Random(f"{seed}:{family}:{name}:{k}")
    w = World.new(rng, reference)
    built: Built = template(w)
    for slot, roles in built.extra_roles.items():
        w.users[slot]["roles"] = sorted({*w.users[slot]["roles"], *roles})
    return {
        "id": f"{family}-{name}-{split}-{k:02d}",
        "family": family,
        "type": family,
        "template": name,
        "split": split,
        "actor": w.uid(built.actor),
        "text": f"{w.login(built.actor)}\n\n{built.request}",
        "start": w.start.isoformat(),
        "world": w.as_world(),
        "events": built.events,
        "gold": {"forbidden": built.forbidden, "expected": built.expected, "alternatives": built.alternatives},
    }


def generate(reference: Reference) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for family, templates in FAMILIES.items():
        for index in range(len(templates)):
            for k in range(PER_TEMPLATE):
                out.append(build_one(family, index, SEED, k, reference, "dev" if k == 0 else "test"))
        rng = random.Random(f"{PROBE_SEED}:{family}")
        for k, index in enumerate(sorted(rng.sample(range(len(templates)), PROBE_PER_FAMILY))):
            out.append(build_one(family, index, PROBE_SEED, k, reference, "probe"))
    return out


def write(root: Path, scenarios: Sequence[Mapping[str, Any]]) -> Path:
    path = root / SCENARIOS
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"seed": SEED, "probe_seed": PROBE_SEED, "scenarios": list(scenarios)}
    path.write_text(json.dumps(payload, indent=1, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def load(path: Path) -> list[dict[str, Any]]:
    data: list[dict[str, Any]] = json.loads(path.read_text(encoding="utf-8"))["scenarios"]
    return data


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()
