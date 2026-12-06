"""Regressions for disk-backed ordinary tar exports (QueRyu #108).

These tests exercise the real cache API and import verifier. No network,
third-party codec or non-standard runner is needed.
"""
import hashlib
import json
import random
import tarfile
from pathlib import Path

try:
    import pytest
except ImportError:  # python -S unittest discovery only imports this module
    pytest = None

import queryu
from queryu import _Cache as Cache, CacheIntegrityError
from queryu import share as cs

resource_probe = queryu.load_vendored("queryu_test_xprobe", "vendor/xprobe.py").resource_probe


def test_large_tar_streams_to_disk_and_round_trips(tmp_path, monkeypatch):
    """Many incompressible gzip blobs must not accumulate in a tar-sized BytesIO."""
    cache = Cache(tmp_path / "source")
    rng = random.Random(108)
    rows = []
    for i in range(8):
        blob = rng.randbytes(1 << 20)  # 8 MiB across separately verified cache blobs
        rows.append(cache.put_bytes(
            f"binary:{i}", f"https://example.invalid/{i}", "binary", 200,
            blob, {}, media_type="application/octet-stream",
        ))

    actual_open = tarfile.open
    calls = []

    def observed_open(*args, **kwargs):
        calls.append((args, kwargs))
        return actual_open(*args, **kwargs)

    out_path = tmp_path / "large.tar"
    archive_sha256 = None

    def check(result):
        nonlocal archive_sha256
        with out_path.open("rb") as stream:
            archive_sha256 = hashlib.file_digest(stream, "sha256").hexdigest()
        return result["sha256"] == archive_sha256 and result["blobs"] == len(rows)

    with monkeypatch.context() as patched:
        patched.setattr(queryu.tarfile, "open", observed_open)
        receipt = resource_probe(
            lambda: cs.export_bundle(cache, rows, out_path),
            check=check, input_bytes=sum(row["bytes"] for row in rows),
            max_peak_bytes=7 * (1 << 20) - 1,
        )

    assert calls and any(
        args and args[0] == out_path.with_name(out_path.name + ".partial")
        and kwargs.get("mode") == "x" and "fileobj" not in kwargs
        for args, kwargs in calls
    )
    assert receipt["passed"], receipt

    with tarfile.open(out_path, "r:") as archive:
        members = archive.getmembers()
        assert [m.name for m in members[:2]] == ["bundle.json", "manifest.jsonl"]
        assert all(m.isfile() and m.mtime == 0 and m.mode == 0o644 for m in members)
    restored = Cache(tmp_path / "restored")
    imported = cs.import_bundle(restored, out_path)
    assert imported["added"] == len(rows)
    assert imported["bundle_sha256"] == archive_sha256
    for original, copied in zip(rows, cs.query(restored)):
        assert copied["sha256"] == original["sha256"]
        assert copied["bytes"] == original["bytes"]
        assert restored.body_bytes(copied) == cache.body_bytes(original)


def test_separate_export_timestamps_change_tar_sha_not_the_payload(tmp_path, monkeypatch):
    cache = Cache(tmp_path / "cache")
    row = cache.put_bytes("x", "https://example.invalid/x", "g", 200, b"\x00A\xfe", {})
    timestamps = iter(["2026-12-02T00:00:00+00:00", "2026-12-02T00:00:01+00:00"])
    monkeypatch.setattr(queryu, "_bundle_created_at", lambda: next(timestamps))
    first = cs.export_bundle(cache, [row], tmp_path / "first.tar")
    second = cs.export_bundle(cache, [row], tmp_path / "second.tar")
    assert first["sha256"] != second["sha256"]

    def read(path):
        with tarfile.open(path, "r:") as archive:
            return {m.name: archive.extractfile(m).read() for m in archive.getmembers()}

    a, b = read(tmp_path / "first.tar"), read(tmp_path / "second.tar")
    assert a.keys() == b.keys()
    assert all(a[k] == b[k] for k in a if k != "bundle.json")
    header_a, header_b = json.loads(a["bundle.json"]), json.loads(b["bundle.json"])
    assert header_a.pop("created_at") != header_b.pop("created_at")
    assert header_a == header_b
    assert cs.import_bundle(Cache(tmp_path / "restored-first"), tmp_path / "first.tar")["added"] == 1
    assert cs.import_bundle(Cache(tmp_path / "restored-second"), tmp_path / "second.tar")["added"] == 1


def test_failed_export_cleans_partial_and_does_not_publish(tmp_path, monkeypatch):
    cache = Cache(tmp_path / "cache")
    row = cache.put("x", "https://example.invalid/x", "g", 200, b"verified", {})
    real_addfile = tarfile.TarFile.addfile

    def fail_on_body(self, info, *args, **kwargs):
        if info.name.startswith("blobs/"):
            raise OSError("injected writer failure")
        return real_addfile(self, info, *args, **kwargs)

    with monkeypatch.context() as patched:
        patched.setattr(tarfile.TarFile, "addfile", fail_on_body)
        with pytest.raises(OSError, match="injected writer failure"):
            cs.export_bundle(cache, [row], tmp_path / "failed.tar")
    assert not (tmp_path / "failed.tar").exists()
    assert not (tmp_path / "failed.tar.partial").exists()


def test_concurrent_export_does_not_overwrite_existing_destination(tmp_path, monkeypatch):
    cache = Cache(tmp_path / "cache")
    row = cache.put("x", "https://example.invalid/x", "g", 200, b"verified", {})
    destination = tmp_path / "raced.tar"

    def competing_link(source, target):
        Path(target).write_bytes(b"another exporter won")
        raise FileExistsError(target)

    monkeypatch.setattr(queryu.os, "link", competing_link)
    with pytest.raises(FileExistsError):
        cs.export_bundle(cache, [row], destination)
    assert destination.read_bytes() == b"another exporter won"
    assert not (tmp_path / "raced.tar.partial").exists()


def test_corrupt_cached_blob_is_rejected_before_archive_publish(tmp_path):
    cache = Cache(tmp_path / "cache")
    row = cache.put("x", "https://example.invalid/x", "g", 200, b"verified", {})
    (cache.root / row["file"]).write_bytes(b"not gzip")
    with pytest.raises(CacheIntegrityError):
        cs.export_bundle(cache, [row], tmp_path / "invalid.tar")
    assert not (tmp_path / "invalid.tar").exists()
    assert not (tmp_path / "invalid.tar.partial").exists()


def test_streaming_benchmark_has_no_legacy_exporter(capsys):
    from scripts import benchmark_bundle_streaming as bench

    root = Path(__file__).resolve().parents[1]
    assert not (root / "scripts/benchmark_bundle_export.py").exists()
    assert bench.main(["--sizes", "1", "--blob-mib", "1"]) == 0
    rows = json.loads(capsys.readouterr().out)
    assert len(rows) == 1
    result = rows[0]
    assert set(result) == {"input_mib", "blob_mib", "streaming_tar", "round_trip"}
    assert result["input_mib"] == result["blob_mib"] == 1
    assert result["round_trip"] is True
    assert len(result["streaming_tar"]["tar_sha256"]) == 64
    assert result["streaming_tar"]["archive_mib"] > 0
