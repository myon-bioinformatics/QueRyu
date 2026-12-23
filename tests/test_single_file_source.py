"""Canonical queryu.py: a single source file, not a generated stub or shim."""
import shutil
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_canonical_queryu_source_isolated_cache_sha_and_plain_bundle(tmp_path):
    shutil.copyfile(ROOT / "queryu.py", tmp_path / "queryu.py")
    program = """
import hashlib, sys
from pathlib import Path
sys.path.insert(0, '.')
import queryu
assert 'queryulib' not in sys.modules
assert 'queryu_cli_args' not in sys.modules
cache = queryu.Cache(Path('verified'))
row = cache.put('k','https://example.invalid/k','group',200,b'original',{})
assert cache.body_bytes(row) == b'original'
assert cache.snapshot(row)['response_sha256'] == hashlib.sha256(b'original').hexdigest()
assert not hasattr(queryu, 'archive')
assert not hasattr(queryu, 'temporary_compressed')
receipt = queryu.share.export_bundle(cache, [row], Path('share.tar'))
other = queryu.Cache(Path('restored'))
assert queryu.share.import_bundle(other, Path('share.tar'))['added'] == 1
assert other.body_bytes(queryu.share.query(other)[0]) == b'original'
assert receipt['sha256'] == hashlib.sha256(Path('share.tar').read_bytes()).hexdigest()
assert 'queryu_cacherecycle' not in sys.modules
assert queryu.read_json_or_toon('{"a": [1]}') == {'a': [1]}  # JSON stays stdlib in a lone copy
try:
    queryu.read_json_or_toon('a: 1')
except ValueError:
    pass
else:
    raise AssertionError('TOON needs the vendored Ironmate reader')
(cache.root / row['file']).write_bytes(b'corrupted')
try:
    cache.body_bytes(row)
except queryu.CacheIntegrityError:
    pass
else:
    raise AssertionError('corrupt cache must fail closed')
"""
    proc = subprocess.run([sys.executable, "-I", "-S", "-c", program], cwd=tmp_path,
                          text=True, capture_output=True, timeout=30, check=False)
    assert proc.returncode == 0, proc.stderr


def test_optional_sources_share_canonical_loader(monkeypatch):
    import runpy
    from unittest.mock import patch
    from types import ModuleType
    import pytest

    import queryu
    from queryulib import suggest

    provider = queryu.load_vendored("queryu_cli_args", "vendor/cli_args.py")
    with patch.object(provider, "load_vendored", wraps=provider.load_vendored) as delegate:
        codec = queryu._cccc()
        assert codec is queryu._cccc()
        namespace = runpy.run_path(str(ROOT / "queryulib/suggest.py"))
        assert namespace["np"] is suggest.np and suggest.np.__name__ == "numpy"  # the locked dev group
        assert [call.args for call in delegate.call_args_list if call.args[0] != "queryu_cli_args"] == [
            ("queryu_cacherecycle", ROOT / "vendor/cacherecycle.py"),
            ("queryu_cacherecycle", ROOT / "vendor/cacherecycle.py"),
        ]
    # A preloaded foreign name must fail closed rather than return that module.
    monkeypatch.setitem(sys.modules, "queryu_cacherecycle", ModuleType("queryu_cacherecycle"))
    with pytest.raises(ImportError, match="another source"):
        queryu._cccc()
