"""Optional Unicode/CLDR emoji-name acquisition and lookup for QueRyu.

This is a specialized feature, not part of the canonical standalone queryu.py.
Use "from queryulib import emoji" for Python or "python queryu.py emoji"
for the sole CLI route. QueRyu owns the verified cache.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import io
import json
import re
import sys
import tarfile
import urllib.parse
import urllib.request
from pathlib import Path

from queryu import _Cache, load_vendored, read_json_or_toon

XPROBE = load_vendored("queryu_xprobe", "vendor/xprobe.py")   # owns the emoji grammar and identity form

# ──── emoji ───────────────────────────────────────────────────────────────────────────────────────────────
# Emoji names from Unicode data acquired through npm, cached and accumulated for offline reuse.
#
# unicode.org is often unreachable from sandboxes and CI, while the npm registry is
# not. ``unicode-emoji-json`` republishes unicode.org's emoji-test.txt (CLDR short
# names, groups, versions) as JSON. This module:
#
# 1. acquires that tarball once (registry metadata -> tarball, sha512 integrity
#    checked) into a QueRyu ``Cache`` with provenance, or reads it back offline;
# 2. reads names, groups and versions from it (stdlib ``tarfile``/``json``);
# 3. accumulates the names of emoji actually used into a small committed 📜 TOON
#    (``emoji_names.toon``) that keeps working with no network at all, and only
#    ever grows (entries are added, never dropped).
#
# Lookups prefer the accumulated table, then the cached package. A skin-tone or hair
# variant missing from both is named from its base and components
# (``thumbs up: medium skin tone``), the CLDR pattern.
#
#     python emoji_data.py --cache data/raw/npm --names emoji_names.toon --use inventory.json
#     python emoji_data.py --cache data/raw/npm --offline --lookup TEXT
#     python emoji_data.py --names emoji_names.toon --lookup TEXT        # no cache, no network

_EMOJI_REGISTRY = "https://registry.npmjs.org"
EMOJI_DEFAULT_PACKAGE = ("unicode-emoji-json", "0.9.0")
_EMOJI_MAX_BYTES = 20 * 1024 * 1024
_EMOJI_COMPONENTS = {"\U0001F3FB": "light skin tone", "\U0001F3FC": "medium-light skin tone",
              "\U0001F3FD": "medium skin tone", "\U0001F3FE": "medium-dark skin tone",
              "\U0001F3FF": "dark skin tone", "\U0001F9B0": "red hair", "\U0001F9B1": "curly hair",
              "\U0001F9B3": "white hair", "\U0001F9B2": "bald"}
_EMOJI_PACKAGE = re.compile(r"(?:@[a-z0-9][a-z0-9._-]*/)?[a-z0-9][a-z0-9._-]*\Z")
_EMOJI_VERSION = re.compile(r"\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?\Z")


def _emoji_get(url: str, opener, limit: int) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "queryu-emoji-data/1",
                                                   "Accept": "application/json, application/octet-stream"})
    with opener(request, timeout=60) as response:
        data = response.read(limit + 1)
    if len(data) > limit:
        raise ValueError(f"{url}: larger than {limit} bytes")
    return data


def npm_tarball(cache: _Cache, package: str = EMOJI_DEFAULT_PACKAGE[0], version: str = EMOJI_DEFAULT_PACKAGE[1], *,
                offline: bool = False, opener=urllib.request.urlopen) -> tuple[bytes, dict]:
    """The package tarball and its manifest entry: from the cache, or fetched once.

    The exact version is required (no ``latest``), so a cache key names one
    immutable tarball. Fetching reads the registry's version metadata, accepts only
    a tarball on the registry host, and checks the sha512 ``integrity`` before
    storing. ``offline=True`` never touches the network and raises LookupError
    when the version was never cached.
    """
    if not _EMOJI_PACKAGE.match(package) or not _EMOJI_VERSION.match(version):
        raise ValueError("package must be an npm name and version an exact x.y.z")
    key = f"npm:{package}@{version}"
    entry = cache.latest().get(key)
    if entry is not None:
        return cache.body_bytes(entry), entry
    if offline:
        raise LookupError(f"{key} is not cached; run once with network access")
    meta = json.loads(_emoji_get(f"{_EMOJI_REGISTRY}/{urllib.parse.quote(package, safe='@')}/{version}", opener, 4 * 1024 * 1024))
    dist = meta.get("dist") or {}
    tarball, integrity = dist.get("tarball"), dist.get("integrity") or ""
    if urllib.parse.urlsplit(tarball or "").netloc != urllib.parse.urlsplit(_EMOJI_REGISTRY).netloc:
        raise ValueError(f"{key}: tarball is not on the registry host: {tarball!r}")
    if not integrity.startswith("sha512-"):
        raise ValueError(f"{key}: registry metadata has no sha512 integrity")
    data = _emoji_get(tarball, opener, _EMOJI_MAX_BYTES)
    if base64.b64encode(hashlib.sha512(data).digest()).decode() != integrity[7:]:
        raise ValueError(f"{key}: tarball does not match its sha512 integrity")
    entry = cache.put(key, tarball, "npm", 200, data, {})
    return data, {**entry, "integrity": integrity}


def emoji_records(tarball: bytes) -> dict[str, dict]:
    """identity -> {emoji, name, group, unicode_version, emoji_version, skin_tone_support}."""
    with tarfile.open(fileobj=io.BytesIO(tarball), mode="r:gz") as archive:
        member = archive.getmember("package/data-by-emoji.json")
        if not member.isfile() or member.size > _EMOJI_MAX_BYTES:
            raise ValueError("package/data-by-emoji.json is missing or too large")
        data = json.loads(archive.extractfile(member).read().decode("utf-8"))
    out = {}
    for emoji, row in data.items():
        if not isinstance(row, dict) or not isinstance(row.get("name"), str):
            raise ValueError(f"unexpected record for {emoji!r}")
        out[XPROBE.emoji_identity(emoji)] = {"emoji": emoji, "name": row["name"], "group": row.get("group"),
                                "unicode_version": row.get("unicode_version"),
                                "emoji_version": row.get("emoji_version"),
                                "skin_tone_support": bool(row.get("skin_tone_support"))}
    return out


def name_for(sequence: str, names: dict[str, str]) -> str | None:
    """CLDR-style name from ``names`` (identity -> name); variants named from base + components."""
    key = XPROBE.emoji_identity(sequence)
    if key in names:
        return names[key]
    parts = [_EMOJI_COMPONENTS[c] for c in key if c in _EMOJI_COMPONENTS]
    base = "".join(c for c in key if c not in _EMOJI_COMPONENTS).replace("\u200d\u200d", "\u200d").strip("\u200d")
    if parts and base in names:
        return names[base] + ": " + ", ".join(dict.fromkeys(parts))
    return None


def _toon():
    """📜 Ironmate's json_structure (parse_toon / dump_toon) with its pinned codec."""
    return load_vendored("queryu_json_structure", "vendor/json_structure.py")


