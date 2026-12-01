"""Measured numeric vectors keep magnitude, provenance, and deterministic nearest results."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import knowledgegraph as kg


class NumericTests(unittest.TestCase):
    def setUp(self):
        self.sha = "a" * 64
        self.index = kg.numeric_index(
            {"a": [100, 10, 2, 10], "b": [200, 20, 4, 20],
             "c": [100, 10, 2, 10], "d": [100, 7, 2, 11]},
            dimensions=["kcal", "P", "F", "C"], source_sha256=self.sha)

    def test_json_and_source_identity(self):
        self.assertEqual(json.loads(json.dumps(self.index)), self.index)
        self.assertEqual(self.index["schema"], "kg-numeric-vectors/1")
        with self.assertRaisesRegex(ValueError, "SHA256 mismatch"):
            kg.numeric_search(self.index, [100, 10, 2, 10], expected_source_sha256="b" * 64)

    def test_magnitude_is_preserved(self):
        self.assertGreater(kg.weighted_rms([100, 10, 2, 10], [200, 20, 4, 20],
                                           weights=[1] * 4, scales=[100, 10, 10, 25]), 0)
        hits = kg.numeric_search(self.index, [100, 10, 2, 10], exclude=("a",),
                                 weights=[1] * 4, scales=[100, 10, 10, 25])
        self.assertEqual([h[0] for h in hits], ["c", "d", "b"])
        self.assertEqual(hits[0][1], 0)

    def test_fixed_calorie_axis_can_be_ignored(self):
        self.assertEqual(kg.weighted_rms([100, 10, 2, 10], [100, 10, 2, 10],
                                         weights=[1] * 4, scales=[100, 10, 10, 25],
                                         active=(1, 2, 3)), 0)
        with self.assertRaises(ValueError):
            kg.weighted_rms([100, 10, 2, 10], [100, 10, 2, 10],
                            weights=[1, 0, 0, 0], scales=[100, 10, 10, 25], active=(1, 2, 3))

    def test_invalid_values_never_become_zero(self):
        for invalid in (None, float("nan"), float("inf"), True):
            with self.subTest(value=invalid), self.assertRaises(ValueError):
                kg.numeric_index({"a": [100, invalid]})
        with self.assertRaises(ValueError):
            kg.numeric_index({"a": [1, 2], "b": [1]})
        with self.assertRaises(ValueError):
            kg.numeric_index({"a": [1, 2]}, dimensions=["x", "x"])
        with self.assertRaises(ValueError):
            kg.numeric_search(self.index, [100, 10, None, 10])

    def test_invalid_parameters_rejected(self):
        for weights, scales in (([0, 0, 0, 0], [1] * 4), ([-1, 1, 1, 1], [1] * 4),
                                ([1] * 4, [1, 0, 1, 1]), ([1, 1], [1] * 4)):
            with self.assertRaises(ValueError):
                kg.numeric_search(self.index, [100, 10, 2, 10], weights=weights, scales=scales)
        with self.assertRaises(ValueError):
            kg.numeric_search(self.index, [100, 10, 2, 10], k=0)


if __name__ == "__main__":
    unittest.main()
