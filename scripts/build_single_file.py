"""Build a self-contained QueRyu entry with the canonical cache implementation."""
from __future__ import annotations

import argparse
import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def build(out: Path) -> None:
    source = (ROOT / "queryu.py").read_text(encoding="utf-8")
    cache = (ROOT / "core" / "cache_core.py").read_text(encoding="utf-8")
    classes = [n for n in ast.parse(cache).body if isinstance(n, ast.ClassDef)]
    functions = [n for n in ast.parse(cache).body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
    if [n.name for n in classes] != ["CacheIntegrityError", "Cache"] or functions:
        raise ValueError("cache_core structure changed; update the standalone builder")
    pieces = [ast.get_source_segment(cache, n) for n in classes]
    pieces[1] = pieces[1].replace("class Cache:", "class _Cache:", 1)
    marker = "from cache_core import Cache as _Cache, CacheIntegrityError"
    if source.count(marker) != 1:
        raise ValueError("queryu cache import changed; update the standalone builder")
    source = source.replace(marker, "# Generated from cache_core.py; do not edit this copy.\nimport copy\n" + "\n\n".join(pieces))
    # Keep the stand-alone queryu.py genuinely self-contained as archive features grow.
    archive = (ROOT / "core" / "tar_archive.py").read_text(encoding="utf-8")
    module = ast.parse(archive)
    functions = [n for n in module.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
    expected = ["_safe_name", "_source_files", "pack", "_scan", "list_entries", "get", "main"]
    if [n.name for n in functions] != expected:
        raise ValueError("tar_archive API changed; update the standalone builder")
    chunk = [n for n in module.body
             if isinstance(n, ast.Assign) and len(n.targets) == 1
             and isinstance(n.targets[0], ast.Name) and n.targets[0].id == "_CHUNK"]
    if len(chunk) != 1:
        raise ValueError("tar_archive chunk constant changed")
    marker = "from tar_archive import pack as archive_pack, list_entries as archive_list, get as archive_get, main as _archive_main"
    if source.count(marker) != 1:
        raise ValueError("queryu archive import changed; update the standalone builder")
    definitions = [ast.get_source_segment(archive, chunk[0])]
    definitions += [ast.get_source_segment(archive, n) for n in functions]
    definitions.append("archive_pack, archive_list, archive_get, _archive_main = pack, list_entries, get, main")
    source = source.replace(marker, "# Generated from tar_archive.py; do not edit this copy.\n"
                            "import stat, tempfile\nfrom contextlib import nullcontext\n"
                            + "\n\n".join(definitions))
    ast.parse(source)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(source, encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="destination path, e.g. dist-single/queryu.py")
    build(parser.parse_args().output)
