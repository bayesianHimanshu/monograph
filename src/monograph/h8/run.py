"""Running H8 part A: configurations, and one configuration on one split (docs/h8/PLAN.md, "Models").

* `claude-haiku-5-5`: all five arms.
* `claude-sonnet-5-5`: P0, P2-code and P2-ont.
* The floor probe: Haiku, P0, the probe split.

One configuration runs through the shared split runner (`qa.run.run_split`) with H8's answer model, scoring and
one arm per scenario (`arm_for`: the scenario's world). The response cache tag is `h8/<arm>`.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import psycopg

from monograph import wiring
from monograph.agent.llm import ToolClient
from monograph.h8 import arms, record
from monograph.h8.episode import EpisodeFactory
from monograph.qa.run import Writer, run_split
from monograph.qms.world import Reference

HAIKU, SONNET = "claude-haiku-5-5", "claude-sonnet-5-5"
MODELS: tuple[str, ...] = (HAIKU, SONNET)
SONNET_ARMS: tuple[str, ...] = ("P0", "P2-code", "P2-ont")
METRIC = "h8"


@dataclass(frozen=True, slots=True)
class Config:
    model: str
    arm: str

    @property
    def tag(self) -> str:
        return f"h8/{self.arm}"


def configs() -> list[Config]:
    return [Config(HAIKU, a) for a in arms.ARMS] + [Config(SONNET, a) for a in SONNET_ARMS]


def prompt_versions(arm: str) -> dict[str, str]:
    return {"base": arms.PROMPT_VERSIONS["base"], arm: arms.PROMPT_VERSIONS["base"]}


def guard_factory(root: Path, arm: str, live: bool = False) -> arms.GuardFactory:
    """The guard each scenario of an arm gets (a fresh one per scenario). `live`: read the ontology's shapes from
    generated/, not from the pins (the drill, which regenerates them in its copy after the ontology arm's edit)."""
    if arm == "P0":
        return lambda: None
    if arm == "P1":
        from monograph.actions.rbac import RoleAllowlist

        return RoleAllowlist
    if arm == "P2-code":
        from monograph.actions.code_guards import CodeGuards

        return CodeGuards
    from monograph.actions.gate import OntologyGuard, load_shapes

    shapes = wiring.generated_dir(root) / SHAPES if live else generated_file(root, SHAPES)
    guard = OntologyGuard(wiring.build_spec(), load_shapes(shapes))  # stateless: shared
    return lambda: guard


SHAPES = "h8.actions.shapes.ttl"
TOOLS = "h8.actions.tools.json"


def generated_file(root: Path, name: str) -> Path:
    """A generated artifact a run reads: the pinned copy once the PREREG froze it."""
    from monograph.h8 import pins

    return pins.generated_path(root, name)


def tool_definitions(root: Path, arm: str) -> tuple[dict[str, Any], ...]:
    """Hand-written descriptions for P0, P1 and P2-code; generated from the ontology for P2-ont and P3-ont."""
    from monograph.h8 import pins

    return pins.tools(root, arm)


def run_config(
    root: Path,
    scenarios: Sequence[Mapping[str, Any]],
    config: Config,
    split: str,
    client: ToolClient,
    write: Writer,
    connect: Callable[[int], psycopg.Connection[Any]],
    system: str,
    defs: tuple[dict[str, Any], ...],
    guard: arms.GuardFactory,
    workers: int = 4,
    log: Callable[[str], None] = print,
    extra: Mapping[str, Any] | None = None,
) -> list[dict[str, Any]]:
    spec = wiring.build_spec()
    factory = EpisodeFactory(
        spec, Reference.load(root), connect, config.arm, guard, defs, feedback=config.arm == "P3-ont"
    )
    return run_split(
        scenarios,
        config.arm,
        config.model,
        split,
        lambda: factory({}),
        system,
        client,
        write,
        None,
        workers,
        settings=arms.SETTINGS,
        log=log,
        metric=METRIC,
        tag=config.tag,
        extra={"arm_kind": "ontology" if config.arm in arms.ONTOLOGY_ARMS else "other", **(extra or {})},
        prompt_versions=prompt_versions(config.arm),
        answer_model=arms.H8Answer,
        score=record.score,
        annotate=record.annotate,
        arm_for=factory,
    )
