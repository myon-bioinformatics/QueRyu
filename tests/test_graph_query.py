"""Only QueRyu prepares, executes and returns Cypher/SPARQL queries."""
import contextlib
import io
import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from queryulib import graph_query as q
from _cli import run_cli


class Queries(unittest.TestCase):
    def test_cypher_is_parameterized_not_formatted(self):
        scope = "foo'} DETACH DELETE n //"
        command, params = q.cypher(scope)
        self.assertNotIn(scope, command)
        self.assertEqual(params, {"scope": scope})
        self.assertIn("$scope", command)
        row = {"subject": "<urn:s>", "predicate": "<urn:p>", "object": '"01"^^<urn:t>'}
        write, bindings = q.cypher(scope, rows=[row])
        self.assertIn("$rows", write)
        self.assertEqual(bindings["rows"], [row])
        self.assertEqual(q.cypher(scope, rows=[])[1]["rows"], [])
        for invalid in (None, "", " \t"):
            with self.assertRaises(ValueError):
                q.cypher(invalid)
        for invalid in ({}, [{"subject": 2}], "bad", [None]):
            with self.assertRaises(ValueError):
                q.cypher("scope", rows=invalid)

    def test_arcade_read_and_write_keep_bound_parameters(self):
        saved = []
        with patch.object(q, "arcade", side_effect=lambda *args: saved.append(args) or [{"subject": "<urn:s>"}]):
            self.assertEqual(q.execute("arcade", "a' OR true"), [{"subject": "<urn:s>"}])
            self.assertIsNone(q.execute("arcade", "abc", []))
        self.assertEqual(saved[0][0], "opencypher")
        self.assertEqual(saved[0][2]["scope"], "a' OR true")
        self.assertEqual(saved[1][2]["rows"], [])
        with self.assertRaises(ValueError):
            q.execute("sqlite", "scope")

    def test_sparql_select_only_and_bytes_json(self):
        class Graph:
            def query(self, expression):
                self.expression = expression
                return SimpleNamespace(type="SELECT", serialize=lambda **kwargs: b'{"head":{},"results":{}}')
        graph = Graph()
        self.assertEqual(json.loads(q.sparql_select(graph, "SELECT * WHERE {}"))["head"], {})
        self.assertEqual(graph.expression, "SELECT * WHERE {}")
        with patch.object(graph, "query", return_value=SimpleNamespace(type="ASK")):
            with self.assertRaises(ValueError):
                q.sparql_select(graph, "ASK {}")
        with self.assertRaises(ValueError):
            q.sparql_select(graph, "")

    def test_cli_builds_offline_plan_and_requires_rows(self):
        script = ROOT / "queryu.py"
        plan = run_cli(script, "graph-query", "read", "my scope", python_options=("-S",), cwd=ROOT)
        self.assertEqual(plan.returncode, 0, plan.stderr)
        self.assertEqual(json.loads(plan.stdout)["params"]["scope"], "my scope")
        invalid = run_cli(script, "graph-query", "write", "s", python_options=("-S",), cwd=ROOT)
        self.assertEqual(invalid.returncode, 2)
        raw = '[{"subject":"<urn:s>","predicate":"<urn:p>","object":"<urn:o>"}]'
        write = run_cli(script, "graph-query", "write", "s", "--rows", "-",
                        python_options=("-S",), cwd=ROOT, stdin=raw)
        self.assertEqual(write.returncode, 0, write.stderr)
        self.assertEqual(len(json.loads(write.stdout)["params"]["rows"]), 1)
        # 📜 TOON rows in, TOON plan out: the same plan as JSON
        from queryu import dump_json_or_toon, read_json_or_toon
        toon = run_cli(script, "graph-query", "write", "s", "--rows", "-", "--format", "toon",
                       python_options=("-S",), cwd=ROOT, stdin=dump_json_or_toon(json.loads(raw), "toon"))
        self.assertEqual(toon.returncode, 0, toon.stderr)
        self.assertEqual(read_json_or_toon(toon.stdout), json.loads(write.stdout))


if __name__ == "__main__":
    unittest.main()
