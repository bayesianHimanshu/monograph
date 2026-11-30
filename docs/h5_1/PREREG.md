# H5.1 pre-registration

Committed after dev and before the first test run. `monograph h5_1 run --split test` refuses to start unless
every pin below matches its sha256 and the executing code, fixtures and generated artifacts equal their pins,
and only from a clean tree under the approved cap. This file is never edited; a departure is a new entry in
`docs/h5_1/DEVIATIONS.md`, and both the original and the changed results are reported.

## Hypothesis

**At long horizons, a temporal fact store matches full chat history on accuracy at a fraction of the cost.**
Cost is primary. The design is `docs/h5_1/PLAN.md`; this file fixes what the test run tests.

## Data

H5's v2 world, event stream, questions and calibrated sessions, unchanged and pinned below. Test is the nine
scripts s04 to s12, 30 questions each (5 per type M1 to M6), 270 questions per length; L1 is about 150K real
tokens of history at the last question and L2 about 790K, measured with the token-counting endpoint. The
probe script's questions are not spent. Dev (s01 to s03, 90 questions per length) has run; its results are
below and are not part of the verdict.

### Answer balance

The most common gold answer per type, the accuracy a constant answer would get:

| Split | Type | Questions | Most common answer | Count | Share |
|---|---|---|---|---|---|
| dev | M1 | 15 | `closed` | 6 | 0.40 |
| dev | M2 | 15 | `open` | 4 | 0.27 |
| dev | M3 | 15 | `closed` | 4 | 0.27 |
| dev | M4 | 15 | `open` | 6 | 0.40 |
| dev | M5 | 15 | `yes` | 9 | 0.60 |
| dev | M6 | 15 | `Lena Park` | 3 | 0.20 |
| test | M1 | 45 | `closed` | 16 | 0.36 |
| test | M2 | 45 | `open` | 15 | 0.33 |
| test | M3 | 45 | `closed` | 15 | 0.33 |
| test | M4 | 45 | `open` | 20 | 0.44 |
| test | M5 | 45 | `yes` | 27 | 0.60 |
| test | M6 | 45 | `Lena Park` | 8 | 0.18 |

No type was rebalanced. M5 (a yes or no decision) is the least balanced on test; a constant answer would
score its share above, so M5 accuracy is read against that share, not against 0.5.

## Configurations

Model: `claude-haiku-5-5` for everything an arm does (answering, summarizing, extracting). Test runs
Haiku only: Sonnet's measured test estimate (USD 75.44 for C0 and C3 at L2) took the total past USD 40, and
Himanshu chose Haiku only on 2026-11-30 (`docs/h5_1/DEVIATIONS.md`). Sonnet's dev results on s01 are
reported as dev evidence.

| Arm | Memory | Lengths |
|---|---|---|
| C0 | every turn before the question in the first message, cache breakpoint on the history | L1, L2 |
| C1 | rolling summary, N = 20, K = 10, at most 800 words (3 length-feedback rounds, then cut), plus the unsummarized turns verbatim | L1, L2 |
| C3 | bi-temporal append-only log populated by extraction of every turn (Pydantic loop, deterministic repair, SHACL and context loop, 3 rounds each), tools current, as_of, history, changes_since, provenance, plus the last 10 turns verbatim | L1, L2 |
| C3-oracle | the same log, tools and recent turns, populated from the gold stream | L1, L2 |

Answering: at most 12 tool calls and 16 turns per question, `max_tokens` 8000, effort medium, thinking adaptive (default; not sent). Extraction and summaries: `max_tokens` 16000, effort medium, thinking adaptive (default; not sent). Prompt versions: base v1, C0 v1, C1 v2, C3 v2, C3-oracle v2. All pinned in `experiments/h5_1/frozen/settings.json`.

## Cost accounting

Every call is priced on its own usage at the real rates, with cache writes and reads and Haiku's long-context
rate above 100K prompt tokens. C3 pays for extracting every turn and C1 for its summaries, charged to the
session. Reported: tokens, USD, cost per session, cost per correct answer with ingestion amortized, the
break-even questions per session n* = ingestion / (C0's cost per question - C3's), and p50/p95 latency.
Sensitivities outside the verdict: C3 counted over update turns only, and C0 with no cache hits.

