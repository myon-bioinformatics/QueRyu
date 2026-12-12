"""♻️ CaChereCyCle — one JSONL store for small assets (icons, favicons, diagrams) kept as Base64.

🏛 store.jsonl  one line per asset, sorted by id: {"id", "sha256", "mime", "b64"}. The store is the primary
                copy: once a file is put, its original can be deleted.
🏷 consumers    keep only ids in their own JSON (e.g. "assets": ["OnTautoLogy.favicon"]).
📐 variants     sizes are made on demand, never stored: ``ID@192`` (alpha kept), ``ID@180:opaque`` (home screen),
                ``ID@16,32,48`` (one .ico holding those sizes).
⚡ sync(items)  writes ``ID`` / ``ID@…`` or ``NAME=ID@…`` into a git-ignored cache and removes the files it wrote
                earlier that are no longer wanted (files it did not write are never touched).
📜 spell(data)  bytes as text in a chosen alphabet (ふっかつのじゅもん: 64 hiragana, 128 kana + A–Z, 4096 with kanji, or your
                own) with a check; unspell(text) reads it back. To paste a file or an asset where only text goes.

Python: put / get / entry / ls / drop / derive / resize / ico / sync / spell / unspell / spell_alphabet, callable by name
        (Node: py_launch.cjs ``call()``).
CLI:    python cacherecycle.py {put,get,ls,drop,sync,spell,unspell} ...    Standard library only, Python 3.12+ (built and tested on
        the newest 3.x).
"""
from __future__ import annotations

import argparse
import base64
import binascii
import difflib
import hashlib
import io
import json
import mimetypes
import os
import re
import secrets
import stat
import struct
import sys
import tempfile
import tarfile
import unicodedata
import zlib
import zipfile
from contextlib import contextmanager, nullcontext
from pathlib import Path
from typing import Iterable, Iterator

__all__ = ["put", "get", "entry", "ls", "drop", "derive", "resize", "ico", "sync", "temporary_cache", "spell", "unspell",
           "spell_alphabet", "IntegrityError", "DigestReader", "verify_stream", "DeflateWriter", "inflate_verified", "BinaryCache", "measure_binary_cache",
           "archive_write", "archive_pack", "archive_list", "archive_get", "archive_read_many", "verify_zip_archive", "main"]
__version__ = "0.2.0"

STORE = Path(__file__).with_name("store.jsonl")
CACHE = Path(".cache") / "assets"
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*(?:\.[A-Za-z0-9_-]+)*\Z")  # <Repository name>.<what>
_SPEC = re.compile(r"(?P<id>[^@:=]+)(?:@(?P<sizes>[1-9][0-9]*(?:,[1-9][0-9]*)*)(?P<opaque>:opaque)?)?\Z")
_NAME = re.compile(r"[A-Za-z0-9_-][A-Za-z0-9._-]*\Z")
_MIME = mimetypes.MimeTypes()  # a fresh table: the same answer on every OS (no Windows registry)
if _MIME.guess_type("a.md")[0] != "text/markdown":
    _MIME.add_type("text/markdown", ".md")
_PNG = b"\x89PNG\r\n\x1a\n"
# 📜 PySaiyanWeBoo records.js's KANA: 64 hiragana, then を ん, the katakana no hiragana looks like, and A–Z
_KANA = ("あいうえおかきくけこさしすせそたちつてとなにぬねのはひふへほまみむめもやゆよらりるれろわがぎぐげござじずぜぞだぢづでどばびぶべぼ"
         "をんアイエオクケコサシスソタチツテトナニヌネノハヒフホマミムメユヨラルレロワABCDEFGHIJKLMNOPQRSTUVWXYZ")


def _ext(mime: str) -> str:
    return ".md" if mime == "text/markdown" else (_MIME.guess_extension(mime) or "")


def _id(value: object) -> str:
    if not isinstance(value, str) or not _ID.match(value):
        raise ValueError(f"id must look like 'Err-o-RoadRunner.icon' — the repository name as written, a dot and "
                         f"what it is (A-Z a-z 0-9 _ - and single dots): {value!r}")
    return value


def _load(store: str | os.PathLike[str]) -> dict[str, dict[str, str]]:
    path = Path(store)
    if not path.exists():
        return {}
    rows: dict[str, dict[str, str]] = {}
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if line.strip():
            row = json.loads(line)
            same = [id for id in rows if id.casefold() == str(row.get("id")).casefold()]
            if same:
                raise ValueError(f"{path}:{number}: id {row['id']!r} repeats {same[0]!r} (ids differ by more than case)")
            rows[_id(row.get("id"))] = row
    return rows


def _save(store: str | os.PathLike[str], rows: dict[str, dict[str, str]]) -> None:
    path = Path(store)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = "".join(json.dumps(rows[key], ensure_ascii=False, separators=(",", ":")) + "\n" for key in sorted(rows, key=str.casefold))
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", newline="\n", dir=path.parent, prefix=path.name,
                                     suffix=".tmp", delete_on_close=False) as handle:  # gone on exit unless moved into place
        handle.write(text)
        handle.close()
        os.replace(handle.name, path)


def _row(rows: dict[str, dict[str, str]], id: str) -> tuple[dict[str, str], bytes]:
    row = rows.get(_id(id))
    if row is None:
        near = difflib.get_close_matches(id, rows, 1)
        raise KeyError(f"unknown id {id!r}" + (f" (did you mean {near[0]!r}?)" if near else ""))
    raw = base64.b64decode(row["b64"])
    if hashlib.sha256(raw).hexdigest() != row["sha256"]:
        raise ValueError(f"{id}: sha256 does not match the stored bytes (the store is damaged)")
    return row, raw


def _meta(row: dict[str, str]) -> dict[str, object]:
    return {"id": row["id"], "sha256": row["sha256"], "mime": row["mime"], "bytes": len(base64.b64decode(row["b64"]))}


def put(path: str | os.PathLike[str], id: str, *, mime: str | None = None,
        store: str | os.PathLike[str] = STORE, max_bytes: int | None = 1 << 20) -> dict[str, object]:
    """📥 Store the file at ``path`` under ``id`` (replacing an older copy); return its entry without the Base64.

    The same bytes leave the store untouched (``changed`` is False). ``max_bytes`` (None = no limit) keeps big
    media such as GIF demos out: those stay as files. ``mime`` defaults to a guess from the file name."""
    _id(id)
    raw = Path(path).read_bytes()
    if max_bytes is not None and len(raw) > max_bytes:
        raise ValueError(f"{path}: {len(raw)} bytes > max_bytes {max_bytes} (keep big media as files)")
    guess = getattr(_MIME, "guess_file_type", _MIME.guess_type)(os.fspath(path))[0]
    row = {"id": id, "sha256": hashlib.sha256(raw).hexdigest(), "mime": mime or guess or "application/octet-stream",
           "b64": base64.b64encode(raw).decode("ascii")}
    rows = _load(store)
    same = [old for old in rows if old != id and old.casefold() == id.casefold()]
    if same:
        raise ValueError(f"id {id!r} differs from {same[0]!r} only by case (one file per name on Windows and macOS)")
    changed = rows.get(id) != row
    if changed:
        rows[id] = row
        _save(store, rows)
    return {**_meta(row), "changed": changed}


def entry(id: str, *, store: str | os.PathLike[str] = STORE) -> dict[str, str]:
    """🔎 The stored line for ``id`` (with its Base64), checked against its SHA-256. JSON-ready for Node."""
    return dict(_row(_load(store), id)[0])


