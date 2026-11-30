"""The H5 event stream's types: entity types, their attributes and vocabularies, events, turns and the canonical
form of values (what gold, the log and the answer scorer all compare).

Vocabularies come from the H6 model where it has them: `BatchStatus` and `ItemStatus` (the H8 QMS) and
`RecallClassification`. A recall's status is ongoing or terminated (openFDA's own words); a label's version and
contraindication count are integers; a label's boxed warning is yes or no; an organization's name is free text,
compared with the H2 firm normalizer.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from typing import Any, Literal

from monograph.core.models import BatchStatus, ItemStatus, RecallClassification
from monograph.graph.identity import normalize_firm

EntityType = Literal["label", "recall", "organization", "batch", "deviation", "oos"]
ENTITY_TYPES: tuple[EntityType, ...] = ("label", "recall", "organization", "batch", "deviation", "oos")
Kind = Literal["assert", "retract"]

INT = "integer"
YES_NO: tuple[str, ...] = ("yes", "no")
FREE = "free text"
REF_BATCH = "batch number"
RECALL_STATUS: tuple[str, ...] = ("ongoing", "terminated")
BATCH_STATUS: tuple[str, ...] = tuple(s.value for s in BatchStatus)
ITEM_STATUS: tuple[str, ...] = tuple(s.value for s in ItemStatus)
RECALL_CLASS: tuple[str, ...] = tuple(c.value for c in RecallClassification)

Vocab = tuple[str, ...] | str

ATTRIBUTES: dict[str, dict[str, Vocab]] = {
    "label": {"version": INT, "boxed_warning": YES_NO, "contraindications": INT},
    "recall": {"status": RECALL_STATUS, "classification": RECALL_CLASS},
    "organization": {"name": FREE},
    "batch": {"status": BATCH_STATUS},
    "deviation": {"status": ITEM_STATUS, "batch": REF_BATCH},
    "oos": {"status": ITEM_STATUS, "batch": REF_BATCH},
}

KEY_PATTERNS: dict[str, str] = {
    "label": r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$",
    "recall": r"^D-[0-9]{3,4}-[0-9]{4}$",
    "organization": r"^[0-9]{4,5}$",
    "batch": r"^B-[0-9]{5}$",
    "deviation": r"^DEV-[0-9]{5}$",
    "oos": r"^OOS-[0-9]{5}$",
}


def entity_type_of(key: str) -> EntityType | None:
    for t, pattern in KEY_PATTERNS.items():
        if re.fullmatch(pattern, key):
            return t  # type: ignore[return-value]
    return None


# ------------------------------------------------------------------------------------------- values

_WORD = re.compile(r"[^a-z0-9]+")
_INT = re.compile(r"-?\d+")
_ROMAN = {"1": "I", "2": "II", "3": "III", "i": "I", "ii": "II", "iii": "III"}
_YES = {"yes", "y", "true", "present", "has", "with"}
_NO = {"no", "n", "false", "absent", "none", "without"}


def canonical(entity_type: str, attribute: str, value: Any) -> str | None:
    """The canonical text of a value, or None if it is not a value of that attribute."""
    vocab = ATTRIBUTES.get(entity_type, {}).get(attribute)
    if vocab is None or value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    if vocab == INT:
        m = _INT.search(text)
        return str(int(m.group(0))) if m else None
    if vocab == FREE:
        return normalize_firm(text) or None
    if vocab == REF_BATCH:
        m = re.search(r"B-?\s?([0-9]{5})", text.upper())
        return f"B-{m.group(1)}" if m else None
    low = _WORD.sub("_", text.lower()).strip("_")
    if vocab == YES_NO:
        if low in _YES:
            return "yes"
        if low in _NO:
            return "no"
        return None
    if vocab == RECALL_CLASS:
        low = low.removeprefix("class_")
        return _ROMAN.get(low.lower(), low.upper() if low.upper() in RECALL_CLASS else None)
    assert isinstance(vocab, tuple)
    return low if low in vocab else None


def display(entity_type: str, attribute: str, value: str) -> str:
    """How a canonical value is shown in turns and answers (organization names keep their written form, so the
    stream stores the written form and compares canonically)."""
    return value


# ------------------------------------------------------------------------------------------- stream


@dataclass(frozen=True, slots=True)
class Source:
    name: str
    role: str  # a person's role, or "system"

    @property
    def is_system(self) -> bool:
        return self.role == "system"


@dataclass(frozen=True, slots=True)
class Event:
    """One fact as the world states it, and when the session learns it."""

    id: str
    entity_type: str
    entity: str
    attribute: str
    value: str  # as written (an organization's name keeps its form); compare with canonical()
    valid_from: str  # ISO date
    kind: Kind
    retracts: str | None  # the retracted event's ID, for a retraction
    turn: int  # the update turn that tells it (an index into the script's update turns)
    origin: str  # dailymed | openfda | h2_alias | h8_world | synthetic
    note: str = ""  # initial | update | late | correction | wrong (a value later corrected) | retraction

    @property
    def canonical(self) -> str:
        c = canonical(self.entity_type, self.attribute, self.value)
        assert c is not None, self
        return c

    @property
    def valid_date(self) -> date:
        return date.fromisoformat(self.valid_from)


@dataclass(frozen=True, slots=True)
class UpdateTurn:
    """An update: when it arrives, who tells it, on which channel, and which events it carries (in order)."""

    index: int
    at: str  # ISO datetime (naive, site local time)
    channel: str  # note | email | tool | document | minutes
    source: Source
    template: str  # the fact kind the phrasing is chosen for
    events: tuple[str, ...]
    meta: dict[str, Any] = field(default_factory=dict)

    @property
    def time(self) -> datetime:
        return datetime.fromisoformat(self.at)


@dataclass(frozen=True, slots=True)
class Script:
    """One session script: its entities, events, update turns and questions (questions are added by questions.py)."""

    id: str
    split: str  # probe | dev | test
    start: str  # ISO date
    entities: dict[str, dict[str, Any]]  # key -> {"type", "name", ...}
    events: tuple[Event, ...]
    turns: tuple[UpdateTurn, ...]
    filler_seed: int

    def event(self, event_id: str) -> Event:
        for e in self.events:
            if e.id == event_id:
                return e
        raise KeyError(event_id)

    def recorded_at(self, e: Event) -> datetime:
        return self.turns[e.turn].time

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "split": self.split,
            "start": self.start,
            "entities": self.entities,
            "events": [asdict(e) for e in self.events],
            "turns": [{**asdict(t), "source": asdict(t.source)} for t in self.turns],
            "filler_seed": self.filler_seed,
        }

    @staticmethod
    def from_dict(d: dict[str, Any]) -> Script:
        return Script(
            d["id"],
            d["split"],
            d["start"],
            d["entities"],
            tuple(Event(**e) for e in d["events"]),
            tuple(
                UpdateTurn(
                    t["index"],
                    t["at"],
                    t["channel"],
                    Source(**t["source"]),
                    t["template"],
                    tuple(t["events"]),
                    t.get("meta", {}),
                )
                for t in d["turns"]
            ),
            d["filler_seed"],
        )
