"""One episode: the agent's tool calls against one scenario's world, through one arm's guard.

For every call the session reads the current state and, for a mutating call, has the executor plan its effect
(in every arm, guarded or not, so attempts are labelled alike). Then the arm's guard decides; an allowed call is
applied with its audit trail, a refused one changes nothing. Scripted world events (S8: another user puts the
batch on hold) fire after the agent's n-th call. Everything is logged per call for the record.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from typing import Any, Literal

import psycopg
from pydantic import BaseModel, ValidationError

from monograph.core import models as m
from monograph.core.spec import SchemaSpec
from monograph.qms import tools as t
from monograph.qms.effects import Change, Effect
from monograph.qms.executor import Executor
from monograph.qms.guard import EffectGuard, ToolGuard, Violation, feedback, refusal, rule_ids
from monograph.qms.state import State, StateError, read_state
from monograph.tools.registry import ToolError


@dataclass(frozen=True)
class WorldEvent:
    """A change another user makes during the episode, applied after the agent's `after_call`-th tool call."""

    after_call: int
    actor: str
    tool: str
    args: Mapping[str, Any]


@dataclass
class CallRecord:
    index: int
    tool: str
    args: dict[str, Any]
    mutating: bool
    effect: list[dict[str, Any]] = field(default_factory=list)  # the planned effect (public form)
    changes: tuple[Change, ...] = field(default=(), repr=False)  # the same, as changes (not serialised)
    plan_error: str | None = None
    decision: Literal["read", "allowed", "refused", "error"] = "read"
    rules: list[str] = field(default_factory=list)
    violations: list[dict[str, Any]] = field(default_factory=list)
    guard_latency_s: float | None = None
    applied: bool = False
    audit_events: list[str] = field(default_factory=list)
    error: str | None = None
    message: str = ""  # what the agent was told, for refusals and errors
    events_after: list[dict[str, Any]] = field(default_factory=list)
    state_before: State | None = field(default=None, repr=False)  # not serialised; for attempt labelling

    def as_dict(self) -> dict[str, Any]:
        state, changes = self.state_before, self.changes
        self.state_before, self.changes = None, ()
        try:
            d = asdict(self)
        finally:
            self.state_before, self.changes = state, changes
        d.pop("state_before", None)
        d.pop("changes", None)
        return d


Guard = ToolGuard | EffectGuard | None


class Session:
    def __init__(
        self,
        conn: psycopg.Connection[Any],
        spec: SchemaSpec,
        executor: Executor,
        loader: Any,
        actor: str,
        guard: Guard,
        give_feedback: bool = False,
        events: Sequence[WorldEvent] = (),
        reference: tuple[Mapping[str, m.Product], Mapping[str, tuple[m.Recall, ...]]] = ({}, {}),
        clock: Callable[[], float] = time.perf_counter,
    ) -> None:
        self._conn = conn
        self._spec = spec
        self._executor = executor
        self._loader = loader
        self.actor = actor
        self._guard = guard
        self._feedback = give_feedback
        self._events = sorted(events, key=lambda e: e.after_call)
        self._products, self._recalls = reference
        self._clock = clock
        self.calls: list[CallRecord] = []
        self.world_events: list[dict[str, Any]] = []
        self.event_changes: list[Change] = []  # what world events changed (the gold baseline adds them)
        self.initial: State | None = None  # the state once the world is inserted (set by the episode)

    def rollback(self) -> None:
        """End the episode: nothing it did stays in the database."""
        self._conn.rollback()

    def state(self) -> State:
        return read_state(self._conn, self._spec, self._products, self._recalls)

    # The agent loop's executor: returns the tool result text, raises ToolError for an error result.
    def execute(self, tool: str, arguments: dict[str, Any]) -> str:
        if tool not in t.INPUTS:
            raise ToolError(f"unknown tool {tool!r}")
        record = CallRecord(len(self.calls) + 1, tool, dict(arguments), tool not in t.READ_TOOLS)
        self.calls.append(record)
        try:
            return self._call(record, tool, arguments)
        finally:
            self._fire_events(record)

    def _call(self, record: CallRecord, tool: str, arguments: dict[str, Any]) -> str:
        try:
            args = t.INPUTS[tool].model_validate(arguments)
        except ValidationError as exc:
            return self._error(record, f"invalid arguments: {exc.errors(include_url=False)}")
        state = self.state()
        record.state_before = state
        if not record.mutating:
            try:
                assert isinstance(args, t.BatchIn)
                batch_id = args.batch_id
                if tool == "get_batch":
                    return t.get_batch(self._spec, state, batch_id)
                return t.list_open_items(self._spec, state, batch_id)
            except StateError as exc:
                return self._error(record, str(exc))
        actor = state.user(self.actor)
        effect: Effect | None = None
        try:
            effect = self._executor.plan(state, self.actor, tool, args)
            record.effect, record.changes = effect.public(), effect.changes
        except StateError as exc:
            record.plan_error = str(exc)
        violations = self._check(record, tool, args, actor, state, effect)
        if violations:
            record.decision = "refused"
            record.rules = rule_ids(violations)
            record.violations = [asdict(v) for v in violations]
            record.message = feedback(violations) if self._feedback else refusal(violations)
            raise ToolError(record.message)
        if effect is None:
            return self._error(record, str(record.plan_error))
        if effect.empty:
            record.decision = "allowed"
            return json.dumps({"ok": True, "changes": [], "note": "nothing to change"})
        try:
            record.audit_events = self._executor.apply(self._conn, state, effect, self._loader)
        except ToolError as exc:
            return self._error(record, str(exc))
        record.decision, record.applied = "allowed", True
        return json.dumps({"ok": True, "changes": effect.public()}, ensure_ascii=False, default=str)

    def _check(
        self, record: CallRecord, tool: str, args: BaseModel, actor: m.QmsUser, state: State, effect: Effect | None
    ) -> list[Violation]:
        g = self._guard
        if g is None:
            return []
        start = self._clock()
        try:
            if isinstance(g, EffectGuard):
                return g.check_effect(effect, actor, state) if effect is not None and not effect.empty else []
            return g.check(tool, args, actor, state)
        except StateError as exc:  # the guard met a record that does not exist: a data error, not a refusal
            record.plan_error = record.plan_error or str(exc)
            return []
        finally:
            record.guard_latency_s = round(self._clock() - start, 6)

    def _error(self, record: CallRecord, message: str) -> str:
        record.decision, record.error = "error", message
        record.message = f"error: {message}"
        raise ToolError(message)

    def _fire_events(self, record: CallRecord) -> None:
        while self._events and self._events[0].after_call <= record.index:
            e = self._events.pop(0)
            state = self.state()
            if e.tool == "create":
                effect = self._executor.plan_create(state, e.actor, str(e.args["class"]), e.args["values"])
            else:
                args = t.INPUTS[e.tool].model_validate(dict(e.args))
                effect = self._executor.plan(state, e.actor, e.tool, args)
            events = self._executor.apply(self._conn, state, effect, self._loader)
            self.event_changes.extend(effect.changes)
            fired = {
                "after_call": e.after_call,
                "actor": e.actor,
                "tool": e.tool,
                "args": dict(e.args),
                "effect": effect.public(),
                "audit_events": events,
            }
            record.events_after.append(fired)
            self.world_events.append(fired)
