"""What H5.1 runs read, pinned under experiments/h5_1/frozen/ by `monograph h5_1 prereg`, and the drift check a test
run must pass.

Before the PREREG (the dev runs) the live fixtures are used. `monograph h5_1 prereg` copies them byte for byte into
experiments/h5_1/frozen/ (world, filler, stream, questions, the session manifest), with every system prompt, C3's
tool definitions, the generated extraction schema and shapes, and the code that executes in a run (under
frozen/code/), and names each with its sha256 in docs/h5_1/PREREG.md. A test run refuses to start if a pin no longer
matches the PREREG, or if executing code, a live fixture or a live generated artifact no longer equals its pin.
"""

from __future__ import annotations

import hashlib
import re
import shutil
from pathlib import Path

from monograph import wiring
from monograph.h5 import data

FROZEN = Path("experiments/h5_1/frozen")
PREREG = Path("docs/h5_1/PREREG.md")
FIXTURES: tuple[Path, ...] = (data.WORLD, data.FILLER, data.STREAM, data.QUESTIONS, data.SESSIONS)
GENERATED: tuple[str, ...] = (wiring.H5_1_EXTRACTION_SCHEMA_FILE, "monograph.shapes.ttl")

# Code that executes in a run or decides its verdict, and the prompt files it reads, pinned under frozen/code/
# (the same relative path).
CODE: tuple[str, ...] = (
    "src/monograph/agent/budget.py",
    "src/monograph/agent/llm.py",
    "src/monograph/agent/loop.py",
    "src/monograph/extract/llm.py",
    "src/monograph/extract/pricing.py",
    "src/monograph/h5/data.py",
    "src/monograph/h5/run.py",
    "src/monograph/h5/score.py",
    "src/monograph/h5_1/analysis.py",
    "src/monograph/h5_1/budget_llm.py",
    "src/monograph/h5_1/cli.py",
    "src/monograph/h5_1/cost.py",
    "src/monograph/h5_1/pins.py",
    "src/monograph/h5_1/report.py",
    "src/monograph/h5_1/score.py",
    "src/monograph/memory/answer.py",
    "src/monograph/memory/c0.py",
    "src/monograph/memory/c1.py",
    "src/monograph/memory/c3.py",
    "src/monograph/memory/prompts/arm_C0_v1.md",
    "src/monograph/memory/prompts/arm_C1_v2.md",
    "src/monograph/memory/prompts/arm_C3_v2.md",
    "src/monograph/memory/prompts/base_v1.md",
    "src/monograph/memory/prompts/summarize_v1.md",
    "src/monograph/sessions/generate.py",
    "src/monograph/sessions/templates.py",
    "src/monograph/temporal/events.py",
    "src/monograph/temporal/extract.py",
    "src/monograph/temporal/gold.py",
    "src/monograph/temporal/ingest.py",
    "src/monograph/temporal/log.py",
    "src/monograph/temporal/prompts/extract_v1.md",
    "src/monograph/temporal/query.py",
    "src/monograph/temporal/questions.py",
    "src/monograph/temporal/stream.py",
    "src/monograph/temporal/tools.py",
)


def sha256(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def write_pins(root: Path, extra: dict[str, bytes]) -> dict[str, str]:
    """Copy the fixtures, generated artifacts and code into frozen/, plus `extra` (rendered prompts and tool
    definitions); return pinned path -> sha256."""
    out = root / FROZEN
    out.mkdir(parents=True, exist_ok=True)
    files: dict[str, bytes] = {f.name: (root / f).read_bytes() for f in FIXTURES}
    files |= {g: (wiring.generated_dir(root) / g).read_bytes() for g in GENERATED}
    files |= extra
    for rel, b in files.items():
        (out / rel).parent.mkdir(parents=True, exist_ok=True)
        (out / rel).write_bytes(b)
    for rel in CODE:
        pin = out / "code" / rel
        pin.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(root / rel, pin)
    hashes = {f"{FROZEN}/{n}": sha256(b) for n, b in sorted(files.items())}
    hashes |= {f"{FROZEN}/code/{rel}": sha256((root / rel).read_bytes()) for rel in CODE}
    return hashes


PIN_ROW = re.compile(r"^\| `(experiments/h5_1/frozen/[^`]+)` \| `([0-9a-f]{64})` \|$", re.MULTILINE)


def pinned_hashes(root: Path) -> dict[str, str]:
    p = root / PREREG
    return dict(PIN_ROW.findall(p.read_text(encoding="utf-8"))) if p.exists() else {}


def frozen_drift(root: Path) -> list[str]:
    """Why a test run must not start: no PREREG, a pin missing or changed against it, or executing code, a live
    fixture or a live generated artifact that no longer equals its pin."""
    hashes = pinned_hashes(root)
    if not hashes:
        return [str(PREREG)]
    problems = [
        rel for rel, d in sorted(hashes.items()) if not (root / rel).exists() or sha256((root / rel).read_bytes()) != d
    ]
    for rel in CODE:
        pin, live = root / FROZEN / "code" / rel, root / rel
        if not pin.exists() or not live.exists() or pin.read_bytes() != live.read_bytes():
            problems.append(rel)
    for f in FIXTURES:
        pin, live = root / FROZEN / f.name, root / f
        if not pin.exists() or pin.read_bytes() != live.read_bytes():
            problems.append(str(f))
    for g in GENERATED:
        pin, live = root / FROZEN / g, wiring.generated_dir(root) / g
        if not pin.exists() or not live.exists() or pin.read_bytes() != live.read_bytes():
            problems.append(f"generated/{g}")
    return sorted(set(problems))
