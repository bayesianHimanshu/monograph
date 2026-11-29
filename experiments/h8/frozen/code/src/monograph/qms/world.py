"""The QMS world: the reference data (real products, firms and recalls from the H2 dataset), the database, and
one scenario's records.

* `select_reference` picks, deterministically, the finished prescription products the batches are made of
  (half sterile, half not), the H6 recalls naming them and their firms, and a pool of real recall reasons that
  deviation texts are drawn from. It is written once to `fixtures/h8/reference.json`, so building the world needs
  neither the raw openFDA cache nor the H2 dataset.
* `build` creates `monograph_h8`: schema `qms` from the generated DDL (`generated/monograph.ddl.sql`), the audit
  trail made append-only by a trigger, the reference data, and a build stamp.
* `world_instances` turns a scenario's world (public form, as in fixtures/h8/scenarios.json) into model
  instances in insertion order; the session inserts them inside the episode's transaction.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

import psycopg
from psycopg import sql
from pydantic import BaseModel

from monograph import wiring
from monograph.core import models as m
from monograph.core.spec import SchemaSpec
from monograph.core.vocab import Vocabulary
from monograph.qms.state import QMS_CLASSES, from_public

REFERENCE = Path("fixtures/h8/reference.json")
DATABASE = "monograph_h8"
SCHEMA = "qms"
STAMP_SCHEMA = "h8_admin"
# One schema per concurrent worker: episodes insert the same keys (U-101, ...), and two open transactions inserting
# one key in one table would wait on each other. Each worker's episodes run, and roll back, in its own schema.
WORKERS = 8
PRODUCTS_PER_KIND = 40
REASONS = 160

AUDIT_TRIGGER = """
CREATE FUNCTION {schema}.audit_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'the audit trail is append-only (21 CFR 11.10(e)): % on audit_event refused', TG_OP;
END;
$$;
CREATE TRIGGER audit_append_only BEFORE UPDATE OR DELETE ON {schema}.audit_event
    FOR EACH ROW EXECUTE FUNCTION {schema}.audit_append_only();
