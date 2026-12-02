"""Compare QueRyu #108's former BytesIO exporter with the disk-backed exporter.

Offline, stdlib only. Reports elapsed time, traced Python peak memory and a
verified round-trip for each archive. The legacy implementation here is a
benchmark reference only, never part of production execution.

Usage:
  python scripts/benchmark_bundle_export.py --sizes 16 64 --blob-mib 2
  python scripts/benchmark_bundle_export.py --sizes 4 --spell 4096
"""
from __future__ import annotations

import argparse
import gc
import hashlib
import io
import json
import random
import sys
import tarfile
import tempfile
import time
import tracemalloc
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import queryu  # noqa: E402
from cache_core import Cache  # noqa: E402
from queryu import share as cs  # noqa: E402


def former_bytesio_export(cache: Cache, entries: list[dict], path: Path) -> dict:
    """The ordinary-tar memory path from #108, frozen for benchmarking."""
    rows, files = [], {}
    for entry in entries:
        cache.body_bytes(entry)
        rows.append(entry)
        files[entry["file"]] = cache._body_path(entry["file"]).read_bytes()
    manifest = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows).encode()
    header = json.dumps({"schema": queryu.BUNDLE_SCHEMA, "entries": len(rows), "blobs": len(files),
                         "created_at": queryu._bundle_created_at(),
                         "source_version": cache.source_version}, ensure_ascii=False).encode()
    packed = io.BytesIO()
    with tarfile.open(fileobj=packed, mode="w") as archive:
        for name, data in (("bundle.json", header), ("manifest.jsonl", manifest),
                           *sorted((f"blobs/{Path(f).name}", c) for f, c in files.items())):
            info = tarfile.TarInfo(name)
            info.size, info.mtime, info.mode = len(data), 0, 0o644
            archive.addfile(info, io.BytesIO(data))
    tar = packed.getvalue()
    path.write_bytes(tar)
    return {"sha256": hashlib.sha256(tar).hexdigest()}


def measure(exporter, cache, entries, output, *, spell=None):
    gc.collect()
    tracemalloc.start()
    started = time.perf_counter()
    try:
        if spell is not None:
            result = exporter(cache, entries, output, spell=spell)
        else:
            result = exporter(cache, entries, output)
        elapsed = time.perf_counter() - started
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    return {
        "seconds": round(elapsed, 4),
        "peak_python_mib": round(peak / (1 << 20), 2),
        "archive_mib": round(output.stat().st_size / (1 << 20), 2),
        "tar_sha256": result["sha256"],
    }


def make_cache(root, size_mib, blob_mib):
    cache = Cache(root)
    rng = random.Random(108)
    entries = []
    bytes_left = size_mib << 20
    while bytes_left:
        length = min(bytes_left, blob_mib << 20)
        content = rng.randbytes(length)  # deliberately low-compressibility
        i = len(entries)
        entries.append(cache.put_bytes(
            f"data:{i}", f"https://example.invalid/{i}", "benchmark", 200, content, {},
        ))
        bytes_left -= length
    return cache, entries


def check_round_trip(source, rows, archive, destination, *, spell=None, expected_sha256):
    restored = Cache(destination)
    outcome = cs.import_bundle(restored, archive, spell=spell)
    assert outcome["added"] == len(rows), outcome
    assert outcome["already_present"] == 0, outcome
    assert sorted((row["key"], row["sha256"], row["bytes"]) for row in cs.query(restored)) == sorted(
        (row["key"], row["sha256"], row["bytes"]) for row in rows
    )
    for row in rows:
        actual = next(r for r in cs.query(restored) if r["key"] == row["key"])
        assert restored.body_bytes(actual) == source.body_bytes(row)
    assert outcome["bundle_sha256"] == expected_sha256
    if spell is None:
        assert measure_digest(archive) == expected_sha256
    return True


def measure_digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sizes", nargs="+", type=int, default=[16, 64],
                        help="total uncompressed MiB of cache bodies")
    parser.add_argument("--blob-mib", type=int, default=2)
    parser.add_argument("--spell", type=int, choices=[64, 128, 4096],
                        help="add opt-in spell comparison; large spells use full memory by design")
    args = parser.parse_args(argv)
    if any(n <= 0 for n in args.sizes) or args.blob_mib <= 0:
        parser.error("sizes and --blob-mib must be positive")
    previous_clock = queryu._bundle_created_at
    queryu._bundle_created_at = lambda: "2026-12-02T00:00:00+00:00"
    results = []
    try:
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            for size in args.sizes:
                source, entries = make_cache(root / f"cache-{size}", size, args.blob_mib)
                comparison = {"input_mib": size, "blob_mib": args.blob_mib}
                baseline = root / f"old-{size}.tar"
                current = root / f"new-{size}.tar"
                comparison["old_bytesio"] = measure(former_bytesio_export, source, entries, baseline)
                comparison["streaming_tar"] = measure(cs.export_bundle, source, entries, current)
                assert comparison["old_bytesio"]["tar_sha256"] == comparison["streaming_tar"]["tar_sha256"], (
                    "same-timestamp tar identity changed"
                )
                for name, path in (("old", baseline), ("new", current)):
                    check_round_trip(source, entries, path, root / f"restore-{name}-{size}",
                                     expected_sha256=comparison["streaming_tar"]["tar_sha256"])
                comparison["round_trip"] = True
                if args.spell is not None:
                    encoded = root / f"spell-{size}.txt"
                    comparison["spell"] = measure(
                        cs.export_bundle, source, entries, encoded, spell=args.spell
                    )
                    assert comparison["spell"]["tar_sha256"] == comparison["streaming_tar"]["tar_sha256"]
                    check_round_trip(source, entries, encoded, root / f"restore-spell-{size}",
                                     spell=args.spell, expected_sha256=comparison["streaming_tar"]["tar_sha256"])
                results.append(comparison)
    finally:
        queryu._bundle_created_at = previous_clock
    print(json.dumps(results, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
