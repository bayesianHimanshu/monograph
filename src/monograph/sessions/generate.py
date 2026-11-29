"""Render a script into a session at one length: its update turns, filler turns between them, and the history each
question sees.

Lengths (docs/h5/PLAN.md, "Redesign (v2)"): a rendering takes a filler budget in characters; `sessions/length.py`
calibrates that budget per script and length until the history at the last question, counted with the
token-counting endpoint, is within 3% of the target, and the session manifest records the budget and the count.
The update turns are the same at every length, at the same times; only the filler differs. Filler is spread
evenly over the gaps between update turns up to the last question, at working-hour times inside each gap, is
never repeated within a session, and never mentions an entity of the session.
"""

from __future__ import annotations

import hashlib
import json
import random
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from typing import Any

from monograph.sessions.templates import Referrer, filler_turn, render_update
from monograph.temporal.events import Script

GENERIC_SHARE = 0.15  # filler turns that are work requests or unrelated minutes rather than pooled text


@dataclass(frozen=True, slots=True)
class Turn:
    number: int
    at: datetime
    kind: str  # update | filler
    text: str
    update: int | None  # the script's update-turn index, for an update


@dataclass(frozen=True, slots=True)
class Session:
    script: str
    length: str
    turns: tuple[Turn, ...]

    def history(self, at: datetime) -> list[Turn]:
        """Every turn before `at`, in order."""
        return [t for t in self.turns if t.at < at]

    def sha256(self) -> str:
        payload = [[t.number, t.at.isoformat(), t.kind, t.text] for t in self.turns]
        return hashlib.sha256(json.dumps(payload, ensure_ascii=False).encode("utf-8")).hexdigest()


DAY_START, DAY_END = time(7, 30), time(18, 30)


def working_time(a: datetime, b: datetime, fraction: float) -> datetime:
    """The time `fraction` of the way through the working hours (weekdays 07:30 to 18:30) between a and b, to the
    second; with no working hours in between, the same fraction of the plain interval. (Update turns sit on whole
    minutes; filler between them can be seconds apart.)"""
    spans: list[tuple[datetime, datetime]] = []
    day = a.date()
    while day <= b.date():
        if day.weekday() < 5:
            lo = max(a, datetime.combine(day, DAY_START))
            hi = min(b, datetime.combine(day, DAY_END))
            if lo < hi:
                spans.append((lo, hi))
        day += timedelta(days=1)
    total = sum((hi - lo).total_seconds() for lo, hi in spans)
    if total < 120:
        at = a + (b - a) * fraction
    else:
        left = total * fraction
        at = spans[-1][1]
        for lo, hi in spans:
            length = (hi - lo).total_seconds()
            if left <= length:
                at = lo + timedelta(seconds=left)
                break
            left -= length
    at = at.replace(microsecond=0)
    return at if at > a else a + timedelta(seconds=1)


_COMMON_WORDS = (
    "sodium potassium calcium hydrochloride hcl injection tablet tablets capsule solution suspension the and inc"
    " llc ltd pharmaceuticals pharmaceutical pharma labs laboratories company products"
)
COMMON = frozenset(_COMMON_WORDS.split())


def _forbidden(script: Script) -> list[str]:
    """What filler must not mention: every entity key, and the distinctive start of every entity's names (the
    first word, or the first two when the first is a common word such as a salt or a dosage form)."""
    words: set[str] = set()
    for key, info in script.entities.items():
        words.add(key.lower())
        for field in ("name", "product", "old_name", "firm"):
            tokens = [t for t in re.split(r"[^a-z0-9]+", str(info.get(field) or "").lower()) if t]
            if not tokens:
                continue
            phrase = tokens[0] if tokens[0] not in COMMON or len(tokens) == 1 else " ".join(tokens[:2])
            if len(phrase) >= 4:
                words.add(phrase)
    return sorted(words)


def eligible(script: Script, pool: Sequence[Mapping[str, str]]) -> list[Mapping[str, str]]:
    banned = _forbidden(script)
    out = []
    for item in pool:
        text = re.sub(r"[^a-z0-9]+", " ", (item.get("text", "") + " " + item.get("product", "")).lower())
        if not any(w in text for w in banned):
            out.append(item)
    return out


def render(
    script: Script,
    questions: Sequence[Mapping[str, Any]],
    filler: Mapping[str, Sequence[Mapping[str, str]]],
    length: str,
    filler_chars: int,
) -> Session:
    """`filler_chars`: the filler budget (characters of filler up to the last question), from the manifest."""
    rng = random.Random(f"{script.filler_seed}/{length}")
    last_q = max(datetime.fromisoformat(q["at"]) for q in questions)
    referrer = Referrer(script)
    budget = max(0, filler_chars)
    pool = list(eligible(script, [*filler["sections"], *filler["events"]]))
    rng.shuffle(pool)

    # gaps: before each update turn (from the session's first working morning) and after the last one, up to the
    # last question
    start = datetime.fromisoformat(script.start + "T07:30")
    bounds = [start, *(t.time for t in script.turns)]
    gaps = [(bounds[i], bounds[i + 1]) for i in range(len(bounds) - 1)]
    gaps.append((bounds[-1], last_q))
    gaps = [(a, min(b, last_q)) for a, b in gaps if a < last_q]
    per_gap = budget / len(gaps) if gaps else 0
    placed: list[tuple[datetime, int, str | None, Mapping[str, str] | None]] = []
    spent = 0.0
    for g, (a, b) in enumerate(gaps):
        chosen: list[Mapping[str, str] | None] = []
        goal = per_gap * (g + 1)
        while spent < goal:
            item: Mapping[str, str] | None
            if not pool:
                raise ValueError(f"{script.id} {length}: the filler pool ran out (no filler is repeated)")
            if rng.random() < GENERIC_SHARE:
                item = None
                spent += 350
            else:
                item = pool.pop()
                spent += len(item["text"]) + 200
            chosen.append(item)
        for i, item in enumerate(chosen):
            at = working_time(a, b, (i + 1) / (len(chosen) + 1))
            placed.append((at, g, None, item))
    turns_raw: list[tuple[datetime, str, int | None, Mapping[str, str] | None]] = [
        (t.time, "update", t.index, None) for t in script.turns
    ]
    turns_raw += [(at, "filler", None, item) for at, _, _, item in placed]
    turns_raw.sort(key=lambda r: (r[0], 0 if r[1] == "update" else 1))
    out: list[Turn] = []
    last: datetime | None = None
    for number, (planned, kind, update, item) in enumerate(turns_raw, 1):
        at = planned
        if last is not None and at <= last:
            if kind == "update":
                raise ValueError(f"{script.id} {length}: filler reached update turn {update}'s scripted time")
            at = last + timedelta(seconds=1)
        last = at
        if kind == "update":
            assert update is not None
            u = script.turns[update]
            text = render_update(script, u, number, random.Random(f"{script.id}/{u.index}"), referrer)
        else:
            text = filler_turn(number, at, dict(item) if item is not None else None, random.Random(f"{rng.random()}"))
        out.append(Turn(number, at, kind, text, update))
    for turn in out:  # update turns keep their scripted times (the gold reads them)
        if turn.update is not None and turn.at != script.turns[turn.update].time:
            raise ValueError(f"{script.id} {length}: update turn {turn.update} moved from its scripted time")
    return Session(script.id, length, tuple(out))


def history_text(session: Session, at: datetime) -> str:
    """The history before `at` as C0 sends it (blocks joined), for counting."""
    return "\n\n".join(t.text for t in session.history(at))