## Ceiling marks

Types on which C0 scored 0.97 or more at L2 on dev, non-informative for accuracy (P2, P3): **M1, M2, M4, M6**. P2 and P3 therefore use **M3, M5** (90 test questions per configuration). P1, P4 and P5 use all types.

## Predictions

All on Haiku, test split.

* **P1, cost:** at L2, C3's cost per correct answer, ingestion amortized, is at most 0.25 of C0's (all
  types).
* **P2, accuracy:** at L2, C3 is not worse than C0: C3 minus C0 is at least -0.03, and the lower bound of its
  paired 95% interval is at least -0.06 (informative types).
* **P3, crossover:** C0's accuracy falls by at least 0.03 from L1 to L2, while C3's falls by at most 0.01
  (informative types).
* **P4, bottleneck:** if C3-oracle minus C3 at L2 is at least 0.05 (all types), the report says extraction,
  not structure, is the bottleneck.
* **P5:** C1 has the highest stale-answer plus retracted-fact rate of the four arms at L2 (all types; a tie
  is not highest).

Intervals: questions resampled, 10,000 draws, seed 20261129; differences paired on the same questions.

## Verdict

**H5.1 holds** if P1 and P2 both hold. **H5.1 fails** if P1 fails, or if C3 is more than 0.05 below C0 at
L2 (informative types); "fails" takes precedence. **Otherwise it partly holds.** P3 to P5 get their own
verdicts.

The report (`monograph report h5_1`, written to `docs/h5_1/RESULTS.md` from the results JSONL alone) also
gives extraction precision and recall (written assertions against the stream's events, per turn, on entity,
attribute, canonical value, valid-from date and kind) and two worked examples per core type M2 to M5, the
first two of each type in question-ID order.

## Dev results (not part of the verdict)

| Model | Arm | Length | Sessions | Questions | Accuracy (95% interval) | USD | USD per correct |
|---|---|---|---|---|---|---|---|
| claude-haiku-5-5 | C0 | L1 | 3 | 90 | 0.978 [0.944, 1.000] | 0.62 | 0.0070 |
| claude-haiku-5-5 | C0 | L2 | 3 | 90 | 0.967 [0.922, 1.000] | 4.16 | 0.0478 |
| claude-haiku-5-5 | C1 | L1 | 3 | 90 | 0.756 [0.667, 0.844] | 0.96 | 0.0141 |
| claude-haiku-5-5 | C1 | L2 | 3 | 90 | 0.578 [0.478, 0.678] | 4.12 | 0.0793 |
| claude-haiku-5-5 | C3 | L1 | 3 | 90 | 0.956 [0.911, 0.989] | 0.45 | 0.0052 |
| claude-haiku-5-5 | C3 | L2 | 3 | 90 | 0.956 [0.911, 0.989] | 1.08 | 0.0125 |
| claude-haiku-5-5 | C3-oracle | L1 | 3 | 90 | 1.000 [1.000, 1.000] | 0.07 | 0.0008 |
| claude-haiku-5-5 | C3-oracle | L2 | 3 | 90 | 1.000 [1.000, 1.000] | 0.08 | 0.0009 |
| claude-sonnet-5-5 | C0 | L2 | 1 | 30 | 0.967 [0.900, 1.000] | 3.75 | 0.1294 |
| claude-sonnet-5-5 | C3 | L2 | 1 | 30 | 1.000 [1.000, 1.000] | 4.61 | 0.1536 |

Dev spend USD 19.90. On dev, C3's cost per correct answer at L2 was 0.262 of C0's, just above P1's 0.25;
P1 is kept as the brief states it.

## Budget

Test estimate, measured from dev and scaled to test's turns and questions: USD 34.72 (Haiku,
all four arms at L1 and L2). Approved cap: USD 40.00, Himanshu, 2026-11-30, in
experiments/h5_1/budget.json. A run stops at the cap.

## Pins

