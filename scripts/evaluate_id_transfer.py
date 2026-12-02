"""Compare the existing QueRyu ID suggestion with ONTO on pinned Aoi evidence.

No production backend switch, no new dependencies and no learned threshold.
Run from the QueRyu root with the pinned sibling checkouts; see
.github/workflows/id-transfer-evaluation.yml.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import statistics
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ask"))
import suggest  # noqa: E402 -- the existing vendored numpy_min backend

AOI_COMMIT = "b57a71cc178dbc145bd0eb81a52c2225ea026b5a"
ONTO_COMMIT = "9fd767ff5cf8a12ad0092c3ea15de4245b0ab812"
QUESTIONS_BLOB = "5f734aae4843ec572cf06ba98333ecb8a406b1ba"
QUESTIONS = ROOT / "tests" / "fixtures" / "id_suggest_questions.jsonl"
CROSS_DOMAIN_RESULTS = Path("cycles/c003-outlets/outputs")
CROSS_DOMAIN_BLOB = "d6179d592db84452b5180534c045fe0e574443f0"
C003_QUESTIONS = ROOT / "tests/fixtures/id_suggest_c003_probe.jsonl"
C003_QUESTIONS_BLOB = "f2fc9eb037beccf7ac980684c14cf9a86bbdea93"
PREDECLARED_CUTOFFS = (0.1, 0.2, 0.3, 0.4, 0.5)
CONFIGS = ((48, (2, 3)), (64, (2, 3)), (96, (2, 3)), (128, (2, 3)),
           (192, (2, 3)), (48, (1, 2, 3)), (96, (1, 2, 3)),
           (128, (1, 2, 3)), (192, (1, 2, 3)),
           (48, (2,)), (64, (2,)), (128, (2,)))


def git(*args: str, cwd: Path) -> str:
    return subprocess.check_output(["git", *args], cwd=cwd, text=True).strip()


def verify_pins(aoi_root: Path, onto_root: Path) -> None:
    for root, expected in ((aoi_root, AOI_COMMIT), (onto_root, ONTO_COMMIT)):
        got = git("rev-parse", "HEAD", cwd=root)
        if got != expected:
            raise ValueError(f"{root}: expected {expected}, got {got}")
    got = git("hash-object", str(QUESTIONS), cwd=ROOT)
    if got != QUESTIONS_BLOB:
        raise ValueError(f"question fixture changed: {got}; re-review the evaluation set")
    cross_domain_file = aoi_root / CROSS_DOMAIN_RESULTS / "propositions.jsonl"
    got = git("hash-object", str(cross_domain_file), cwd=aoi_root)
    if got != CROSS_DOMAIN_BLOB:
        raise ValueError(f"cross-domain Aoi c003 source changed: {got}; re-review the negative source")
    got = git("hash-object", str(C003_QUESTIONS), cwd=ROOT)
    if got != C003_QUESTIONS_BLOB:
        raise ValueError(f"c003 question fixture changed: {got}; re-review independent probe")


def load_onto(onto_root: Path):
    path = onto_root / "knowledgegraph.py"
    if not path.is_file():
        raise FileNotFoundError(path)
    spec = importlib.util.spec_from_file_location("onto_retention_knowledgegraph", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def read_inputs(results: Path, *, require_snapshot: bool = True):
    docs = suggest.load_docs(results)
    cases = [json.loads(line) for line in QUESTIONS.read_text(encoding="utf-8").splitlines()
             if line.strip()]
    if require_snapshot and (len(cases), len(docs)) != (35, 145):
        raise ValueError(f"expected 35 questions / 145 docs; got {len(cases)} / {len(docs)}")
    if len(dict(docs)) != len(docs):
        raise ValueError("duplicate IDs would make lexical/SVD inputs non-comparable")
    return docs, cases


def json_bytes(index: dict) -> int:
    return len(json.dumps(index, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


def svd_complete_payload_bytes(index) -> dict:
    """A raw-array + UTF-8 metadata estimate, not a serialized ONTO-compatible file.

    Include projection, centering, dictionary and IDF; index.sizes() alone omits them.
    B and bits coexist at runtime, so count both in the resident-array estimate.
    """
    attrs = ("idf", "mu", "P", "Zf", "bits", "B", "l")
    arrays = {name: int(getattr(index, name).nbytes) for name in attrs}
    metadata = json_bytes({"ids": index.ids, "vocab": index.vocab})
    return {"arrays": arrays, "metadata_utf8_bytes": metadata,
            "raw_arrays_plus_metadata_bytes": sum(arrays.values()) + metadata,
            "scope": "raw arrays + UTF-8 ids/vocab; excludes Python objects and container framing"}


def score_ranker(rank, cases: list[dict], ids: set[str], *, repeats: int):
    eligible = [case for case in cases
                if case["type"] == "paraphrase" and case["expect"] in ids]
    ranks = {}
    samples = []
    first = {}
    for iteration in range(repeats):
        for case in cases:
            start = time.perf_counter()
            found = rank(case["q"], 5)
            samples.append((time.perf_counter() - start) * 1000)
            if iteration == 0:
                first[id(case)] = found
    for case in eligible:
        wanted = case["expect"]
        ranked = [key for key, _ in first[id(case)]]
        ranks[wanted] = ranked.index(wanted) + 1 if wanted in ranked else None
    unknown = [case for case in cases if case["type"] in ("negative", "negative_unregistered",
                                                          "part7_unregistered")]
    case_results = [
        {"q": case["q"], "type": case["type"], "expect": case["expect"],
         "target_present": case["expect"] in ids if case["expect"] is not None else None,
         "top5": first[id(case)]}
        for case in cases
    ]
    return {
        "cases": case_results,
        "eligible": len(eligible),
        "top1": sum(rank == 1 for rank in ranks.values()),
        "top5": sum(rank is not None for rank in ranks.values()),
        "missed": sorted(key for key, pos in ranks.items() if pos is None),
        "ranks": ranks,
        "query_median_ms": round(statistics.median(samples), 4),
        "query_samples": len(samples),
        "unknown_nonempty": sum(bool(first[id(case)]) for case in unknown),
        "unknown_total": len(unknown),
        "unknown_empty": sum(not first[id(case)] for case in unknown),
        "empty_probe": rank("", 5),
        "unmatched_probe": rank("🦄🛸🦄", 5),
        "rare_ascii_probe": rank("zzzzz qqqq", 5),
    }


def simulate_missing_targets(kg, docs: list[tuple[str, str]], cases: list[dict], *, keep: int, sizes: tuple[int, ...]) -> dict:
    """Remove each *existing* paraphrase target, then measure misleading neighbours.

    This is a synthetic source-ablation stress test on the original questions,
    NOT an independent quality holdout or a calibrated no-answer threshold.
    """
    known = set(dict(docs))
    rows = []
    for case in cases:
        target = case["expect"]
        if case["type"] != "paraphrase" or target not in known:
            continue
        remaining = {key: text for key, text in docs if key != target}
        index = kg.vector_index(remaining, keep=keep, sizes=sizes)
        ranked = kg.search(index, case["q"], k=5)
        rows.append({"q": case["q"], "removed_target": target,
                     "top5": ranked, "highest_score": ranked[0][1] if ranked else None})
    return {"kind": "synthetic_source_ablation_not_independent_holdout",
            "total": len(rows),
            "nonempty": sum(bool(row["top5"]) for row in rows),
            "cases": rows}


def cross_domain_negative_probe(kg, docs: list[tuple[str, str]], cases: list[dict], *,
                                keep: int, sizes: tuple[int, ...]) -> dict:
    """Original c001 questions against a different Aoi c003 corpus.

    The documents are independent of c001, not the questions. This is a
    cross-domain candidate/abstention stress test, not held-out accuracy.
    """
    ids = set(dict(docs))
    if len(ids) != len(docs):
        raise ValueError("cross-domain corpus contains duplicate IDs")
    if any(case["expect"] in ids for case in cases if case["expect"] is not None):
        raise ValueError("cross-domain target collision invalidates negative probe")
    start = time.perf_counter()
    index = kg.vector_index(dict(docs), keep=keep, sizes=sizes)
    build_seconds = round(time.perf_counter() - start, 5)
    rows, durations = [], []
    for case in cases:
        start = time.perf_counter()
        found = kg.search(index, case["q"], k=5)
        durations.append((time.perf_counter() - start) * 1000)
        rows.append({"q": case["q"], "type": case["type"],
                     "original_expect": case["expect"], "top5": found,
                     "highest_score": found[0][1] if found else None})
    scores = [row["highest_score"] for row in rows if row["highest_score"] is not None]
    return {
        "kind": "cross_domain_c003_not_independent_question_holdout",
        "corpus": "Aoi/cycles/c003-outlets/outputs",
        "corpus_blob": CROSS_DOMAIN_BLOB,
        "docs": len(docs),
        "questions": len(cases),
        "nonempty": sum(bool(row["top5"]) for row in rows),
        "highest_score_max": max(scores, default=None),
        "highest_score_median": statistics.median(scores) if scores else None,
        "index_utf8_json_bytes": json_bytes(index),
        "build_seconds": build_seconds,
        "query_median_ms": round(statistics.median(durations), 4),
        "cases": rows,
    }


def read_c003_probe(docs: list[tuple[str, str]]) -> list[dict]:
    """A new, pre-declared fixture authored against c003 statements, not a human holdout."""
    cases = [json.loads(line) for line in C003_QUESTIONS.read_text(encoding="utf-8").splitlines()
             if line.strip()]
    if len(cases) != 27 or len({case["q"] for case in cases}) != 27:
        raise ValueError("c003 probe must retain 27 unique questions")
    ids = set(dict(docs))
    positive = [case for case in cases if case["type"] == "paraphrase"]
    negative = [case for case in cases if case["type"] == "out_of_scope"]
    if len(positive) != 18 or len(negative) != 9:
        raise ValueError("c003 probe needs 18 paraphrases and 9 negatives")
    if any(case["expect"] not in ids for case in positive):
        raise ValueError("c003 positive expected target missing from pinned source")
    if any(case["expect"] is not None for case in negative):
        raise ValueError("c003 negatives must not claim an expected ID")
    if any(case.get("source") != "c003-outlets" for case in cases):
        raise ValueError("c003 probe provenance changed")
    return cases


def score_c003_probe(rank, cases: list[dict]) -> dict:
    """Top-k and abstention diagnostics; never learns or asserts a score cutoff."""
    rows = []
    for case in cases:
        ranked = rank(case["q"], 5)
        ids = [key for key, _ in ranked]
        expected = case["expect"]
        rows.append({
            "q": case["q"], "type": case["type"], "expected": expected,
            "top5": ranked, "top1_correct": bool(ids) and ids[0] == expected if expected else False,
            "top5_correct": expected in ids if expected else False,
            "top_score": ranked[0][1] if ranked else None
        })
    pos = [row for row in rows if row["type"] == "paraphrase"]
    neg = [row for row in rows if row["type"] == "out_of_scope"]
    curves = []
    for cutoff in PREDECLARED_CUTOFFS:
        passed = lambda row: row["top_score"] is not None and row["top_score"] >= cutoff
        curves.append({
            "threshold": cutoff,
            "positive_with_candidate_at_or_above": sum(passed(r) for r in pos),
            "positive_correct_top1_at_or_above": sum(r["top1_correct"] and passed(r) for r in pos),
            "negative_candidate_at_or_above": sum(passed(r) for r in neg),
        })
    return {
        "top1": sum(r["top1_correct"] for r in pos),
        "top5": sum(r["top5_correct"] for r in pos),
        "positives": len(pos),
        "negatives": len(neg),
        "negative_nonempty": sum(r["top_score"] is not None for r in neg),
        "cutoff_diagnostics_not_calibration": curves,
        "cases": rows,
    }


def evaluate_c003_probe(kg, docs: list[tuple[str, str]]) -> dict:
    """Compare unchanged retrieval engines on new questions for a separate domain.

    No scoring is used to alter the profile. This fixture was manually written
    from visible c003 text, and is NOT a blinded human-adjudicated holdout.
    """
    cases = read_c003_probe(docs)
    t0 = time.perf_counter()
    svd = suggest.Index(docs, dim=32)
    svd_build = round(time.perf_counter() - t0, 5)
    modes = {}
    for mode in ("float", "binary"):
        start = time.perf_counter()
        row = score_c003_probe(lambda q, k, mode=mode: svd.query(q, mode, k), cases)
        row["query_seconds_total"] = round(time.perf_counter() - start, 5)
        row["build_seconds"] = svd_build
        row["complete_payload_estimate"] = svd_complete_payload_bytes(svd)
        modes["svd_"+mode] = row
    t0 = time.perf_counter()
    lexical = kg.vector_index(dict(docs), keep=suggest.LEXICAL_KEEP,
                              sizes=suggest.LEXICAL_SIZES)
    lex_build = round(time.perf_counter() - t0, 5)
    start = time.perf_counter()
    row = score_c003_probe(lambda q, k: kg.search(lexical, q, k=k), cases)
    row["query_seconds_total"] = round(time.perf_counter() - start, 5)
    row["build_seconds"] = lex_build
    row["index_utf8_json_bytes"] = json_bytes(lexical)
    modes["onto_lexical"] = row
    # Explain rank failures for *every* positive question; no E25/O-ID
    # exceptions and no change to the search profile. These extra full-k
    # diagnostic queries are excluded from the measured top-5 query timings.
    full_rankers = {
        "svd_float": lambda q, k: svd.query(q, "float", k),
        "svd_binary": lambda q, k: svd.query(q, "binary", k),
        "onto_lexical": lambda q, k: kg.search(lexical, q, k=k),
    }
    positive = [case for case in cases if case["type"] == "paraphrase"]
    for name, ranker in full_rankers.items():
        ranks = {}
        for case in positive:
            ranked = ranker(case["q"], len(docs))
            target = case["expect"]
            ranks[target] = next((i for i, (key, _) in enumerate(ranked, 1)
                                  if key == target), None)
        modes[name]["positive_target_full_ranks"] = ranks
        modes[name]["missed_top5_ids"] = sorted(
            case["expect"] for case in positive
            if ranks[case["expect"]] is None or ranks[case["expect"]] > 5)
    feature_diagnostics = []
    for case in positive:
        target = case["expect"]
        query_grams = set(kg.text_grams(case["q"], sizes=suggest.LEXICAL_SIZES))
        stored = set(lexical["docs"][target])
        shared = sorted(query_grams & stored)
        rank = modes["onto_lexical"]["positive_target_full_ranks"][target]
        feature_diagnostics.append({
            "expected": target, "question": case["q"], "full_rank": rank,
            "document_grams_kept": len(stored),
            "query_grams": len(query_grams),
            "shared_gram_count": len(shared),
            "shared_grams": shared,
            "reason": ("no_shared_feature" if not shared else
                       "below_top5" if rank is None or rank > 5 else "top5_hit"),
        })
    modes["onto_lexical"]["feature_diagnostics_not_a_tuning_signal"] = feature_diagnostics
    return {
        "kind": "manually_authored_source_derived_probe_not_blinded_holdout",
        "source": "Aoi/c003-outlets pinned by Aoi SHA and source blob",
        "questions_blob": C003_QUESTIONS_BLOB,
        "cases": len(cases), "docs": len(docs),
        "no_score_threshold_is_adopted": True,
        "modes": modes,
    }


def evaluate(aoi_root: Path, onto_root: Path, *, results: Path, repeats: int = 3) -> dict:
    if repeats < 1:
        raise ValueError("repeats must be positive")
    kg = load_onto(onto_root)
    docs, cases = read_inputs(results)
    ids = set(dict(docs))
    eligible = [c for c in cases if c["type"] == "paraphrase" and c["expect"] in ids]
    missing = [c["expect"] for c in cases if c["type"] == "paraphrase" and c["expect"] not in ids]
    explicit = [c for c in cases if c["type"] == "explicit"]
    selection_correct = sum(suggest.written_id(c["q"]) == c["expect"] for c in explicit)

    t0 = time.perf_counter()
    svd = suggest.Index(docs, dim=32)
    svd_build = round(time.perf_counter() - t0, 5)
    legacy = {}
    for mode in ("float", "binary"):
        got = score_ranker(lambda q, k, mode=mode: svd.query(q, mode, k),
                           cases, ids, repeats=repeats)
        got["build_seconds"] = svd_build
        got["projected_vector_bytes"] = svd.sizes()["float32_bytes" if mode == "float" else "binary_bytes"]
        got["complete_payload_estimate"] = svd_complete_payload_bytes(svd)
        legacy[mode] = got

    experiments = {}
    for keep, sizes in CONFIGS:
        t0 = time.perf_counter()
        idx = kg.vector_index(dict(docs), keep=keep, sizes=sizes)
        build = round(time.perf_counter() - t0, 5)
        result = score_ranker(lambda q, k: kg.search(idx, q, k=k), cases, ids,
                              repeats=repeats)
        e25 = next(c for c in eligible if c["expect"] == "E25")
        all_ids = [key for key, _ in kg.search(idx, e25["q"], k=len(docs))]
        query_grams = kg.text_grams(e25["q"], sizes=sizes)
        result.update({
            "build_seconds": build,
            "index_utf8_json_bytes": json_bytes(idx),
            "e25_shared_grams": sorted(idx["docs"]["E25"].keys() & query_grams.keys()),
            "e25_full_rank": all_ids.index("E25") + 1 if "E25" in all_ids else None,
        })
        experiments[f"keep={keep},sizes={','.join(map(str, sizes))}"] = result

    default = experiments["keep=48,sizes=2,3"]
    candidate = f"keep={suggest.LEXICAL_KEEP},sizes={','.join(map(str, suggest.LEXICAL_SIZES))}"
    proposal = experiments[candidate]
    missing_target = simulate_missing_targets(kg, docs, cases,
                                              keep=suggest.LEXICAL_KEEP, sizes=suggest.LEXICAL_SIZES)
    cross_docs = suggest.load_docs(aoi_root / CROSS_DOMAIN_RESULTS)
    cross_domain = cross_domain_negative_probe(kg, cross_docs, cases,
                                               keep=suggest.LEXICAL_KEEP, sizes=suggest.LEXICAL_SIZES)
    c003_probe = evaluate_c003_probe(kg, cross_docs)
    previously_found = {k for k, r in default["ranks"].items() if r is not None}
    regression_ids = sorted(k for k in previously_found if proposal["ranks"][k] is None)
    pass_gate = (
        not regression_ids
        and proposal["top5"] >= legacy["float"]["top5"]
        and proposal["top5"] >= legacy["binary"]["top5"]
        and proposal["top1"] >= default["top1"]
        and proposal["empty_probe"] == []
        and proposal["unmatched_probe"] == []
        and selection_correct == len(explicit)
    )
    return {
        "schema": "queryu-id-transfer-evidence/1",
        "input": {"aoi": AOI_COMMIT, "onto": ONTO_COMMIT,
                  "questions_blob": QUESTIONS_BLOB, "docs": len(docs),
                  "questions": len(cases), "comparable_paraphrases": len(eligible),
                  "missing_expected_ids": missing,
                  "explicit_id_correct": selection_correct, "explicit_id_total": len(explicit)},
        "legacy_svd": legacy,
        "onto": experiments,
        "missing_target_ablation": missing_target,
        "cross_domain_negative": cross_domain,
        "c003_probe": c003_probe,
        "gate": {"pass": pass_gate, "regressed_ids": regression_ids,
                 "candidate": candidate,
                 "decision": "evaluate opt-in lexical caller; retain existing SVD until consumer parity"},
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--aoi-root", type=Path, default=ROOT / ".test-deps/aoi-retention")
    parser.add_argument("--onto-root", type=Path, default=ROOT / ".test-deps/onto-retention")
    parser.add_argument("--results", type=Path, required=True, help="Aoi-supplied cycle output directory")
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--require-pins", action="store_true")
    parser.add_argument("--assert-gate", action="store_true")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    if args.require_pins:
        verify_pins(args.aoi_root, args.onto_root)
    report = evaluate(args.aoi_root, args.onto_root, results=args.results, repeats=args.repeats)
    body = json.dumps(report, ensure_ascii=False, indent=2)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(body + "\n", encoding="utf-8")
    else:
        print(body)
    if args.assert_gate and not report["gate"]["pass"]:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
