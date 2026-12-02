"""📦 Generic QueRyu tar archiving: no extraction by path, stdlib only."""
import hashlib
import io
import json
import random
import tarfile
import tracemalloc
import subprocess
import sys
from pathlib import Path

import pytest

import queryu
from cache_core import CacheIntegrityError


def test_archive_binary_round_trip_is_streamed(tmp_path):
    root = tmp_path / "input"
    (root / "nested").mkdir(parents=True)
    data = random.Random(108).randbytes(8 * 1024 * 1024)
    (root / "nested" / "genome.fasta").write_bytes(data)
    (root / "日本語.txt").write_bytes("可逆です".encode("utf-8"))
    tar = tmp_path / "sample.tar"

    tracemalloc.start()
    try:
        result = queryu.archive.pack(root, tar)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert result["files"] == 2 and result["bytes"] == len(data) + len("可逆です".encode())
    assert peak < 6 * 1024 * 1024, f"archive pack retained too much Python heap: {peak}"
    with tar.open("rb") as f:
        assert hashlib.file_digest(f, "sha256").hexdigest() == result["sha256"]
    with tarfile.open(tar, "r:") as archive:
        members = archive.getmembers()
        assert {x.name for x in members} == {"nested/genome.fasta", "日本語.txt"}
        assert all(x.isfile() and x.mtime == 0 and x.mode == 0o644 for x in members)

    index = queryu.archive.list(tar)
    assert {e["name"] for e in index} == {"nested/genome.fasta", "日本語.txt"}
    assert next(e for e in index if e["name"] == "nested/genome.fasta")["sha256"] == hashlib.sha256(data).hexdigest()
    out = tmp_path / "restored.fasta"
    copied = queryu.archive.get(tar, "nested/genome.fasta", out,
                                sha256=hashlib.sha256(data).hexdigest(),
                                archive_sha256=result["sha256"])
    assert copied["bytes"] == len(data)
    assert out.read_bytes() == data


