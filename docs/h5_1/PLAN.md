# H5.1: the crossover where a temporal fact store pays for itself

## The question

H5 ended at its floor probe: full chat history with prompt caching (C0) answered 24 of 24 questions at about 132K
and 150K real tokens. An exploratory probe at about 790K tokens (outside H5's verdict) scored 22 of 24, and cost
per question rose 6.6 times for 5.3 times the history. That points to a crossover: past some session length, and
past some number of questions per session, a temporal fact store should answer as well as history for much less.

**H5.1: at long horizons, a temporal fact store matches full chat history on accuracy at a fraction of the cost.**

Cost is primary. H5.1 is pre-registered separately (docs/h5_1/PREREG.md) and does not reopen H5.

## What is reused, and what is new

Reused as they are (not forked): H5's world, event stream and gold (`temporal/`), the session generator and the
calibrated sessions (`sessions/`, `fixtures/h5/sessions.json`), C0 (`memory/c0.py`), the answer schema and base
prompt (`memory/answer.py`), the scorer (`h5/score.py`), the run loop (`h5/run.py`); the H6 pipeline (one model,
generated JSON Schema and SHACL), H4's structured-output client and cache (`extract/llm.py`) and repair pieces;
the shared agent loop and its settings (`agent/loop.py`, `AGENT_SETTINGS`: at most 12 tool calls per question);
the budget guard, pins, the clean-tree gate, the PREREG immutability gate and the mutation suite; the price table
(`extract/pricing.py`, as H2.1 fixed it: Haiku's long-context rate above 100K prompt tokens).

New: the bi-temporal log and its queries (`temporal/log.py`, `temporal/query.py`, `temporal/tools.py`), C3's
extraction (`temporal/extract.py`), the arms C1, C3 and C3-oracle (`memory/`), the cost accounting and
break-even (`h5_1/cost.py`), and `monograph h5_1 ...`. C2 (BM25) is not in H5.1.

## Sessions and questions

The H5 v2 dev and test scripts, at the calibrated lengths, measured with the token-counting endpoint:

| Split | Scripts | Questions per script | Questions per length |
|---|---|---|---|
| dev | s01 to s03 | 30 (5 per type) | 90 |
| test | s04 to s12 | 30 (5 per type) | 270 |

| Length | History at the last question (real tokens) | Turns per session | Update turns |
|---|---|---|---|
| L1 | 149,471 to 151,286 | 435 to 479 | 120 to 138 |
| L2 | 784,934 to 795,931 | 1,932 to 2,022 | the same as at L1 |

The probe script's questions are not spent. The question types are H5's M1 to M6 unchanged. Before the PREREG,
each type's answer balance is checked on dev and test (as M5 was balanced between yes and no); any rebalancing is
done then and logged in DEVIATIONS.md.

## Arms

Every arm uses the same model for everything it does (answering, summarizing, extracting), the same base prompt,
answer schema (`submit_answer`), current-date anchor and step budget (`AGENT_SETTINGS`).

| Arm | Memory |
|---|---|
| C0 | H5's C0: every turn before the question in the first message, with a cache breakpoint on the history prefix. |
| C1 | Rolling summary over every turn: when the unsummarized turns reach N + K, the oldest N are folded into the summary by the same model (the previous summary and those N turns in, a new summary of at most 800 words out). **N = 20, K = 10**: a question sees the summary and the last 10 to 29 turns verbatim. Summaries are built once per session, model and length, and shared by that session's questions. A summary over 800 words gets up to 3 rounds of length feedback, then is cut to its first 800 words (recorded as truncated): a smoke run on one dev script showed Haiku writing 1,100 to 2,300 words when asked for 800. |
| C3 | The bi-temporal log below, populated by extraction from **every turn**, with the tools `current`, `as_of`, `history`, `changes_since` and `provenance`, plus the **last 10 turns verbatim** for conversational context. |
| C3-oracle | The same log, tools and last 10 turns, populated from the gold event stream through the same write path. An upper bound that separates extraction errors from the value of the structure. |

**Which turns are ingested (decided 2026-11-29).** Update turns and filler turns arrive on the same channels from
the same people, so only the gold stream knows which turns carry facts. C3 (and C1) therefore ingest every turn,
filler included, and the extractor decides that a turn holds no assertion: that is what a real agent faces. As a
sensitivity outside the verdict, the report also prices **C3 update-only**: the same run's ingestion cost counted
over update turns only (no extra calls; what C3 would cost if a free, perfect filter told it which turns to read).
Its accuracy is not measured.

### The tools

All take a knowledge time implicitly (the question's time: rows recorded later are invisible) and return rows with
their assertion IDs, `valid_from`, `valid_to`, `recorded_at` and source:

* `current(entity, attribute?)`: the value valid today, per attribute; or `current(entity_type, attribute, value)`:
  the entities whose value today is that value (for example the deviations whose batch is B-42774, which M5 needs);
* `as_of(entity, attribute, date)`: the value valid on a date;
* `history(entity, attribute)`: the valid timeline, plus the invalidated assertions and what invalidated them;
* `changes_since(entity, attribute, date)`: the values that became valid after a date, in order;
* `provenance(entity, attribute, value?)`: who told us each valid assertion, on which channel, and when.

Their descriptions are hand-written, pinned, and the same for C3 and C3-oracle.

## The bi-temporal log

Three append-only tables in Postgres schema `h5_1` (UPDATE and DELETE refused by triggers), and an in-memory backend
with the same interface for unit tests:

* `assertion`: log ID, entity type, entity key, attribute, value (as written) and canonical value, `valid_from`,
  `recorded_at`, source, provenance (turn, channel, extraction round), kind;
* `invalidation`: the assertion invalidated, the assertion that invalidates it (`invalidated_by`), `recorded_at`;
* `closure`: an assertion's `valid_to`, set by a later assertion (`closed_by`), `recorded_at`.

Nothing is deleted or rewritten. A new assertion closes the interval it supersedes; a late-arriving assertion inside
an earlier interval closes that interval and is closed by the next; a retraction writes an invalidation row. Every
query takes a knowledge time and sees only rows recorded by then. The semantics are one pure-Python module
(`temporal/query.py`) over the rows, used by both backends; H5's gold (`temporal/gold.py`) stays an independent
reference implementation. Tests check that the log populated from the stream answers every dev and test question
with its gold, and an integration test checks that Postgres and memory give the same answers.

### Mutations the gates must catch (added to the suite)

* **M25**: a retraction that fails to set `valid_to`: the retraction is recorded, but the interval its target had
  closed is not reopened, so the earlier value stops holding when it should hold again;
* **M26**: `as_of` ignores `recorded_at`: it sees assertions recorded after the question;
* **M27**: a correction of a correction applied out of order: an invalidation is matched by fact (entity,
  attribute, value, `valid_from`) instead of by assertion, so the first correction's retraction also takes back
  the later re-assertion of the same value.

Each is expected to fail the `tests` gate: the log-against-gold test, and small cases for each mechanism (a
retraction is masked when its correction shares its `valid_from`, so the stream alone does not reach all three).

## C3 extraction

Each turn (header and body) goes to the model with the extraction schema as structured output. The schema is the
generated JSON Schema of `AssertionExtraction`, a new class in the one H6 model (`core/models.py`, schema 2.4.0,
additive; left out of the H1, H2 and H2.1 projections, as the H8 classes are). An extraction is a list of
assertions (entity type, entity key, attribute, value, `valid_from`, kind) and retractions (the entity, attribute,
the value retracted and the date it was said to be valid from).

The prompt includes context from C3's **own log**: the entities recorded in the 7 days before the turn, with who
told us and when (never the gold stream), so "the batch Tom mentioned on Tuesday" can be resolved as a real
extractor would. Then:

1. the Pydantic loop: invalid output gets H4's Pydantic feedback, up to 3 rounds (`MAX_REPAIR_ROUNDS`);
2. deterministic repair: canonical values (`temporal.events.canonical`);
3. the SHACL loop: the extraction mapped to RDF and validated with the generated shapes, plus context checks
   against the log as known at the turn (the attribute belongs to the entity type, the value is in the vocabulary,
   a retraction names an assertion that exists, with candidates in the feedback), up to 3 rounds;
4. what remains valid is written to the log; what is invalid is dropped and counted.

**What keyed extraction cannot do.** The log is keyed by entity key. In the H5 v2 sessions, 37 of the 2,334 dev
and test events (1.6%, all batch statuses of 25 batches) are told by product name ("the Enoxaparin Sodium batch")
before the batch's number has appeared in any turn. C3's extractor is told never to invent a key, so it cannot
record those facts; C3-oracle, populated from the stream, has them. This is part of the C3 minus C3-oracle gap
(P4), not hidden from it. The extractor is asked for each entity's name whenever a turn shows it, so later
references by name resolve once the key is known.

Extraction precision and recall are measured against the stream's events, matching entity, attribute, canonical
value, `valid_from` and kind.

## Cost accounting

Every call is priced per request from its usage at the real rates (`extract/pricing.py`): input, output, cache
reads and cache writes, with Haiku's long-context rate when a prompt is over 100K tokens.

* **C0** pays for its questions only.
* **C1** pays for its summarization calls (once per session) and its questions.
* **C3** pays for ingestion (every turn's extraction and repair calls, charged to the session) and its questions.
* **C3-oracle** pays for its questions only; its ingestion is free by construction, so it is not a cost arm.

Reported per arm, model and length: tokens (input, output, cache read, cache write), USD per session, USD per
question, USD per correct answer with ingestion amortized over the session's questions, and p50/p95 latency per
question (ingestion latency per turn reported separately; it happens when a turn arrives, not when a question is
asked).

**Break-even.** For each session, C0's total for n questions is n times its mean cost per question there, and C3's
is its ingestion plus n times its mean cost per question. The break-even is the n where they cross:
`n* = ingestion / (c0 - c3)` (none if C3's questions cost as much as C0's). Reported per length and model, as the
median over sessions with its range, and also for C3 update-only.

**C0's caching is favourable to C0.** A session's questions run back to back, so each reads the previous one's
prefix from the cache. In real use, questions hours apart would miss the 5-minute cache. As a sensitivity outside
the verdict, the report also prices C0 with no cache hits (cache reads and writes repriced as plain input).

## Models and budget

* `claude-haiku-5-5` runs C0, C1, C3 and C3-oracle at L1 and L2.
* `claude-sonnet-5-5` runs C0 and C3 at L2 only, if the estimate allows.
* Both IDs are pinned in the PREREG. Questions use `AGENT_SETTINGS`; extraction and summaries use H4's `Settings`.

**Dev.** Haiku runs all four arms at both lengths on the three dev scripts. Sonnet runs C0, then C3, on one dev
script (s01) at L2, to measure what the test estimate needs. A rough estimate from H5's probes and the price table:
Haiku dev about USD 10 (C0 at L2 about 4.6, C3 ingestion about 3), Sonnet dev on s01 about USD 4 for C0 and USD 8 to
16 for C3. Sonnet has no long-context premium and cheap cache reads, while extraction pays for every turn, so Sonnet
C3 may cost more than Sonnet C0 at L2. Each dev run prints its estimate first; if dev's total would pass USD 25
(H4's approval threshold), the work stops for approval before that run.

**Test.** After dev, `monograph h5_1 estimate` prints the test cost split by model, arm and length, and the work
stops for the cap in `experiments/h5_1/budget.json`. If the Sonnet part takes the total above USD 40, the brief's
fallback is to run Sonnet on the core types M2 to M5 only. That trims C0's question cost but not C3's ingestion,
which is per session whatever the questions, so the estimate shows both and the choice is made then.

## Metrics

* accuracy per type, length, arm and model, with 95% bootstrap intervals (questions resampled, 10,000 draws, fixed
  seed); differences between arms are paired (the same questions);
* stale-answer rate and retracted-fact use (H5's scorer);
* for C3: extraction precision and recall, and the Pydantic and SHACL repair rounds used;
* the cost breakdown above, with the break-even;
* p50/p95 latency.

## Predictions and verdict (fixed in PREREG.md before any test run)

All on Haiku unless stated. "Informative types" are the types not marked non-informative by the ceiling rule.

* **P1, cost:** at L2, C3's cost per correct answer, ingestion amortized, is at most 0.25 of C0's (all types).
* **P2, accuracy:** at L2, C3 is not worse than C0: C3 minus C0 is at least -0.03, and the lower bound of its paired
  95% interval is at least -0.06 (informative types).
* **P3, crossover:** C0's accuracy falls by at least 0.03 from L1 to L2, while C3's falls by at most 0.01
  (informative types).
* **P4, bottleneck:** if C3-oracle minus C3 at L2 is at least 0.05 (all types), the report says extraction, not
  structure, is the bottleneck.
* **P5:** C1 has the highest stale-answer plus retracted-fact rate of the four arms at L2 (all types).
* **Ceiling rule:** a type on which C0 scores 0.97 or more at L2 on dev is marked non-informative for accuracy (P2,
  P3) in the PREREG before test. Cost (P1) is judged on all types.

Verdict: **H5.1 holds** if P1 and P2 both hold. **H5.1 fails** if P1 fails, or if C3 is more than 0.05 below C0 at
L2 (informative types); "fails" takes precedence. **Otherwise it partly holds.** P3 to P5 get their own verdicts.
Sonnet's results are reported with the same tests but do not enter the verdict.

## Stages (one commit each, every gate green)

1. This plan.
2. The bi-temporal log, query tools and mutations M25 to M27.
3. C1, C3 (with `AssertionExtraction`, schema 2.4.0) and C3-oracle with a fake client, plus the cost accounting and
   break-even.
4. Dev runs at L1 and L2, and the ceiling marks.
5. The PREREG commit with pins, then the test estimate; stop for the approved cap.
6. The test runs.
7. `monograph report h5_1` writes RESULTS.md from the JSONL alone.
8. The PR.
