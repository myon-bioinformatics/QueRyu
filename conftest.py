"""QueRyu 単独リポジトリ用。サイクルデータ・blueprobe の fixture・nagoyaction/nagoyalib は Aoi に残す（AOI_ROOT）。

BlueProbe（抽出）は最新 main の BlueProbe checkout を PYTHONPATH で渡す。Aoi の blueprobe/ は使わない。
テストでは球団表を tests/fixtures/teams.toon（📜 TOON 原本）から入れる（本番は呼び出し側が ask.set_teams / --teams で渡す）。
"""
import os, sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent


def _root() -> Path:
    # Aoi の場所は AOI_ROOT で受け取る（Aoi の中では Aoi の conftest.py が入れる）。ここでは推定しない
    value = os.environ.get("AOI_ROOT")
    here = Path(__file__).resolve().parent
    if not value and (here.parent / "aoi_paths.py").is_file():
        # Aoi に subtree として埋め込まれ、子のディレクトリだけで pytest を動かしたとき（rootdir が子になる）
        value = str(here.parent)
    if not value:
        raise pytest.UsageError("AOI_ROOT=<Aoi のルート> を渡す（.github/workflows/ci.yml と同じ）")
    root = Path(value).expanduser().resolve()
    # テストのデータの場所（cycles/ の既定のサイクルなど）は Aoi の aoi_paths.py に聞く。QueRyu には置かない
    if str(root) not in sys.path:
        sys.path.append(str(root))
    return root


def _blueprobe_origin_is_allowed(origin: Path, root: Path, here: Path = HERE) -> bool:
    """Embedded subtree uses Aoi/blueprobe; standalone must use an external checkout."""
    if here == root / "queryu":
        return origin.parent == root / "blueprobe"
    return root not in origin.parents


def pytest_configure(config):
    root = _root()
    if not (root / "cycles").is_dir():
        raise pytest.UsageError(f"Aoi cycle data missing: {root}")
    # In Aoi use the synchronized subtree. Standalone CI supplies an immutable
    # NagoyAction checkout independently of the Aoi result-data checkout.
    value = os.environ.get("NAGOYA_ROOT")
    nagoya = Path(value).resolve() if value else root / "nagoyaction"
    if not (nagoya / "nagoyalib" / "inbox.py").is_file():
        raise pytest.UsageError(f"Canonical NagoyAction checkout missing: {nagoya}")
    if str(nagoya) not in sys.path:
        sys.path.append(str(nagoya))
    from nagoyalib import inbox
    if Path(inbox.__file__).resolve() != (nagoya / "nagoyalib" / "inbox.py").resolve():
        raise pytest.UsageError(f"NagoyAction origin mismatch: {inbox.__file__}")
    try:
        import blueprobe
    except ImportError as error:
        raise pytest.UsageError(
            f"blueprobe を import できない（{error}）。BlueProbe を checkout して PYTHONPATH に渡す"
        ) from None
    origin = Path(blueprobe.__file__).resolve()
    if not _blueprobe_origin_is_allowed(origin, root):
        raise pytest.UsageError(f"blueprobe の出どころが不正（{origin}）。単独では外部 checkout、Aoi 内では Aoi/blueprobe を使う")


def pytest_report_header(config):
    import blueprobe
    return [f"AOI_ROOT={_root()}", f"blueprobe={Path(blueprobe.__file__).resolve()}"]


def _own_module_origin_is_allowed(origin: Path, here: Path = HERE) -> bool:
    """QueRyu modules must come from this checkout."""
    return here.resolve() in origin.resolve().parents


def pytest_sessionfinish(session, exitstatus):
    wrong = {}
    for name, module in tuple(sys.modules.items()):
        if name != "queryu" and name != "queryulib" and not name.startswith("queryulib."):
            continue
        origin = getattr(module, "__file__", None)
        if origin is not None and not _own_module_origin_is_allowed(Path(origin)):
            wrong[name] = origin
    if wrong:
        if exitstatus == pytest.ExitCode.OK:
            session.exitstatus = pytest.ExitCode.TESTS_FAILED
        terminal = session.config.pluginmanager.get_plugin("terminalreporter")
        if terminal is not None:
            terminal.write_sep("=", "QueRyu のモジュールが別の場所から読まれた")
            for name, origin in sorted(wrong.items()):
                terminal.write_line(f"{name}: {origin}")


@pytest.fixture(scope="session")
def aoi_root() -> Path:
    return _root()


TEAMS_FILE = HERE / "tests" / "fixtures" / "teams.toon"  # 📜 read by ask.load_teams, the same reader as --teams


@pytest.fixture(autouse=True)
def _ask_teams():
    from queryulib import ask
    before = dict(ask.TEAMS)
    ask.set_teams(ask.load_teams(TEAMS_FILE))
    yield
    ask.set_teams(before)