def test_archive_single_file_and_cli(tmp_path, capsys):
    original = tmp_path / "sample.txt"
    original.write_bytes(b"hello\n")
    tar = tmp_path / "files.tar"
    restored = tmp_path / "restored.txt"
    assert queryu.main(["archive", "pack", str(original), "--out", str(tar)]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["schema"] == "queryu-archive/1" and result["files"] == 1
    assert queryu.main(["archive", "list", str(tar)]) == 0
    index = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert index == [{"name": original.name, "bytes": 6,
                      "sha256": hashlib.sha256(b"hello\n").hexdigest()}]
    assert queryu.main(["archive", "get", str(tar), original.name, "--out", str(restored),
                        "--archive-sha256", result["sha256"], "--max-bytes", "6"]) == 0
    assert json.loads(capsys.readouterr().out)["bytes"] == 6
    assert restored.read_bytes() == original.read_bytes()
    assert queryu.main(["archive", "get", str(tar), original.name, "--out", str(restored)]) == 2
    assert "already exists" in capsys.readouterr().err


@pytest.mark.parametrize("unsafe", ["../escape", "/absolute", "sub/../../escape",
                                      "C:/windows", "sub\\windows", "a/./b", "a//b"])
def test_archive_rejects_unsafe_tar_members_even_after_requested_member(tmp_path, unsafe):
    tar = tmp_path / "bad.tar"
    with tarfile.open(tar, "x") as archive:
        for name in ("ok.txt", unsafe):
            info = tarfile.TarInfo(name)
            info.size = 2
            archive.addfile(info, io.BytesIO(b"ok"))
    with pytest.raises(CacheIntegrityError):
        queryu.archive.list(tar)
    out = tmp_path / "output.txt"
    with pytest.raises(CacheIntegrityError):
        queryu.archive.get(tar, "ok.txt", out)
    assert not out.exists() and not list(tmp_path.glob(".output.txt.*.partial"))


@pytest.mark.parametrize("kind", [tarfile.SYMTYPE, tarfile.LNKTYPE, tarfile.FIFOTYPE])
def test_archive_rejects_links_and_special_members(tmp_path, kind):
    tar = tmp_path / "special.tar"
    with tarfile.open(tar, "x") as archive:
        regular = tarfile.TarInfo("ok.txt")
        regular.size = 2
        archive.addfile(regular, io.BytesIO(b"ok"))
        unsafe = tarfile.TarInfo("special")
        unsafe.type, unsafe.linkname = kind, "../escape"
        archive.addfile(unsafe)
    out = tmp_path / "out"
    with pytest.raises(CacheIntegrityError, match="non-regular"):
        queryu.archive.get(tar, "ok.txt", out)
    assert not out.exists()


def test_archive_rejects_duplicate_truncated_and_corrupt_headers(tmp_path):
    duplicate = tmp_path / "duplicate.tar"
    with tarfile.open(duplicate, "x") as archive:
        for _ in range(2):
            info = tarfile.TarInfo("name.txt")
            info.size = 1
            archive.addfile(info, io.BytesIO(b"x"))
    with pytest.raises(CacheIntegrityError, match="duplicate"):
        queryu.archive.list(duplicate)

    good = tmp_path / "good.tar"
    with tarfile.open(good, "x") as archive:
        info = tarfile.TarInfo("target")
        info.size = 5000
        archive.addfile(info, io.BytesIO(b"A" * 5000))
    with tarfile.open(good) as archive:
        offset = archive.getmember("target").offset_data

    truncated = tmp_path / "truncated.tar"
    truncated.write_bytes(good.read_bytes()[:offset + 10])
    with pytest.raises(CacheIntegrityError):
        queryu.archive.get(truncated, "target", tmp_path / "truncated-output")
    assert not (tmp_path / "truncated-output").exists()

    bad_header = bytearray(good.read_bytes())
    bad_header[0] ^= 1
    damaged = tmp_path / "header.tar"
    damaged.write_bytes(bad_header)
    with pytest.raises(CacheIntegrityError):
        queryu.archive.list(damaged)

    appended = tmp_path / "appended.tar"
    appended.write_bytes(good.read_bytes() + b"APPENDED")
    with pytest.raises(CacheIntegrityError, match="nonzero"):
        queryu.archive.list(appended)

    unterminated = tmp_path / "unterminated.tar"
    unterminated.write_bytes(good.read_bytes()[:offset + ((5000 + 511) // 512) * 512])
    with pytest.raises(CacheIntegrityError, match="end markers"):
        queryu.archive.list(unterminated)


def test_archive_trusted_hash_detects_same_length_tampering(tmp_path):
    original = tmp_path / "original"
    original.write_bytes(b"known contents")
    tar = tmp_path / "original.tar"
    result = queryu.archive.pack(original, tar)
    with tarfile.open(tar, "r:") as archive:
        offset = archive.getmember("original").offset_data
    bad_data = bytearray(tar.read_bytes())
    bad_data[offset] ^= 1  # tar header remains intact; tar itself has no payload checksum
    modified = tmp_path / "modified.tar"
    modified.write_bytes(bad_data)
    for kwargs in ({"archive_sha256": result["sha256"]},
                   {"sha256": hashlib.sha256(original.read_bytes()).hexdigest()}):
        out = tmp_path / "not-extracted"
        with pytest.raises(CacheIntegrityError, match="sha256"):
            queryu.archive.get(modified, "original", out, **kwargs)
        assert not out.exists()


def test_archive_rejects_bad_inputs_and_cleans_partial(tmp_path, monkeypatch):
    root = tmp_path / "input"
    root.mkdir()
    (root / "good.txt").write_text("good")
    tar = tmp_path / "archive.tar"
    with pytest.raises(ValueError, match="inside source"):
        queryu.archive.pack(root, root / "self.tar")

    link = root / "link.txt"
    try:
        link.symlink_to(root / "good.txt")
    except (OSError, NotImplementedError):
        pytest.skip("symlinks unavailable")
    with pytest.raises(CacheIntegrityError, match="non-regular"):
        queryu.archive.pack(root, tar)
    assert not tar.exists() and not (tmp_path / "archive.tar.partial").exists()
    link.unlink()

    import tar_archive
    def broken_link(source, dest):
        Path(dest).write_bytes(b"other writer")
        raise FileExistsError(dest)

    with monkeypatch.context() as patch:
        patch.setattr(tar_archive.os, "link", broken_link)
        with pytest.raises(FileExistsError):
            queryu.archive.pack(root, tar)
    assert tar.read_bytes() == b"other writer"
    assert not (tmp_path / "archive.tar.partial").exists()


def test_archive_output_limits_and_missing_names(tmp_path):
    src = tmp_path / "src"
    src.write_bytes(b"123456789")
    tar = tmp_path / "data.tar"
    queryu.archive.pack(src, tar)
    for member, limit, error in (("src", 8, "max-bytes"),
                                  ("not-here", 100, "not found"),
                                  ("../src", 100, "unsafe")):
        with pytest.raises(CacheIntegrityError, match=error):
            queryu.archive.get(tar, member, tmp_path / "output", max_bytes=limit)
        assert not (tmp_path / "output").exists()
        assert not list(tmp_path.glob(".output.*.partial"))



def test_archive_standalone_single_file_is_really_self_contained(tmp_path):
    """The builder inlines tar_archive, so isolated -I runs need no core checkout."""
    root = Path(__file__).resolve().parents[1]
    standalone = tmp_path / "queryu.py"
    built = subprocess.run([sys.executable, str(root / "scripts/build_single_file.py"), str(standalone)],
                           capture_output=True, text=True)
    assert built.returncode == 0, built.stderr
    source = tmp_path / "source.txt"
    source.write_bytes(b"one-file archive")
    output = tmp_path / "standalone.tar"
    for args in (
        ["archive", "pack", str(source), "--out", str(output)],
        ["archive", "list", str(output)],
        ["archive", "get", str(output), source.name, "--out", str(tmp_path / "copy.txt")],
    ):
        result = subprocess.run([sys.executable, "-I", str(standalone), *args], cwd=tmp_path,
                                capture_output=True, text=True)
        assert result.returncode == 0, result.stderr
        assert result.stdout.strip()
    assert (tmp_path / "copy.txt").read_bytes() == source.read_bytes()



def test_archive_accepts_standard_tar_dot_prefix(tmp_path):
    """GNU tar -C DIR . commonly emits a root '.' and paths prefixed './'."""
    tar = tmp_path / "dot.tar"
    with tarfile.open(tar, "w") as archive:
        directory = tarfile.TarInfo(".")
        directory.type = tarfile.DIRTYPE
        archive.addfile(directory)
        member = tarfile.TarInfo("./genome.fasta")
        member.size = 4
        archive.addfile(member, io.BytesIO(b"ACGT"))
    assert queryu.archive.list(tar) == [{"name": "genome.fasta", "bytes": 4,
                                          "sha256": hashlib.sha256(b"ACGT").hexdigest()}]
    out = tmp_path / "genome.fasta"
    assert queryu.archive.get(tar, "genome.fasta", out)["bytes"] == 4
    assert out.read_bytes() == b"ACGT"
