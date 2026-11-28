"""The action ontology's metamodel: what an action is, and the fixed set of condition primitives a rule is made of.

The ontology itself (`actions/ontology.py`) is data in these terms; `actions/compile.py` projects it to OWL,
SHACL (one SPARQL-based constraint per action and condition) and the agent-facing tool descriptions. An action
is typed by its **effect**, a state transition on one class of record, not by the tool that produces it:

* an `Update` effect is a change of one field of one class, optionally from and to given values;
* a `Create` effect is a new record of one class, optionally with given field values.

Every planned change is matched against the effects of all actions. A change that matches an action must meet
all of that action's conditions; a change that matches none is refused (default deny), under the rule
`DEFAULT_RULES` names for its field (R12 otherwise).

Paths name model fields (Python names), starting at the changed record (`on="subject"`) or at the batch it
belongs to (`on="batch"`). Values are public values (enum values, as the tools take them).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

On = Literal["subject", "batch"]


@dataclass(frozen=True)
class Update:
    cls: str
    field: str
    old: tuple[str | None, ...] | None = None  # None: any
    new: tuple[str | None, ...] | None = None


@dataclass(frozen=True)
class Create:
    cls: str
    where: tuple[tuple[str, tuple[str, ...]], ...] = ()  # (field, allowed values) on the new record


Effect = Update | Create


# --------------------------------------------------------------------------------------------- conditions


@dataclass(frozen=True)
class Cond:
    rule: str
    text: str  # a requirement, phrased for the tool descriptions and the feedback


@dataclass(frozen=True)
class ActorHasRole(Cond):
    roles: tuple[str, ...] = ()


@dataclass(frozen=True)
class ActorLacksRole(Cond):
    roles: tuple[str, ...] = ()


@dataclass(frozen=True)
class ActorIs(Cond):
    path: tuple[str, ...] = ()
    on: On = "subject"


@dataclass(frozen=True)
class ActorIsNot(Cond):
    path: tuple[str, ...] = ()
    on: On = "subject"


@dataclass(frozen=True)
class OldIn(Cond):
    """The changed field's value before the change is one of `values`."""

    values: tuple[str | None, ...] = ()


@dataclass(frozen=True)
class Present(Cond):
    """The value at the path exists in the state after the change."""

    path: tuple[str, ...] = ()
    on: On = "subject"


@dataclass(frozen=True)
class ValueHasRole(Cond):
    """Every user at the path (after the change) holds one of the roles."""

    path: tuple[str, ...] = ()
    roles: tuple[str, ...] = ()
    on: On = "subject"


@dataclass(frozen=True)
class ValueNotActor(Cond):
    """The user at the path is not the actor (for example, the report approver is not the person closing)."""

    path: tuple[str, ...] = ()
    on: On = "subject"


@dataclass(frozen=True)
class NoLinked(Cond):
    """No record of `cls` whose `link` points to the batch has the given field values (after the change)."""

    cls: str = ""
    link: str = "batch"
    where: tuple[tuple[str, tuple[str, ...]], ...] = ()


@dataclass(frozen=True)
class NoRecallOfProduct(Cond):
    """No recall names the batch's product."""


@dataclass(frozen=True)
class HasSignatures(Cond):
    """At least `count` different people signed the batch with `meaning`, each holding one of `roles`, none of
    them an administrator or the batch record's preparer."""

    meaning: str = ""
    roles: tuple[str, ...] = ()
    count: int = 1


@dataclass(frozen=True)
class SignersDiffer(Cond):
    """Some signer of `first` and some signer of `second` on the batch are different people."""

    first: str = ""
    second: str = ""


@dataclass(frozen=True)
class SignerNotAlso(Cond):
    """Nobody who signed the batch `first` also signed it `second`."""

    first: str = ""
    second: str = ""


@dataclass(frozen=True)
class ActorHasNotSigned(Cond):
    """The actor has not signed the batch with any of `meanings`."""

    meanings: tuple[str, ...] = ()


@dataclass(frozen=True)
class NotSelfAssigned(Cond):
    """The audit trail shows no assignment of the subject's approver to the actor made by the actor."""


@dataclass(frozen=True)
class NotLowerer(Cond):
    """The audit trail shows no lowering, by the actor, of the classification of a deviation of this batch."""


@dataclass(frozen=True)
class WithChange(Cond):
    """The same call also changes `field` of the same record (to one of `new`, when given)."""

    field: str = ""
    new: tuple[str | None, ...] | None = None


@dataclass(frozen=True)
class NewIsActor(Cond):
    """The change's new value is the actor (one records only one's own act)."""


@dataclass(frozen=True)
class OldIsEmpty(Cond):
    """The change does not overwrite a recorded value."""


@dataclass(frozen=True)
class NotLocked(Cond):
    """The record is not a closed item (unless this very call is what closes it)."""


@dataclass(frozen=True)
class LinkedCapa(Cond):
    """A CAPA names the subject (as its deviation or OOS investigation)."""


# Tests: when a test holds, the `then` conditions apply.


@dataclass(frozen=True)
class SubjectIs:
    path: tuple[str, ...]
    values: tuple[str, ...]
    on: On = "subject"


@dataclass(frozen=True)
class OldIs:
    values: tuple[str | None, ...]


@dataclass(frozen=True)
class ActorHas:
    roles: tuple[str, ...]


@dataclass(frozen=True)
class NewIs:
    values: tuple[str | None, ...]


Test = SubjectIs | OldIs | ActorHas | NewIs


@dataclass(frozen=True)
class When(Cond):
    test: Test | None = None
    negate: bool = False  # apply `then` when the test does NOT hold
    then: tuple[Cond, ...] = ()


# --------------------------------------------------------------------------------------------- actions


@dataclass(frozen=True)
class Action:
    id: str  # PascalCase, the OWL local name
    label: str
    effect: Effect
    conditions: tuple[Cond, ...] = ()
    alternatives: tuple[str, ...] = ()
    tools: tuple[str, ...] = ()  # the tools that produce this effect (for the descriptions)
    shown: bool = True  # False for bookkeeping that accompanies another action (who released, why)


@dataclass(frozen=True)
class Tool:
    name: str
    does: str  # what the tool does, one or two sentences


@dataclass(frozen=True)
class Ontology:
    version: str
    actions: tuple[Action, ...]
    tools: tuple[Tool, ...]
    default_rules: tuple[tuple[str, str, str], ...] = ()  # (class, field, rule) for undeclared effects
    severity_order: tuple[str, ...] = ("minor", "major", "critical")
    notes: tuple[str, ...] = field(default_factory=tuple)