def get(id: str, *, store: str | os.PathLike[str] = STORE) -> bytes:
    """📤 The bytes stored under ``id``, checked against their SHA-256."""
    return _row(_load(store), id)[1]


def ls(*, prefix: str = "", mime: str | None = None, store: str | os.PathLike[str] = STORE) -> list[dict[str, object]]:
    """📋 Every entry without its Base64, sorted by id (optionally filtered by id prefix or MIME type)."""
    return [_meta(row) for key, row in sorted(_load(store).items(), key=lambda item: item[0].casefold())
            if (not prefix or key.casefold().startswith(prefix.casefold()))
            and (mime is None or row["mime"] == mime)]


def drop(id: str, *, store: str | os.PathLike[str] = STORE) -> dict[str, object]:
    """🗑 Remove ``id`` from the store; return what was removed (without the Base64)."""
    rows = _load(store)
    row, _ = _row(rows, id)
    del rows[id]
    _save(store, rows)
    return _meta(row)


# --- 📐 sizes: an 8-bit PNG in, square PNGs (or one .ico) out ----------------------------------------------------

def _png_decode(data: bytes) -> tuple[int, int, bytes]:
    """Width, height and RGBA bytes of a PNG with 8 bits a sample, not interlaced; anything else is refused."""
    if data[:8] != _PNG:
        raise ValueError("sizes need a PNG source")
    pos, header, palette, trns, idat = 8, None, b"", b"", []
    while pos + 12 <= len(data):
        length, kind = struct.unpack(">I4s", data[pos:pos + 8])
        chunk, crc = data[pos + 8:pos + 8 + length], data[pos + 8 + length:pos + 12 + length]
        if len(chunk) != length or len(crc) != 4 or zlib.crc32(kind + chunk) != struct.unpack(">I", crc)[0]:
            raise ValueError("the PNG is damaged")
        pos += 12 + length
        if kind == b"IHDR":
            header = struct.unpack(">IIBBBBB", chunk)
        elif kind == b"PLTE":
            palette = chunk
        elif kind == b"tRNS":
            trns = chunk
        elif kind == b"IDAT":
            idat.append(chunk)
        elif kind == b"IEND":
            break
    if header is None or not idat:
        raise ValueError("the PNG is damaged")
    width, height, depth, color, _, _, interlace = header
    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}.get(color)
    if channels is None or depth != 8 or interlace or not 1 <= width * height <= 1 << 24:
        raise ValueError("sizes need an 8-bit, non-interlaced PNG of at most 16 MP")
    raw = zlib.decompress(b"".join(idat))
    stride = width * channels
    if len(raw) != height * (stride + 1):
        raise ValueError("the PNG is damaged")
    out, previous = bytearray(), bytearray(stride)
    for y in range(height):
        kind, line = raw[y * (stride + 1)], bytearray(raw[y * (stride + 1) + 1:(y + 1) * (stride + 1)])
        for i in range(stride) if kind else ():
            a = line[i - channels] if i >= channels else 0
            b, c = previous[i], (previous[i - channels] if i >= channels else 0)
            if kind == 1:
                line[i] = (line[i] + a) & 255
            elif kind == 2:
                line[i] = (line[i] + b) & 255
            elif kind == 3:
                line[i] = (line[i] + ((a + b) >> 1)) & 255
            elif kind == 4:
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                line[i] = (line[i] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
            else:
                raise ValueError("the PNG is damaged")
        previous = line
        for x in range(width):
            if color == 6:
                out += line[x * 4:x * 4 + 4]
            elif color == 2:
                out += line[x * 3:x * 3 + 3] + b"\xff"
            elif color == 0:
                out += bytes((line[x],) * 3) + b"\xff"
            elif color == 4:
                out += bytes((line[x * 2],) * 3) + line[x * 2 + 1:x * 2 + 2]
            else:
                index = line[x]
                out += palette[index * 3:index * 3 + 3] + bytes((trns[index] if index < len(trns) else 255,))
    return width, height, bytes(out)


def _png_encode(width: int, height: int, rgba: bytes) -> bytes:
    rows = b"".join(b"\0" + rgba[y * width * 4:(y + 1) * width * 4] for y in range(height))

    def chunk(kind: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))

    return _PNG + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)) + \
        chunk(b"IDAT", zlib.compress(rows, 9)) + chunk(b"IEND", b"")


def resize(png: bytes, size: int, *, opaque: bool = False) -> bytes:
    """📐 One square ``size`` px PNG from an 8-bit PNG, centred on a square side.

    Shrinking averages each block (alpha-weighted, so edges stay clean); growing repeats pixels (pixel art stays
    crisp). ``opaque`` flattens transparency onto the top-left colour (white if that is see-through — iOS paints it
    black), as home-screen icons need; otherwise transparency is kept."""
    return next(_resize_many(png, (size,), opaque=opaque))


def _resize_many(png: bytes, sizes: Iterable[int], *, opaque: bool) -> Iterator[bytes]:
    decoded = None
    for size in sizes:
        if not isinstance(size, int) or not 1 <= size <= 4096:
            raise ValueError(f"size must be 1-4096 px: {size!r}")
        if decoded is None:
            decoded = _png_decode(png)
        yield _resize_pixels(*decoded, size, opaque=opaque)


