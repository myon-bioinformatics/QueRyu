"""Inspect, visualize and search directed graphs supplied by callers."""
import base64
import math
import re
import unicodedata
from collections import Counter
from graphlib import CycleError, TopologicalSorter

__all__ = ["relation_cycles", "topological_order", "rdf_graph_mermaid", "graph_mermaid", "mermaid_renderer_js",
           "text_grams", "vector_index", "search", "pack_vector", "unpack_vector", "neighbors", "numeric_index", "weighted_rms", "numeric_search"]


def relation_cycles(edges, *, limit=5):
    """Representative cycles, reported and never fatal: a graph with guesses and refutations need not be a DAG."""
    out = {}
    for edge in edges:
        out.setdefault(edge["source"], []).append(edge["target"])
    colour, found = {}, []
    for start in sorted(out):
        if colour.get(start):
            continue
        stack, path = [(start, iter(sorted(out[start])))], [start]
        colour[start] = 1
        while stack and len(found) < limit:
            node, children = stack[-1]
            child = next(children, None)
            if child is None:
                colour[node] = 2
                stack.pop()
                path.pop()
            elif colour.get(child) == 1:
                found.append(path[path.index(child):] + [child])
            elif not colour.get(child):
                colour[child] = 1
                path.append(child)
                stack.append((child, iter(sorted(out.get(child, ())))))
    return found

def topological_order(edges):
    """Order nodes so each edge's source comes before its target.

    On success ``cycle`` is None and ``order`` lists every node that appears as a source or target; on a
    cycle, ``order`` is empty and ``cycle`` is the node list (first node repeated at the end). Ask the core
    ``order`` instead when the acyclic remainder should still be ordered.
    """
    predecessors = {}
    for edge in edges:
        predecessors.setdefault(edge["source"], set())
        predecessors.setdefault(edge["target"], set()).add(edge["source"])
    sorter = TopologicalSorter({key: sorted(values) for key, values in predecessors.items()})
    try:
        sorter.prepare()
    except CycleError as error:
        return {"order": [], "cycle": list(error.args[1])}
    ordered = []
    while sorter.is_active():
        ready = sorted(sorter.get_ready())
        ordered.extend(ready)
        sorter.done(*ready)
    return {"order": ordered, "cycle": None}


def rdf_graph_mermaid(graph, *, focus=None):
    """Draw an already parsed RDF graph with its namespace labels."""
    triples = [tuple(term.n3(graph.namespace_manager) for term in triple) for triple in graph]
    return _diagram({}, triples, focus)


def graph_mermaid(data, *, focus=None):
    """Draw the topology of an OTL graph, optionally just one node and its neighbours."""
    labels = {n["id"]: n.get("name", n["id"]) for n in data["nodes"]}
    if "edges" in data:
        triples = []
        for edge in data["edges"]:
            kind = edge["kind"] if "kind" in edge else edge["relation"]
            if edge.get("basis"):
                kind += " (" + edge["basis"] + ")"
            triples.append((edge["source"], kind, edge["target"]))
    else:
        # OTL graph JSON stores each RDF predicate on the directed statement.
        triples = [(r["start"]["id"], r["properties"]["predicate"], r["end"]["id"])
                   for r in data["rels"]]
    return _diagram(labels, triples, focus)


def _diagram(labels, triples, focus):
    terms = set(labels)
    for source, _, target in triples:
        terms.update((source, target))
    if focus is not None:
        if focus not in terms:
            raise ValueError(f"Unknown focus node: {focus}")
        triples = [t for t in triples if focus in (t[0], t[2])]
        terms = {focus} | {term for source, _, target in triples for term in (source, target)}
    terms = sorted(terms)
    ids = {term: f"n{i}" for i, term in enumerate(terms)}

    def label(value):
        # Mermaid decimal entities keep RDF strings inside their quoted labels.
        return "".join(c if c.isalnum() or c in " ._:-" else f"#{ord(c)};" for c in value)

    lines = ["```mermaid", "flowchart TD"]
    for term in terms:
        lines.append(f'  {ids[term]}["{label(labels.get(term, term))}"]')
    for subject, predicate, obj in sorted(triples):
        lines.append(f'  {ids[subject]} -->|"{label(predicate)}"| {ids[obj]}')
    return "\n".join([*lines, "```", ""])


def mermaid_renderer_js():
    """ES module exporting renderDiagram(id, source); loads the pinned CDN on first render."""
    return """let renderer;
export async function renderDiagram(id, source) {
  renderer ??= import('https://cdn.jsdelivr.net/npm/mermaid@11.12.1/dist/mermaid.esm.min.mjs')
    .then(({default: mermaid}) => {
      mermaid.initialize({startOnLoad: false, securityLevel: 'strict'});
      return mermaid;
    });
  const mermaid = await renderer;
  return (await mermaid.render(id, source)).svg;
}
"""


