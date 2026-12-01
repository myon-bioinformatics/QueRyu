"""Graph and vector backends work without ONTO, and retain existing contracts."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import knowledgegraph as kg
from mottainai import link_gaps


class GraphTests(unittest.TestCase):
    def test_topological_order_and_cycles(self):
        dag = [{"source": "A", "target": "B"}, {"source": "B", "target": "C"}]
        self.assertEqual(kg.relation_cycles(dag), [])
        self.assertEqual(kg.topological_order(dag), {"order": ["A", "B", "C"], "cycle": None})
        cyclic = dag + [{"source": "C", "target": "A"}]
        self.assertEqual(kg.relation_cycles(cyclic), [["A", "B", "C", "A"]])
        self.assertEqual(kg.topological_order(cyclic)["order"], [])

    def test_mermaid_json_graph(self):
        graph = {"nodes": [{"id": "a", "name": "食品A"}, {"id": "b", "name": "食品B"}],
                 "edges": [{"source": "a", "target": "b", "kind": "SIMILAR_TO", "basis": "100g"}]}
        text = kg.graph_mermaid(graph, focus="a")
        for token in ("食品A", "SIMILAR_TO", "100g"):
            self.assertIn(token, text)
        with self.assertRaises(ValueError):
            kg.graph_mermaid(graph, focus="absent")

    def test_link_audit_and_cli(self):
        graph = json.loads((ROOT / "examples/mottainai/evidence-links.json").read_text(encoding="utf-8"))
        findings = link_gaps(graph, graph["expected_links"])
        self.assertEqual([(x["target"], x["kind"]) for x in findings],
                         [("old", "unavailable-endpoint"), ("stored", "unlinked"),
                          ("unknown", "missing-endpoint")])
        self.assertEqual(link_gaps(graph, []), [])
        with tempfile.TemporaryDirectory() as tmp:
            expected = Path(tmp) / "links.json"
            expected.write_text(json.dumps([{"source": "assessment", "target": "retained",
                                              "relation": "supported_by"}]), encoding="utf-8")
            bad = subprocess.run([sys.executable, "-S", str(ROOT / "mottainai.py"), "-"],
                                 input=json.dumps(graph), text=True, capture_output=True)
            good = subprocess.run([sys.executable, "-S", str(ROOT / "mottainai.py"), "-",
                                   "--expected", str(expected)], input=json.dumps(graph),
                                  text=True, capture_output=True)
            self.assertEqual(bad.returncode, 1, bad.stderr)
            self.assertEqual(len(json.loads(bad.stdout)), 3)
            self.assertEqual(good.returncode, 0, good.stderr)

    def test_stdlib_and_no_ontology_dependency(self):
        proc = subprocess.run([sys.executable, "-S", "-c",
                               "import knowledgegraph,mottainai; assert knowledgegraph.numeric_index({'x':[42]})['docs']['x']==[42.0]"],
                              cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)


if __name__ == "__main__":
    unittest.main()
