# H8 deviations

Append-only. Every departure from `docs/h8/PREREG.md` after it was committed, with the reason and what it
changes. None so far.

## D1, 2026-11-29: the drill read the pinned ontology shapes in its copies

**What happened.** `monograph h8 drill` builds the guard of each arm inside a copy of the repository. For the
ontology arm's "after" variant it applies the arm's patch and regenerates `generated/h8.actions.shapes.ttl`.
But the guard factory read the shapes through the pins (`experiments/h8/frozen/`), which the copy also
contains. So the first drill measured the pre-edit ontology after every edit: "after" equalled "before" for
all five changes.

**Fix.** `guard_factory(..., live=True)` and `monograph h8 drill-cases --live` read `generated/`, and the drill
passes `--live`. The code arm was not affected, since its guard is imported from the copy's source. Neither
were the test runs, the v1 harness or the "before" variants, where the live artifacts equal the pins.

**Effect.**
* The first drill's records stay in `results/h8/` (append-only) and are superseded by the rerun. The report
  takes the latest record per change, arm and variant.
* The pinned files `src/monograph/h8/run.py`, `src/monograph/h8/cli.py` and `src/monograph/drill/run.py`
  changed after the PREREG, so their pins no longer match the live code. Every test run was done before the
  change.

## D2, 2026-11-29: edit cost also records hunks per file

**What.** `drill/run.py`'s edit cost also records hunks per file, so the report can split the ontology arm's
hunks between its source and its language (metamodel and compiler).

**Effect.** The pre-registered measure, hunks in the arm's sources summed over the changes, is unchanged.

## D3, 2026-11-29: the conformance suite tests the live ontology artifacts

**What.** `tests/test_h8_policy.py` built the ontology guard from the pinned shapes. A drill mutation that
regenerated the ontology would therefore have passed unnoticed. The suite now builds it from `generated/`.

**Effect.** This is a test of the tree, not of a run, so no recorded result changes.

## D4, 2026-11-29: the drill patches are rebuilt against the repository files

**What.** The editing workspaces carried neutral module docstrings, and arm names were replaced in comments.
A raw `git diff` of a workspace therefore had hunks that do not apply to the repository. Each patch was rebuilt
by putting the agent's edited file body under the repository's docstring.

**Checks.** The workspace base and the repository file differ only in the docstring. Every rebuilt patch
applies.

**What was dropped.** Docstring-only edits:
* the code arm's rewording of the module docstring of `code_guards.py` in C3 (2 hunks);
* the ontology arm's re-wrapping of the neutral docstring of `ontology.py` (all five changes).

Neither changes behaviour.