# 🧮 Vectors for a graph's nodes, so a word finds its node: one lexical index (any host, no model) and, when a host has
# embeddings of its own (an embedding model run elsewhere), their nearest neighbours. Standard library only (Pyodide too).

def text_grams(text, *, sizes=(2, 3)):
    """🔡 What a text is made of, counted: its character n-grams (NFKC, case folded, each word padded with spaces) and, for an
    ASCII identifier, the word and its camelCase / snake_case parts (``ModuleNotFoundError`` → module · not · found · error)."""
    folded = unicodedata.normalize("NFKC", text)
    grams = Counter()
    for word in re.findall(r"[A-Za-z0-9_]+|[^\sA-Za-z0-9_]+", folded):
        if word[0].isascii() and (word[0].isalnum() or word[0] == "_"):
            parts = [p for p in re.split(r"_+|(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", word) if p]
            for part in {word, *parts}:
                grams["w:" + part.casefold()] += 1
        padded = f" {word.casefold()} "
        for n in sizes:
            for i in range(len(padded) - n + 1):
                grams[padded[i:i + n]] += 1
    return grams


def vector_index(texts, *, keep=48, sizes=(2, 3)):
    """🧮 A lexical vector for each text (id → text): TF-IDF over ``text_grams``, the ``keep`` heaviest grams, L2-normalised.

    The index is plain JSON (``schema`` kg-vectors/1): ``idf`` for the grams kept, ``docs`` id → {gram: weight}. ``search``
    weighs a query the same way, so it can be built once (at build time) and read anywhere."""
    grams = {key: text_grams(text, sizes=sizes) for key, text in texts.items()}
    seen = Counter(gram for counted in grams.values() for gram in counted)
    idf = {gram: math.log((1 + len(grams)) / (1 + count)) + 1 for gram, count in seen.items()}
    docs = {}
    for key, counted in grams.items():
        weights = sorted(((gram, (1 + math.log(n)) * idf[gram]) for gram, n in counted.items()), key=lambda gw: (-gw[1], gw[0]))[:keep]
        norm = math.sqrt(sum(w * w for _, w in weights)) or 1.0
        docs[key] = {gram: round(w / norm, 4) for gram, w in weights}
    used = {gram for vector in docs.values() for gram in vector}
    return {"schema": "kg-vectors/1", "kind": "char-ngram-tfidf", "sizes": list(sizes),
            "idf": {gram: round(idf[gram], 4) for gram in sorted(used)}, "docs": docs}


def search(index, query, *, k=5):
    """🔎 The ``k`` texts of a ``vector_index`` nearest a query (cosine), best first: [(id, score)], ties by id; grams the
    index never kept do not count, and a query that shares none finds nothing."""
    idf = index["idf"]
    weights = {gram: (1 + math.log(n)) * idf[gram] for gram, n in text_grams(query, sizes=tuple(index["sizes"])).items() if gram in idf}
    norm = math.sqrt(sum(w * w for w in weights.values()))
    if not norm:
        return []
    scored = ((key, sum(weights[g] * w for g, w in vector.items() if g in weights) / norm) for key, vector in index["docs"].items())
    return sorted(((key, round(score, 4)) for key, score in scored if score > 0), key=lambda ks: (-ks[1], ks[0]))[:k]


def pack_vector(vector):
    """📦 A dense vector (an embedding) as short text: L2-normalised, then signed bytes in base64 (``int8:`` + base64)."""
    norm = math.sqrt(sum(x * x for x in vector)) or 1.0
    return "int8:" + base64.b64encode(bytes((round(x / norm * 127) & 0xFF) for x in vector)).decode("ascii")


def unpack_vector(text):
    """📦 ``pack_vector``'s text back to floats (unit length up to rounding)."""
    if not text.startswith("int8:"):
        raise ValueError("a packed vector starts with int8:")
    return [(b - 256 if b > 127 else b) / 127 for b in base64.b64decode(text[5:])]


def neighbors(vectors, *, k=5, floor=0.0):
    """🧭 Each vector's ``k`` nearest others by cosine (id → [(id, score)], best first, ties by id; none under ``floor``).
    The vectors are a host's embeddings (packed or as floats), all of one length; a graph keeps the table, so a reader
    walks to what is near without the model."""
    unit = {}
    for key, vector in vectors.items():
        values = unpack_vector(vector) if isinstance(vector, str) else list(vector)
        norm = math.sqrt(sum(x * x for x in values)) or 1.0
        unit[key] = [x / norm for x in values]
    if len({len(v) for v in unit.values()}) > 1:
        raise ValueError("neighbors needs vectors of one length")
    table = {}
    for key, mine in unit.items():
        scored = ((other, sum(a * b for a, b in zip(mine, theirs))) for other, theirs in unit.items() if other != key)
        table[key] = sorted(((o, round(s, 4)) for o, s in scored if s >= floor), key=lambda os: (-os[1], os[0]))[:k]
    return table