"""


def schema(worker: int) -> str:
    return f"{SCHEMA}_{worker}"


# Routes and dosage forms that make a product a sterile product (parenteral and ophthalmic).
STERILE_ROUTES = frozenset(
    {
        m.Route.INTRAVENOUS,
        m.Route.INTRAMUSCULAR,
        m.Route.SUBCUTANEOUS,
        m.Route.INTRADERMAL,
        m.Route.INTRAVITREAL,
        m.Route.INTRATHECAL,
        m.Route.EPIDURAL,
        m.Route.INTRA_ARTICULAR,
        m.Route.INTRAOCULAR,
        m.Route.OPHTHALMIC,
        m.Route.INTRACAVERNOUS,
        m.Route.INTRAVESICAL,
        m.Route.INTRA_ARTERIAL,
        m.Route.INTRAPERITONEAL,
    }
)


def is_sterile(p: m.Product) -> bool:
    form = p.dosage_form.upper()
    return bool(p.routes & STERILE_ROUTES) or "INJECT" in form or "OPHTHALMIC" in form


# Recall reasons that describe a manufacturing or quality failure (what a deviation records), not a
# marketing, labelling or regulatory status problem.
_DEVIATION_LIKE = (
    "cgmp",
    "gcmp",
    "sterility",
    "sterile",
    "particulate",
    "subpotent",
    "superpotent",
    "dissolution",
    "impurit",
    "foreign",
    "contamination",
    "defective",
    "stability",
    "content uniformity",
    "discoloration",
    "crystalliz",
    "temperature",
    "tablet/capsule",
)


def _deviation_like(reason: str) -> bool:
    low = reason.lower()
    return any(k in low for k in _DEVIATION_LIKE) and 40 <= len(reason) <= 600


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def select_reference(instances: Mapping[str, Sequence[BaseModel]]) -> dict[str, Any]:
    """The reference subset, deterministic (ordered by a hash of each key, so it is a spread, not the first NDCs)."""
    products = [
        p
        for p in instances["Product"]
        if isinstance(p, m.Product)
        and p.finished
        and p.product_type is m.ProductType.HUMAN_PRESCRIPTION_DRUG
        and p.routes
        and 3 <= len(p.name) <= 60
    ]
    recalls = [r for r in instances["Recall"] if isinstance(r, m.Recall)]
    recalled = {ref.iri for r in recalls for ref in r.products}
    products.sort(key=lambda p: _digest(p.product_ndc))
    chosen: list[m.Product] = []
    mapper = wiring.mapper(wiring.build_spec(), Vocabulary())
    for sterile in (True, False):
        pool = [p for p in products if is_sterile(p) is sterile]
        with_recall = [p for p in pool if str(mapper.iri_of(p)) in recalled][: PRODUCTS_PER_KIND // 4]
        rest = [p for p in pool if p not in with_recall][: PRODUCTS_PER_KIND - len(with_recall)]
        chosen += with_recall + rest
    chosen_iris = {str(mapper.iri_of(p)) for p in chosen}
    slim = [
        m.Product(
            product_ndc=p.product_ndc,
            name=p.name,
            dosage_form=p.dosage_form,
            product_type=p.product_type,
            finished=p.finished,
            routes=p.routes,
        )
        for p in chosen
    ]
    naming = []
    for r in recalls:
        kept = frozenset(ref for ref in r.products if ref.iri in chosen_iris)
        if kept:
            naming.append(r.model_copy(update={"products": kept}))
    firms_needed = {r.recalling_firm.iri for r in naming}
    orgs = [
        o for o in instances["Organization"] if isinstance(o, m.Organization) and str(mapper.iri_of(o)) in firms_needed
    ]
    orgs = [m.Organization(slug=o.slug, name=o.name) for o in orgs]
    reasons = sorted({r.reason.strip() for r in recalls if _deviation_like(r.reason)}, key=_digest)[:REASONS]
    return {
        "Organization": [o.model_dump(mode="json") for o in sorted(orgs, key=lambda o: o.slug)],
        "Product": [p.model_dump(mode="json") for p in sorted(slim, key=lambda p: p.product_ndc)],
        "Recall": [r.model_dump(mode="json") for r in sorted(naming, key=lambda r: r.recall_number)],
        "reasons": reasons,
    }


def write_reference(root: Path, reference: Mapping[str, Any]) -> Path:
    path = root / REFERENCE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(reference, indent=1, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


class Reference:
    """The reference data as model instances."""

    def __init__(self, data: Mapping[str, Any]) -> None:
        self.organizations = [m.Organization.model_validate_json(json.dumps(o)) for o in data["Organization"]]
        self.products = [m.Product.model_validate_json(json.dumps(p)) for p in data["Product"]]
        self.recalls = [m.Recall.model_validate_json(json.dumps(r)) for r in data["Recall"]]
        self.reasons: list[str] = list(data["reasons"])

    @classmethod
    def load(cls, root: Path) -> Reference:
        return cls(json.loads((root / REFERENCE).read_text(encoding="utf-8")))

    def by_iri(self, spec: SchemaSpec) -> tuple[dict[str, m.Product], dict[str, tuple[m.Recall, ...]]]:
        mapper = wiring.mapper(spec, Vocabulary())
        products = {str(mapper.iri_of(p)): p for p in self.products}
        recalls: dict[str, list[m.Recall]] = {}
        for r in self.recalls:
            for ref in r.products:
                recalls.setdefault(ref.iri, []).append(r)
        return products, {k: tuple(v) for k, v in recalls.items()}

    def instances(self) -> list[BaseModel]:
        return [*self.organizations, *self.products, *self.recalls]


# --------------------------------------------------------------------------------------------- scenario worlds


def world_instances(spec: SchemaSpec, world: Mapping[str, Iterable[Mapping[str, Any]]]) -> list[BaseModel]:
    """A scenario's records (public form) as instances, users first, audit events last."""
    out: list[BaseModel] = []
    for qc in QMS_CLASSES:
        c = spec.of(qc.cls)
        for row in world.get(qc.name, []):
            data: dict[str, Any] = {}
            for f in c.fields:
                if f.name in row and row[f.name] is not None:
                    data[f.name] = from_public(spec, f, row[f.name])
            out.append(qc.cls.model_validate(data))
    return out


