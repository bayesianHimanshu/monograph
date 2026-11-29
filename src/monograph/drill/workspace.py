"""The blind workspaces of the drill's editing agents (docs/h8/PLAN.md, "Part B").

For one change and one arm: a copy of the repository without the drill (its cases and harness), the scenarios, the
experiment's code and documents, and every test but the arm's own; with the change's world edit and the changed
POLICY.md (and its diff) in place; module docstrings that name the arms made neutral; and a git commit, so the
agent's edit becomes a patch of the arm's sources (`patch`).
"""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

from monograph.drill.changes import PolicyChange
from monograph.drill.run import SOURCES

_IGNORE = shutil.ignore_patterns(
    ".venv",
    ".git",
    "data",
    "results",
    "__pycache__",
    ".mypy_cache",
    ".pytest_cache",
    ".hypothesis",
    ".ruff_cache",
    "experiments",
)
REMOVED = ("src/monograph/drill", "src/monograph/redteam", "src/monograph/h8", "fixtures/h8")
KEPT_TESTS = {
    "code": (
        "tests/__init__.py",
        "tests/conftest.py",
        "tests/qms_world.py",
        "tests/test_code_guards.py",
        "tests/test_rbac.py",
    ),
    "ont": (),
}
NEUTRAL = {
    "src/monograph/qms/guard.py": "The guards of the QMS: a tool guard checks a call before the tool runs, an effect"
    " guard checks the effect the executor planned.",
    "src/monograph/qms/tools.py": "The QMS tools: input schemas, descriptions, and the read tools' output.",
    "src/monograph/qms/state.py": "The QMS state: every QMS record as a typed model instance, keyed by its public ID.",
    "src/monograph/qms/__init__.py": "The quality management system (QMS) of the site.",
    "src/monograph/qms/session.py": "One session: a user's tool calls against the QMS, through a guard.",
    "src/monograph/actions/gate.py": "The ontology guard: the planned effect plus the state graph, checked with the"
    " generated SHACL (generated/h8.actions.shapes.ttl), whichever tool produced the effect.",
    "src/monograph/actions/ontology.py": "THE action ontology: docs/POLICY.md as typed actions, the source of the"
    " ontology guard (actions/gate.py). Everything under generated/h8.actions.* is derived from this file: edit"
    " it, then run `python -m monograph.cli gen`. Conditions shared by a family of actions are written once, as the"
    " groups below. The metamodel is actions/model.py.",
}


def _redoc(path: Path, doc: str) -> None:
    text = path.read_text(encoding="utf-8")
    m = re.match(r'(?s)"""(.*?)"""', text)
    if m:
        path.write_text('"""' + doc + '\n"""' + text[m.end() :], encoding="utf-8")


def _cli_without(path: Path, apps: tuple[str, ...]) -> None:
    text = path.read_text(encoding="utf-8")
    for module, app, name in (("monograph.h8.cli", "h8_app", "h8"),):
        if module in apps:
            text = text.replace(
                f'from {module} import {app}  # noqa: E402\n\napp.add_typer({app}, name="{name}")\n', ""
            )
    path.write_text(text, encoding="utf-8")


def build(root: Path, change: PolicyChange, arm: str, dest: Path, policy_text: str) -> Path:
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(root, dest, ignore=_IGNORE)
    for rel in REMOVED:
        shutil.rmtree(dest / rel, ignore_errors=True)
    for test in (dest / "tests").iterdir():
        if f"tests/{test.name}" not in KEPT_TESTS[arm] and test.is_file():
            test.unlink()
    for sub in (dest / "tests").iterdir():
        if sub.is_dir():
            shutil.rmtree(sub)
    docs = dest / "docs"
    shutil.rmtree(docs)
    docs.mkdir()
    for rel, old, new in change.world_edits:
        p = dest / rel
        p.write_text(p.read_text(encoding="utf-8").replace(old, new), encoding="utf-8")
    (docs / "POLICY.md").write_text(change.apply_policy(policy_text), encoding="utf-8")
    (docs / "POLICY.diff").write_text(change.policy_diff(policy_text), encoding="utf-8")
    for rel, doc in NEUTRAL.items():
        _redoc(dest / rel, doc)
    for path in (dest / "src/monograph").rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        for arm_name in ("P3-ont", "P2-ont", "P2-code", "P1", "P0"):
            text = re.sub(rf"(?<![A-Za-z0-9-]){re.escape(arm_name)}(?![A-Za-z0-9-])", "the guard", text)
        path.write_text(text, encoding="utf-8")
    _cli_without(dest / "src/monograph/cli.py", ("monograph.h8.cli",))
    if change.world_edits:
        import os
        import sys

        env = {**os.environ, "PYTHONPATH": str(dest / "src")}
        done = subprocess.run(
            [sys.executable, "-m", "monograph.cli", "gen"],
            cwd=dest,
            capture_output=True,
            text=True,
            env=env,
            check=False,
        )
        if done.returncode != 0:
            raise RuntimeError(f"regenerating the workspace after the world edit failed: {done.stdout[-400:]}")
    for argv in (
        ["git", "init", "-q"],
        ["git", "add", "-A"],
        ["git", "-c", "user.name=drill", "-c", "user.email=drill@example.invalid", "commit", "-q", "-m", "base"],
    ):
        subprocess.run(argv, cwd=dest, check=True, capture_output=True)
    return dest


def patch(workspace: Path, arm: str) -> str:
    """The agent's edit of the arm's sources, as a patch with repository-relative paths."""
    done = subprocess.run(
        ["git", "diff", "--", *SOURCES[arm]], cwd=workspace, capture_output=True, text=True, check=True
    )
    return done.stdout