def load_names(path: Path) -> dict:
    """The committed 📜 TOON table (``queryu.emoji-names/1``); an absent file is an empty table."""
    if not path.exists():
        return {"schema": "queryu.emoji-names/1", "sources": [], "names": {}}
    data = _toon().parse_toon(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("schema") != "queryu.emoji-names/1" or not isinstance(data.get("names"), dict):
        raise ValueError(f"{path}: not a queryu.emoji-names/1 table")
    return data


def accumulate(path: Path, identities, records: dict[str, dict], source: dict) -> dict:
    """Add names for ``identities`` to the committed table; never remove or rename entries.

    Returns ``added``, ``kept`` and ``unknown`` (no name in the package, even via
    base + components). The file is rewritten sorted, so diffs stay reviewable.
    """
    table = load_names(path)
    names = table["names"]
    package_names = {key: row["name"] for key, row in records.items()}
    added, kept, unknown = [], [], []
    for item in sorted({XPROBE.emoji_identity(i) for i in identities}):
        if item in names:
            kept.append(item)
            continue
        name = name_for(item, package_names)
        if name is None:
            unknown.append(item)
            continue
        names[item] = name
        added.append(item)
    if added and source not in table["sources"]:
        table["sources"].append(source)
    table["names"] = dict(sorted(names.items()))
    if added or not path.exists():
        path.write_text(_toon().dump_toon(table), encoding="utf-8")
    return {"added": added, "kept": kept, "unknown": unknown, "total": len(names)}


def icon_identities(data: dict) -> tuple[list[str], list[str]]:
    """Project a decoded TOON icon registry onto Unicode emoji identities.

    Concept IDs and labels belong to its author; QueRyu only registers Unicode
    names. Non-emoji symbols, kaomoji and images are not CLDR emoji requests.
    Reused glyphs may be legitimate in distinct display scopes.
    """
    if not isinstance(data, dict) or set(data) != {"icons"} or not isinstance(data["icons"], list):
        raise ValueError("expected a decoded icons registry")
    seen, identities, skipped = set(), [], []
    for row in data["icons"]:
        if not isinstance(row, dict) or not isinstance(row.get("id"), str) or not row["id"].strip():
            raise ValueError("each icon requires a nonempty concept id")
        key = row["id"]
        if key in seen:
            raise ValueError(f"duplicate icon concept: {key}")
        seen.add(key)
        value = row.get("emoji")
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{key}: emoji must be a nonempty string")
        tokens = XPROBE.emoji_sequences(value)
        if len(tokens) == 1 and tokens[0]["emoji"] == value:
            identities.append(tokens[0]["identity"])
        else:
            skipped.append(key)
    return sorted(set(identities)), skipped


def _emoji_identities_from(path: Path) -> tuple[list[str], list[str]]:
    """Read a JSON or TOON inventory, emoji list or icon registry; '-' reads stdin."""
    data = read_json_or_toon(sys.stdin.read() if path == Path("-") else path.read_text(encoding="utf-8"))
    if isinstance(data, dict) and data.get("schema") == "xprobe.emoji-inventory.v1":
        return [row["identity"] for row in data["emoji"]], []
    if isinstance(data, list) and all(isinstance(x, str) for x in data):
        return data, []
    if isinstance(data, dict) and "icons" in data:
        return icon_identities(data)
    raise ValueError(f"{path}: expected an xprobe emoji inventory, a list or icons")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="queryu.py emoji", description="😀 Emoji names from Unicode data acquired through npm, cached and accumulated for offline reuse.")
    ap.add_argument("--cache", type=Path, help="QueRyu cache directory for npm tarballs")
    ap.add_argument("--package", default="@".join(EMOJI_DEFAULT_PACKAGE), help="NAME@x.y.z (default: %(default)s)")
    ap.add_argument("--offline", action="store_true", help="use only the cache; never touch the network")
    ap.add_argument("--names", type=Path, help="accumulated 📜 TOON table (queryu.emoji-names/1) to read and grow")
    ap.add_argument("--use", type=Path, help="add emoji from xprobe inventory, list or icons (JSON or 📜 TOON; - reads stdin)")
    ap.add_argument("--all", action="store_true", help="add every emoji in the package to --names")
    ap.add_argument("--lookup", metavar="TEXT", help="print a name for each emoji in TEXT")
    args = ap.parse_args(argv)
    package, _, version = args.package.rpartition("@")
    records, source = {}, None
    try:
        if args.cache is not None:
            data, entry = npm_tarball(_Cache(args.cache), package, version, offline=args.offline)
            records = emoji_records(data)
            source = {"package": package, "version": version, "url": entry.get("url"),
                      "sha256": entry["sha256"], "fetched_at": entry.get("fetched_at")}
        if args.use or args.all:
            if not args.names or not records:
                ap.error("--use/--all need --names and --cache")
            identities, skipped = (list(records), []) if args.all else _emoji_identities_from(args.use)
            report = accumulate(args.names, identities, records, source)
            print(f"emoji names: +{len(report['added'])} kept {len(report['kept'])} "
                  f"unknown {len(report['unknown'])} total {report['total']}")
            for concept in skipped:
                print(f"  non-emoji icon {concept}")
            for item in report["unknown"]:
                print(f"  unknown {item} " + " ".join("U+%04X" % ord(c) for c in item))
        if args.lookup is not None:
            names = {k: r["name"] for k, r in records.items()}
            if args.names:
                names.update(load_names(args.names)["names"])
            found = 0
            for token in (row["emoji"] for row in XPROBE.emoji_sequences(args.lookup)):
                name = name_for(token, names)
                found += name is not None
                print(f"{token}\t{name or '(unknown)'}")
            return 0 if found else 1
    except (LookupError, ValueError, OSError) as error:
        print(f"emoji_data: {error}", file=sys.stderr)
        return 2
    return 0