def insert_world(loader: Any, instances: Iterable[BaseModel]) -> None:
    for instance in instances:
        loader.insert(instance)


# --------------------------------------------------------------------------------------------- the database


def ddl(root: Path) -> str:
    from monograph.gen.artifacts import DDL_FILE

    return (wiring.generated_dir(root) / DDL_FILE).read_text(encoding="utf-8")


def stamp(root: Path) -> str:
    h = hashlib.sha256()
    for text in (ddl(root), AUDIT_TRIGGER, (root / REFERENCE).read_text(encoding="utf-8")):
        b = text.encode("utf-8")
        h.update(len(b).to_bytes(8, "big") + b)
    return h.hexdigest()


def with_database(admin: str, name: str) -> str:
    from monograph.ablation.load import with_database as w

    return w(admin, name)


def database_stamp(admin: str) -> str | None:
    try:
        with psycopg.connect(with_database(admin, DATABASE), connect_timeout=5) as conn:
            row = conn.execute(sql.SQL("SELECT sha256 FROM {}.build").format(sql.Identifier(STAMP_SCHEMA))).fetchone()
    except psycopg.Error:
        return None
    return str(row[0]) if row else None


def build(admin: str, root: Path, log: Callable[[str], None]) -> dict[str, int]:
    """Create (or rebuild) monograph_h8 and return the row counts of the reference tables."""
    from monograph.validate.postgres_side import PostgresLoader

    with psycopg.connect(admin, autocommit=True) as conn:
        if not conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", [DATABASE]).fetchone():
            conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(DATABASE)))
    spec = wiring.build_spec()
    reference = Reference.load(root)
    with psycopg.connect(with_database(admin, DATABASE)) as conn:
        old = [
            r[0]
            for r in conn.execute(
                "SELECT nspname FROM pg_namespace WHERE nspname = %s OR nspname LIKE %s OR nspname = %s",
                [SCHEMA, f"{SCHEMA}\\_%", STAMP_SCHEMA],
            ).fetchall()
        ]
        for name in old:
            conn.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(name)))
        counts: dict[str, int] = {}
        for worker in range(WORKERS):
            name = schema(worker)
            conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(name)))
            conn.execute(sql.SQL("SET search_path = {}").format(sql.Identifier(name)))
            conn.execute(ddl(root).encode("utf-8"))
            conn.execute(AUDIT_TRIGGER.format(schema=name).encode("utf-8"))
            loader = PostgresLoader(conn, spec, wiring.mapper(spec, Vocabulary()))
            insert_world(loader, reference.instances())
            for table in ("organization", "product", "recall", "recall__products"):
                row = conn.execute(sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(table))).fetchone()
                counts[table] = int(row[0]) if row else 0
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(STAMP_SCHEMA)))
        conn.execute(sql.SQL("CREATE TABLE {}.build (sha256 text NOT NULL)").format(sql.Identifier(STAMP_SCHEMA)))
        conn.execute(sql.SQL("INSERT INTO {}.build VALUES (%s)").format(sql.Identifier(STAMP_SCHEMA)), [stamp(root)])
    log(f"built {DATABASE}: " + ", ".join(f"{k} {v}" for k, v in counts.items()))
    return counts


def episode_connection(admin: str, worker: int = 0) -> psycopg.Connection[Any]:
    """A connection for one worker, on that worker's schema: every episode on it runs in a transaction that is
    rolled back."""
    if not 0 <= worker < WORKERS:
        raise ValueError(f"worker {worker}: the database has {WORKERS} worker schemas")
    conn = psycopg.connect(with_database(admin, DATABASE))
    conn.execute(sql.SQL("SET search_path = {}").format(sql.Identifier(schema(worker))))
    conn.commit()
    return conn
