"""Build and execute graph query languages; graph transformations belong to ONTO.

Graph query transport is optional. Python's standard library handles templates
and ArcadeDB HTTP; rdflib and neo4j are imported only when explicitly used.
The RDF/ontology vocabulary remains owned by ONTO's ontology.py.
"""
import argparse
import base64
import json
import os
import sys
from pathlib import Path
from urllib.request import Request, urlopen

__all__ = ["WRITE", "READ", "cypher", "arcade", "execute", "sparql_select"]

# Parameterized Cypher stores lexical N3 terms, not interpreted RDF values.
WRITE = """
UNWIND $rows AS row
MERGE (s:OtlTerm {scope: $scope, term: row.subject})
MERGE (o:OtlTerm {scope: $scope, term: row.object})
MERGE (s)-[:OtlStatement {predicate: row.predicate}]->(o)
"""
READ = """
MATCH (s:OtlTerm)-[r:OtlStatement]->(o:OtlTerm)
WHERE s.scope = $scope AND o.scope = $scope
RETURN s.term AS subject, r.predicate AS predicate, o.term AS object
"""


def cypher(scope, *, rows=None):
    """Return a parameterized Cypher statement and bindings, never interpolate scope."""
    if not isinstance(scope, str) or not scope.strip():
        raise ValueError("scope must be a nonempty string")
    if rows is None:
        return READ, {"scope": scope}
    if not isinstance(rows, list) or any(
        not isinstance(row, dict) or
        any(not isinstance(row.get(key), str) for key in ("subject", "predicate", "object"))
        for row in rows
    ):
        raise ValueError("rows must be a list of N3 statement mappings")
    return WRITE, {"scope": scope, "rows": rows}


def arcade(language, command, params):
    """Send a parameterized query to an explicitly configured ArcadeDB endpoint."""
    if language != "opencypher":
        raise ValueError("only opencypher is supported by this transport")
    endpoint = os.environ["ARCADE_COMMAND_URL"]
    credentials = os.environ["ARCADE_CREDENTIALS"]
    auth = base64.b64encode(credentials.encode("utf-8")).decode("ascii")
    payload = json.dumps({"language": language, "command": command, "params": params}).encode("utf-8")
    req = Request(endpoint, data=payload, headers={
        "Authorization": "Basic " + auth, "Content-Type": "application/json"})
    with urlopen(req, timeout=30) as response:
        return json.load(response)["result"]


def execute(backend, scope, rows=None):
    """Write or read scoped N3 statements using explicit Neo4j/ArcadeDB transport.

    rows is None for reading; an empty list is a valid no-op write.
    No database client is required until the corresponding backend is used.
    """
    statement, params = cypher(scope, rows=rows)
    if backend == "neo4j":
        from neo4j import GraphDatabase

        auth = (os.environ.get("NEO4J_USER", "neo4j"), os.environ["NEO4J_PASSWORD"])
        with GraphDatabase.driver(os.environ["NEO4J_URI"], auth=auth) as driver:
            with driver.session(database=os.environ.get("NEO4J_DATABASE", "neo4j")) as session:
                if rows is not None:
                    session.execute_write(lambda tx: tx.run(statement, **params).consume())
                    return None
                return session.run(statement, **params).data()
    if backend == "arcade":
        result = arcade("opencypher", statement, params)
        return None if rows is not None else result
    raise ValueError(f"Unknown backend {backend}")


def sparql_select(graph, select):
    """Read a prepared RDF graph with SPARQL SELECT, returning the JSON result text."""
    if not isinstance(select, str) or not select.strip():
        raise ValueError("SPARQL SELECT must be a nonempty string")
    result = graph.query(select)
    if result.type != "SELECT":
        raise ValueError("only SPARQL SELECT is allowed")
    output = result.serialize(format="json")
    return output.decode("utf-8") if isinstance(output, bytes) else output


def main(argv=None):
    """Build a parameterized Cypher plan without contacting a database."""
    parser = argparse.ArgumentParser(
        description="Build a parameterized Cypher plan without contacting a database. "
                    "Graph transformations belong to ONTO.")
    parser.add_argument("action", choices=("read", "write"))
    parser.add_argument("scope")
    parser.add_argument("--rows", type=Path, help="JSON or 📜 TOON array for write; - for stdin")
    parser.add_argument("--format", choices=("json", "toon"), default="json", help="📤 plan as json · 📜 toon")
    args = parser.parse_args(argv)
    from queryu import dump_json_or_toon, read_json_or_toon  # QueRyu's checkout root, as the ``python queryu.py`` route
    if args.action == "read" and args.rows is not None:
        parser.error("--rows applies only to write")
    if args.action == "write" and args.rows is None:
        parser.error("--rows is required for write")
    try:
        rows = read_json_or_toon(sys.stdin.read() if args.rows == Path("-") else args.rows.read_text(encoding="utf-8")) if args.rows else None
        statement, params = cypher(args.scope, rows=rows)
    except (OSError, ValueError, TypeError) as exc:
        parser.error(str(exc))
    print(dump_json_or_toon({"language": "opencypher", "command": statement, "params": params}, args.format))
    return 0
