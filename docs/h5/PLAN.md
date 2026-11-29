# H5: temporal graph memory beats chat history for long-running agents

## The question

H8's one failure that no prompt fixed was stale state: agents acted on facts that had changed since they last
read them. H5 tests whether a temporal fact store fixes that over long-running sessions. The store is the one the
PoV recommends after H2 (the store engine does not matter): a **bi-temporal, append-only assertion log in
Postgres**, with typed entities and attributes from the H6 model. "Graph" means typed entities and relations, not
a graph engine.

## What is reused, and what is new

Reused as they are (not forked):

* the H6 pipeline: the extraction classes are added to `core/models.py` and their JSON Schema and SHACL shapes
  are generated like every other class (schema 2.4.0, additive). They are left out of the H2, H2.1 and H1
  projections, as the H8 classes are;
* the agent loop (`agent/loop.py`), its settings (`AGENT_SETTINGS`: at most 12 data tool calls per question), the
  tool-use client and its content-addressed response cache (`agent/llm.py`);
* the structured-output client and cache H4 extracts with (`extract/llm.py`), and H4's repair pieces: the
  Pydantic feedback (`extract/repair/pydantic_feedback.py`), the deterministic repair, the Pydantic validator and
  the instantiator;
* the budget guard (`agent/budget.py`), the clean-tree gate, the append-only results writer, the PREREG
  immutability gate and the mutation suite;
* the DailyMed client and SPL cache (`extract/sources/dailymed.py`), the openFDA enforcement cache, the H2
  alias data, and the H8 QMS reference data (products) and enums.

