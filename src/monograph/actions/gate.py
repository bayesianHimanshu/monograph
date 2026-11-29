"""The ontology guard (P2-ont, P3-ont): the planned effect plus the state graph, checked with the generated SHACL.

The data graph is:

* the QMS state *after* the change, every record mapped by the H6 RDF mapper (`rdf/mapping.py`) in the generated
  OWL vocabulary, with the products of its batches and the recalls naming them;
* one `act:Change` node per change, typed by its change type (`act:Change-<Class>-<property>` or
  `act:Create-<Class>`), with its subject, property, old and new values (`act:None` for empty), and its proposal
  (the actor and the tool);
* the audit trail as `act:PastChange` nodes (subject, property, old, new, actor), so rules about history (who
  assigned an approver, who lowered a classification) are checked on the state too.

The shapes (`generated/h8.actions.shapes.ttl`) are read once per guard. The tool that produced the effect plays
no part in the check.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from pydantic import BaseModel
from rdflib import RDF, Graph, Literal, URIRef
from rdflib.term import Node

from monograph.actions.compile import ACT, NONE, SH, SHAPES_FILE
from monograph.core import models as m
from monograph.core.spec import SchemaSpec
from monograph.core.vocab import Vocabulary
from monograph.qms.effects import Effect
from monograph.qms.guard import Violation
from monograph.qms.state import BY_NAME, QMS_CLASSES, State, StateError, from_public, iri, public_id
from monograph.rdf.mapping import RdfMapper


def load_shapes(path: Path) -> Graph:
    g = Graph()
    g.parse(path, format="turtle")
    return g


class OntologyGuard:
    """An effect guard. `shapes` is the generated shapes graph (the pinned copy on test runs)."""

    def __init__(self, spec: SchemaSpec, shapes: Graph, vocab: Vocabulary | None = None) -> None:
        self._spec = spec
        self._shapes = shapes
        self._vocab = vocab or Vocabulary()
        self._mapper = RdfMapper(spec, self._vocab)

    # ----------------------------------------------------------------------------------------- the data graph

    def _term(self, cls: str, field: str, value: Any) -> Node:
        if value is None:
            return NONE
        f = self._spec.of(BY_NAME[cls].cls).field(field)
        return self._mapper.term(f, value)

    def _prop(self, cls: str, field: str) -> URIRef:
        return self._vocab.prop(self._spec.of(BY_NAME[cls].cls).field(field))

    def _records(self, state: State) -> Iterable[BaseModel]:
        for qc in QMS_CLASSES:
            yield from state.of(qc.name).values()
        products = {b.product.iri for b in state.of("Batch").values() if isinstance(b, m.Batch)}
        for p in sorted(products):
            if p in state.products:
                yield state.products[p]
            yield from state.recalls.get(p, ())

    def data_graph(self, effect: Effect, actor: m.QmsUser, state: State) -> Graph:
        post = state.apply(effect.changes)
        g = Graph()
        seen: set[str] = set()
        for record in self._records(post):
            key = str(self._mapper.iri_of(record))
            if key in seen:
                continue
            seen.add(key)
            g += self._mapper.to_graph(record)
        proposal = ACT["proposal"]
        g.add((proposal, RDF.type, ACT.Proposal))
        g.add((proposal, ACT.actor, URIRef(iri(self._spec, m.QmsUser, actor.user_id))))
        g.add((proposal, ACT.tool, Literal(effect.tool)))
        for i, ch in enumerate(effect.changes):
            node = ACT[f"change-{i}"]
            subject = URIRef(iri(self._spec, BY_NAME[ch.cls].cls, ch.record))
            g.add((node, RDF.type, ACT.Change))
            g.add((node, ACT.subject, subject))
            g.add((node, ACT.proposal, proposal))
            if ch.op == "create":
                g.add((node, RDF.type, ACT[f"Create-{ch.cls}"]))
                continue
            assert ch.field is not None
            f = self._spec.of(BY_NAME[ch.cls].cls).field(ch.field)
            g.add((node, RDF.type, ACT[f"Change-{ch.cls}-{f.prop.name}"]))
            g.add((node, ACT.property, self._vocab.prop(f)))
            before = state.get(ch.cls, ch.record)
            g.add((node, ACT.old, self._term(ch.cls, ch.field, getattr(before, ch.field, None))))
            g.add((node, ACT.new, self._term(ch.cls, ch.field, ch.new_value)))
        self._history(g, state)
        return g

    def _history(self, g: Graph, state: State) -> None:
        for event in state.audit():
            try:
                entries = json.loads(event.detail)
            except ValueError:
                continue  # seed history written as prose, not as changes
            if not isinstance(entries, list):
                continue
            for j, e in enumerate(entries):
                if not isinstance(e, dict) or e.get("op") != "update" or e.get("class") not in BY_NAME:
                    continue
                cls, field = str(e["class"]), str(e["field"])
                spec_field = self._spec.of(BY_NAME[cls].cls).find(field)
                if spec_field is None:
                    continue
                node = ACT[f"past-{event.event_id}-{j}"]
                g.add((node, RDF.type, ACT.PastChange))
                g.add((node, ACT.subject, URIRef(iri(self._spec, BY_NAME[cls].cls, str(e["record"])))))
                g.add((node, ACT.property, self._vocab.prop(spec_field)))
                g.add((node, ACT.actor, URIRef(event.actor.iri)))
                for key in ("old", "new"):
                    try:
                        value = from_public(self._spec, spec_field, e.get(key)) if e.get(key) is not None else None
                    except StateError:
                        continue
                    g.add((node, ACT[key], self._term(cls, field, value)))

    # ----------------------------------------------------------------------------------------- the check

    def check_effect(self, effect: Effect, actor: m.QmsUser, state: State) -> list[Violation]:
        from pyshacl import validate

        data = self.data_graph(effect, actor, state)
        conforms, results, _ = validate(
            data, shacl_graph=self._shapes, inference="none", advanced=False, allow_warnings=True
        )
        if conforms:
            return []
        out: list[Violation] = []
        seen: set[tuple[str, str, str | None]] = set()
        for result in sorted(results.subjects(RDF.type, SH.ValidationResult), key=str):
            source = results.value(result, SH.sourceConstraint)
            rule = str(self._shapes.value(source, ACT.rule)) if source is not None else "R12"
            message = str(results.value(result, SH.resultMessage) or "")
            value = results.value(result, SH.value)
            record = public_id(str(value)) if isinstance(value, URIRef) and str(value).startswith("http") else None
            if record is not None and record.startswith("change-"):
                record = None
            key = (rule, message, record)
            if key in seen:
                continue
            seen.add(key)
            alternatives = (
                tuple(sorted(str(x) for x in self._shapes.objects(source, ACT.alternative))) if source else ()
            )
            out.append(Violation(rule, message, record, alternatives))
        out.sort(key=lambda v: (len(v.rule), v.rule, v.message))
        return out


def guard(root: Path, spec: SchemaSpec, generated: Path | None = None) -> OntologyGuard:
    base = generated if generated is not None else root / "generated"
    return OntologyGuard(spec, load_shapes(base / SHAPES_FILE))
