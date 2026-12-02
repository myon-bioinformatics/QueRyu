"""Regression gates for the existing 35 questions and pinned Aoi source.

Unittest is used so this check can run with python -S and no new packages.
The separate pinned-evidence workflow supplies ONTO and Aoi; normal QueRyu
CI still exercises the pure report helpers when those checkouts are absent.
"""
import json
import os
import unittest
from pathlib import Path

from scripts import evaluate_id_transfer as evidence

ROOT = Path(__file__).resolve().parents[1]
AOI = ROOT / ".test-deps" / "aoi-retention"
ONTO = ROOT / ".test-deps" / "onto-retention"
RESULTS = Path(os.environ.get("AOI_ID_TRANSFER_RESULTS", "/__id_transfer_not_configured__"))


class ReportContract(unittest.TestCase):
    def test_json_bytes_include_unicode_without_ascii_expansion(self):
        self.assertEqual(evidence.json_bytes({"あ": "い"}), len('{"あ":"い"}'.encode("utf-8")))

    def test_ranker_keeps_missing_targets_distinct_from_unrelated_queries(self):
        docs = {"A", "B"}
        cases = [
            {"q": "first", "expect": "A", "type": "paraphrase"},
            {"q": "second", "expect": "B", "type": "paraphrase"},
            {"q": "absent", "expect": "C", "type": "paraphrase"},
            {"q": "nonsense", "expect": None, "type": "negative"},
        ]
        def rank(query, limit):
            return {"first": [("B", .8), ("A", .7)],
                    "second": [("B", .9)],
                    "nonsense": []}.get(query, [])[:limit]
        got = evidence.score_ranker(rank, cases, docs, repeats=2)
        self.assertEqual((got["eligible"], got["top1"], got["top5"]), (2, 1, 2))
        self.assertEqual(got["ranks"], {"A": 2, "B": 1})
        self.assertEqual((got["unknown_nonempty"], got["unknown_empty"]), (0, 1))
        self.assertEqual(got["query_samples"], 8)

    def test_repetitions_must_be_positive(self):
        with self.assertRaises(ValueError):
            evidence.evaluate(AOI, ONTO, results=RESULTS, repeats=0)


@unittest.skipUnless((ONTO / "knowledgegraph.py").is_file() and
                     (RESULTS / "sets.jsonl").is_file(),
                     "pinned Aoi and ONTO are tested by id-transfer-evaluation workflow")
class FixedSourceRegression(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        evidence.verify_pins(AOI, ONTO)
        cls.report = evidence.evaluate(AOI, ONTO, results=RESULTS, repeats=1)

    def test_full_original_fixture_is_not_reduced_to_e25(self):
        inp = self.report["input"]
        self.assertEqual((inp["docs"], inp["questions"], inp["comparable_paraphrases"]),
                         (145, 35, 14))
        self.assertEqual(len(inp["missing_expected_ids"]), 9)
        self.assertEqual((inp["explicit_id_correct"], inp["explicit_id_total"]), (4, 4))

    def test_original_baseline_is_reproducible(self):
        base = self.report["onto"]["keep=48,sizes=2,3"]
        self.assertEqual((base["top1"], base["top5"]), (8, 13))
        self.assertEqual(base["missed"], ["E25"])
        self.assertEqual(base["index_utf8_json_bytes"], 163584)
        self.assertEqual(self.report["legacy_svd"]["float"]["top5"], 14)
        self.assertEqual(self.report["legacy_svd"]["binary"]["top5"], 14)

    def test_keep128_has_no_top_five_regressions(self):
        proposed = self.report["onto"]["keep=128,sizes=2,3"]
        self.assertEqual((proposed["top1"], proposed["top5"]), (11, 14))
        self.assertEqual(proposed["e25_full_rank"], 2)
        self.assertEqual(proposed["index_utf8_json_bytes"], 340752)
        self.assertTrue(self.report["gate"]["pass"])
        self.assertEqual(self.report["gate"]["regressed_ids"], [])
        self.assertEqual(proposed["empty_probe"], [])
        self.assertEqual(proposed["unmatched_probe"], [])
        self.assertEqual(proposed["unknown_total"], 7)

    def test_no_global_ngrams_or_keep_default_changed(self):
        kg = evidence.load_onto(ONTO)
        sample = {"A": "星の色と大きさ", "B": "空の色と天気"}
        self.assertEqual(kg.vector_index(sample), kg.vector_index(sample, keep=48, sizes=(2, 3)))
        self.assertEqual(kg.search(kg.vector_index(sample), "zzzz qqqq"), [])
        index = kg.vector_index(sample, keep=128)
        self.assertEqual(json.loads(json.dumps(index, ensure_ascii=False)), index)


if __name__ == "__main__":
    unittest.main()
