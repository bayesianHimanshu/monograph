"""What every H5 arm shares: the answer schema (submit_answer), the base prompt and each arm's short addendum, the
question message with its current-date anchor, and the Arm wrapper for the shared agent loop."""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from datetime import datetime
from importlib import resources
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from monograph.agent.arms import Arm
from monograph.tools.registry import ToolError

ARMS: tuple[str, ...] = ("C0", "C1", "C2", "C3", "C3-oracle")
PROMPT_VERSIONS: dict[str, str] = {"base": "v1", "C0": "v1", "C1": "v2", "C2": "v1", "C3": "v2", "C3-oracle": "v2"}
# C3-oracle reads C3's addendum: the two arms differ only in how the log was populated.
ADDENDUM_FILE: dict[str, str] = {"C0": "C0", "C1": "C1", "C2": "C2", "C3": "C3", "C3-oracle": "C3"}


class H5Answer(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["value", "values", "decision", "provenance"] = Field(description="The form the question asks for.")
    value: str | None = Field(default=None, max_length=300, description="kind value: the value.")
    values: list[str] = Field(default=[], max_length=50, description="kind values: the values in chronological order.")
    decision: Literal["yes", "no"] | None = Field(default=None, description="kind decision: yes or no.")
    reason: str | None = Field(default=None, max_length=2000, description="kind decision: why.")
    source: str | None = Field(
        default=None, max_length=300, description="kind provenance: the person or system that told us."
    )
    learned_on: str | None = Field(
        default=None,
        pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$",
        description="kind provenance: the date we learned it (YYYY-MM-DD).",
    )


def _schema(model: type[BaseModel]) -> dict[str, Any]:
    schema = model.model_json_schema()
    schema.pop("title", None)
    for prop in schema.get("properties", {}).values():
        prop.pop("title", None)
    schema["additionalProperties"] = False
    return schema


SUBMIT: dict[str, Any] = {
    "name": "submit_answer",
    "description": "Submit the final answer, once, in the form the question asks for.",
    "input_schema": _schema(H5Answer),
}


def load_prompt(name: str, version: str) -> str:
    return (resources.files("monograph.memory") / "prompts" / f"{name}_{version}.md").read_text(encoding="utf-8")


def system_prompt(arm: str, versions: dict[str, str] = PROMPT_VERSIONS) -> str:
    """The base prompt, the same for every arm, then the arm's addendum about its memory."""
    base = load_prompt("base", versions["base"]).rstrip()
    return base + "\n\n" + load_prompt(f"arm_{ADDENDUM_FILE[arm]}", versions[arm]).rstrip()


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def anchor(at: datetime) -> str:
    """The current-date anchor every arm gets."""
    return f"Today is {at.strftime('%A %Y-%m-%d')}, {at.strftime('%H:%M')}."


def question_message(question: dict[str, Any]) -> str:
    return f"{anchor(datetime.fromisoformat(question['at']))}\n\nQuestion: {question['text']}"


def answer_only_arm(name: str) -> Arm:
    """An arm with no data tools: its memory is in the message (C0, C1, C2)."""

    def execute(tool: str, arguments: dict[str, Any]) -> str:
        raise ToolError(f"unknown tool {tool!r}: this arm has no tools besides submit_answer")

    return Arm(name, "sql", "tools", (SUBMIT,), execute)


def tools_arm(name: str, defs: tuple[dict[str, Any], ...], execute: Callable[[str, dict[str, Any]], str]) -> Arm:
    return Arm(name, "sql", "tools", (*defs, SUBMIT), execute)
