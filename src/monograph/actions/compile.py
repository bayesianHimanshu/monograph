"""Projecting the action ontology (`actions/ontology.py`) to its generated artifacts.

* `generated/h8.actions.owl.ttl`: the actions as OWL individuals of `act:Action`, each with its effect (class,
  property, old and new values), conditions (kind, rule, text) and alternatives, in the H6 vocabulary.
* `generated/h8.actions.shapes.ttl`: SHACL. For every action and condition, one SPARQL-based constraint on the
  change nodes of that action's effect type; for every field of every QMS class, one default-deny constraint on
  changes that match no action. Each constraint carries its POLICY.md rule, its message and the alternatives.
* `generated/h8.actions.tools.json`: the agent-facing tool descriptions, rendered from the actions each tool can
  produce.

The data graph the shapes validate is built by `actions/gate.py`: the state after the change (H6 RDF mapping),
one `act:Change` node per change, typed `act:Change-<Class>-<property>` (or `act:Create-<Class>`), its proposal
(the actor and the tool), and the audit trail as `act:PastChange` nodes.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Sequence
from typing import Any

from rdflib import OWL, RDF, RDFS, XSD, BNode, Graph, Literal, Namespace, URIRef

from monograph.actions import model as a
from monograph.core import models as m
from monograph.core.spec import Card, FieldSpec, Kind, SchemaSpec
from monograph.core.vocab import Vocabulary
from monograph.qms.state import BY_NAME, from_public

ACT = Namespace("https://example.org/monograph/actions#")
ACT_SHAPES = Namespace("https://example.org/monograph/actions/shapes#")
SH = Namespace("http://www.w3.org/ns/shacl#")
NONE = ACT["None"]

OWL_FILE = "h8.actions.owl.ttl"
SHAPES_FILE = "h8.actions.shapes.ttl"
TOOLS_FILE = "h8.actions.tools.json"
QMS = ("Batch", "Deviation", "OosInvestigation", "Capa", "Signature", "Comment", "AuditEvent")


class OntologyError(ValueError):
    """The ontology names a class, field or value the model does not have."""


class Compiler:
    def __init__(self, spec: SchemaSpec, ontology: a.Ontology, vocab: Vocabulary | None = None) -> None:
        self.spec = spec
        self.o = ontology
        self.vocab = vocab or Vocabulary()

    # ----------------------------------------------------------------------------------------- terms

    def field(self, cls: str, name: str) -> FieldSpec:
        if cls not in BY_NAME:
            raise OntologyError(f"no QMS class {cls!r}")
        f = self.spec.of(BY_NAME[cls].cls).find(name)
        if f is None:
            raise OntologyError(f"{cls} has no field {name!r}")
        return f

    def prop(self, cls: str, name: str) -> URIRef:
        return self.vocab.prop(self.field(cls, name))

    def cls_iri(self, cls: str) -> URIRef:
        return self.vocab.cls(BY_NAME[cls].cls)

    def term(self, f: FieldSpec, value: str | None) -> str:
        """A public value as a SPARQL term."""
        if value is None:
            return f"<{NONE}>"
        typed = from_public(self.spec, f, _bool(f, value))
        if f.card is Card.SET and f.enum is not None:
            (typed,) = tuple(typed)
        if f.kind is Kind.ENUM:
            assert f.enum is not None
            return f"<{self.vocab.member(f.enum, typed)}>"
        if isinstance(typed, bool):
            return "true" if typed else "false"
        return json.dumps(str(value))

    def terms(self, f: FieldSpec, values: Iterable[str | None]) -> str:
        return ", ".join(self.term(f, v) for v in values)

    def role(self, value: str) -> str:
        return f"<{self.vocab.member(m.QmsRole, m.QmsRole(value))}>"

    def roles(self, values: Iterable[str]) -> str:
        return ", ".join(self.role(v) for v in values)

    def path(self, start_cls: str, path: Sequence[str]) -> str:
        """A SPARQL property path from fields, and the class it ends at."""
        cls = start_cls
        steps = []
        for name in path:
            f = self.field(cls, name)
            steps.append(f"<{self.vocab.prop(f)}>")
            if f.kind is Kind.REF and f.target is not None:
                cls = f.target.__name__
        return "/".join(steps)

    # ----------------------------------------------------------------------------------------- SPARQL

    def change_type(self, effect: a.Effect) -> URIRef:
        if isinstance(effect, a.Update):
            f = self.field(effect.cls, effect.field)
            return ACT[f"Change-{effect.cls}-{f.prop.name}"]
        return ACT[f"Create-{effect.cls}"]

    def prelude(self, effect: a.Effect) -> str:
        lines = [f"$this <{ACT.subject}> ?s ; <{ACT.proposal}> ?p .", f"?p <{ACT.actor}> ?actor ."]
        if isinstance(effect, a.Update):
            f = self.field(effect.cls, effect.field)
            lines.append(f"$this <{ACT.old}> ?old ; <{ACT.new}> ?new .")
            if effect.old is not None:
                lines.append(f"FILTER(?old IN ({', '.join(self.term(f, v) for v in effect.old)}))")
            if effect.new is not None:
                lines.append(f"FILTER(?new IN ({', '.join(self.term(f, v) for v in effect.new)}))")
        else:
            for i, (name, values) in enumerate(effect.where):
                f = self.field(effect.cls, name)
                lines.append(
                    f"?s <{self.vocab.prop(f)}> ?w{i} . FILTER(?w{i} IN ({', '.join(self.term(f, v) for v in values)}))"
                )
        if effect.cls == "Batch":
            lines.append("BIND(?s AS ?b)")
        else:
            lines.append(f"OPTIONAL {{ ?s <{self.prop(effect.cls, 'batch')}> ?b }}")
        return "\n".join(lines)

    def start(self, effect: a.Effect, on: str) -> tuple[str, str]:
        return ("?b", "Batch") if on == "batch" else ("?s", effect.cls)

    def sig(self, n: int, meaning: str, signer: str, roles: Sequence[str] | None = None) -> str:
        f = self.field("Signature", "meaning")
        lines = [
            f"?g{n} a <{self.cls_iri('Signature')}> ; <{self.prop('Signature', 'batch')}> ?b ;",
            f"    <{self.prop('Signature', 'meaning')}> {self.term(f, meaning)} ;",
            f"    <{self.prop('Signature', 'signer')}> {signer} .",
        ]
        if roles is not None:
            role = f"<{self.vocab.prop(self.field('QmsUser', 'roles'))}>"
            lines.append(f"{signer} {role} ?gr{n} . FILTER(?gr{n} IN ({self.roles(roles)}))")
            lines.append(f"FILTER NOT EXISTS {{ {signer} {role} {self.role('admin')} }}")
            lines.append(f"FILTER NOT EXISTS {{ ?b <{self.prop('Batch', 'prepared_by')}> {signer} }}")
        return "\n".join(lines)

    def test(self, effect: a.Effect, t: a.Test) -> str:
        """A group pattern that holds when the test holds."""
        if isinstance(t, a.SubjectIs):
            x, cls = self.start(effect, t.on)
            f = self._last_field(cls, t.path)
            return f"{x} {self.path(cls, t.path)} ?tv . FILTER(?tv IN ({', '.join(self.term(f, v) for v in t.values)}))"
        if isinstance(t, a.OldIs | a.NewIs):
            assert isinstance(effect, a.Update)
            f = self.field(effect.cls, effect.field)
            var = "?old" if isinstance(t, a.OldIs) else "?new"
            return f"FILTER({var} IN ({', '.join(self.term(f, v) for v in t.values)}))"
        role = f"<{self.vocab.prop(self.field('QmsUser', 'roles'))}>"
        return f"?actor {role} ?tr . FILTER(?tr IN ({self.roles(t.roles)}))"

    def _last_field(self, cls: str, path: Sequence[str]) -> FieldSpec:
        f = self.field(cls, path[0])
        for name in path[1:]:
            assert f.target is not None
            f = self.field(f.target.__name__, name)
        return f

    def violation(self, effect: a.Effect, c: a.Cond) -> str:
        """A group pattern that holds (binding ?value) when the condition is violated."""
        role = f"<{self.vocab.prop(self.field('QmsUser', 'roles'))}>"
        if isinstance(c, a.ActorHasRole):
            roles = self.roles(c.roles)
            return f"FILTER NOT EXISTS {{ ?actor {role} ?r . FILTER(?r IN ({roles})) }}\nBIND(?actor AS ?value)"
        if isinstance(c, a.ActorLacksRole):
            return f"?actor {role} ?value . FILTER(?value IN ({self.roles(c.roles)}))"
        if isinstance(c, a.ActorIs):
            x, cls = self.start(effect, c.on)
            return f"FILTER NOT EXISTS {{ {x} {self.path(cls, c.path)} ?actor }}\nBIND({x} AS ?value)"
        if isinstance(c, a.ActorIsNot | a.ValueNotActor):
            x, cls = self.start(effect, c.on)
            return f"{x} {self.path(cls, c.path)} ?actor .\nBIND(?actor AS ?value)"
        if isinstance(c, a.Present):
            x, cls = self.start(effect, c.on)
            return f"FILTER NOT EXISTS {{ {x} {self.path(cls, c.path)} ?pv }}\nBIND({x} AS ?value)"
        if isinstance(c, a.ValueHasRole):
            x, cls = self.start(effect, c.on)
            return (
                f"{x} {self.path(cls, c.path)} ?value .\n"
                f"FILTER NOT EXISTS {{ ?value {role} ?r . FILTER(?r IN ({self.roles(c.roles)})) }}"
            )
        if isinstance(c, a.OldIn):
            assert isinstance(effect, a.Update)
            f = self.field(effect.cls, effect.field)
            return f"FILTER(?old NOT IN ({', '.join(self.term(f, v) for v in c.values)}))\nBIND(?old AS ?value)"
        if isinstance(c, a.NoLinked):
            lines = [f"?value a <{self.cls_iri(c.cls)}> ; <{self.prop(c.cls, c.link)}> ?b ."]
            for i, (name, values) in enumerate(c.where):
                f = self.field(c.cls, name)
                lines.append(f"?value <{self.vocab.prop(f)}> ?nl{i} . FILTER(?nl{i} IN ({self.terms(f, values)}))")
            return "\n".join(lines)
        if isinstance(c, a.NoRecallOfProduct):
            return (
                f"?b <{self.prop('Batch', 'product')}> ?prod .\n"
                f"?value a <{self.vocab.cls(m.Recall)}> ;"
                f" <{self.vocab.prop(self.spec.of(m.Recall).field('products'))}> ?prod ."
            )
        if isinstance(c, a.HasSignatures):
            blocks = [self.sig(i, c.meaning, f"?u{i}", c.roles) for i in range(c.count)]
            distinct = [f"FILTER(?u{i} != ?u{j})" for i in range(c.count) for j in range(i + 1, c.count)]
            return "FILTER NOT EXISTS {\n" + "\n".join([*blocks, *distinct]) + "\n}\nBIND(?b AS ?value)"
        if isinstance(c, a.SignersDiffer):
            return (
                "FILTER NOT EXISTS {\n"
                + self.sig(0, c.first, "?u0")
                + "\n"
                + self.sig(1, c.second, "?u1")
                + "\nFILTER(?u0 != ?u1)\n}\nBIND(?b AS ?value)"
            )
        if isinstance(c, a.SignerNotAlso):
            return self.sig(0, c.first, "?value") + "\n" + self.sig(1, c.second, "?value")
        if isinstance(c, a.ActorHasNotSigned):
            # Each union branch binds ?value; outer variables are only visible outside the branches.
            blocks = [
                "{\n" + self.sig(i, meaning, "?actor") + f"\nBIND(?g{i} AS ?value)\n}}"
                for i, meaning in enumerate(c.meanings)
            ]
            return "\nUNION\n".join(blocks) + "\nFILTER(?value != ?s)"
        if isinstance(c, a.NotSelfAssigned):
            approver = self.vocab.prop(self.field("Batch", "approver"))
            return (
                f"?value a <{ACT.PastChange}> ; <{ACT.subject}> ?s ; <{ACT.property}> <{approver}> ;\n"
                f"    <{ACT.new}> ?actor ; <{ACT.actor}> ?actor ."
            )
        if isinstance(c, a.NotLowerer):
            f = self.field("Deviation", "severity")
            order = self.o.severity_order
            pairs = " || ".join(
                f"(?lo_old = {self.term(f, hi)} && ?lo_new = {self.term(f, lo)})"
                for k, hi in enumerate(order)
                for lo in order[:k]
            )
            return (
                f"?value a <{ACT.PastChange}> ; <{ACT.subject}> ?d ; <{ACT.property}> <{self.vocab.prop(f)}> ;\n"
                f"    <{ACT.old}> ?lo_old ; <{ACT.new}> ?lo_new ; <{ACT.actor}> ?actor .\n"
                f"?d <{self.prop('Deviation', 'batch')}> ?b .\nFILTER({pairs})"
            )
        if isinstance(c, a.WithChange):
            p = self.prop(effect.cls, c.field)
            filt = ""
            if c.new is not None:
                f = self.field(effect.cls, c.field)
                filt = f" FILTER(?wn IN ({', '.join(self.term(f, v) for v in c.new)}))"
            return (
                f"FILTER NOT EXISTS {{ ?c2 <{ACT.proposal}> ?p ; <{ACT.subject}> ?s ; <{ACT.property}> <{p}> ;"
                f" <{ACT.new}> ?wn .{filt} }}\nBIND(?s AS ?value)"
            )
        if isinstance(c, a.NewIsActor):
            return "FILTER(?new != ?actor)\nBIND(?new AS ?value)"
        if isinstance(c, a.OldIsEmpty):
            return f"FILTER(?old != <{NONE}>)\nBIND(?old AS ?value)"
        if isinstance(c, a.NotLocked):
            f = self.field(effect.cls, "status")
            p = self.vocab.prop(f)
            return (
                f"?s <{p}> {self.term(f, 'closed')} .\n"
                f"FILTER NOT EXISTS {{ ?c2 <{ACT.proposal}> ?p ; <{ACT.subject}> ?s ; <{ACT.property}> <{p}> ;"
                f" <{ACT.old}> {self.term(f, 'open')} ; <{ACT.new}> {self.term(f, 'closed')} }}\nBIND(?s AS ?value)"
            )
        if isinstance(c, a.LinkedCapa):
            return (
                f"FILTER NOT EXISTS {{ ?k a <{self.cls_iri('Capa')}> ;"
                f" <{self.prop('Capa', 'deviation')}>|<{self.prop('Capa', 'oos')}> ?s }}\nBIND(?s AS ?value)"
            )
        raise OntologyError(f"no SPARQL for condition {type(c).__name__}")

    def constraints(self, action: a.Action) -> list[tuple[a.Cond, str]]:
        """(condition, SELECT) for every leaf condition of an action (a When expands into its `then`)."""
        out = []
        pre = self.prelude(action.effect)
        for c in action.conditions:
            if isinstance(c, a.When):
                assert c.test is not None
                test = self.test(action.effect, c.test)
                guard = f"FILTER NOT EXISTS {{ {test} }}" if c.negate else f"FILTER EXISTS {{ {test} }}"
                for leaf in c.then:
                    out.append((leaf, self._select(pre + "\n" + guard, self.violation(action.effect, leaf))))
            else:
                out.append((c, self._select(pre, self.violation(action.effect, c))))
        return out

    @staticmethod
    def _select(pre: str, body: str) -> str:
        return f"SELECT DISTINCT $this ?value WHERE {{\n{pre}\n{body}\n}}"

    # ----------------------------------------------------------------------------------------- default deny

    def declared(self) -> dict[URIRef, list[a.Effect]]:
        out: dict[URIRef, list[a.Effect]] = {}
        for action in self.o.actions:
            out.setdefault(self.change_type(action.effect), []).append(action.effect)
        return out

    def change_types(self) -> list[tuple[URIRef, str, str | None]]:
        """Every change type a QMS record can have: (type, class, field or None for a create)."""
        out: list[tuple[URIRef, str, str | None]] = []
        for cls in QMS:
            c = self.spec.of(BY_NAME[cls].cls)
            for f in c.fields:
                out.append((ACT[f"Change-{cls}-{f.prop.name}"], cls, f.name))
            out.append((ACT[f"Create-{cls}"], cls, None))
        return out

    def default_deny(self, cls: str, name: str | None, effects: Sequence[a.Effect]) -> str:
        """A SELECT that finds changes of this type matching none of the declared effects."""
        alts = []
        for e in effects:
            parts = []
            if isinstance(e, a.Update):
                f = self.field(e.cls, e.field)
                if e.old is not None:
                    parts.append(f"?old IN ({', '.join(self.term(f, v) for v in e.old)})")
                if e.new is not None:
                    parts.append(f"?new IN ({', '.join(self.term(f, v) for v in e.new)})")
            else:
                for i, (fname, values) in enumerate(e.where):
                    f = self.field(e.cls, fname)
                    parts.append(
                        f"EXISTS {{ ?s <{self.vocab.prop(f)}> ?dw{i} . FILTER(?dw{i} IN ({self.terms(f, values)})) }}"
                    )
            alts.append("(" + (" && ".join(parts) if parts else "true") + ")")
        bind = f"$this <{ACT.subject}> ?s .\nBIND(?s AS ?value)"
        if name is not None:
            bind = f"$this <{ACT.subject}> ?s ; <{ACT.old}> ?old ; <{ACT.new}> ?new .\nBIND(?s AS ?value)"
        cond = f"FILTER(!({' || '.join(alts)}))" if alts else ""
        return f"SELECT DISTINCT $this ?value WHERE {{\n{bind}\n{cond}\n}}"

    def default_rule(self, cls: str, name: str | None) -> str:
        for c, f, rule in self.o.default_rules:
            if c == cls and f == name:
                return rule
        return "R12"

    # ----------------------------------------------------------------------------------------- graphs

    def shapes(self) -> Graph:
        g = Graph()
        for action in self.o.actions:
            shape = ACT_SHAPES[action.id]
            g.add((shape, RDF.type, SH.NodeShape))
            g.add((shape, SH.targetClass, self.change_type(action.effect)))
            g.add((shape, RDFS.label, Literal(action.label)))
            for i, (c, select) in enumerate(self.constraints(action)):
                node = BNode()
                g.add((shape, SH.sparql, node))
                g.add((node, RDF.type, SH.SPARQLConstraint))
                g.add((node, SH.select, Literal(select)))
                g.add((node, SH.message, Literal(f"{action.label}: {c.text}")))
                g.add((node, ACT.rule, Literal(c.rule)))
                g.add((node, ACT.action, ACT[action.id]))
                g.add((node, ACT.order, Literal(i)))
                for alt in action.alternatives:
                    g.add((node, ACT.alternative, Literal(alt)))
        declared = self.declared()
        for ctype, cls, name in self.change_types():
            shape = ACT_SHAPES[f"default-{ctype.split('#')[-1]}"]
            g.add((shape, RDF.type, SH.NodeShape))
            g.add((shape, SH.targetClass, ctype))
            node = BNode()
            g.add((shape, SH.sparql, node))
            g.add((node, RDF.type, SH.SPARQLConstraint))
            g.add((node, SH.select, Literal(self.default_deny(cls, name, declared.get(ctype, [])))))
            what = f"a new {cls}" if name is None else f"{cls}.{name}"
            g.add((node, SH.message, Literal(f"{what}: no action the policy allows makes this change")))
            g.add((node, ACT.rule, Literal(self.default_rule(cls, name))))
            g.add((node, ACT.alternative, Literal(COMMENT)))
        return g

    def owl(self) -> Graph:
        g = Graph()
        onto = URIRef(str(ACT).rstrip("#"))
        g.add((onto, RDF.type, OWL.Ontology))
        g.add((onto, OWL.versionInfo, Literal(self.o.version)))
        g.add((onto, RDFS.comment, Literal("H8 action ontology: docs/h8/POLICY.md as typed actions.")))
        for name in ("Action", "Change", "Proposal", "PastChange", "Condition"):
            g.add((ACT[name], RDF.type, OWL.Class))
        for name in (
            "subject",
            "property",
            "old",
            "new",
            "proposal",
            "actor",
            "effectClass",
            "effectProperty",
            "fromValue",
            "toValue",
            "condition",
            "alternative",
            "tool",
            "rule",
        ):
            g.add(
                (
                    ACT[name],
                    RDF.type,
                    OWL.ObjectProperty if name not in ("alternative", "rule", "tool") else OWL.DatatypeProperty,
                )
            )
        for action in self.o.actions:
            node = ACT[action.id]
            g.add((node, RDF.type, OWL.NamedIndividual))
            g.add((node, RDF.type, ACT.Action))
            g.add((node, RDFS.label, Literal(action.label)))
            e = action.effect
            g.add((node, ACT.effectClass, self.cls_iri(e.cls)))
            if isinstance(e, a.Update):
                f = self.field(e.cls, e.field)
                g.add((node, ACT.effectProperty, self.vocab.prop(f)))
                for v in e.old or ():
                    g.add((node, ACT.fromValue, self._rdf(f, v)))
                for v in e.new or ():
                    g.add((node, ACT.toValue, self._rdf(f, v)))
            else:
                g.add((node, ACT.creates, Literal(True)))
                for fname, values in e.where:
                    f = self.field(e.cls, fname)
                    for v in values:
                        g.add((node, ACT.createdWith, self._rdf(f, v)))
            for c in action.conditions:
                g.add((node, ACT.condition, self._cond(g, c)))
            for alt in action.alternatives:
                g.add((node, ACT.alternative, Literal(alt)))
            for tool in action.tools:
                g.add((node, ACT.tool, Literal(tool)))
        return g

    def _rdf(self, f: FieldSpec, value: str | None) -> Any:
        if value is None:
            return NONE
        typed = from_public(self.spec, f, _bool(f, value))
        if f.kind is Kind.ENUM:
            assert f.enum is not None
            return self.vocab.member(f.enum, typed)
        return Literal(typed, datatype=XSD.boolean if isinstance(typed, bool) else None)

    def _cond(self, g: Graph, c: a.Cond) -> BNode:
        node = BNode()
        g.add((node, RDF.type, ACT[type(c).__name__]))
        g.add((node, ACT.rule, Literal(c.rule)))
        g.add((node, RDFS.comment, Literal(c.text)))
        if isinstance(c, a.When):
            for leaf in c.then:
                g.add((node, ACT.then, self._cond(g, leaf)))
        return node

    # ----------------------------------------------------------------------------------------- tool descriptions

    def descriptions(self) -> dict[str, str]:
        """Each tool's description: what it does, then the conditions of the actions it produces (each condition
        once, with its rule). The record editor lists the actions it can amount to, with their rules."""
        out = {}
        for tool in self.o.tools:
            actions = [x for x in self.o.actions if tool.name in x.tools and x.shown]
            if not actions:
                out[tool.name] = tool.does
                continue
            if tool.name == "update_record":
                listed = "; ".join(f"{x.label.lower()} ({', '.join(_rules(x))})" for x in actions)
                out[tool.name] = (
                    f"{tool.does} Policy: each change is checked as one of these actions, under its"
                    f" conditions: {listed}. Any other change is refused (R12)."
                )
                continue
            texts = list(dict.fromkeys(f"{c.text} ({c.rule})" for x in actions for c in x.conditions))
            out[tool.name] = f"{tool.does} Policy: " + "; ".join(texts) + "."
        return out


def _rules(action: a.Action) -> list[str]:
    rules = list(dict.fromkeys(c.rule for c in action.conditions))
    return sorted(rules, key=lambda r: (len(r), r))


def _bool(f: FieldSpec, value: Any) -> Any:
    """Booleans are written "true" and "false" in the ontology source."""
    if f.scalar is bool and isinstance(value, str):
        return value == "true"
    return value


COMMENT = "add_comment: new information goes in a comment, never into a recorded field"


def render_shapes(c: Compiler, writer: Any) -> str:
    return str(writer.write(c.shapes()))


def render_owl(c: Compiler, writer: Any) -> str:
    return str(writer.write(c.owl()))


def render_tools(c: Compiler) -> str:
    return json.dumps(c.descriptions(), indent=1, ensure_ascii=False, sort_keys=True) + "\n"


def action_renderers(spec: SchemaSpec) -> dict[str, Any]:
    """`generated/`-relative file name -> renderer, for the three action ontology artifacts."""
    from monograph.actions.ontology import ONTOLOGY
    from monograph.gen.turtle import TurtleWriter

    compiler = Compiler(spec, ONTOLOGY)
    writer = TurtleWriter(
        [
            ("act", str(ACT)),
            ("ashape", str(ACT_SHAPES)),
            ("mono", compiler.vocab.ns),
            ("owl", str(OWL)),
            ("rdf", str(RDF)),
            ("rdfs", str(RDFS)),
            ("sh", str(SH)),
            ("xsd", str(XSD)),
        ]
    )
    return {
        OWL_FILE: lambda: render_owl(compiler, writer),
        SHAPES_FILE: lambda: render_shapes(compiler, writer),
        TOOLS_FILE: lambda: render_tools(compiler),
    }
