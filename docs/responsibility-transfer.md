# QueRyu responsibility transfer gates

This records the migration in [QueRyu #97](https://github.com/myon-bioinformatics/QueRyu/issues/97). A transfer is complete when the recipient and the existing consumers work from the new owner and the old implementation has been removed. Publishing a second implementation is not a completed transfer.

## Verified current boundary

- [`queryulib/graph_query.py`](../queryulib/graph_query.py) keeps explicit Cypher and SPARQL query construction and execution in QueRyu. General graph building, slicing, masking, perturbation, display, and numeric vector indexing are owned by [ONTO's knowledgegraph.py](https://github.com/myon-bioinformatics/ONTO/blob/main/ontolib/knowledgegraph.py). The generic expected-link audit is owned by [the parent repository's mottainai.py](https://github.com/myon-bioinformatics/myon-bioinformatics/blob/main/tools/mottainai.py).
- [Binary acquisition](binary-acquisition.md) and the existing HTML snapshot contract retain QueRyu's polite HTTP transport, original bytes, SHA-256 verification, versioned acquisition history, and offline replay. CaChereCyCle's separately selected published assets must not replace raw acquisition receipts.

## Remaining transfers

| Surface | Transfer boundary | Removal gate |
| --- | --- | --- |
| [Deterministic query and answer](../queryulib/ask.py) | Move the domain grammar and projection of pre-judged evidence to the domain owner. This is not a model or MCP client. | Migrate [Aoi feedback](https://github.com/myon-bioinformatics/Aoi/blob/main/research_loop/feedback.py), [NagoyAction's inbox](https://github.com/myon-bioinformatics/Aoi/blob/main/nagoyaction/nagoyalib/inbox.py), and DRAgoWing callers/fixtures first. Verify parsed forms, unread spans, answer output, unknown queries, and freshness-manifest code paths from pinned inputs. |
| [Suggestion index](../queryulib/suggest.py) | Reuse ONTO's generic vector operations only to the extent they match the existing retrieval contract. Keep domain labels and thresholds with the caller. | Compare float and binary modes on the saved Aoi holdouts: ordered top-k, explicit-ID selection, below/above-threshold cases, empty/no-token queries, index bytes, build time, and query time. ONTO's lexical index is not a drop-in replacement for centered SVD or its packed-sign rankings. |
| [Acquisition cache](../queryu.py) and [answer bank](../queryulib/bank.py) | Separate generic verified-storage primitives from QueRyu's HTTP and capture provenance; move the cycle/result/code fingerprint with deterministic answers. | Run BlueProbe's v1 HTML-snapshot consumer and [the standalone entry](../queryu.py) copied byte-for-byte, including SHA mismatch rejection, 304 history, offline replay, snapshot identity and stale-bank rejection. Do not send private source data to the public asset store. |
| [Emoji names](../emoji_names.toon) | Make CaChereCyCle the owner of the selected shared table only after its source provenance and license are retained. | Verify a digest-pinned `queryu.emoji-names/1` table can be used offline by [xprobe](https://github.com/myon-bioinformatics/xprobe/blob/main/xprobe.py), its BrowserTestKit snapshot, and QueRyu's standalone consumer. No required network access at import and no duplicate producer. |

Use a recipient change first, then pinned consumer changes and parity evidence, then remove the old authoritative implementation. Aoi's subtree and vendor/source checks must continue to pass. Reuse existing CI and avoid introducing runtime dependencies solely for the transition.

## Retention check: existing ID-suggestion index

One local run compared QueRyu's vendored `numpy_min` LAPACK backend (rank 32, the existing test baseline) with ONTO's unchanged lexical defaults (`keep=48`, character 2- and 3-grams). Inputs: QueRyu `aeb377443d1be4d97fbc3786440f36404c24014f` [35 labeled questions](../tests/fixtures/id_suggest_questions.jsonl), ONTO `9fd767ff5cf8a12ad0092c3ea15de4245b0ab812`, and Aoi `b57a71cc178dbc145bd0eb81a52c2225ea026b5a` cycle c001 `outputs` (145 indexed proposition/set IDs).

| Ranking | Top-1 / top-5 (14 eligible paraphrases) | Build | Median query |
| --- | --- | --- | --- |
| QueRyu SVD float | 7 / 14 | 1.875 s (shared SVD build) | 9.59 ms |
| QueRyu SVD binary | 4 / 14 | same build | 10.93 ms |
| ONTO lexical | 8 / 13 | 0.032 s | 0.43 ms |

There are 23 plain paraphrases, but the expected IDs for 9 do not exist in this fixed source snapshot; this affects all three rankings. On the full 23, top-5 is 14, 14, and 13 respectively. ONTO newly loses **E25** from the top five. The all-unmatched probe returned no ONTO candidates, while legacy ranking returned a list. Explicit-ID selection still belongs to `suggest.written_id` (4/4 on this fixture), not either ranking. Do not reuse the existing SVD score threshold for lexical scores. The ONTO serializable index was 163,584 UTF-8 JSON bytes; legacy float/binary figures 18,560/1,288 cover only projected document vectors, not their projection or dictionary, and are not directly comparable. Times are single-host observations, not a steady-state performance guarantee.

Historical reproduction only: use the exact three commits listed above. The current lexical caller imports `ontolib.knowledgegraph` from the ONTO checkout root; the old flat path below is not a current supported entry.

```sh
PYTHONPATH=".:../ONTO" python -B - <<'PY'
import json
from pathlib import Path
import knowledgegraph as kg
from queryulib import suggest

docs = suggest.load_docs(Path("../Aoi/cycles/c001-chunichi/outputs"))
cases = [json.loads(line) for line in
         Path("tests/fixtures/id_suggest_questions.jsonl").read_text().splitlines()
         if line.strip()]
ids = set(dict(docs))
eligible = [case for case in cases
            if case["type"] == "paraphrase" and case["expect"] in ids]
svd = suggest.Index(docs, dim=32)
lexical = kg.vector_index(dict(docs))
rankers = {
    "SVD float": lambda query: svd.query(query, "float", 5),
    "SVD binary": lambda query: svd.query(query, "binary", 5),
    "ONTO lexical": lambda query: kg.search(lexical, query, k=5),
}
for name, rank in rankers.items():
    ranked = [(case["expect"], [key for key, _ in rank(case["q"])])
              for case in eligible]
    print(name, sum(keys[:1] == [wanted] for wanted, keys in ranked),
          sum(wanted in keys for wanted, keys in ranked), len(ranked))
PY
```

**Decision:** retain the current ID-suggestion backend. A narrower future transfer can move only storage or math that reproduces ranking and score behavior, or use the lexical engine in a separately calibrated mode without removing the old path.


## E25 diagnostic and parameter comparison (follow-up to #99)

The missed **E25** is present in the fixed Aoi c001 snapshot. Its long repeated
machine-readable conditions (such as `run_balance_t`, `rf_state2`, and
`pbar_gap`) dominate the highest-weight TF-IDF grams. With ONTO's default
`keep=48`, **zero** of the 48 stored E25 grams overlap the query. The first
overlapping gram is ranked **79th** by document weight. This is a generic
feature-truncation problem, not an absent ID or an E25-specific parser bug.

The same 145 indexed documents and original 35 questions were processed with
the ONTO `text_grams` / `vector_index` / `search` algorithm. The following
figures are a JavaScript cross-check of that Python algorithm (the original
`keep=48` index reproduces the published 163,584-byte JSON size exactly).
**Python timings and full SVD payload sizes are supplied by the separately
pinned CI job; do not treat these cross-check timings as Python measurements.**

| ONTO lexical | Top-1 / Top-5 (14 comparable) | E25 | Complete compact UTF-8 index JSON |
| --- | --- | --- | ---: |
| keep=48, sizes=(2,3) | 8 / 13 | no positive-score result | 163,584 bytes |
| keep=64, sizes=(2,3) | 11 / 13 | no positive-score result | 204,865 bytes |
| keep=96, sizes=(2,3) | 11 / 13 | #6 | 279,379 bytes |
| **keep=128, sizes=(2,3)** | **11 / 14** | **#2** | **340,752 bytes** |
| keep=192, sizes=(2,3) | 11 / 14 | #2 | 397,298 bytes |
| keep=48, sizes=(1,2,3) | 8 / 13 | no positive-score result | 162,265 bytes |
| keep=96, sizes=(1,2,3) | 11 / 13 | #13 | 279,088 bytes |
| keep=192, sizes=(1,2,3) | 11 / 14 | #2 | 450,148 bytes |

The 9 paraphrase targets missing from the snapshot must be recorded separately
from a retrieval miss; explicit ID selection remains 4/4 and does not need the
lexical index. An entirely unmatched query should produce zero ONTO candidates.
Most natural out-of-scope questions may still share vocabulary and yield
**unconfirmed candidates**; they must not be silently treated as an answer.
No SVD similarity threshold is transferable to lexical scores.

**Candidate:** keep the ONTO defaults unchanged for its other consumers; if
a QueRyu lexical mode is introduced, start with explicit `keep=128,
sizes=(2,3)` and measure it on future held-out cases. This is a candidate, not
an approved migration: 340,752 vs 163,584 bytes is about 2.08x for ONTO,
and 35 hand-written cases cannot establish out-of-sample quality.

To reproduce independently, run the
[evaluation workflow (Aoi / ONTO / NagoyAction main)](../.github/workflows/id-transfer-evaluation.yml)
or, with Aoi and ONTO at the commits above:

```sh
python -S -m unittest discover -s tests -p 'test_id_transfer.py' -v
AOI_ID_TRANSFER_RESULTS=.test-deps/aoi-retention/cycles/c001-chunichi/outputs \
  python -S -m unittest discover -s tests -p 'test_id_transfer.py' -v
python -S scripts/evaluate_id_transfer.py --verify-inputs --assert-gate \
  --aoi-root .test-deps/aoi-retention --onto-root .test-deps/onto-retention \
  --results .test-deps/aoi-retention/cycles/c001-chunichi/outputs \
  --output reports/id-transfer.json
```

The report includes all 35 cases, 14 eligible paraphrases, Top-1/Top-5,
nonexistent IDs, negative probes, build/query times, ONTO's complete UTF-8
index, and a separate **full SVD array-plus-vocabulary estimate** (projection,
centering, IDF and document arrays, not just projected vectors).
The formats and memory accounting are deliberately labeled non-equivalent.
The CI job checks source SHAs, preserves JSON as an artifact, and fails if any
previously found Top-5 ID is lost, the SVD reference is not matched, or explicit
ID / empty-probe invariants break.

**#97 gate:** leave `queryulib/suggest.py` and its float/binary SVD intact. First
obtain Python CI evidence, exercise actual Aoi/standalone consumers and
threshold/no-answer behavior on separate holdouts, then decide whether a
lexical mode can be adopted. No E25 special cases, new libraries, or additional
retrieval engine are justified.

## Opt-in candidate on the fixed c001 corpus

QueRyu can now request ONTO's existing `vector_index` and `search` via
`queryulib/suggest.py --mode lexical`. The caller uses character bigrams and
`keep=128`. The index can be supplied to `suggest(..., mode="lexical", index=index)`
for repeated queries. The normal entry point still uses SVD float. To inspect
the candidates with the pinned ONTO checkout, use the following command from QueRyu.
The deliberately high threshold keeps lexical suggestions unconfirmed for this inspection.

```sh
PYTHONPATH=.test-deps/onto-retention python -S queryulib/suggest.py \
  '真ん中のます目か線の近くで、その年の高さに点の差で届かず点の差より負けた式の判例' \
  --mode lexical --threshold 1.1 --results .test-deps/aoi-retention/cycles/c001-chunichi/outputs
```

Measured with CPython 3.15.2 and the vendored LAPACK-backed SVD on the pinned
145 documents and 35 original questions. Each of three processes ran the
pinned `scripts/evaluate_id_transfer.py` command with `--repeats 5`. Build is the median of three
builds. Search is the median of the three per-process medians, each covering
175 calls to the ranker with a ready index (including explicit and negative
questions). CLI startup, parsing the corpus and serializing indexes are outside
these timings. Ranking counts use the 14 plain paraphrases with a target.

| Mode | Top-1 / Top-5 | E25 rank | Build (s) | Search (ms) | Complete payload (bytes) |
| --- | ---: | ---: | ---: | ---: | ---: |
| SVD float, rank 32 | 7 / 14 | 5 | 1.39186 | 8.4864 | 523,579 (shared) |
| SVD binary, rank 32 | 4 / 14 | 3 | same build | 10.3380 | same index |
| 2,3-grams, keep 48 | 8 / 13 | no hit | 0.02524 | 0.3641 | 163,584 |
| 2,3-grams, keep 96 | 11 / 13 | 6 | 0.03366 | 0.7348 | 279,379 |
| 2,3-grams, keep 128 | 11 / 14 | 2 | 0.03076 | 0.8834 | 340,752 |
| 1,2,3-grams, keep 128 | 11 / 14 | 4 | 0.03728 | 0.9912 | 345,315 |
| 2-grams, keep 48 | 11 / 13 | 12 | 0.01778 | 0.3918 | 128,395 |
| 2-grams, keep 64 | 11 / 14 | 3 | 0.01707 | 0.5044 | 159,450 |
| **2-grams, keep 128** | **11 / 14** | **2** | **0.01810** | **0.6714** | **208,016** |

ONTO sizes measure the complete compact UTF-8 JSON. The shared SVD estimate
includes all seven resident array payloads (478,488 bytes) and UTF-8 ID and
vocabulary metadata (45,091 bytes). Neither measure includes Python object
overhead. The JSON evidence records the top five IDs and scores for each
original question in each mode.

With the original grams, keeping 78 features gives E25 zero overlapping grams.
Keeping 79 admits the first one, `点の差`. Bigrams at keep 128 retain 27 shared
features. E24 still ranks first for the E25 paraphrase. Of the other 13 plain
paraphrases, P4, P9 and P46 move from second to first relative to ONTO defaults,
and the other ten keep their positions. Comparing with SVD float, P106 and
P112 move from first to second.

The nine missing paraphrase targets each return five other candidates, giving
14 top-five hits across all 23 plain paraphrases. Six of the seven out-of-scope
questions also return candidates. Empty input and the unmatched emoji probe
return none. The four explicit-ID requests select the written ID, including
P117 and P121 with `known=False`. The separate mixed-mention case names E25
but expects E26. With bigrams it ranks E26 ninth at keep 64 and third at keep
128 when the full question is searched. The existing `similar_candidates`
path strips the mentioned ID and ranks E26 seventh at keep 128 (outside its
default five). The explicit-selection path returns the written E25.

For #97 this supports opt-in candidate retrieval on this snapshot. Production
consumer migration still needs independent holdouts and a caller-specific
threshold or abstention evaluation, especially for missing targets and
mixed-ID questions. SVD float and binary remain available.


### Synthetic missing-target stress test

The pinned evaluator also repeats the candidate-only `2-gram, keep=128`
index for **each of the 14 comparable paraphrases**, removing that question's
existing target before rebuilding. `missing_target_ablation` records the
resulting top-five IDs and scores, including how often a different ID is still
suggested. The regression test confirms that these candidates remain
**unconfirmed**, even when text overlaps an unrelated surviving document.

This is an ablation of the **same** 35-question fixture, not a new holdout:
it must never be used to fit a lexical similarity cutoff or claim precision
on independent questions. It complements, rather than replaces, the nine
naturally absent targets and seven genuinely out-of-scope probes. The
migration gate remains blocked until independent abstention and consumer
parity results are available.


### Aoi c003 cross-domain negative and real inbox boundary

The same pinned Aoi checkout also contains a separate 123-document
cycles/c003-outlets/outputs corpus (IDs O1 through O123, pinned source blob
d6179d592db84452b5180534c045fe0e574443f0). The evaluator runs the
**original 35 c001 questions** against c003 using the opt-in 2-character
gram and keep=128 ONTO profile. None of the original P/E targets are
present in c003. The cross_domain_negative report records the returned
O IDs and scores, the number of nonempty results, median and maximum top
score, full JSON index size, build time and query time.

**The source documents are independent; the questions are not.** This
exercise exposes cross-domain false-candidate risk, not independently
measured question accuracy. A lexical hit on unrelated O propositions
is not evidence for the baseball question. No threshold is selected from
these 35 questions. The existing candidate-only interface must leave
all such responses unconfirmed, including mixed ID mentions.

A pinned regression also invokes the real
Aoi/nagoyaction/inbox/inbox.py ask_question consumer using the existing
QueRyu ask and bank modules in a separate interpreter. It exercises an
explicit E25 request, an E25/E26 mixed mention, an unregistered question,
and an unknown P999 ID. Suggestions must never become deterministic
answers or an implicitly selected target. Aoi's normal inbox still
uses SVD; no production backend is switched.

**Remaining #97 removal gate:** collect independently human-judged
in-domain and out-of-domain questions for caller-specific abstention
calibration, verify mixed-ID behavior and run consumer parity tests
before any default switch. Neither the c003 corpus test nor the
original 35 questions authorizes SVD removal.


### Frozen c003 domain-specific question probe (not independent human annotation)

A separate question file,
`tests/fixtures/id_suggest_c003_probe.jsonl`, was recorded **before
computing its retrieval metrics**. It contains 18 manually reworded
questions with expected O IDs present in the pinned, 123-document Aoi
c003 corpus and 9 out-of-scope queries with `expect=null`.

These are **different questions and source texts** from the original
c001 35-question fixture; however, the 18 positive labels were authored
by reading the c003 statements. This is not blind or independently
human-adjudicated evidence of generalization. Its fixed Git blob is
verified alongside the Aoi and ONTO source pins. No search parameters
are changed based on these scores.

`c003_probe` in the existing JSON evidence compares the original SVD
float and binary rankings against the current opt-in ONTO bigram profile.
For each mode, it records top-1/top-5 correct IDs, all candidate IDs and
scores, false candidates for the nine out-of-scope questions, build time,
query time, and complete index payload estimates (with format caveats).
It additionally prints *diagnostic only* counts for predeclared cutoffs
0.1, 0.2, 0.3, 0.4 and 0.5. These cutoffs are not fitted, adopted as
production thresholds, or a basis to substitute ONTO for SVD. The
candidate-only API is exercised on all 27 questions with
`threshold=None` and must preserve `selected=None` and
`status=判定不能` regardless of score.

**Still required for #97:** independently human-judged, blindly
collected in-domain and missing-target user questions, measured
abstention error by domain and consumer parity after an explicit
Aoi-side backend selection. The default Aoi path and QueRyu SVD are
unchanged.


### Generic feature-overlap diagnosis for all c003 positives

The frozen c003 probe also records the **full rank** of each of its 18
expected O IDs for the unchanged SVD float, SVD binary, and ONTO lexical
modes. ONTO additionally records each question's character 2-grams,
the features retained for its expected document, their intersection,
and whether the result is a top-five hit, ranked lower than five, or
has no shared retained features. All 18 positives are examined; there
are no E25/O1/O3/O45-specific token rules or retrieval changes.

These full-k diagnostic queries run *after* the timed top-five calls
and are not included in query latency. The JSON artifact retains
question-by-question evidence so reviewers can distinguish lexical
feature truncation, low rank despite feature overlap, and ambiguous
positive labels. The hand-authored fixture remains a probe rather
than an independently validated benchmark. Any score cutoff or corpus
adaptation still needs blinded external labels before adoption.


### Aoi inbox shadow parity before any consumer migration

The pinned regression now executes six questions through the **actual**
`Aoi/nagoyaction/inbox/inbox.py::ask_question` consumer twice in one
fresh interpreter: once with its existing SVD candidate provider,
then with the candidate-provider call temporarily routed through
ONTO's unchanged `vector_index` / `search` and QueRyu's caller-owned
2-gram, `keep=128` profile. The shadow substitution is **test-only**:
the real source, application defaults, imported modules, and user
answers are not modified.

The test covers E25 explicit selection, the E25/E26 mixed mention,
an unregistered question, a naturally missing P178 target, unknown
P999, and an unsupported E25 restriction. It checks that the parsed
query, unread spans/presentation, deterministic answer, and reader
are identical across both candidate providers. Lexical suggestions
must remain `selected=None` and `判定不能` with a visible
"candidate, not answer" disclaimer. This checks one Aoi consumer
boundary but does **not** establish quality parity for independently
judged new user queries or authorize changing Aoi's normal SVD path.


### Retrieval result transport (TalkCompress)

The existing ID-transfer workflow exports the already evaluated selected ONTO candidate's 35 case results once, in fixed fixture order (12/12/11 rows). No search is rerun for transport. The three compact JSON messages retain the original candidates, IDs, expected values, scores and input provenance. [TalkCompress's public CLI](https://github.com/myon-bioinformatics/TalkCompress/blob/47feb1e0279a7eb759d74badc8be85559d01b19d/talkcompress.py) measures these messages with a frozen dictionary learned from the first batch, and verifies byte-exact restoration. This is a controlled result-delivery session, not historical graph changes or LLM quality evidence. The original ID-transfer artifact and its gate remain unchanged. The separate `id-transfer-transport` artifact contains the three measurement inputs and report, including shared setup and framing costs, SHA-256 and raw fallback. The workflow uses `--tokenizer none` (real UTF-8 byte counts; token fields are unavailable, never estimated). The pinned sparse checkout contains the public entry, the four RulePeerCodec modules and the three talklib modules only; it requires no experiment scripts. No dependency installation for the codec and no extra workflow. Both PR and main push trigger the existing lane on the same paths; manual dispatch has been removed.
