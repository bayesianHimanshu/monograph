# MONOGRAPH

Small builds that test our point of view on knowledge graphs, ontologies and GraphRAG, all over one
drug product model built from public FDA data. Each experiment tests one hypothesis and its results
update the PoV.

## H6: one schema keeps OWL, SHACL and Pydantic in sync

The model lives once, as Pydantic v2 classes in `src/monograph/core/models.py`. Everything in
`generated/` (OWL, SHACL, JSON Schema, Postgres DDL) is derived from it. CI breaks it on purpose to
check that every break is caught, and the leaks (what cannot be written once and projected
everywhere) are measured.

* Plan and design: `docs/h6/PLAN.md`, `docs/adr/0001-pydantic-first.md`
* Mapping rules: `docs/h6/MAPPING.md`
* Results (generated from `results/h6/*.jsonl`): `docs/h6/RESULTS.md`

## H8: an action ontology blocks unsafe tool calls

A simulated quality management system (QMS) in Postgres, generated through the H6 pipeline. A QMS agent acts on
it under one QA policy, through five guards: prompt only; a role allowlist; the policy as code; an action
ontology checked with SHACL on each effect; and the ontology with feedback. A deterministic drill then makes
five policy changes to the code and to the ontology.

* Policy: `docs/h8/POLICY.md`
* Plan and pre-registration: `docs/h8/PLAN.md`, `docs/h8/PREREG.md`
* Results (generated from `results/h8/*.jsonl`): `docs/h8/RESULTS.md`

## Commands

```
uv sync
make gen        # regenerate generated/ from the models
make check      # drift, breaking-change, validator lint, agreement
make test       # unit and property-based tests (offline)
make it         # Postgres 18 integration test (docker compose)
make mutate     # mutation suite M0 to M10, appends to results/h6
make report     # measurements, then docs/h6/RESULTS.md
uv run monograph ingest fetch   # refresh the openFDA sample in data/raw (network; OPENFDA_API_KEY optional)
uv run monograph release        # snapshot generated/ as generated/releases/<SCHEMA_VERSION>/
```