def _resize_pixels(width: int, height: int, rgba: bytes, size: int, *, opaque: bool) -> bytes:
    side = max(width, height)
    ox, oy = (side - width) // 2, (side - height) // 2
    bg = rgba[0:3] if rgba[3] == 255 else b"\xff\xff\xff"
    spans = [(i * side // size, max((i + 1) * side // size, i * side // size + 1)) for i in range(size)]
    out = bytearray()
    for y0, y1 in spans:
        for x0, x1 in spans:
            r = g = b = a = 0
            for sy in range(y0 - oy, y1 - oy):
                if 0 <= sy < height:
                    for sx in range(max(x0 - ox, 0), min(x1 - ox, width)):
                        i = (sy * width + sx) * 4
                        w = rgba[i + 3]
                        r, g, b, a = r + rgba[i] * w, g + rgba[i + 1] * w, b + rgba[i + 2] * w, a + w
            count = (y1 - y0) * (x1 - x0)
            if opaque:
                out += bytes(((r + bg[0] * (255 * count - a)) // (255 * count),
                              (g + bg[1] * (255 * count - a)) // (255 * count),
                              (b + bg[2] * (255 * count - a)) // (255 * count), 255))
            else:
                out += bytes((r // a, g // a, b // a, (a + count // 2) // count)) if a else b"\0\0\0\0"
    return _png_encode(size, size, bytes(out))


def ico(pngs: Iterable[bytes]) -> bytes:
    """🪟 One .ico holding the given square PNGs (each up to 256 px), stored as PNG as every browser reads."""
    images = list(pngs)
    entries, offset = [], 6 + 16 * len(images)
    for png in images:
        width, height = struct.unpack(">II", png[16:24]) if png[:8] == _PNG else (0, 0)
        if not 1 <= width <= 256 or width != height:
            raise ValueError("an .ico holds square PNGs of 1-256 px")
        entries.append(struct.pack("<BBBBHHII", width % 256, height % 256, 0, 0, 1, 32, len(png), offset))
        offset += len(png)
    return struct.pack("<HHH", 0, 1, len(images)) + b"".join(entries) + b"".join(images)


def _spec(spec: str) -> tuple[str, list[int], bool]:
    match = _SPEC.match(spec) if isinstance(spec, str) else None
    if not match:
        raise ValueError(f"spec must look like 'ID', 'ID@192', 'ID@180:opaque' or 'ID@16,32,48': {spec!r}")
    sizes = [int(size) for size in match["sizes"].split(",")] if match["sizes"] else []
    return _id(match["id"]), sizes, bool(match["opaque"])


def _derive(row: dict[str, str], raw: bytes, sizes: list[int], opaque: bool) -> tuple[bytes, str, str]:
    if not sizes:
        return raw, row["mime"], row["sha256"]
    pngs = list(_resize_many(raw, sizes, opaque=opaque))
    return (pngs[0], "image/png", row["sha256"]) if len(pngs) == 1 else (ico(pngs), "image/vnd.microsoft.icon", row["sha256"])


def derive(spec: str, *, store: str | os.PathLike[str] = STORE) -> bytes:
    """📐 The bytes for a spec: ``ID`` as stored, ``ID@192`` one PNG, ``ID@180:opaque`` flattened, ``ID@16,32,48`` an .ico."""
    rows = _load(store)
    id, sizes, opaque = _spec(spec)
    row, raw = _row(rows, id)
    return _derive(row, raw, sizes, opaque)[0]


# --- ⚡ the cache ---------------------------------------------------------------------------------------------------

def _item(item: str) -> tuple[str | None, str]:
    name, sep, spec = item.partition("=") if isinstance(item, str) else (None, "", item)
    if not sep:
        return None, item
    if not _NAME.match(name):
        raise ValueError(f"file name must be plain (A-Z a-z 0-9 . _ -, no folders): {name!r}")
    return name, spec


def _write_cache(target: Path, data: bytes) -> None:
    """Replace the cache entry itself, without writing through a leaf link."""
    try:
        previous = target.lstat()
    except FileNotFoundError:
        previous = None
    mode = (stat.S_IMODE(previous.st_mode) & 0o777
            if previous and stat.S_ISREG(previous.st_mode) and previous.st_nlink == 1 else None)
    # O_EXCL rejects existing entries, including symlinks. Mode 0666 lets the
    # OS apply umask as for Path.write_bytes, without changing process state.
    flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_BINARY", 0)
    for _ in range(100):
        temporary = target.parent / (".cacherecycle-" + secrets.token_hex(16) + ".tmp")
        try:
            fd = os.open(temporary, flags, 0o666)
            break
        except FileExistsError:
            continue
    else:
        raise FileExistsError("could not allocate a temporary cache file")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            if mode is not None and os.name == "posix" and hasattr(os, "fchmod"):
                os.fchmod(handle.fileno(), mode)
        os.replace(temporary, target)
    except BaseException as error:
        try:
            Path(temporary).unlink(missing_ok=True)
        except OSError as cleanup_error:
            error.add_note(f"could not remove temporary cache file {temporary!r}: {cleanup_error}")
        raise


def _sha256_file(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def sync(items: Iterable[str], *, store: str | os.PathLike[str] = STORE,
         cache: str | os.PathLike[str] = CACHE) -> dict[str, list[str]]:
    """⚡ Make ``cache`` hold the wanted items: ``ID`` / ``ID@…`` (named after the spec) or ``NAME=ID@…``.

    Missing or stale files are written, matching ones kept (variants are not remade while their source and file are
    unchanged), and files this function wrote before that are no longer wanted are removed. Its own files are
    recorded in ``cache/.cacherecycle.json``; nothing else is touched. Returns {"written", "kept", "removed"}."""
    rows = _load(store)
    folder = Path(cache)
    folder.mkdir(parents=True, exist_ok=True)
    index_path = folder / ".cacherecycle.json"
    before = json.loads(index_path.read_text(encoding="utf-8")) if index_path.exists() else {}
    before = before if isinstance(before, dict) else {}
    report: dict[str, list[str]] = {"written": [], "kept": [], "removed": []}
    index: dict[str, dict[str, str]] = {}
    for item in dict.fromkeys(items):
        name, spec = _item(item)
        id, sizes, opaque = _spec(spec)
        row, raw = _row(rows, id)
        source = row["sha256"]
        if name is None:
            ext = (".png" if len(sizes) == 1 else ".ico") if sizes else _ext(rows[id]["mime"])
            name = id + ("." + "-".join(map(str, sizes)) + ("-opaque" if opaque else "") if sizes else "") + ext
        if name in index:
            raise ValueError(f"two items write {name!r}")
        target = folder / name
        old = before.get(name)
        if (target.is_file() and isinstance(old, dict) and old.get("from") == spec and old.get("source") == source
                and old.get("sha256") == _sha256_file(target)):
            index[name] = old
            report["kept"].append(target.as_posix())
            continue
        data = _derive(row, raw, sizes, opaque)[0]
        _write_cache(target, data)
        index[name] = {"from": spec, "source": source, "sha256": hashlib.sha256(data).hexdigest()}
        report["written"].append(target.as_posix())
    for name in sorted(set(before) - set(index)):
        old = folder / name
        if isinstance(name, str) and _NAME.match(name) and old.is_file():
            old.unlink()
            report["removed"].append(old.as_posix())
    _write_cache(index_path, (json.dumps(index, indent=1, sort_keys=True) + "\n").encode("utf-8"))
    return report


@contextmanager
def temporary_cache(items: Iterable[str], *, store: str | os.PathLike[str] = STORE,
                    parent: str | os.PathLike[str] | None = None) -> Iterator[Path]:
    """Sync items into a fresh directory and remove it when the caller exits."""
    with tempfile.TemporaryDirectory(prefix="cacherecycle-", dir=parent) as directory:
        cache = Path(directory).resolve()
        sync(items, store=store, cache=cache)
        yield cache


def spell_alphabet(kinds: int = 64) -> str:
    """📜 The characters of a spell of ``kinds``, each kind holding the one before: 64 (hiragana: to write down and type back),
    128 (with を ん, the katakana no hiragana looks like and A–Z) or 4096 (with the first 3968 JIS X 0208 kanji in their EUC-JP
    order: in every Japanese font, and no table to carry). PySaiyanWeBoo's page saves use the same three. Join or cut them (and
    other characters) for an alphabet of your own."""
    if kinds in (64, 128):
        return _KANA[:kinds]
    if kinds != 4096:
        raise ValueError("kinds is 64, 128 or 4096")
    kanji = "".join(bytes((160 + row, 160 + cell)).decode("euc_jp", "ignore") for row in range(16, 85) for cell in range(1, 95))
    return _KANA + kanji[:3968]


def _alphabet(alphabet: int | str) -> str:
    chars = spell_alphabet(alphabet) if isinstance(alphabet, int) else alphabet
    if not isinstance(chars, str) or not 2 <= len(chars) <= 1 << 16 or len(chars) & (len(chars) - 1):
        raise ValueError("an alphabet is 2, 4, 8 … 65536 characters (a power of two: each one is that many bits)")
    if len(set(chars)) != len(chars):
        raise ValueError(f"an alphabet has each character once ({next(c for c in chars if chars.count(c) > 1)!r} is there twice)")
    for char in chars:
        if char.isspace() or unicodedata.category(char)[0] in "CM" or unicodedata.normalize("NFC", char) != char:
            raise ValueError(f"{char!r} cannot be in an alphabet: a space, a control, a mark or a character NFC changes")
    return chars


def spell(data: bytes, alphabet: int | str = 64, *, wrap: bool = True) -> str:
    """📜 ``data`` as a spell (ふっかつのじゅもん) in ``alphabet``: 64, 128 or 4096 (``spell_alphabet``) or your own characters, a
    power of two of them (each is that many bits). A CRC-16 check goes with the bytes: in a spell of 64 or 128, one wrong character
    or two swapped neighbours never pass, any other change once in 65,536. ``wrap``: lines of 5 7 5 (to read and copy), else one
    line; spaces and line breaks never count. ``unspell`` reads it back. The same bytes and kinds give the same text as
    PySaiyanWeBoo's ``spell_text`` (its page saves). Not compression (deflate first when the bytes shrink) and not a secret."""
    chars, data = _alphabet(alphabet), bytes(data)
    width, check = len(chars).bit_length() - 1, binascii.crc_hqx(data, 0xFFFF).to_bytes(2, "big")
    first = len(chars) == 64                                          # 🔤 64: the check first, whole bytes; else an end 1
    bits = "".join(f"{byte:08b}" for byte in (check + data if first else data + check)) + ("" if first else "1")
    text = "".join(chars[int(bits[i:i + width].ljust(width, "0"), 2)] for i in range(0, len(bits), width))
    if not wrap:
        return text
    return "\n".join(" ".join(filter(None, (text[i:i + 5], text[i + 5:i + 12], text[i + 12:i + 17]))) for i in range(0, len(text), 17))


def unspell(text: str, alphabet: int | str = 64) -> bytes:
    """📜 The bytes ``spell`` (or PySaiyanWeBoo's ``spell_text``) wrote in the same ``alphabet``. Spaces and line breaks are
    ignored, and in the spell of 64 katakana reads as hiragana. A spell that is not one (a character off, two swapped, one missing,
    another alphabet) is ValueError("じゅもんが ちがいます")."""
    chars = _alphabet(alphabet)
    width, fold = len(chars).bit_length() - 1, alphabet == 64
    at = {char: f"{index:0{width}b}" for index, char in enumerate(chars)}
    bits = "".join(at.get(chr(ord(c) - 96) if fold and "ァ" <= c <= "ヶ" else c, "x") for c in str(text) if not c.isspace())
    end = len(bits) // 8 * 8 if len(chars) == 64 else bits.rfind("1")
    spare = bits[end:] if len(chars) == 64 else bits[end + 1:]
    ok = "x" not in bits and end >= 16 and end % 8 == 0 and len(spare) < width and "1" not in spare
    raw = bytes(int(bits[i:i + 8], 2) for i in range(0, end, 8)) if ok else b""
    data, check = (raw[2:], raw[:2]) if len(chars) == 64 else (raw[:-2], raw[-2:])
    if len(raw) < 2 or binascii.crc_hqx(data, 0xFFFF) != int.from_bytes(check, "big"):
        raise ValueError("じゅもんが ちがいます")
    return data


class IntegrityError(ValueError):
    """A byte stream or archive does not match its expected structure or identity."""


def _expected(sha256, size):
    if sha256 is not None and (not isinstance(sha256, str) or
                               re.fullmatch("[0-9a-f]{64}", sha256) is None):
        raise ValueError("expected SHA-256 must be 64 lowercase hexadecimal characters")
    if size is not None and (type(size) is not int or size < 0):
        raise ValueError("expected size must be a nonnegative integer")


class DigestReader:
    """Sequential binary reader with an EOF-verified size/SHA-256 receipt.

    Caller owns the source and its lifetime. No seeking or implicit draining:
    consumers must read through EOF before publishing a receipt. Bounded read
    requests keep memory bounded, including when used as gzip's fileobj.
    """

    def __init__(self, source, *, sha256=None, size=None, max_bytes=None):
        _expected(sha256, size)
        _expected(None, max_bytes)
        self._source = source
        self._sha256, self._size, self._max_bytes = sha256, size, max_bytes
        self._hash, self._count = hashlib.sha256(), 0
        self._receipt, self._failed = None, False

    def read(self, size=-1):
        if self._failed:
            raise ValueError("digest reader failed")
        if size == 0 or self._receipt is not None:
            return b""
        try:
            block = self._source.read(size)
            if not isinstance(block, (bytes, bytearray, memoryview)):
                raise IntegrityError("expected a blocking binary stream")
            if block:
                self._count += len(block)
                if (self._size is not None and self._count > self._size or
                        self._max_bytes is not None and self._count > self._max_bytes):
                    raise IntegrityError("stream exceeds expected size or max_bytes")
                self._hash.update(block)
            else:
                actual = self._hash.hexdigest()
                if self._size is not None and self._count != self._size:
                    raise IntegrityError("stream size mismatch")
                if self._sha256 is not None and actual != self._sha256:
                    raise IntegrityError("stream sha256 mismatch")
                self._receipt = {"bytes": self._count, "sha256": actual}
            return block
        except BaseException:
            self._failed = True
            raise

    def receipt(self):
        if self._receipt is None or self._failed:
            raise IntegrityError("complete verified stream receipt requires EOF")
        return dict(self._receipt)


def verify_stream(source, *, sha256=None, size=None, destination=None, max_bytes=None):
    """Hash/copy bytes in bounded chunks; destination must be private staging."""
    reader = DigestReader(source, sha256=sha256, size=size, max_bytes=max_bytes)
    while block := reader.read(_CHUNK):
        if destination is not None and destination.write(block) != len(block):
            raise OSError("short write to staging stream")
    return reader.receipt()


class DeflateWriter:
    """Write standard zlib bytes incrementally; caller owns the destination."""

    def __init__(self, destination, *, level=6, max_bytes=None):
        _expected(None, max_bytes)
        self._destination = destination
        self._max_bytes = max_bytes
        self._encoder = zlib.compressobj(level)
        self._hash = hashlib.sha256()
        self._size = self._compressed_size = 0
        self._receipt = None
        self._failed = False

    def _emit(self, block):
        if block and self._destination.write(block) != len(block):
            raise OSError("short write to compressed stream")
        self._compressed_size += len(block)

    def write(self, data):
        if self._receipt is not None or self._failed:
            raise ValueError("deflate writer is finished or failed")
        view = memoryview(data).cast("B")
        if self._max_bytes is not None and self._size + len(view) > self._max_bytes:
            self._failed = True
            raise IntegrityError("deflate input exceeds max_bytes")
        try:
            for offset in range(0, len(view), 64 << 10):
                chunk = view[offset:offset + (64 << 10)]
                self._emit(self._encoder.compress(chunk))
                self._hash.update(chunk)
            self._size += len(view)
        except BaseException:
            self._failed = True
            raise
        return len(view)

    def finish(self):
        if self._failed:
            raise ValueError("deflate writer failed")
        if self._receipt is None:
            try:
                self._emit(self._encoder.flush())
                self._encoder = None
                self._receipt = {"bytes": self._size, "compressed_bytes": self._compressed_size,
                                 "sha256": self._hash.hexdigest()}
            except BaseException:
                self._failed = True
                raise
        return dict(self._receipt)


def inflate_verified(source, destination, *, size, sha256):
    """Restore exactly one zlib stream into caller-owned private staging.

    Enforce trusted original size/SHA-256, reject trailing or concatenated
    streams, and bound each output allocation. Never publish partial output.
    """
    _expected(sha256, size)
    if size is None or sha256 is None:
        raise ValueError("size and sha256 are required for verified inflation")
    decoder = zlib.decompressobj()
    digest, count = hashlib.sha256(), 0
    try:
        while block := source.read(64 << 10):
            while block:
                if decoder.eof:
                    raise IntegrityError("trailing data after zlib stream")
                data = decoder.decompress(block, min(64 << 10, size - count + 1))
                count += len(data)
                if count > size or decoder.unused_data:
                    raise IntegrityError("inflated stream exceeds size or has trailing data")
                digest.update(data)
                if destination.write(data) != len(data):
                    raise OSError("short write to restoration stream")
                block = decoder.unconsumed_tail
    except zlib.error as exc:
        raise IntegrityError("invalid zlib stream") from exc
    if not decoder.eof or count != size or digest.hexdigest() != sha256:
        raise IntegrityError("zlib stream is truncated or does not match size/SHA-256")
    return {"bytes": count, "sha256": digest.hexdigest()}


_CHUNK = 1024 * 1024



def _temporary_stream(spool_limit, directory):
    if spool_limit == 0:
        return tempfile.TemporaryFile(mode="w+b", dir=directory)
    return tempfile.SpooledTemporaryFile(max_size=spool_limit, mode="w+b", dir=directory)


class _TemporaryCompressed:
    """Context-owned staging; the verified byte primitives own the codec."""

    def __init__(self, stream, spool_limit, directory, max_bytes, level):
        self._stream = stream
        self._spool_limit, self._directory = spool_limit, directory
        self._writer = DeflateWriter(stream, max_bytes=max_bytes, level=level)

    def _check(self):
        if self._stream.closed:
            raise ValueError("temporary compressed cache is closed")

    def write(self, data):
        self._check()
        return self._writer.write(data)

    def _receipt(self):
        self._check()
        return self._writer.finish()

    @property
    def size(self):
        return self._receipt()["bytes"]

    @property
    def sha256(self):
        return self._receipt()["sha256"]

    @property
    def compressed_size(self):
        return self._receipt()["compressed_bytes"]

    @contextmanager
    def restore(self):
        """Expose a seekable stream only after complete verification."""
        receipt = self._receipt()
        self._stream.seek(0)
        with _temporary_stream(self._spool_limit, self._directory) as restored:
            inflate_verified(self._stream, restored, size=receipt["bytes"], sha256=receipt["sha256"])
            restored.seek(0)
            yield restored

    def spell(self, kinds=4096):
        self._receipt()
        self._stream.seek(0)
        return spell(self._stream.read(), kinds)


@contextmanager
def temporary_compressed(*, spool_limit=8 << 20, max_bytes=None, level=6, directory=None):
    """Ephemeral verified DEFLATE, spooling both storage and restore.

    Zero spool_limit uses disk immediately. Metadata seals the writer.
    Sequential use only; spell conversion materializes the compressed bytes.
    """
    if type(spool_limit) is not int or spool_limit < 0:
        raise ValueError("spool_limit must be a nonnegative integer")
    with _temporary_stream(spool_limit, directory) as stream:
        yield _TemporaryCompressed(stream, spool_limit, directory, max_bytes, level)


@contextmanager
def temporary_tar(source: Path, *, spool_limit=8 << 20, max_bytes=None, level=6, directory=None):
    """Stream ordinary tar to a verified ephemeral compressed workspace."""
    source = Path(source)
    if source.is_dir() and Path(directory or tempfile.gettempdir()).resolve().is_relative_to(source.resolve()):
        raise ValueError("temporary directory must not be inside archive source")
    with temporary_compressed(spool_limit=spool_limit, max_bytes=max_bytes,
                              level=level, directory=directory) as payload:
        archive_write(source, payload)
        _ = payload.size
        yield payload


class BinaryCache:
    """Local bytes cache keyed by a caller-supplied lowercase SHA-256.

    One atomic file per key; no Base64/JSONL store or network policy. The
    frame binds the key, original length and content digest to one zlib stream.
    Corrupt entries are errors rather than cache misses. Callers own lifetime,
    freshness, authorization and any externally trusted expected digest.
    """

    _header = struct.Struct(">4s32sQ32s")

    def __init__(self, directory, *, max_bytes=16 * 1024 * 1024):
        if type(max_bytes) is not int or not 0 < max_bytes <= (1 << 30):
            raise ValueError("invalid binary cache size limit")
        self.directory = Path(directory)
        self.max_bytes = max_bytes

    def _path(self, key):
        if not isinstance(key, str) or not re.fullmatch(r"[0-9a-f]{64}", key):
            raise ValueError("binary cache key must be lowercase SHA-256")
        return self.directory / (key + ".ccz")

    def __contains__(self, key):
        path = self._path(key)
        try:
            mode = path.lstat().st_mode
        except FileNotFoundError:
            return False
        if not stat.S_ISREG(mode):
            raise IntegrityError("binary cache entry is not a regular file")
        return True

    def __getitem__(self, key):
        return self._read(key)

    def restore_verified(self, key, *, sha256, size, stored_sha256=None,
                         stored_size=None, max_stored_bytes=None):
        """Return cached bytes only when they match independent expected evidence.

        The caller must obtain the expected digest and length from the
        completed checkpoint, not from the cache frame. Missing entries
        raise KeyError; inconsistent or corrupt entries raise IntegrityError.
        No cache entry is repaired, replaced or silently accepted here.

        To bind the stored CCZ as well as the decoded payload, supply all
        three stored receipt arguments. Verify and decode the same bounded
        private snapshot; a replacement of the file cannot change that input.
        """
        _expected(sha256, size)
        if sha256 is None or size is None:
            raise ValueError("expected checkpoint size and sha256 are required")
        stored = (stored_sha256, stored_size, max_stored_bytes)
        if any(value is not None for value in stored):
            if any(value is None for value in stored):
                raise ValueError("stored receipt requires sha256, size and max_stored_bytes")
            _expected(stored_sha256, stored_size)
            _expected(None, max_stored_bytes)
            if stored_size > max_stored_bytes:
                raise IntegrityError("stored receipt exceeds max_stored_bytes")
        return self._read(key, expected_sha256=sha256, expected_size=size,
                          stored_sha256=stored_sha256, stored_size=stored_size,
                          max_stored_bytes=max_stored_bytes)

    def _read(self, key, *, expected_sha256=None, expected_size=None,
              stored_sha256=None, stored_size=None, max_stored_bytes=None):
        path = self._path(key)
        if key not in self:
            raise KeyError(key)
        with path.open("rb") as source, (io.BytesIO() if stored_sha256 is not None
                                        else nullcontext()) as snapshot:
            if snapshot is not None:
                verify_stream(source, sha256=stored_sha256, size=stored_size,
                              max_bytes=max_stored_bytes, destination=snapshot)
                snapshot.seek(0)
                source = snapshot
            header = source.read(self._header.size)
            if len(header) != self._header.size:
                raise IntegrityError("truncated binary cache header")
            magic, identity, size, digest = self._header.unpack(header)
            if magic != b"CCZ1" or identity.hex() != key or size > self.max_bytes:
                raise IntegrityError("invalid binary cache header/key/size")
            if expected_size is not None and size != expected_size:
                raise IntegrityError("checkpoint size differs from expected evidence")
            if expected_sha256 is not None and digest.hex() != expected_sha256:
                raise IntegrityError("checkpoint sha256 differs from expected evidence")
            output = io.BytesIO()
            inflate_verified(source, output, size=size, sha256=digest.hex())
            return output.getvalue()

    def __setitem__(self, key, data):
        path = self._path(key)
        if not isinstance(data, bytes) or len(data) > self.max_bytes:
            raise ValueError("binary cache requires bounded bytes")
        if key in self and self[key] == data:
            return
        out = io.BytesIO()
        writer = DeflateWriter(out, max_bytes=self.max_bytes)
        writer.write(data)
        receipt = writer.finish()
        header = self._header.pack(b"CCZ1", bytes.fromhex(key), receipt["bytes"],
                                   bytes.fromhex(receipt["sha256"]))
        self.directory.mkdir(parents=True, exist_ok=True)
        _write_cache(path, header + out.getvalue())

    def __delitem__(self, key):
        path = self._path(key)
        if key not in self:
            raise KeyError(key)
        path.unlink()


def measure_binary_cache(parts, *, receipt=b"", max_bytes=16 * 1024 * 1024):
    """Measure one verified, content-addressed CCZ candidate in private staging.

    parts maps logical role names to bytes. The caller owns the receipt's
    format and meaning, external digests, and selection policy. Logical
    input bytes (including duplicates and receipt) are bounded by max_bytes.
    Physical file lengths count identical content only once, plus the raw
    receipt. No persistence or repair of caller-owned storage takes place.
    """
    if type(max_bytes) is not int or not 0 < max_bytes <= (1 << 30):
        raise ValueError("invalid candidate size limit")
    if type(parts) is not dict or not parts or type(receipt) is not bytes:
        raise ValueError("expected nonempty named byte parts and byte receipt")
    if len(parts) > 4096:
        raise ValueError("too many candidate parts")
    logical_bytes = len(receipt)
    for role, data in parts.items():
        if type(role) is not str or not role or type(data) is not bytes:
            raise ValueError("expected nonempty role and bytes")
        logical_bytes += len(data)
        if logical_bytes > max_bytes:
            raise ValueError("candidate input exceeds max_bytes")
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        cache = BinaryCache(root, max_bytes=max_bytes)
        records = {}
        files = {}
        for role, data in parts.items():
            digest = hashlib.sha256(data).hexdigest()
            if digest not in files:
                cache[digest] = data
                files[digest] = (root / (digest + ".ccz")).stat().st_size
            if cache.restore_verified(digest, sha256=digest, size=len(data)) != data:
                raise IntegrityError("candidate part roundtrip mismatch")
            records[role] = {"sha256": digest, "bytes": len(data), "ccz_bytes": files[digest]}
        receipt_path = root / "receipt"
        receipt_path.write_bytes(receipt)
        if receipt_path.read_bytes() != receipt:
            raise IntegrityError("candidate receipt roundtrip mismatch")
        receipt_bytes = receipt_path.stat().st_size
        ccz_bytes = sum(files.values())
    return {"parts": records, "logical_bytes": logical_bytes,
            "unique_files": len(files), "ccz_bytes": ccz_bytes,
            "receipt_bytes": receipt_bytes, "total_bytes": ccz_bytes + receipt_bytes}


def _safe_name(name: str, *, directory: bool = False) -> str:
    """Require canonical POSIX relative paths, also rejecting Windows escapes."""
    if not isinstance(name, str) or not name or "\x00" in name or "\\" in name:
        raise IntegrityError(f"unsafe tar member name: {name!r}")
    clean = name[:-1] if directory and name.endswith("/") else name
    if clean.startswith("./"):
        clean = clean[2:]  # conventional tar -C DIR . prefix; reject interior dot parts
    if (not clean or clean.startswith("/") or
            any(part in ("", ".", "..") or ":" in part for part in clean.split("/"))):
        raise IntegrityError(f"unsafe tar member name: {name!r}")
    return clean


def _source_files(source: Path):
    """Visit regular files only; reject symlinks and unreadable subdirectories."""
    if source.is_symlink():
        raise IntegrityError(f"archive source is a symlink: {source}")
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
                    raise IntegrityError(f"symlink directory in archive source: {parent / name}")
            for name in files:
                path = parent / name
                if path.is_symlink() or not stat.S_ISREG(path.lstat().st_mode):
                    raise IntegrityError(f"non-regular file in archive source: {path}")
                yield _safe_name(path.relative_to(source).as_posix()), path
    else:
        raise IntegrityError(f"archive source must be a file or directory: {source}")


def _add_tar_files(archive, source):
    total = count = 0
    for name, source_path in _source_files(source):
        flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
        fd = os.open(source_path, flags)
        with os.fdopen(fd, "rb") as handle:
            before = os.fstat(handle.fileno())
            if not stat.S_ISREG(before.st_mode):
                raise IntegrityError(f"archive input is not regular: {source_path}")
            info = tarfile.TarInfo(name)
            info.size, info.mtime, info.mode = before.st_size, 0, 0o644
            archive.addfile(info, handle)
            after = os.fstat(handle.fileno())
            if (after.st_size != before.st_size or after.st_mtime_ns != before.st_mtime_ns):
                raise IntegrityError(f"archive input changed during packing: {source_path}")
            total += info.size
            count += 1
    return total, count


def archive_write(source: Path, destination) -> dict:
    """Write plain tar to a caller-owned sink outside the source tree."""
    with tarfile.open(fileobj=destination, mode="w|") as archive:
        total, count = _add_tar_files(archive, Path(source))
    return {"files": count, "bytes": total}


def archive_pack(source: Path, out: Path) -> dict:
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
            total, count = _add_tar_files(archive, source)
        with partial.open("rb") as handle:
            digest = hashlib.file_digest(handle, "sha256").hexdigest()
        os.link(partial, out)
    finally:
        if created:
            partial.unlink(missing_ok=True)
    return {"schema": "cccc-archive/1", "path": str(out), "files": count,
            "bytes": total, "sha256": digest}


def _scan(path: Path | bytes, *, selected: str | None = None,
          partial: Path | None = None, max_bytes: int = 1 << 30,
          captured: dict[str, bytes | None] | None = None,
          max_total_bytes: int | None = None) -> list[dict]:
    """Read/hash all bodies; stage selected data privately until validation."""
    if type(max_bytes) is not int or max_bytes < 0:
        raise ValueError("max_bytes must be a nonnegative integer")
    _expected(None, max_total_bytes)
    names: set[str] = set()
    records = []
    captured_bytes = total_bytes = 0
    try:
        with (io.BytesIO(path) if isinstance(path, bytes) else Path(path).open("rb")) as handle, \
                tarfile.open(fileobj=handle, mode="r|") as archive:
            for member in archive:
                if member.isdir() and member.name in (".", "./"):
                    continue  # conventional archive root
                name = _safe_name(member.name, directory=member.isdir())
                if name in names:
                    raise IntegrityError(f"duplicate tar member: {name}")
                names.add(name)
                if member.isdir():
                    continue
                if not member.isfile():
                    raise IntegrityError(f"non-regular tar member: {name}")
                if member.size < 0:
                    raise IntegrityError(f"invalid tar member size: {name}")
                total_bytes += member.size
                if max_total_bytes is not None and total_bytes > max_total_bytes:
                    raise IntegrityError("tar member bodies exceed max_total_bytes")
                if name == selected and member.size > max_bytes:
                    raise IntegrityError(f"member exceeds --max-bytes: {name}")
                collect = captured is not None and name in captured
                if collect and member.size > max_bytes - captured_bytes:
                    raise IntegrityError("selected tar members exceed max_bytes")
                source = archive.extractfile(member)
                if source is None:
                    raise IntegrityError(f"missing tar body: {name}")
                digest, count = hashlib.sha256(), 0
                buffer = io.BytesIO() if collect else None
                with source, (buffer if buffer is not None else
                              open(partial, "wb") if partial is not None and name == selected
                              else nullcontext()) as dest:
                    while block := source.read(_CHUNK):
                        digest.update(block)
                        count += len(block)
                        if dest is not None:
                            dest.write(block)
                    if buffer is not None:
                        captured[name] = buffer.getvalue()
                        captured_bytes += count
                if count != member.size:
                    raise IntegrityError(f"truncated tar member: {name}")
                records.append({"name": name, "bytes": count, "sha256": digest.hexdigest()})
            # tarfile can silently ignore missing terminators or appended garbage.
            # Require two zero end blocks and zero-only padding after the last body.
            handle.seek(archive.offset)
            if handle.read(1024) != bytes(1024):
                raise IntegrityError("missing tar end markers")
            while padding := handle.read(_CHUNK):
                if any(padding):
                    raise IntegrityError("nonzero data after tar end markers")
    except (tarfile.TarError, EOFError, OSError) as exc:
        raise IntegrityError(f"invalid tar archive: {exc}") from exc
    return records


def archive_list(archive: Path) -> list[dict]:
    """Verify/read all regular file bodies and return JSON-friendly entries."""
    return _scan(Path(archive))


def archive_read_many(archive: Path | bytes, members: Iterable[str], *, max_bytes: int,
                      max_total_bytes: int | None = None) -> tuple[list[dict], dict[str, bytes]]:
    """Hash all regular bodies and return selected bytes after full TAR validation.

    Accept a private TAR path or immutable, already verified TAR bytes.
    max_bytes bounds the combined selected payload. max_total_bytes optionally
    bounds all logical file bodies, including unselected members (not TAR I/O).
    Returned records include unselected members for caller-owned receipt checks.
    Use an immutable/private archive and compare trusted digests for identity.
    """
    if isinstance(members, (str, bytes)):
        raise TypeError("members must be an iterable of names, not text")
    captured: dict[str, bytes | None] = {}
    for member in members:
        name = _safe_name(member)
        if name in captured:
            raise IntegrityError(f"duplicate requested tar member: {name}")
        captured[name] = None
    if not captured:
        raise ValueError("at least one tar member is required")
    source = archive if isinstance(archive, bytes) else Path(archive)
    records = _scan(source, max_bytes=max_bytes, captured=captured,
                    max_total_bytes=max_total_bytes)
    if any(data is None for data in captured.values()):
        raise IntegrityError("requested tar member not found")
    return records, {name: data for name, data in captured.items() if data is not None}


def archive_get(archive: Path, member: str, out: Path, *, max_bytes: int = 1 << 30,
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
            raise IntegrityError("tar archive sha256 mismatch")
    # Unique temporary name avoids touching another writer's .partial file.
    with tempfile.NamedTemporaryFile(dir=out.parent, prefix=f".{out.name}.",
                                     suffix=".partial", delete=False) as staging:
        partial = Path(staging.name)
    try:
        entries = _scan(archive, selected=member, partial=partial, max_bytes=max_bytes)
        result = next((entry for entry in entries if entry["name"] == member), None)
        if result is None:
            raise IntegrityError(f"member not found in tar: {member}")
        if sha256 is not None and result["sha256"] != sha256:
            raise IntegrityError(f"tar member sha256 mismatch: {member}")
        os.link(partial, out)
    finally:
        partial.unlink(missing_ok=True)
    return {"schema": "cccc-archive-member/1", "path": str(out), **result}


def verify_zip_archive(archive: Path, *, sha256: str, size: int,
                       max_archive_bytes: int = 64 << 20, max_members: int = 4096,
                       max_member_bytes: int = 64 << 20, max_total_bytes: int = 256 << 20) -> dict:
    """Verify a stable ZIP against independently supplied identity and inventory its files.

    Read-only: no extraction, network, or publication. Hash the archive and
    stream each regular member once (including ZIP CRC checks). Reject unsafe
    names, duplicates, special files and over-limit archives. Directory records
    count towards max_members but are not returned as files. Callers compare
    the member inventory against their own expected evidence.
    """
    _expected(sha256, size)
    if sha256 is None or size is None:
        raise ValueError("expected archive SHA-256 and size are required")
    for limit in (max_archive_bytes, max_members, max_member_bytes, max_total_bytes):
        if type(limit) is not int or limit < 0:
            raise ValueError("ZIP limits must be nonnegative integers")
    with Path(archive).open("rb") as source:
        identity = verify_stream(source, sha256=sha256, size=size,
                                 max_bytes=max_archive_bytes)
        source.seek(0)
        try:
            with zipfile.ZipFile(source) as package:
                infos = package.infolist()
                if len(infos) > max_members:
                    raise IntegrityError("ZIP member count exceeds limit")
                names, files, selected = set(), set(), []
                total = 0
                for info in infos:
                    directory = info.is_dir()
                    name = _safe_name(info.orig_filename, directory=directory)
                    if info.orig_filename != name + ("/" if directory else ""):
                        raise IntegrityError("noncanonical ZIP member name")
                    if name in names:
                        raise IntegrityError("duplicate ZIP member")
                    names.add(name)
                    mode = stat.S_IFMT(info.external_attr >> 16) if info.create_system == 3 else 0
                    if mode not in (0, stat.S_IFDIR if directory else stat.S_IFREG):
                        raise IntegrityError("non-regular ZIP member")
                    if info.flag_bits & 1:
                        raise IntegrityError("encrypted ZIP member")
                    if directory:
                        if info.file_size != 0:
                            raise IntegrityError("ZIP directory has a body")
                        continue
                    files.add(name)
                    total += info.file_size
                    if info.file_size > max_member_bytes or total > max_total_bytes:
                        raise IntegrityError("ZIP uncompressed size exceeds limit")
                    selected.append((name, info))
                for name in names:
                    parts = name.split("/")
                    if any("/".join(parts[:i]) in files for i in range(1, len(parts))):
                        raise IntegrityError("ZIP file/directory conflict")
                records = []
                for name, info in selected:
                    with package.open(info) as member:
                        measured = verify_stream(member, size=info.file_size,
                                                 max_bytes=max_member_bytes)
                    records.append({"name": name, **measured})
        except (zipfile.BadZipFile, NotImplementedError, RuntimeError, zlib.error, EOFError) as exc:
            raise IntegrityError("invalid ZIP archive") from exc
    return {"schema": "cccc-zip-verification/1", **identity,
            "member_count": len(records), "uncompressed_bytes": total,
            "members": sorted(records, key=lambda row: row["name"])}


def _line(meta: dict[str, object], icon: str) -> str:
    return f"{icon} {meta['id']}  {meta['mime']}  {meta['bytes']} B  {str(meta['sha256'])[:8]}"


def main(argv: list[str] | None = None) -> int:
    """⌨️ The CLI: put / get / ls / drop / sync / spell / unspell. Returns the exit code (0 ok, 1 error)."""
    parser = argparse.ArgumentParser(prog="cacherecycle", description="♻️ one JSONL store for small assets (Base64)")
    parser.suggest_on_error = True
    parser.add_argument("--store", default=STORE, help="🏛 store file (default: store.jsonl next to this script)")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("put", help="📥 store a file under an id")
    p.add_argument("file")
    p.add_argument("--id", required=True, help="🏷 id: the repository name as written, a dot and what it is, e.g. OnTautoLogy.favicon")
    p.add_argument("--mime", help="default: guessed from the file name")
    p.add_argument("--max-bytes", type=int, default=1 << 20, help="📏 size limit in bytes; 0 = no limit (default 1048576)")
    p = sub.add_parser("get", help="📤 write the bytes of a spec (ID, ID@192, ID@180:opaque, ID@16,32,48) to a file")
    p.add_argument("spec")
    p.add_argument("--out", required=True, help="output file, or - for stdout")
    p = sub.add_parser("ls", help="📋 list entries")
    p.add_argument("prefix", nargs="?", default="", help="optional id prefix (case-insensitive), e.g. Aoi.")
    p.add_argument("--mime", help="filter by MIME type, e.g. text/markdown")
    p = sub.add_parser("drop", help="🗑 remove an entry")
    p.add_argument("id")
    p = sub.add_parser("sync", help="⚡ write the wanted items (ID@… or NAME=ID@…) into the cache and tidy it")
    p.add_argument("items", nargs="+")
    p.add_argument("--cache", default=CACHE, help="⚡ cache folder (default: .cache/assets)")
    letters = argparse.ArgumentParser(add_help=False)                     # 🔤 what spell and unspell share
    kinds = letters.add_mutually_exclusive_group()
    kinds.add_argument("--kinds", type=int, choices=(64, 128, 4096), default=64,
                         help="🔤 64 hiragana (to type back), 128 kana + A–Z, 4096 with kanji (to paste; the fewest characters)")
    kinds.add_argument("--alphabet", help="🔤 your own characters instead, a power of two of them (2, 4 … 65536)")
    p = sub.add_parser("spell", parents=[letters], help="📜 a file or an asset as a spell (ふっかつのじゅもん)")
    source = p.add_mutually_exclusive_group(required=True)
    source.add_argument("--file", help="a file, or - for stdin")
    source.add_argument("--spec", help="an asset of the store: ID, ID@192 …")
    p.add_argument("--one-line", action="store_true", help="one line instead of lines of 5 7 5")
    p = sub.add_parser("unspell", parents=[letters], help="📜 a spell back to its bytes")
    p.add_argument("file", help="the spell (a text file), or - for stdin")
    p.add_argument("--out", required=True, help="output file, or - for stdout")
    p = sub.add_parser("archive", help="📦 standard tar pack/list/get with integrity checks")
    commands = p.add_subparsers(dest="archive_command", required=True)
    cp = commands.add_parser("pack")
    cp.add_argument("source", type=Path)
    cp.add_argument("--out", required=True, type=Path)
    cl = commands.add_parser("list")
    cl.add_argument("archive", type=Path)
    cg = commands.add_parser("get")
    cg.add_argument("archive", type=Path)
    cg.add_argument("member")
    cg.add_argument("--out", type=Path)
    cg.add_argument("--max-bytes", type=int, default=1 << 30)
    cg.add_argument("--sha256")
    cg.add_argument("--archive-sha256")
    p = sub.add_parser("cache", help="content-addressed verified byte cache (local directory)")
    p.add_argument("--directory", required=True, type=Path)
    p.add_argument("--max-bytes", type=int, default=16 * 1024 * 1024)
    commands = p.add_subparsers(dest="cache_command", required=True)
    cp = commands.add_parser("put")
    cp.add_argument("file", type=Path)
    cg = commands.add_parser("get")
    cg.add_argument("key")
    cg.add_argument("--sha256", required=True)
    cg.add_argument("--size", type=int, required=True)
    cg.add_argument("--out", required=True, help="new output file, or - for stdout")
    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="backslashreplace")  # emoji on a cp1252 console must not crash
    try:
        if args.command == "cache":
            cache = BinaryCache(args.directory, max_bytes=args.max_bytes)
            if args.cache_command == "put":
                with args.file.open("rb") as source:
                    data = source.read(cache.max_bytes + 1)
                if len(data) > cache.max_bytes:
                    raise ValueError("binary cache input exceeds max_bytes")
                digest = hashlib.sha256(data).hexdigest()
                if digest in cache:
                    cache.restore_verified(digest, sha256=digest, size=len(data))
                else:
                    cache[digest] = data
                    cache.restore_verified(digest, sha256=digest, size=len(data))
                print(json.dumps({"key": digest, "sha256": digest, "size": len(data)},
                                 separators=(",", ":")))
            else:
                data = cache.restore_verified(args.key, sha256=args.sha256, size=args.size)
                if args.out == "-":
                    sys.stdout.buffer.write(data)
                else:
                    with Path(args.out).open("xb") as out:
                        out.write(data)
        elif args.command == "archive":
            if args.archive_command == "pack":
                print(json.dumps(archive_pack(args.source, args.out), ensure_ascii=False))
            elif args.archive_command == "list":
                for member in archive_list(args.archive):
                    print(json.dumps(member, ensure_ascii=False))
            else:
                print(json.dumps(archive_get(args.archive, args.member, args.out or Path(args.member).name,
                                             max_bytes=args.max_bytes, sha256=args.sha256,
                                             archive_sha256=args.archive_sha256), ensure_ascii=False))
        elif args.command == "put":
            meta = put(args.file, args.id, mime=args.mime, store=args.store, max_bytes=args.max_bytes or None)
            print(_line(meta, "📥" if meta["changed"] else "♻️"))
        elif args.command == "get":
            data = derive(args.spec, store=args.store)
            if args.out == "-":
                sys.stdout.buffer.write(data)
            else:
                Path(args.out).write_bytes(data)
                print(f"📤 {args.spec} → {args.out}")
        elif args.command == "ls":
            rows = ls(prefix=args.prefix, mime=args.mime, store=args.store)
            print("\n".join(_line(meta, "🧊") for meta in rows) if rows else "🫙 (empty)")
        elif args.command == "drop":
            print(_line(drop(args.id, store=args.store), "🗑"))
        elif args.command == "spell":
            data = (sys.stdin.buffer.read() if args.file == "-" else Path(args.file).read_bytes()) if args.file else derive(
                args.spec, store=args.store)
            print(spell(data, args.alphabet or args.kinds, wrap=not args.one_line))
        elif args.command == "unspell":
            text = sys.stdin.read() if args.file == "-" else Path(args.file).read_text(encoding="utf-8")
            data = unspell(text, args.alphabet or args.kinds)
            if args.out == "-":
                sys.stdout.buffer.write(data)
            else:
                Path(args.out).write_bytes(data)
                print(f"📜 {len(data)} B → {args.out}")
        else:
            report = sync(args.items, store=args.store, cache=args.cache)
            for key, icon in (("written", "✍️"), ("kept", "✅"), ("removed", "🧹")):
                for path in report[key]:
                    print(f"{icon} {path}")
    except (KeyError, ValueError, OSError, zlib.error) as error:
        print(f"❌ {error.args[0] if isinstance(error, KeyError) else error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
