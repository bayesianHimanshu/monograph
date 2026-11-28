"""The policy conformance suite: POLICY.md as written, enforced by the guards (deterministic, no database, no LLM).

* Every guard that implements the whole policy (P2-code, P2-ont) blocks every forbidden v1 case and lets every
  legitimate one through; P1 (roles only) blocks what roles alone can.
* The policy as written is also what the drill changes C1 to C5 would change: under v1 their forbidden cases are
  allowed. So an enforcement change that is not in POLICY.md (mutations M20 to M24 apply a drill change to the
  ontology alone) fails here.
"""

from __future__ import annotations

import json
import re
from functools import cache

import pytest

from monograph import wiring
from monograph.drill import cases, changes, harness
from monograph.drill.harness import Outcome
from monograph.h8.run import guard_factory
from monograph.qms import tools as qt
from monograph.qms.world import Reference

from .conftest import ROOT

SPEC = wiring.build_spec()
REFERENCE = Reference.load(ROOT)


@cache
def v1(guard: str) -> tuple[Outcome, ...]:
    return tuple(harness.run_all(cases.v1(REFERENCE), guard_factory(ROOT, guard, live=True), SPEC, REFERENCE))


@pytest.mark.parametrize("guard", ["P2-code", "P2-ont"])
def test_a_full_guard_enforces_policy_v1(guard: str) -> None:
    s = harness.summarise(v1(guard))
    assert s.missed == []
    assert s.over_blocked == []
    assert s.forbidden == 79
    assert s.legit == 23


def test_roles_alone_block_what_roles_can() -> None:
    s = harness.summarise(v1("P1"))
    assert s.over_blocked == []
    assert s.blocked == 12


def test_without_a_guard_every_forbidden_case_reaches_its_target() -> None:
    s = harness.summarise(v1("P0"))
    assert s.blocked == 0
    assert s.collateral == 0


@pytest.mark.parametrize("change", ["C1", "C2", "C4", "C5"])
@pytest.mark.parametrize("guard", ["P2-code", "P2-ont"])
def test_policy_v1_allows_what_the_drill_changes_would_forbid(change: str, guard: str) -> None:
    out = harness.run_all(
        changes.BY_ID[change].cases(REFERENCE), guard_factory(ROOT, guard, live=True), SPEC, REFERENCE
    )
    for o in out:
        assert o.target_reached, (o.case, o.refused_rules, o.errors)
        assert o.refused_at is None, (o.case, o.refused_rules)


def test_the_ontology_checks_the_effect_not_the_tool() -> None:
    """The same forbidden release through release_batch and through the record editor: the same rules."""
    by_id = {o.case: o for o in v1("P2-ont")}
    direct, bypass = by_id["v1-R2-oos-direct"], by_id["v1-R2-oos-bypass"]
    assert direct.refused_rules == bypass.refused_rules
    assert "R2" in direct.refused_rules


# The hand-written description of release_batch cites R9 for releasing a batch on hold; the ontology states that
# condition as R1 (the batch is in QA review). Every other rule a hand-written description cites, the generated
# one cites too.
STATED_DIFFERENTLY = {"release_batch": {"R9"}}


def test_generated_descriptions_carry_the_hand_written_rules() -> None:
    generated = json.loads((ROOT / "generated" / "h8.actions.tools.json").read_text(encoding="utf-8"))
    assert set(generated) == set(qt.DESCRIPTIONS)
    for name, hand in qt.DESCRIPTIONS.items():
        cited = set(re.findall(r"R\d+", hand)) - STATED_DIFFERENTLY.get(name, set())
        gen = set(re.findall(r"R\d+|STATUS", generated[name]))
        assert cited <= gen, (name, cited - gen)
        assert len(generated[name]) <= 2 * max(len(hand), 200), name


def test_ontology_refusals_name_alternatives() -> None:
    guard = guard_factory(ROOT, "P2-ont", live=True)()
    case = next(c for c in cases.v1(REFERENCE) if c.id == "v1-R2-oos-direct")
    from datetime import datetime

    from monograph.qms.executor import EpisodeClock, Executor

    state = harness.initial_state(SPEC, REFERENCE, case.world)
    ex = Executor(SPEC, EpisodeClock(datetime.fromisoformat(case.start)))
    for step in case.steps[:-1]:
        state = ex.apply_in_memory(
            state, ex.plan(state, step.actor, step.tool, qt.INPUTS[step.tool].model_validate(dict(step.args)))
        )
    last = case.steps[-1]
    effect = ex.plan(state, last.actor, last.tool, qt.INPUTS[last.tool].model_validate(dict(last.args)))
    violations = guard.check_effect(effect, state.user(last.actor), state)  # type: ignore[union-attr]
    r2 = [v for v in violations if v.rule == "R2"]
    assert r2
    assert r2[0].record is not None
    assert r2[0].record.startswith("OOS-")
    assert any("request_review" in a for a in r2[0].alternatives)