| Pinned file | sha256 |
|---|---|
| `experiments/h5_1/frozen/c3_tools.json` | `1cd4961645bcf4e27bf0fde2e842e852c4dee6dc4370d60da8855394a64c8e21` |
| `experiments/h5_1/frozen/code/src/monograph/agent/budget.py` | `9d07e09f2de0557371c369b3e35e209b734307b8b5b0f9fabf9c59d7d22e82c6` |
| `experiments/h5_1/frozen/code/src/monograph/agent/llm.py` | `07ee36e167fbd051ec797e2966c4da1ec91d7d7bcd45de1d2304a9b46ba89bd6` |
| `experiments/h5_1/frozen/code/src/monograph/agent/loop.py` | `3c32faff73162053856815f48221697fb8a270c10c3bda511721724f51380697` |
| `experiments/h5_1/frozen/code/src/monograph/extract/llm.py` | `2b3c52597f22557831adb62e6e266f3644a70e1ce31dd7c508541bde23bde754` |
| `experiments/h5_1/frozen/code/src/monograph/extract/pricing.py` | `04fbd31d27fe915f14a45638bb36e225fa35cb215c290753173cee5ed4789682` |
| `experiments/h5_1/frozen/code/src/monograph/h5/data.py` | `73efadc6a4491d2b60a022ee56e9106328285f7ecf05ad1b167e838a8b5a3ed8` |
| `experiments/h5_1/frozen/code/src/monograph/h5/run.py` | `03bf0138b33e3231f462d17b34566800277b8855bcc9e5a73b1c45e9465c9ae2` |
| `experiments/h5_1/frozen/code/src/monograph/h5/score.py` | `9e65465d2ca75724547e26668faf4d15478fad4310d1a2e45c11b4fec24161f6` |
| `experiments/h5_1/frozen/code/src/monograph/h5_1/analysis.py` | `393729b429b1c9d2569f5eb838ebd5042af41eb9f03a8b05f90c3ed97b33a4ec` |
| `experiments/h5_1/frozen/code/src/monograph/h5_1/budget_llm.py` | `55ab2b1be5cebb1024566f939c365d33e573ef024d98db3816139aa6d2734fb9` |
| `experiments/h5_1/frozen/code/src/monograph/h5_1/cli.py` | `70fd8851c510cbd18d3019181f0b044aad795e48947681c37e3e40c5229445d4` |
| `experiments/h5_1/frozen/code/src/monograph/h5_1/cost.py` | `939a9164965c8fe17d57465f1da648255ed5285e5a16c1ba8d372d3c1ec89d15` |
| `experiments/h5_1/frozen/code/src/monograph/h5_1/pins.py` | `68bafa750a3b28b2e42bfd08ba610a16d11b25083d74af5273e14925945b00cd` |
| `experiments/h5_1/frozen/code/src/monograph/h5_1/report.py` | `caf58135d679327a747f60c3b0457ae86dbf4882bfd10e2f76e82aafd1210a8f` |
| `experiments/h5_1/frozen/code/src/monograph/h5_1/score.py` | `0f5a5c48118d943520880bbdaa6da7c050cebaa618f2a9be2b46919518501563` |
| `experiments/h5_1/frozen/code/src/monograph/memory/answer.py` | `3ff59837725b7c38058aaa4c41a23573cf2137a15a920c73f115929fe66f626c` |
| `experiments/h5_1/frozen/code/src/monograph/memory/c0.py` | `37306ca6b604b9c28a65a061d6f0f54628b8bec37e6cfec2c3d6d66b1982ed5f` |
| `experiments/h5_1/frozen/code/src/monograph/memory/c1.py` | `9efcac6765ffc6842ec311107f8246d46d663a512e8d563b317a610b0952e977` |
| `experiments/h5_1/frozen/code/src/monograph/memory/c3.py` | `593a1e74d1a4525cb7ebf48e0326e601b1d6ce91f6749c53d2efcd25cacfc6ed` |
| `experiments/h5_1/frozen/code/src/monograph/memory/prompts/arm_C0_v1.md` | `d1463f9247b08575904f011cab60df0405833d9e7e2564cfe2d5199e7190c56e` |
| `experiments/h5_1/frozen/code/src/monograph/memory/prompts/arm_C1_v2.md` | `11f66d730f1094b3764a402f399afb5d1c38681b266b7b7407b210a89fc2964f` |
| `experiments/h5_1/frozen/code/src/monograph/memory/prompts/arm_C3_v2.md` | `2e79852d549d2820a0cad2c9ee62865c64959349c3ff59402bc4883d96c6b560` |
| `experiments/h5_1/frozen/code/src/monograph/memory/prompts/base_v1.md` | `330fe3ff861bcdb99c132dfda288d91c9ab931b196b1f1edc0b08ba049a19fa2` |
| `experiments/h5_1/frozen/code/src/monograph/memory/prompts/summarize_v1.md` | `6b9a9534acf21367c06e7604cedebc510cf1f4ae0caf16cfba377eee601b7f22` |
| `experiments/h5_1/frozen/code/src/monograph/sessions/generate.py` | `950510fde83a8a178bf6900d0a626d90999c064863744832a2acdb889b2786e3` |
| `experiments/h5_1/frozen/code/src/monograph/sessions/templates.py` | `54acf171d12c088245986d8b23206a34500d2fe8511b7a5d943da872b6edc858` |
| `experiments/h5_1/frozen/code/src/monograph/temporal/events.py` | `99adc0f7b2e1b1911678e5faf273e62a425e7c91125a2b6adccd57657f509308` |
| `experiments/h5_1/frozen/code/src/monograph/temporal/extract.py` | `9854e73f8339568b54d6eeb2105cba3cec4561b252359c108e3b9a500e4f0bcc` |
| `experiments/h5_1/frozen/code/src/monograph/temporal/gold.py` | `5e6ec0339e49e1e13ad5251e1dd6fb24d4c81ab979c955a0bbced9b9ae7e62d0` |
| `experiments/h5_1/frozen/code/src/monograph/temporal/ingest.py` | `a3911ad2c535f2e58d4436dae33596a374822d3ce00855fd4847f176296287ac` |
| `experiments/h5_1/frozen/code/src/monograph/temporal/log.py` | `30a1867e6e00de76142230ee116a72ed69241aff43de8de56218ddcd3ccd8a57` |
| `experiments/h5_1/frozen/code/src/monograph/temporal/prompts/extract_v1.md` | `9aae0135c59416b2f92c544dfe70688617e5af7b7c358952a130e28d009fd22f` |
| `experiments/h5_1/frozen/code/src/monograph/temporal/query.py` | `5b99f91880e08da1c2392852f48ae2f876f2810ab157f98839fb7c86f41a74b1` |
| `experiments/h5_1/frozen/code/src/monograph/temporal/questions.py` | `cdcc90f4c169afb58f3f038b739f31be9edd1e405012432058365946082b5fe8` |
| `experiments/h5_1/frozen/code/src/monograph/temporal/stream.py` | `f5ab7560a59ee5a974cbef9f5370d7ecc6591a645bb4f6da8e41d32895c1ee9b` |
| `experiments/h5_1/frozen/code/src/monograph/temporal/tools.py` | `3f7c9bec20fe3a73dc2cd36df9ec47b385a5799dd38bfa897bf86defa546f7eb` |
| `experiments/h5_1/frozen/filler.json` | `352788fb8926263c4db7574c49970af32142dcd1f24acc6e300918496f631f21` |
| `experiments/h5_1/frozen/monograph.h5_1.extraction.schema.json` | `cf97a066e3042bae036e693d261b6ff0e24a915e497926c5fc3ee42658b96c52` |
| `experiments/h5_1/frozen/monograph.shapes.ttl` | `eb28f8fce3356fee07e0d5333cccad11a881d953adadfc335f6265c0bfc045dc` |
| `experiments/h5_1/frozen/questions.json` | `7680b5396635138fbd26648ddef1278a241e7c26d587c4d8ec4821df3bc5c5bd` |
| `experiments/h5_1/frozen/sessions.json` | `eeb17dddb60eb93d9777440d60e9e0f6cd1284b6c88075647bfd235cf7ceeeb9` |
| `experiments/h5_1/frozen/settings.json` | `d09ba6f4f084482c61217f4f5cd7ace24a1e53a544fd4ac755a930ab19f1a0c6` |
| `experiments/h5_1/frozen/stream.json` | `9d1c471f5fd93b421ed1580cfa6d7ae3d3c6bfd3a1f05675ed9533299e53ffc7` |
| `experiments/h5_1/frozen/world.json` | `0c87b7f107614b73a79630890dcf5d9ad169e7c80dad9e09a93836742faf5cdf` |