# 📐 Measured quantities use a numerical metric, not cosine embedding similarity.
def _numeric_values(vector, *, length=None):
    if not isinstance(vector, (list, tuple)) or not vector:
        raise ValueError("numeric vector must be a nonempty list or tuple")
    if length is not None and len(vector) != length:
        raise ValueError("numeric vector dimensions differ")
    if any(isinstance(v, bool) or not isinstance(v, (float, int)) or not math.isfinite(v) for v in vector):
        raise ValueError("numeric vectors must contain finite numbers only")
    return [float(v) for v in vector]


def numeric_index(vectors, *, dimensions=None, source_sha256=None):
    """JSON-serializable numeric index retaining magnitude, units and source identity.

    Missing/trace fields require an upstream explicit policy: no silent zeros.
    """
    if not isinstance(vectors, dict) or not vectors:
        raise ValueError("numeric index needs a nonempty id -> vector mapping")
    if source_sha256 is not None and (not isinstance(source_sha256, str) or
                                      re.fullmatch(r"[0-9a-f]{64}", source_sha256) is None):
        raise ValueError("source_sha256 must be a lowercase 64-character SHA256")
    docs, length = {}, None
    for key, vector in sorted(vectors.items()):
        if not isinstance(key, str) or not key:
            raise ValueError("numeric vector ids must be nonempty strings")
        values = _numeric_values(vector, length=length)
        length = len(values)
        docs[key] = values
    if dimensions is None:
        dimensions = [str(i) for i in range(length)]
    if not isinstance(dimensions, (tuple, list)) or len(dimensions) != length or any(
        not isinstance(item, str) or not item for item in dimensions
    ) or len(set(dimensions)) != length:
        raise ValueError("dimensions must uniquely name each numeric coordinate")
    return {"schema": "kg-numeric-vectors/1", "dimensions": list(dimensions),
            "source_sha256": source_sha256, "docs": docs}


def weighted_rms(a, b, *, weights, scales, active=None):
    """Distance in original units; unlike cosine, proportional quantities differ."""
    a = _numeric_values(a)
    b = _numeric_values(b, length=len(a))
    if len(weights) != len(a) or len(scales) != len(a):
        raise ValueError("weights and scales must match numeric dimensions")
    w = _numeric_values(weights, length=len(a))
    s = _numeric_values(scales, length=len(a))
    if any(v < 0 for v in w) or any(v <= 0 for v in s):
        raise ValueError("weights must be nonnegative and scales positive")
    if active is None:
        active = tuple(range(len(a)))
    active = tuple(active)
    if not active or len(set(active)) != len(active) or any(
        isinstance(i, bool) or not isinstance(i, int) or i not in range(len(a)) for i in active
    ):
        raise ValueError("active dimensions must be unique valid integer indices")
    total = math.fsum(w[i] for i in active)
    if total <= 0:
        raise ValueError("at least one active weight must be positive")
    score = math.sqrt(math.fsum(w[i] * ((a[i] - b[i]) / s[i]) ** 2 for i in active) / total)
    if not math.isfinite(score):
        raise ValueError("nonfinite numeric distance")
    return score


def numeric_search(index, query, *, k=5, weights=None, scales=None, active=None,
                   exclude=(), expected_source_sha256=None):
    """Exact nearest numeric vectors; increasing RMS distance, stable id ties."""
    import heapq
    if not isinstance(index, dict) or index.get("schema") != "kg-numeric-vectors/1":
        raise ValueError("unsupported numeric vector index schema")
    if expected_source_sha256 is not None and index.get("source_sha256") != expected_source_sha256:
        raise ValueError("numeric vector index source SHA256 mismatch")
    if not isinstance(k, int) or isinstance(k, bool) or k < 1:
        raise ValueError("k must be a positive integer")
    dimensions = len(index["dimensions"])
    query = _numeric_values(query, length=dimensions)
    weights = [1.0] * dimensions if weights is None else weights
    scales = [1.0] * dimensions if scales is None else scales
    excluded = set(exclude)
    scored = ((weighted_rms(query, vector, weights=weights, scales=scales, active=active), key)
              for key, vector in index["docs"].items() if key not in excluded)
    return [(key, score) for score, key in heapq.nsmallest(k, scored)]
