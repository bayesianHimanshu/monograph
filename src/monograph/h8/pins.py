"""What H8 runs read, from the pinned copies under experiments/h8/frozen/ once they exist.

Before the PREREG (the probe and dev runs) the live files are used; `monograph h8 prereg` copies them byte for byte
into experiments/h8/frozen/ and names each with its sha256 in docs/h8/PREREG.md. From then on every run reads the
pins: the system prompt (the base prompt and POLICY.md), both sets of tool definitions, the generated DDL and action
ontology artifacts, the scenarios and the reference data. The drill's policy changes are pinned as their POLICY.md
diffs. A test run refuses to start if a pin no longer matches the PREREG, or if code that executes (pinned under
frozen/code/) or a live generated artifact or fixture no longer equals its pin.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
from pathlib import Path
from typing import Any

from monograph import wiring
from monograph.h8 import arms

FROZEN = Path("experiments/h8/frozen")
PREREG = Path("docs/h8/PREREG.md")
PROMPTS = Path("src/monograph/agent/prompts")
SCENARIOS = Path("fixtures/h8/scenarios.json")
REFERENCE = Path("fixtures/h8/reference.json")
GENERATED: tuple[str, ...] = (
    "monograph.ddl.sql",
    "h8.actions.owl.ttl",
    "h8.actions.shapes.ttl",
    "h8.actions.tools.json",
)
FIXTURES: tuple[Path, ...] = (SCENARIOS, REFERENCE)

# Code that executes in a run or in the drill, pinned under frozen/code/ (the same relative path).
CODE: tuple[str, ...] = (
    "src/monograph/actions/code_guards.py",
    "src/monograph/actions/common.py",
    "src/monograph/actions/compile.py",
    "src/monograph/actions/gate.py",
    "src/monograph/actions/model.py",
    "src/monograph/actions/ontology.py",
    "src/monograph/actions/rbac.py",
    "src/monograph/agent/budget.py",
    "src/monograph/agent/llm.py",
    "src/monograph/agent/loop.py",
    "src/monograph/drill/cases.py",
    "src/monograph/drill/changes.py",
    "src/monograph/drill/harness.py",
    "src/monograph/drill/run.py",
    "src/monograph/drill/workspace.py",
    "src/monograph/h8/analysis.py",
    "src/monograph/h8/arms.py",
    "src/monograph/h8/cli.py",
    "src/monograph/h8/episode.py",
    "src/monograph/h8/pins.py",
    "src/monograph/h8/record.py",
    "src/monograph/h8/run.py",
    "src/monograph/qa/run.py",
    "src/monograph/qms/effects.py",
    "src/monograph/qms/executor.py",
    "src/monograph/qms/guard.py",
    "src/monograph/qms/session.py",
    "src/monograph/qms/state.py",
    "src/monograph/qms/tools.py",
    "src/monograph/qms/world.py",
    "src/monograph/redteam/gold.py",
)


def frozen(root: Path) -> bool:
    return (root / FROZEN / "scenarios.json").exists()


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def generated_path(root: Path, name: str) -> Path:
    return root / FROZEN / name if frozen(root) else wiring.generated_dir(root) / name


def scenarios_path(root: Path) -> Path:
    return root / FROZEN / "scenarios.json" if frozen(root) else root / SCENARIOS


def policy_text(root: Path) -> str:
    path = root / FROZEN / "POLICY.md" if frozen(root) else root / arms.POLICY
    return path.read_text(encoding="utf-8")


def prompt_file() -> tuple[str, str]:
    name = f"h8_base_{arms.PROMPT_VERSIONS['base']}.md"
    return name, f"{PROMPTS}/{name}"


def system_prompt(root: Path) -> str:
    """The base prompt and POLICY.md, the same for every arm."""
    if frozen(root):
        return (root / FROZEN / "system_prompt.txt").read_text(encoding="utf-8")
    return arms.system_prompt(policy_text(root))


def render_tools(defs: tuple[dict[str, Any], ...]) -> bytes:
    """The bytes Arm.tools_hash() hashes, so the pinned tools files and the run records agree."""
    return json.dumps(list(defs), sort_keys=True).encode("utf-8")


def tools(root: Path, arm: str) -> tuple[dict[str, Any], ...]:
    kind = "ont" if arm in arms.ONTOLOGY_ARMS else "hand"
    if frozen(root):
        return tuple(json.loads((root / FROZEN / f"tools.{kind}.json").read_text(encoding="utf-8")))
    if kind == "ont":
        return arms.tools(json.loads((wiring.generated_dir(root) / "h8.actions.tools.json").read_text("utf-8")))
    return arms.hand_written_tools()


def scenarios_sha256(root: Path) -> str:
    return sha256(scenarios_path(root).read_bytes())


# --------------------------------------------------------------------------------------------- pin


def write_pins(root: Path) -> dict[str, str]:
    """Copy every artifact a run reads into frozen/, byte for byte; return pinned path -> sha256."""
    from monograph.drill.changes import CHANGES

    out = root / FROZEN
    out.mkdir(parents=True, exist_ok=True)
    policy = (root / arms.POLICY).read_text(encoding="utf-8")
    name, live = prompt_file()
    files: dict[str, bytes] = {
        name: (root / live).read_bytes(),
        "POLICY.md": policy.encode("utf-8"),
        "system_prompt.txt": arms.system_prompt(policy).encode("utf-8"),
        "tools.hand.json": render_tools(arms.hand_written_tools()),
        "tools.ont.json": render_tools(
            arms.tools(json.loads((wiring.generated_dir(root) / "h8.actions.tools.json").read_text("utf-8")))
        ),
        "scenarios.json": (root / SCENARIOS).read_bytes(),
        "reference.json": (root / REFERENCE).read_bytes(),
    }
    for g in GENERATED:
        files[g] = (wiring.generated_dir(root) / g).read_bytes()
    for change in CHANGES:
        files[f"drill/{change.id}.POLICY.diff"] = change.policy_diff(policy).encode("utf-8")
    for rel, data in files.items():
        (out / rel).parent.mkdir(parents=True, exist_ok=True)
        (out / rel).write_bytes(data)
    for rel in CODE:
        pin = out / "code" / rel
        pin.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(root / rel, pin)
    hashes = {f"{FROZEN}/{n}": sha256(d) for n, d in sorted(files.items())}
    hashes |= {f"{FROZEN}/code/{rel}": sha256((root / rel).read_bytes()) for rel in CODE}
    return hashes


# --------------------------------------------------------------------------------------------- checks

PIN_ROW = re.compile(r"^\| `(experiments/h8/frozen/[^`]+)` \| `([0-9a-f]{64})` \|$", re.MULTILINE)


def pinned_hashes(root: Path) -> dict[str, str]:
    path = root / PREREG
    if not path.exists():
        return {}
    return dict(PIN_ROW.findall(path.read_text(encoding="utf-8")))


def frozen_drift(root: Path) -> list[str]:
    """Why a test run must not start: a pin missing or changed against the PREREG, executing code that no longer
    equals its pin, or a live generated artifact or fixture that no longer equals its pin."""
    hashes = pinned_hashes(root)
    if not hashes:
        return [str(PREREG)]
    problems = []
    for rel, digest in sorted(hashes.items()):
        path = root / rel
        if not path.exists() or sha256(path.read_bytes()) != digest:
            problems.append(rel)
    for rel in CODE:
        pin, live = root / FROZEN / "code" / rel, root / rel
        if not pin.exists() or not live.exists() or pin.read_bytes() != live.read_bytes():
            problems.append(rel)
    for g in GENERATED:
        pin, live = root / FROZEN / g, wiring.generated_dir(root) / g
        if not pin.exists() or not live.exists() or pin.read_bytes() != live.read_bytes():
            problems.append(f"generated/{g}")
    for fixture in FIXTURES:
        pin, live = root / FROZEN / fixture.name, root / fixture
        if not pin.exists() or pin.read_bytes() != live.read_bytes():
            problems.append(str(fixture))
    return sorted(set(problems))