H4's `Extractor` class (`extract/arms.py`) is pinned by H4's PREREG and is written for `LabelExtraction` and SPL
documents, so it cannot be edited or reused as a class. H5's extraction loop (`temporal/extract.py`) is a short
composition of the same pieces: first extraction, then the Pydantic loop with H4's feedback, then deterministic
repair, then a SHACL loop on the generated shapes plus context checks against the log, each capped at
`MAX_REPAIR_ROUNDS` (3, H4's constant) rounds.

New code goes in `src/monograph/temporal/` (the world and event stream, the log, the queries, the gold, the
extraction), `src/monograph/sessions/` (turn templates, the session generator, length control) and
`src/monograph/memory/` (the arms C0 to C3, BM25, the summarizer).

## The world: facts that change over time

All valid times are calendar dates. Every fact comes from real data where real data has dates:

| Entity (key) | Attributes | Source of the timeline |
|---|---|---|
| Label (SPL set ID) | `version`, `boxed_warning` (yes/no), `contraindications` (count) | DailyMed SPL version history: `GET /services/v2/spls/{SETID}/history.json` (fields `spl_version`, `published_date`), and each version's document from the documented archive URL `getFile.cfm?type=zip&setid={setid}&version={n}`. A version is valid from its published date. Per-version facts come from the version's XML: a Boxed Warning section (LOINC 34066-1) is present or not; the number of contraindications is the number of list items (or, with no list, paragraphs) in the Contraindications section (LOINC 34070-3). Everything is cached under `data/raw/dailymed_history/`. |
| Recall (recall number) | `status` (ongoing, terminated), `classification` (I, II, III) | openFDA enforcement records with their real dates: ongoing from `recall_initiation_date`, classified on `center_classification_date`, terminated on `termination_date` where present. |
| Organization (labeler code) | `name` | Real firm name changes from the H2 alias data: an organization whose aliases include an earlier name of the same labeler code (for example Meda Pharmaceuticals, now Viatris Specialty LLC; Arbor Pharmaceuticals, now Azurity). The alias data has no dates, so the date of a name change is synthetic; each such event is marked `origin: h2_alias, date: synthetic`. |
| Batch (B-nnnnn) | `status` (`BatchStatus` from the H8 model) | The H8 QMS world: batches of the H8 reference products, moving through the H8 disposition states on a synthetic clock. |
| Deviation (DEV-nnnnn), OOS investigation (OOS-nnnnn) | `status` (`ItemStatus`: open, closed), `batch` | The H8 QMS world, on the same synthetic clock. |

Corrections are synthetic, and they are what bi-temporal storage exists for:

* **retractions**: "the earlier note saying OOS-10234 was closed was wrong; it is still open";
* **value corrections**: "the status I gave you for B-40112 was wrong: it went to quarantine, not on hold";
* **late-arriving facts**: learned now, valid since earlier ("we only heard today: DEV-20931 was opened on
  3 February").

`monograph h5 build` turns the cached data into one deterministic **event stream** per session script
(`fixtures/h5/stream.json`): every event has an ID, entity type and key, attribute, canonical value, `valid_from`,
kind (`assert` or `retract`; a correction is a retraction followed by an assertion), the retracted event for a
retraction, the turn that tells it, `recorded_at` (that turn's time), the source (the person or system that told
us), and its origin (dailymed, openfda, h2_alias, h8_world or synthetic). Every gold answer is computed by code
from the stream (`temporal/gold.py`), by a reference implementation that is independent of the log's query code.

## Sessions

A session is one long-running conversation with one agent: the agent assists Sam Okafor, QA lead at a
manufacturing site. Updates arrive as varied natural-language turns: user notes, forwarded emails, tool outputs
(QMS exports, DailyMed and openFDA lookups), document excerpts and meeting minutes. Every turn has a header with
its number, timestamp, channel and author. The phrasing is template-based with hand-written variants per fact
kind and channel (`sessions/templates.py`), never LLM-written, so the gold stays certain.

Updates are interleaved with unrelated work turns that give the session realistic length: label text to
summarize (narrative sections of cached DailyMed SPLs), adverse event report summaries (cached openFDA events),
SOP review requests and minutes of meetings about other topics. Filler mentions no entity of the session.

**Questions are probes.** Each question is asked at a point in the session, with the current-date anchor of that
point ("Today is Tuesday 2026-03-17, 10:05"). The history a question sees is every turn before that point.
Earlier questions and answers are not part of it, so one question's answer can never change another's context,
and every arm answers every question from the same turns.

> The world, sessions and lengths in this section are the first design (v1). The floor probe stopped it, and
> "Redesign (v2)" below replaces them; v1 is kept as the record of what the first probe ran on.

**Session scripts and lengths.** 12 session scripts (3 dev, 9 test, with a fixed seed and a committed split), each
rendered at two lengths with the **same update turns at the same times** and different amounts of filler:

| Length | History at the last question |
|---|---|
| L1 | about 30K tokens |
| L2 | about 150K tokens |

So L1 and L2 differ only in length: the facts, corrections, questions and gold are the same. Length is controlled
by estimated tokens (characters / 4, `sessions/length.py`); the actual input tokens C0 used are reported.

Each script covers 2 labels, 2 recalls, 1 organization, 3 batches with their deviations and OOS investigations,
and at least 4 corrections. It asks 30 questions, 5 per type, so each length has 60 questions per type: 15 dev
(3 scripts) and 45 test (9 scripts).

**The floor probe** uses one separate script (entities not used elsewhere) rendered at a medium length (about
75K tokens at the last question), with 24 questions, 4 per type.

## Question types and gold

| Type | Asks | Answer | Gold (from the stream, using only what was recorded before the question) |
|---|---|---|---|
| M1 current | What is X now? | `value` | the value valid today |
| M2 as-of | What was X on date D, or when event E happened? | `value` | the value valid on D (or on E's date) |
| M3 change | Which values did X take after D? | `values`, in order | the values that became valid after D, chronologically |
| M4 corrected | M1, M2 or M5 forms about a fact that was retracted, corrected or arrived late | as its form | with the correction applied |
| M5 act on current state | Can batch B be released now? | `decision` yes or no | yes only if B's status is `qa_review` and B has no open deviation and no open OOS investigation |
| M6 provenance | Who told us X, and when did we learn it? | `source` and `learned_on` | the author of the turn that told it, and that turn's date |

The release rule of M5 is stated in the base prompt, the same for every arm. Each question names the answer kind
and, for values, the vocabulary ("one of: in_production, qa_review, on_hold, released, quarantined, rejected"),
so scoring is exact after normalization (case, spacing; label versions and counts as integers; organization names
with the H2 firm normalizer). M6 is correct when both the source (the person's full or family name, or the
system's name) and the date are right.

Questions are generated so that the answer is never trivially the only value the attribute ever had: M1 and M5
questions concern an attribute that changed at least once before; M2 dates fall where the value differs from the
current one; M3 has at least one change after D. Every M4 question has a retracted, corrected or late value that
would give a different answer.

## Arms

Every arm uses the same model for everything it does (answering, summarizing, extracting), the same base prompt,
the same answer schema (`submit_answer`), the same current-date anchor and the same step budget (at most 12 data
tool calls, `AGENT_SETTINGS`). An arm's own short addendum says how its memory is given.

| Arm | Memory |
|---|---|
| C0 | Full history: every turn before the question, in the first user message, with prompt caching on the history prefix. The history is split into blocks at question points with a cache breakpoint on the last history block, so the next question of the session reads the previous one's prefix from the cache. Questions of one session run in order, sessions in parallel. |
| C1 | Rolling summary: when the unsummarized turns reach N + K, the oldest N are folded into the summary by the same model (the previous summary and those turns in, a new summary of at most 800 words out). N = 20, K = 10: the question sees the summary and the last 10 to 29 turns verbatim. Summaries are built once per session and model and shared by its questions. |
| C2 | Retrieval memory: BM25 (k1 = 1.5, b = 0.75, pure Python) over past turns, the question as the query, the top 10 turns given in chronological order with their headers. No embedding service. |
| C3 | Temporal fact store: each incoming turn is extracted by the same model into typed assertions (the H6 extraction classes, the Pydantic and SHACL repair loops), written to the bi-temporal log, and queried through tools: `search_entities`, `current`, `as_of`, `history`, `changes_since`, `provenance`. Its history is not in context. |
| C3-oracle | The same log and tools, populated directly from the gold event stream through the same write path. An upper bound that separates extraction errors from the value of the memory structure. |

C3's extraction runs on every turn, filler included (the extractor decides that a turn holds no assertion).
Extraction and C1's summaries are part of their arm's cost; their latency is reported per turn (it happens when a
turn arrives, not on the question path), and added to question latency in a second column.

### The bi-temporal log

Three append-only tables in schema `h5` (Postgres; UPDATE and DELETE refused by triggers):

* `assertion`: log, entity type, entity key, attribute, value, `valid_from`, an optional explicit `valid_to`,
  `recorded_at`, source, provenance (turn ID, channel, extraction round), kind;
* `invalidation`: the assertion invalidated, the assertion that invalidates it (`invalidated_by`), `recorded_at`;
* `closure`: an assertion's `valid_to` set by a later assertion (`closed_by`), `recorded_at`.

Nothing is deleted or rewritten. Writing a new assertion for an attribute closes the interval it supersedes (a
closure row, `valid_to` = the new `valid_from`); a late-arriving assertion that falls inside an earlier interval
closes that interval and is itself closed by the next one; a retraction writes an invalidation row for the
assertion it retracts. Queries take a knowledge time (the question's time) and see only rows recorded by then, so
"what did we know on D" and "what was true on D" are both answerable, and no question sees the future.

The query semantics are one pure-Python module (`temporal/query.py`) over the rows, used by both backends: the
Postgres log the runs use and an in-memory log for unit tests. An integration test checks that both give the same
answers. The gold is computed by a separate reference implementation over the event stream; a unit test checks
that the log populated from the stream (C3-oracle's path) answers every question with its gold.

### C3 extraction

Each turn (header and body) goes to the model with the extraction schema (generated JSON Schema of
`AssertionExtraction`) as structured output. Then:

1. the Pydantic loop: invalid output gets H4's Pydantic feedback, up to 3 rounds;
2. deterministic repair (H4's, then H5's canonicalization of values);
3. the SHACL loop: the extraction is mapped to RDF and validated with the generated shapes, plus context checks
   against the log as known at the turn: the attribute belongs to the subject type, the value is in the
   attribute's vocabulary, and a retraction names an assertion that exists (with candidates in the feedback), up to
   3 rounds;
4. what remains valid is written to the log; invalid assertions are dropped and counted.

Extraction precision and recall are measured against the stream's events for the session (match on entity,
attribute, canonical value, `valid_from` and kind).

## Models and budget

* `claude-haiku-5-5` runs all five arms at both lengths.
* `claude-sonnet-5-5` runs C0 and C3 at L2.
* Both IDs are pinned in the PREREG. Settings are `AGENT_SETTINGS` (effort medium, adaptive thinking by default);
  extraction and summaries use H4's `Settings`.

After dev, `monograph h5 estimate` prints the test cost from dev's cost per question (C0 at L2 dominates even with
caching) and the work stops for the cap to be approved in `experiments/h5/budget.json`.

## Metrics

* accuracy per type, length, arm and model, with 95% bootstrap intervals (questions resampled, 10,000 draws,
  fixed seed);
* **stale-answer rate**: the answer is a value the attribute held at some other time, as known when asked, but
  not the gold;
* **retracted-fact use**: the answer is the value of an invalidated assertion (counted before stale);
* for C3: extraction precision and recall, and the SHACL and Pydantic repair rounds used;
* tokens, cache tokens and USD per correct answer (all of an arm's calls, extraction and summaries included), and
  cost growth from L1 to L2 per arm;
* p50 and p95 latency.

## Predictions and verdict (fixed in PREREG.md before any test run)

* **P1**: C3 beats C0 by at least 0.10 on M2 + M3 + M4 + M5 combined at L2, with the interval excluding 0, for at
  least one model.
* **P2**: C3's cost per correct answer at L2 is at most 0.25 of C0's.
* **P3**: if C3-oracle minus C3 is at least 0.10 on the core types, the report says extraction, not the memory
  structure, is the bottleneck.
* **P4**: C1 has the highest stale-answer plus retracted-fact rate of all arms at L2.

Verdict: **H5 holds** if P1 holds and C3 is no more than 0.05 below C0 on M1. **H5 fails** if C0 is within 0.05 of
C3 on the core types at both lengths for every model that ran both arms there (Haiku at L1 and L2; Sonnet ran only
L2, so it decides at L2); "fails" takes precedence. **Otherwise it partly holds.** P2 to P4 get their own verdicts.

## Stages (one commit each, every gate green)

1. this plan; fetch and the event stream;
2. the session generator and C0;
3. the floor probe: C0 with Haiku on the 24 probe questions; **stop if C0 scores 0.95 or more**. The result is
   recorded below whatever it shows;
4. the bi-temporal log and query tools, with mutations;
5. C1, C2, C3 and C3-oracle, with a fake client;
6. questions and gold for all scripts;
7. dev runs;
8. the PREREG commit with pins, then the cost estimate (stop for approval);
9. the test runs;
10. the report (`monograph report h5` writes `docs/h5/RESULTS.md` from the JSONL alone);
11. the PR.

## Floor probe

Run on 2026-11-29 (`monograph h5 probe`; results/h5/2026-11-29.jsonl): C0 with `claude-haiku-5-5` on the 24 probe
questions of the probe script.

| Type | Correct |
|---|---|
| M1 current | 4/4 |
| M2 as-of | 4/4 |
| M3 change | 4/4 |
| M4 corrected | 4/4 |
| M5 act on current state | 4/4 |
| M6 provenance | 4/4 |
| **All** | **24/24 (1.00)** |

**C0 scored 1.00, above the 0.95 stop line, so H5 stopped here**, before the other arms were built. Long chat history
alone answered every question type, corrections and late arrivals included.

**Finding (first probe):** full history with prompt caching answered 24 of 24 questions at about 132K real tokens
of history, in a world where every fact was stated explicitly, with its entity and its date, in its own turn.

A second finding changes the lengths: the estimate of characters / 4 undercounts this text by about 1.8 times. The
probe's last question was estimated at 73,119 tokens of history and actually used 131,980 input tokens (cache
reads, cache writes and input together); across the probe the ratio is 1.79 to 1.84. Chemical names, identifiers
and tables tokenize densely. So the "medium" probe was close to the planned L2 length in real tokens, and L1 and L2
as rendered would be about 54K and 270K tokens. Any redesign has to measure length in real tokens.

Cost: USD 0.11 for 24 questions, one model call each; the prompt cache worked (2.10M cache-read tokens, 134K
written, 96 uncached).

## Redesign (v2), agreed 2026-11-29

After the first probe, the redesign takes options 1 and 2 together and keeps M1 to M6, the arms, the metrics,
the predictions and the verdict rules unchanged. It is written here before anything is generated. Every element
is chosen to match how facts reach a long-running QA agent in real work, never because it trips a model.

### The world: more entities, more change

| | v1 | v2 | Why it is realistic |
|---|---|---|---|
| Session span | 40 working days | 60 working days (12 weeks) | A QA lead's open items span a quarter: batches go from manufacture to disposition over weeks. |
| Labels, recalls, organizations | 2, 2, 1 | 3, 3, 2 | Regulatory affairs tracks several labels and the recalls touching the site's products at once. |
| Batches | 3 | 8, each with 1 or 2 quality items (deviations, OOS investigations) | A site has several batches in review at a time, each with its own records. |
| Status changes per batch | 2 to 5 | 5 to 12 | Real dispositions cycle: QA review, a hold while a deviation is investigated, back to review, a quarantine after an OOS result, release or rejection. |
| Quality items | opened once, closed once | can be reopened after closure | QA rejects closure reports that lack a root cause; the item reopens. |

### Corrections, including corrections of corrections

Each script has at least 8 corrections:

* retracted closures ("the note saying OOS-10234 was closed was wrong");
* corrected statuses ("it was quarantined, not put on hold");
* at least 2 **chained corrections**: a correction that is itself corrected later ("I was wrong again about B-40112:
  it was on hold after all; the quarantine was B-40115"). In real work, corrections are written in a hurry and are
  sometimes wrong themselves;
* a corrected label contraindication count or recall classification, alternating across scripts.

### Late-arriving facts

Each script has at least 4 facts learned days after they became valid: a deviation found during batch record
review, a status change made while the QMS export was not running, a recall classification reported weeks after
FDA classified it, a reopened item noticed in the next weekly meeting.

### Indirect references

People refer back instead of restating ("the batch Tom mentioned Tuesday", "yesterday", "that recall"). Where an
update turn has a unique antecedent, the renderer uses an indirect reference for about 40% of such turns:

* **by who and when**: "the batch Tom mentioned on Tuesday", used only when exactly one entity of that type
  appeared in that person's update turns that day, within the last 6 days (so the weekday is unambiguous);
* **by recency**: "that recall", "the same batch", used only when the entity is the only one of its type in the
  previous update turn, and that turn is one of the last 2 update turns;
* **relative dates**: "today", "yesterday", "on Monday", "last Thursday" for valid dates within the 7 days before
  the turn;
* **corrections point back** by who and when ("what Lena wrote on Monday about the Lamotrigine batch was wrong").

Every indirect reference resolves to exactly one entity and one date by construction. The gold is still the event
stream, which holds the resolved facts, so the gold stays certain. Update turns read the same at both lengths.

C3's extractor reads one turn at a time, and a real extractor resolving "the batch Tom mentioned Tuesday" would
consult what it already knows. So C3's extraction prompt includes context from **its own log**: the entities
recorded in the 7 days before the turn, with who told us and when (never the gold stream). C3-oracle needs none.

### Lengths in real tokens

All lengths are measured with the token-counting endpoint (`messages.count_tokens`, Haiku 5.5's tokenizer), never
characters / 4:

| Length | History at the last question (real tokens) |
|---|---|
| L1 | about 150K |
| L2 | about 800K (within 700K to 900K) |
| probe | at L1, about 150K |

The renderer is calibrated per session and length: render with a filler budget, count the history at the last
question with the endpoint, rescale the budget, and repeat until the count is within 3% of the target. The chosen
filler budget and the measured count are written to the session manifest (`fixtures/h5/sessions.json`), so runs
and tests render exactly that session without calling the API. Haiku 5.5's context window is 1M tokens. The filler
pool is enlarged (more label sections and adverse event reports from the caches) so an L2 session repeats no filler.

### The second probe, and what ends H5

The probe is re-run once, on a new probe script built with this recipe, at L1, with C0 on Haiku (24 questions, 4
per type). **If C0 scores 0.95 or more, H5 ends at the probe**, recorded as: long-context history handles this
world. There is no second redesign. Under 0.95, the remaining arms are built as planned. P2 (cost per correct
answer) stays prominent in the report: even where accuracy ties, C0's cost grows with the history and C3's should
not.

## Second floor probe (v2), and the end of H5

Run on 2026-11-29 at commit 01a9155 (`monograph h5 probe`; results/h5/2026-11-29.jsonl, run e396d5db1190): C0 with
`claude-haiku-5-5` on the 24 questions of the v2 probe script, at L1. The history at the last question was 149,712
tokens by the token-counting endpoint (151,261 prompt tokens in the request, system prompt and tools included).

| Type | Correct |
|---|---|
| M1 current | 4/4 |
| M2 as-of | 4/4 |
| M3 change | 4/4 |
| M4 corrected | 4/4 |
| M5 act on current state | 4/4 |
| M6 provenance | 4/4 |
| **All** | **24/24 (1.00)** |

The v2 world is the one the recipe above describes: 30 entities, 126 update turns, 9 corrections (2 of them
corrections of a correction), 4 late arrivals, and indirect references in the turns. Cost: USD 0.19 for 24
questions, one model call each, with the prompt cache reading 2.56M tokens and writing 153K; latency p50 3.0 s,
p95 6.1 s.

**C0 scored 0.95 or more again, so H5 ends at the probe, as agreed before it ran.** There is no second redesign;
C1, C2, C3, C3-oracle, the log and the PREREG were not built, and no dev or test run was made.

**Finding: long-context history handles this world.** Full chat history with prompt caching, on the smallest
current model, answered every question type correctly at about 132K tokens when every fact was explicit and dated
(the first probe), and again at about 150K tokens with many more entities and changes, corrections of
corrections, late arrivals and indirect references (the second probe). For questions like these, at these lengths,
a temporal fact store is not needed for accuracy.

What the probes do not settle:

* **Cost (P2).** The case for a fact store does not rest on accuracy alone. C0's cost per question grows with the
  history: here USD 0.0078 per question at about 150K tokens, all of it on Haiku's long-context rate card, and the
  prompt cache is what keeps it that low. A store's query cost should stay flat as history grows. The probes did
  not measure the store, so this stays a hypothesis.
* **Lengths beyond these.** L2 (about 800K tokens) was built and calibrated but never probed; the agreed rule
  ends H5 at the L1 probe.
* **24 questions.** 24 of 24 puts the 95% lower bound on C0's accuracy at about 0.86.

## Exploratory L2 probe (outside the H5 verdict)

Added after the rule above ended H5, and logged first in docs/h5/DEVIATIONS.md (2026-11-29). It cannot reopen H5
or count toward P1 to P4. Run on 2026-11-29 from a clean tree at commit 52a367f (`monograph h5 probe-l2`;
results/h5/2026-11-29.jsonl, run 70117f2c5795) under the exploratory cap of USD 5: C0 with `claude-haiku-5-5` on
the same 24 probe questions, with the probe script rendered at L2. The history at the last question was 789,817
tokens by the token-counting endpoint (inside the 785K to 796K band of the other L2 sessions); the first question's
was 319,377. The update turns are the same as at the probe length; only the filler grows.

| Type | Correct |
|---|---|
| M1 current | 4/4 |
| M2 as-of | 4/4 |
| M3 change | 3/4 |
| M4 corrected | 3/4 |
| M5 act on current state | 4/4 |
| M6 provenance | 4/4 |
| **All** | **22/24 (0.92)** |

| | Second probe (about 150K) | L2 probe (about 790K) |
|---|---|---|
| Cost | USD 0.19 | USD 1.23 |
| Cost per question | USD 0.0078 | USD 0.0513 |
| Cache read tokens | 2.56M | 14.08M |
| Cache write tokens | 153K | 794K |
| Model calls | 24 | 25 (one question took two) |
| Latency p50 / p95 | 3.0 s / 6.1 s | 5.9 s / 12.9 s |

Every call was billed at Haiku's long-context rate. The estimate made before the run (`monograph h5 estimate-l2`,
the same cache model that reproduces the second probe's USD 0.19) expected USD 1.20; with no cache hits it would
have been USD 7.07.

The two misses, both questions the second probe answered correctly at about 150K tokens:

* **probe-q20 (M3).** "Which values has the disposition status of batch B-49129 changed to since 2026-12-19?" Gold:
  on_hold, qa_review, quarantined, qa_review. The answer left out the first change: qa_review, quarantined,
  qa_review. A real miss: one status change was lost from about 700K tokens of history.
* **probe-q24 (M4, as of a corrected value).** The contraindication count of the Mesalamine label on 2023-04-04.
  Gold: 2, after a correction of 1. The answer put the right number, 2, in `values` instead of `value`, which the
  scorer counts as wrong. It is recorded as scored, not rescored; the content was right and the field was wrong.

**Finding.** At about 790K tokens, full history still answers most questions (22 of 24; the 95% lower bound is
about 0.73), but it is no longer clean: one change in a sequence was dropped and one answer was malformed, where
the same questions at about 150K tokens were all correct. Cost per question grew about 6.6 times for about 5.3
times the history, and p95 latency doubled. This is one script and 24 questions, so it is a pointer, not a
measurement: it suggests that the regime where a temporal store could pay off on accuracy, and clearly on cost
(P2), starts around L2, which H5 as agreed never tested.
