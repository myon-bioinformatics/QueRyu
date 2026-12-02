"""Generic plain-tar operations for QueRyu (stdlib only, no custom codec).

The share tool handles cache provenance/bundles; this module manages ordinary
tar files. Paths are never extracted automatically: get writes one chosen member.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
import sys
import tarfile
import tempfile
from contextlib import nullcontext
from pathlib import Path

from cache_core import CacheIntegrityError

__all__ = ["pack", "list_entries", "get", "main"]
_CHUNK = 1024 * 1024


def _safe_name(name: str, *, directory: bool = False) -> str:
    """Require canonical POSIX relative paths, also rejecting Windows escapes."""
    if not isinstance(name, str) or not name or "\x00" in name or "\\" in name:
        raise CacheIntegrityError(f"unsafe tar member name: {name!r}")
    clean = name[:-1] if directory and name.endswith("/") else name
    if clean.startswith("./"):
        clean = clean[2:]  # conventional tar -C DIR . prefix; reject interior dot parts
    if (not clean or clean.startswith("/") or
            any(part in ("", ".", "..") or ":" in part for part in clean.split("/"))):
        raise CacheIntegrityError(f"unsafe tar member name: {name!r}")
    return clean


def _source_files(source: Path):
    """Visit regular files only; reject symlinks and unreadable subdirectories."""
    if source.is_symlink():
        raise CacheIntegrityError(f"archive source is a symlink: {source}")
    if source.is_file():
        yield _safe_name(source.name), source
    elif source.is_dir():
        def onerror(error):
            raise error
        for root, dirs, files in os.walk(source, followlinks=False, onerror=onerror):
            dirs.sort()
            files.sort()
            parent = Path(root)
            for name in dirs:
                if (parent / name).is_symlink():
                    raise CacheIntegrityError(f"symlink directory in archive source: {parent / name}")
            for name in files:
                path = parent / name
                if path.is_symlink() or not stat.S_ISREG(path.lstat().st_mode):
                    raise CacheIntegrityError(f"non-regular file in archive source: {path}")
                yield _safe_name(path.relative_to(source).as_posix()), path
    else:
        raise CacheIntegrityError(f"archive source must be a file or directory: {source}")


def pack(source: Path, out: Path) -> dict:
    """Write a portable, uncompressed tar with bounded in-memory file buffers.

    Directory contents are archived relative to the root (no leading root dir).
    Output is published without overwriting another writer's file.
    """
    source, out = Path(source), Path(out)
    if out.exists() or out.is_symlink():
        raise FileExistsError(f"archive output already exists: {out}")
    if source.is_dir():
        root = source.resolve()
        if out.resolve().is_relative_to(root):
            raise ValueError("archive output must not be inside source directory")
    partial = out.with_name(out.name + ".partial")
    created, total, count = False, 0, 0
    try:
        with tarfile.open(partial, mode="x") as archive:
            created = True
            for name, source_path in _source_files(source):
                flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
                fd = os.open(source_path, flags)
                with os.fdopen(fd, "rb") as handle:
                    before = os.fstat(handle.fileno())
                    if not stat.S_ISREG(before.st_mode):
                        raise CacheIntegrityError(f"archive input is not regular: {source_path}")
                    info = tarfile.TarInfo(name)
                    info.size, info.mtime, info.mode = before.st_size, 0, 0o644
                    archive.addfile(info, handle)
                    after = os.fstat(handle.fileno())
                    if (after.st_size != before.st_size or after.st_mtime_ns != before.st_mtime_ns):
                        raise CacheIntegrityError(f"archive input changed during packing: {source_path}")
                    total += info.size
                    count += 1
        with partial.open("rb") as handle:
            digest = hashlib.file_digest(handle, "sha256").hexdigest()
        os.link(partial, out)
    finally:
        if created:
            partial.unlink(missing_ok=True)
    return {"schema": "queryu-archive/1", "path": str(out), "files": count,
            "bytes": total, "sha256": digest}


def _scan(path: Path, *, selected: str | None = None,
          partial: Path | None = None, max_bytes: int = 1 << 30) -> list[dict]:
    """Read and hash all bodies; stage one requested member but never publish it."""
    if type(max_bytes) is not int or max_bytes < 0:
        raise ValueError("max_bytes must be a nonnegative integer")
    names: set[str] = set()
    records = []
    try:
        with tarfile.open(path, mode="r|") as archive:
            for member in archive:
                if member.isdir() and member.name in (".", "./"):
                    continue  # conventional archive root
                name = _safe_name(member.name, directory=member.isdir())
                if name in names:
                    raise CacheIntegrityError(f"duplicate tar member: {name}")
                names.add(name)
                if member.isdir():
                    continue
                if not member.isfile():
                    raise CacheIntegrityError(f"non-regular tar member: {name}")
                if member.size < 0:
                    raise CacheIntegrityError(f"invalid tar member size: {name}")
                if name == selected and member.size > max_bytes:
                    raise CacheIntegrityError(f"member exceeds --max-bytes: {name}")
                source = archive.extractfile(member)
                if source is None:
                    raise CacheIntegrityError(f"missing tar body: {name}")
                digest, count = hashlib.sha256(), 0
                with source, (open(partial, "wb") if partial is not None and name == selected
                              else nullcontext()) as dest:
                    while block := source.read(_CHUNK):
                        digest.update(block)
                        count += len(block)
                        if dest is not None:
                            dest.write(block)
                if count != member.size:
                    raise CacheIntegrityError(f"truncated tar member: {name}")
                records.append({"name": name, "bytes": count, "sha256": digest.hexdigest()})
            # tarfile can silently ignore missing terminators or appended garbage.
            # Require two zero end blocks and zero-only padding after the last body.
            with Path(path).open("rb") as handle:
                handle.seek(archive.offset)
                if handle.read(1024) != bytes(1024):
                    raise CacheIntegrityError("missing tar end markers")
                while padding := handle.read(_CHUNK):
                    if any(padding):
                        raise CacheIntegrityError("nonzero data after tar end markers")
    except (tarfile.TarError, EOFError, OSError) as exc:
        raise CacheIntegrityError(f"invalid tar archive: {exc}") from exc
    return records


def list_entries(archive: Path) -> list[dict]:
    """Verify/read all regular file bodies and return JSON-friendly entries."""
    return _scan(Path(archive))


def get(archive: Path, member: str, out: Path, *, max_bytes: int = 1 << 30,
        sha256: str | None = None, archive_sha256: str | None = None) -> dict:
    """Extract one file with no-overwrite publication after whole-archive checks.

    A tar header checksum does not authenticate file contents. Supply a trusted
    sha256 and/or archive_sha256 to detect same-length tampering.
    """
    member = _safe_name(member)
    archive, out = Path(archive), Path(out)
    if out.exists() or out.is_symlink():
        raise FileExistsError(f"archive output already exists: {out}")
    for digest in (sha256, archive_sha256):
        if digest is not None and (not isinstance(digest, str) or re.fullmatch("[0-9a-f]{64}", digest) is None):
            raise ValueError("expected SHA-256 must be 64 lowercase hexadecimal characters")
    if archive_sha256 is not None:
        with archive.open("rb") as handle:
            actual = hashlib.file_digest(handle, "sha256").hexdigest()
        if actual != archive_sha256:
            raise CacheIntegrityError("tar archive sha256 mismatch")
    # Unique temporary name avoids touching another writer's .partial file.
    with tempfile.NamedTemporaryFile(dir=out.parent, prefix=f".{out.name}.",
                                     suffix=".partial", delete=False) as staging:
        partial = Path(staging.name)
    try:
        entries = _scan(archive, selected=member, partial=partial, max_bytes=max_bytes)
        result = next((entry for entry in entries if entry["name"] == member), None)
        if result is None:
            raise CacheIntegrityError(f"member not found in tar: {member}")
        if sha256 is not None and result["sha256"] != sha256:
            raise CacheIntegrityError(f"tar member sha256 mismatch: {member}")
        os.link(partial, out)
    finally:
        partial.unlink(missing_ok=True)
    return {"schema": "queryu-archive-member/1", "path": str(out), **result}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="queryu.py archive", description="📦 Stream plain tar pack/list/get")
    commands = parser.add_subparsers(dest="command", required=True)
    cp = commands.add_parser("pack", help="pack a file/directory as plain tar")
    cp.add_argument("source", type=Path)
    cp.add_argument("--out", type=Path, required=True)
    cl = commands.add_parser("list", help="validate and list all regular files as JSONL")
    cl.add_argument("archive", type=Path)
    cg = commands.add_parser("get", help="extract one verified regular member")
    cg.add_argument("archive", type=Path)
    cg.add_argument("member")
    cg.add_argument("--out", type=Path)
    cg.add_argument("--max-bytes", type=int, default=1 << 30)
    cg.add_argument("--sha256", help="trusted SHA-256 of member body")
    cg.add_argument("--archive-sha256", help="trusted SHA-256 of complete tar")
    args = parser.parse_args(argv)
    try:
        if args.command == "pack":
            print(json.dumps(pack(args.source, args.out), ensure_ascii=False))
        elif args.command == "list":
            for entry in list_entries(args.archive):
                print(json.dumps(entry, ensure_ascii=False))
        else:
            print(json.dumps(get(args.archive, args.member,
                                 args.out or Path(args.member).name,
                                 max_bytes=args.max_bytes, sha256=args.sha256,
                                 archive_sha256=args.archive_sha256), ensure_ascii=False))
    except (CacheIntegrityError, OSError, ValueError) as exc:
        print(f"queryu archive: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
