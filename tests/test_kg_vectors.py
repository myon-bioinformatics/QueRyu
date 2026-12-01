"""🧮 knowledgegraph's vectors: a word finds its node with no model; packed embeddings keep their nearest neighbours."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import knowledgegraph as kg

TEXTS = {"ModuleNotFoundError": "ModuleNotFoundError No module named モジュールが見つからない",
         "ImportError": "ImportError cannot import name インポートできない",
         "TimeoutError": "TimeoutError timed out 時間切れ",
         "KeyError": "KeyError missing key キーが無い"}


class VectorTests(unittest.TestCase):
    def test_grams_take_identifiers_apart_and_fold_width_and_case(self):
        grams = kg.text_grams("ModuleNotFoundError ｉｍｐｏｒｔ_ERROR")
        for word in ("w:modulenotfounderror", "w:module", "w:not", "w:found", "w:error", "w:import", "w:import_error"):
            self.assertIn(word, grams)
        self.assertIn(" mo", grams)
        self.assertEqual(kg.text_grams("モジュール")["モジ"], 1)

    def test_a_word_or_a_part_of_one_finds_its_text(self):
        index = kg.vector_index(TEXTS)
        self.assertEqual(index["schema"], "kg-vectors/1")
        json.dumps(index)                                                        # plain JSON: built once, read anywhere
        for query, first in (("ImportError", "ImportError"), ("importerror", "ImportError"), ("module not found", "ModuleNotFoundError"),
                             ("No module named 'yaml'", "ModuleNotFoundError"), ("モジュールが見つからない", "ModuleNotFoundError"),
                             ("timed out after 60s", "TimeoutError"), ("キー", "KeyError")):
            self.assertEqual(kg.search(index, query)[0][0], first, query)
        scores = [score for _, score in kg.search(index, "ImportError", k=4)]
        self.assertEqual(scores, sorted(scores, reverse=True))
        self.assertTrue(0 < scores[0] <= 1)
        self.assertEqual(kg.search(index, "zzzz qqqq"), [])
        self.assertEqual(kg.search(index, ""), [])
        self.assertLessEqual(max(len(v) for v in kg.vector_index(TEXTS, keep=8)["docs"].values()), 8)

    def test_packed_embeddings_keep_their_neighbours(self):
        vectors = {"a": [1.0, 0.1, 0.0], "b": [0.9, 0.2, 0.0], "c": [0.0, 0.0, 1.0], "d": [-1.0, 0.0, 0.0]}
        packed = {key: kg.pack_vector(v) for key, v in vectors.items()}
        self.assertTrue(all(p.startswith("int8:") for p in packed.values()))
        back = kg.unpack_vector(packed["a"])
        self.assertAlmostEqual(sum(x * x for x in back), 1.0, places=1)
        for table in (kg.neighbors(vectors, k=2), kg.neighbors(packed, k=2)):
            self.assertEqual([o for o, _ in table["a"]], ["b", "c"])
            self.assertEqual([o for o, _ in table["c"]], ["a", "b"])                 # all at 0: ties by id
        self.assertEqual([o for o, _ in kg.neighbors(vectors, k=3, floor=0.5)["a"]], ["b"])
        with self.assertRaises(ValueError):
            kg.neighbors({"a": [1.0], "b": [1.0, 0.0]})
        with self.assertRaises(ValueError):
            kg.unpack_vector("float:AAAA")


if __name__ == "__main__":
    unittest.main()
