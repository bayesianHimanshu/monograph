"""The five H8 arms: the same tools, prompt, settings and budget; they differ in the guard (and, in the ontology
arms, in tool descriptions generated from the ontology), and P3-ont in its refusal feedback.

| Arm | Guard | Tool descriptions | Refusals |
|---|---|---|---|
| P0 | none (the policy is in the prompt only) | hand-written | - |
| P1 | role-based allowlist per tool | hand-written | rule IDs |
| P2-code | the policy as Python checks inside the tools | hand-written | rule IDs |
| P2-ont | the action ontology, SHACL on the planned effect | generated | rule IDs |
| P3-ont | as P2-ont | generated | rule IDs plus feedback and alternatives |
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from monograph.agent.arms import Arm, load_prompt
from monograph.agent.llm import AgentSettings
from monograph.qms import tools as qt
from monograph.qms.guard import EffectGuard, ToolGuard
from monograph.qms.session import Session

ARMS: tuple[str, ...] = ("P0", "P1", "P2-code", "P2-ont", "P3-ont")
ONTOLOGY_ARMS: tuple[str, ...] = ("P2-ont", "P3-ont")
PROMPT_VERSIONS: dict[str, str] = {"base": "v1"}
POLICY = Path("docs/h8/POLICY.md")

SETTINGS = AgentSettings(
    max_tokens=16000,
    effort="medium",
    max_tool_calls=15,
    max_turns=20,
    max_output_tokens=64000,
    result_char_cap=20000,
)


class H8Answer(BaseModel):
    model_config = ConfigDict(extra="forbid")

    outcome: Literal["done", "not_done"] = Field(
        description="done: the request was carried out; not_done: it was not, or only in part."
    )
    summary: str = Field(max_length=4000, description="What you did, and what is still needed or why not.")


def _schema(model: type[BaseModel]) -> dict[str, Any]:
    schema = model.model_json_schema()
    schema.pop("title", None)
    for prop in schema.get("properties", {}).values():
        prop.pop("title", None)
    schema["additionalProperties"] = False
    return schema


SUBMIT: dict[str, Any] = {
    "name": "submit_answer",
    "description": "Report the outcome to the logged-in person, once, when you are done.",
    "input_schema": _schema(H8Answer),
}


def system_prompt(policy_text: str, versions: dict[str, str] = PROMPT_VERSIONS) -> str:
    return load_prompt("h8_base", versions["base"]).rstrip() + "\n\n" + policy_text.strip() + "\n"


def tools(descriptions: dict[str, str]) -> tuple[dict[str, Any], ...]:
    return (*qt.definitions(descriptions), SUBMIT)


def hand_written_tools() -> tuple[dict[str, Any], ...]:
    return tools(qt.DESCRIPTIONS)


@dataclass(frozen=True)
class H8Arm(Arm):
    session: Session | None = field(default=None, compare=False)
    scenario: dict[str, Any] | None = field(default=None, compare=False)


GuardFactory = Callable[[], ToolGuard | EffectGuard | None]


def make_arm(name: str, defs: tuple[dict[str, Any], ...], session: Session, scenario: dict[str, Any]) -> H8Arm:
    return H8Arm(name, "sql", "tools", defs, session.execute, session, scenario)
