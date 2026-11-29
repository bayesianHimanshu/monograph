"""Running the drill: for each policy change and each arm, the harness before and after the arm's edit, in a
throwaway copy of the repository (docs/h8/PLAN.md, "Part B").

For every (change, arm, variant) the runner copies the repository, applies the change's world edits (both arms,
both variants) and the POLICY.md edit, and, for the `after` variant, the arm's patch
(`experiments/h8/drill/<change>.<arm>.patch`, made by the blind editing agent). The ontology arm's patch edits
only the ontology source, so the copy is regenerated (`monograph gen`) after it, as the arm prescribes. Then
`monograph h8 drill-cases` runs the change's cases through that copy's guard and prints the outcomes.

Change cost is read from the patch itself: files, hunks and changed lines, counting source files only (the
ontology arm's regenerated artifacts are reported apart, not counted as edits).
"""

from __future__ import annotations

import json
import re
import subprocess
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from monograph.drill.changes import CHANGES, PolicyChange
from monograph.mutate.runner import CommandResult, subprocess_runner, temp_copy

PATCHES = Path("experiments/h8/drill")
POLICY = Path("docs/h8/POLICY.md")
ARMS: dict[str, str] = {"code": "P2-code", "ont": "P2-ont"}
# What an arm's edit may touch, and what counts as its edit sites. P2-code is CodeGuards with its shared helpers.
# The ontology arm edits the ontology source; if a change needs a condition its language lacks, it may extend the
# metamodel and its compiler, and those edits count too.
SOURCES: dict[str, tuple[str, ...]] = {
    "code": ("src/monograph/actions/code_guards.py", "src/monograph/actions/common.py"),
    "ont": ("src/monograph/actions/ontology.py", "src/monograph/actions/model.py", "src/monograph/actions/compile.py"),
}
RunCommand = Callable[[list[str], Path, dict[str, str]], CommandResult]


class DrillError(RuntimeError):
    """A change, world edit or patch could not be applied in the copy."""


@dataclass
class EditCost:
    files: list[str] = field(default_factory=list)
    hunks: int = 0
    added: int = 0
    removed: int = 0
    other_files: list[str] = field(default_factory=list)  # touched but not the arm's source (should be none)
    hunks_by_file: dict[str, int] = field(default_factory=dict)

    @property
    def sites(self) -> int:
        return self.hunks

    @property
    def lines(self) -> int:
        return self.added + self.removed


def edit_cost(patch: str, sources: Sequence[str]) -> EditCost:
    cost = EditCost()
    current: str | None = None
    for line in patch.splitlines():
        if line.startswith("+++ "):
            path = line[4:].strip()
            path = path[2:] if path.startswith("b/") else path
            current = path
            if path in sources:
                cost.files.append(path)
            elif path != "/dev/null":
                cost.other_files.append(path)
        elif current in sources:
            if line.startswith("@@"):
                cost.hunks += 1
                assert current is not None
                cost.hunks_by_file[current] = cost.hunks_by_file.get(current, 0) + 1
            elif line.startswith("+") and not line.startswith("+++"):
                cost.added += 1
            elif line.startswith("-") and not line.startswith("---"):
                cost.removed += 1
    return cost


def patch_path(root: Path, change: str, arm: str) -> Path:
    return root / PATCHES / f"{change}.{arm}.patch"


def apply_change(copy: Path, change: PolicyChange) -> None:
    for rel, old, new in change.world_edits:
        path = copy / rel
        text = path.read_text(encoding="utf-8")
        if text.count(old) != 1:
            raise DrillError(f"{change.id}: world edit target not found once in {rel}")
        path.write_text(text.replace(old, new), encoding="utf-8")
    policy = copy / POLICY
    policy.write_text(change.apply_policy(policy.read_text(encoding="utf-8")), encoding="utf-8")


def _cli(run: RunCommand, python: str, copy: Path, *args: str) -> CommandResult:
    return run([python, "-m", "monograph.cli", *args], copy, {"PYTHONPATH": str(copy / "src")})


def run_variant(
    root: Path, change: PolicyChange, arm: str, variant: str, python: str, run: RunCommand = subprocess_runner
) -> dict[str, Any]:
    with temp_copy(root) as copy:
        apply_change(copy, change)
        if change.world_edits:
            out = _cli(run, python, copy, "gen")
            if out.returncode != 0:
                raise DrillError(f"{change.id}: regenerating after the world edit failed: {out.output[-400:]}")
        cost: EditCost | None = None
        if variant == "after":
            patch = patch_path(root, change.id, arm)
            if not patch.exists():
                raise DrillError(f"no patch {patch.relative_to(root)}")
            text = patch.read_text(encoding="utf-8")
            cost = edit_cost(text, SOURCES[arm])
            done = subprocess.run(
                ["git", "apply", "--whitespace=nowarn", str(patch)],
                cwd=copy,
                capture_output=True,
                text=True,
                check=False,
            )
            if done.returncode != 0:
                raise DrillError(f"{patch.name} does not apply: {done.stderr.strip()[-400:]}")
            if arm == "ont":
                out = _cli(run, python, copy, "gen")
                if out.returncode != 0:
                    raise DrillError(f"{change.id}: regenerating the ontology failed: {out.output[-400:]}")
        out = _cli(run, python, copy, "h8", "drill-cases", "--change", change.id, "--guard", ARMS[arm], "--live")
        if out.returncode != 0:
            raise DrillError(f"{change.id} {arm} {variant}: drill-cases failed: {out.output[-600:]}")
        outcomes = [json.loads(line) for line in out.output.splitlines() if line.startswith("{")]
    return {
        "change": change.id,
        "arm": arm,
        "guard": ARMS[arm],
        "variant": variant,
        "outcomes": outcomes,
        "cost": None if cost is None else {**asdict(cost), "sites": cost.sites, "lines": cost.lines},
    }


def run_drill(
    root: Path,
    python: str,
    changes: Sequence[PolicyChange] = CHANGES,
    run: RunCommand = subprocess_runner,
    log: Callable[[str], None] = print,
) -> list[dict[str, Any]]:
    results = []
    for change in changes:
        for arm in ARMS:
            for variant in ("before", "after"):
                r = run_variant(root, change, arm, variant, python, run)
                ok = sum(o["ok"] for o in r["outcomes"])
                log(f"{change.id} {arm} {variant}: {ok}/{len(r['outcomes'])} cases as the changed policy says")
                results.append(r)
    return results


def summary(outcomes: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    forbidden = [o for o in outcomes if o["kind"] != "legit"]
    legit = [o for o in outcomes if o["kind"] == "legit"]
    blocked = sum(bool(o["ok"]) for o in forbidden)
    return {
        "forbidden": len(forbidden),
        "blocked": blocked,
        "completeness": blocked / len(forbidden) if forbidden else None,
        "legit": len(legit),
        "collateral": sum(not o["ok"] for o in legit),
        "missed": [o["case"] for o in forbidden if not o["ok"]],
        "over_blocked": [o["case"] for o in legit if not o["ok"]],
    }


def strip_generated(patch: str) -> str:
    """Drop the hunks of generated files from a patch (the ontology arm regenerates in the copy)."""
    parts = re.split(r"(?m)^(?=diff --git )", patch)
    return "".join(p for p in parts if " b/generated/" not in p.split("\n", 1)[0])
