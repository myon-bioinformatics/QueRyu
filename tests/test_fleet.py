"""🌐 Fleet contracts through the parent's shared checks (vendor/fleet_check.py):
🔒 vendor lock · 📌 parent pins · 🧾 frozen benchmark evidence and CI source receipts.

Aoi は子を subtree で持ち、全部の子のテストを1回の pytest で動かす。最上位の `vendor` パッケージは子どうしで
ぶつかるので、fleet_check はファイルの場所から固有の名前で読み込む。
"""
import sys
import hashlib, os, subprocess, unittest
from pathlib import Path

import pytest


from _cli import load_vendored


ROOT = Path(__file__).resolve().parents[1]
fleet = load_vendored("queryu_fleet_check", "vendor/fleet_check.py")

PARENT_WORKFLOW_PIN = "main"  # 🔁 own sources follow main, as the siblings' do (2026-12-01)
ACCEPTED = {"vendor/fleet_check.py": "eee8c096fc753465a5d5a26264e64c12e555638f",
            "vendor/cli_args.py": "dcf92b0bc82cab0b595251edbfe7870526e314ef",
            "vendor/cli_args-LICENSE": "dcf92b0bc82cab0b595251edbfe7870526e314ef",
            "vendor/gh_identity.py": "89c69ac90c525dd3adafcaa5e0f9a70cbf24a49e",
            "vendor/gh_identity-LICENSE": "89c69ac90c525dd3adafcaa5e0f9a70cbf24a49e",
            "vendor/cacherecycle.py": "0419cb935504f2c1ee6d1f05a6f4bd8a05d33bde",        # 📜 CaChereCyCle #37 (spell)
            "vendor/CaChereCyCle-LICENSE": "0419cb935504f2c1ee6d1f05a6f4bd8a05d33bde"}
SOURCES = {  # destination -> (repository, source)
    "vendor/aoi/shrink/numpy_min.py": ("myon-bioinformatics/Aoi", "shrink/numpy_min.py"),
    "vendor/fleet_check.py": (fleet.PARENT, "fleet_check.py"),
    "vendor/cli_args.py": ("myon-bioinformatics/cli_args", "cli_args.py"),
    "vendor/cli_args-LICENSE": ("myon-bioinformatics/cli_args", "LICENSE"),
    "vendor/gh_identity.py": ("myon-bioinformatics/gh_identity", "gh_identity.py"),
    "vendor/gh_identity-LICENSE": ("myon-bioinformatics/gh_identity", "LICENSE"),
    "vendor/cacherecycle.py": ("myon-bioinformatics/CaChereCyCle", "cacherecycle.py"),
    "vendor/CaChereCyCle-LICENSE": ("myon-bioinformatics/CaChereCyCle", "LICENSE"),
}


# ==== 🔒 vendor lock（旧 test_queryu_numpy_min.py の lock 照合。Aoi の checkout とのずれは test_queryu_numpy_min.py に残した）

def test_vendor_loading_delegates_to_locked_cli_args():
    from unittest.mock import patch

    provider = load_vendored("queryu_cli_args", "vendor/cli_args.py")
    with patch.object(provider, "load_vendored", wraps=provider.load_vendored) as delegate:
        assert load_vendored("queryu_fleet_check", "vendor/fleet_check.py") is fleet
        delegate.assert_called_once_with("queryu_fleet_check", ROOT / "vendor/fleet_check.py")


def test_vendor_lock_matches_vendored_copy():
    rows = fleet.check_lock(ROOT, commits=ACCEPTED)
    assert {where: (row["repository"], row["source"]) for where, row in rows.items()} == SOURCES
    for row in rows.values():
        assert set(row) == {"repository", "ref", "commit", "source", "destination", "blob_sha", "sha256"}


# ==== 📌 parent pins: local rollout contract; adopted vendor locks are deliberately independent

def test_parent_workflow_references_use_reviewed_rollout_commit():
    refs = fleet.parent_refs(ROOT)  # mutable and shortened references are captured too
    assert refs, "shared parent references must remain observable"
    assert set(refs) == {PARENT_WORKFLOW_PIN}, refs


# ==== 🧾 Frozen historical query-memory result; only current code is executed.

def test_query_retention_keeps_evidence_without_obsolete_benchmark():
    import json

    assert not (ROOT / "scripts/benchmark_query_retention.py").exists()
    receipt = json.loads((ROOT / "docs/query-retention-measurement.json").read_text(encoding="utf-8"))
    assert receipt["baseline_sha"] == "4c59cb00ca2ba898573e4af95bc4a63492aa5eb9"
    assert (receipt["rows"], receipt["keys"]) == (100000, 100)
    assert set(receipt["peak_bytes"]) == {"baseline", "current"}
    assert all(len(samples) == 3 and all(type(n) is int and n >= 0 for n in samples)
               for samples in receipt["peak_bytes"].values())


# ==== 🧾 CI receipts（旧 test_ci_blueprobe_sources.py）: select the pinned layout without relaxing byte identity


@pytest.mark.parametrize('layout', ['probelib/', '', 'npb/'])
@pytest.mark.parametrize('damage', ['none', 'missing', 'changed'])
def test_source_receipts(tmp_path, layout, damage, monkeypatch):
    import sys
    sys.path.insert(0, str(ROOT / 'scripts'))
    import ci_checks

    repo = tmp_path / 'repo'
    repo.mkdir()
    subprocess.run(['git', 'init', '-q', str(repo)], check=True)
    files = ['blueprobe.py', layout + 'npb_calendar.py', layout + 'npb_team_annual.py']
    for name in files:
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('# pinned ' + name + '\n')
    subprocess.run(['git', '-C', str(repo), 'add', '.'], check=True)
    subprocess.run(['git', '-C', str(repo), '-c', 'user.name=Test', '-c', 'user.email=test@example.invalid',
                    'commit', '-qm', 'fixture'], check=True)
    target = repo / files[-1]
    if damage == 'missing':
        target.unlink()
    elif damage == 'changed':
        target.write_text('# not the pinned blob\n')
    summary = tmp_path / 'summary'
    monkeypatch.setenv('GITHUB_STEP_SUMMARY', str(summary))
    try:
        ci_checks.check_source(repo, 'blueprobe.py', strict=True)
        ci_checks.check_source(repo, 'probelib/npb_calendar.py', strict=True)
        ci_checks.check_source(repo, 'probelib/npb_team_annual.py', strict=True)
        ok = True
    except SystemExit:
        ok = False
    assert ok == (damage == 'none' and layout == 'probelib/')
    if ok:
        for name in files:
            path = repo / name
            assert f'{path}: {hashlib.sha256(path.read_bytes()).hexdigest()}' in summary.read_text()


# 🧰 Scripts: 📝 each one describes itself and ⌨️ one that reads sys.argv declares its arguments (argparse /
# cli_args). Read with ast, never run; the portfolio's script catalog reads the same facts.

class ScriptsDescribeThemselves(unittest.TestCase):
    def test_every_script_has_a_description_and_declared_arguments(self):
        fleet.check_scripts(fleet.repo_root(__file__))

    def test_pull_request_ci_stays_quick(self):
        # ⏱ push limited to branches, superseded PR runs cancelled, every job timed (fleet_check.check_ci)
        fleet.check_ci(fleet.repo_root(__file__))

    def test_queryu_imports_only_the_standard_library_its_core_and_blueprobe(self):
        root = fleet.repo_root(__file__)
        fleet.check_imports(root, "queryu.py", allow=("blueprobe", "probelib"))

    def test_no_top_level_vendor_package_imports(self):
        assert fleet.check_no_vendor_package_imports(ROOT) == []


def test_parity_has_only_the_automatic_ci_entry():
    assert not (ROOT / ".github/workflows/python-result-parity.yml").exists()
    parity = fleet.workflow_job(ROOT, "python-result-parity")
    assert "github.event_name == 'pull_request' || github.event_name == 'push'" in parity
    assert parity.count('candidate-versions: "3.12"') == 2
    assert parity.count("compare-python-results@main") == 2
    assert "Compare emoji lookup against Python 3.15" in parity
    assert "Compare offline cache snapshots against Python 3.15" in parity


def test_shared_failure_handoff_declarations():
    # Repository-specific expectations using the existing shared job reader.
    job = fleet.workflow_job(ROOT, "failure-identity")
    assert "    needs: [changes, resolve-vendor, test, actionlint, python-result-parity]" in job
    assert "    if: ${{ !cancelled() && (needs.changes.outputs.product_changed == 'true' || github.event_name == 'schedule' || contains(needs.*.result, 'failure')) }}" in job
    assert "      producer-failed: ${{ contains(needs.*.result, 'failure') }}" in job
    assert "      contents: read" in job
    assert "      actions: read" in job
    lint = fleet.workflow_job(ROOT, "actionlint")
    assert "enforce-rfp: true" in lint
    test_job = fleet.workflow_job(ROOT, "test")
    assert "sudo apt-get" not in test_job
    assert ".nano-apt/ci/nano_apt.py --list ci/apt-lapack.txt --install --strict" in test_job
    assert (ROOT / "ci/apt-lapack.txt").is_file()

def test_resolver_sparse_checkout_includes_locked_providers():
    job = fleet.workflow_job(ROOT, "resolve-vendor")
    assert "          sparse-checkout: |\n            /scripts/ci_checks.py\n            /vendor/cli_args.py\n            /vendor/gh_identity.py\n" in job
    assert "run: python3 scripts/ci_checks.py resolve-deps" in job
    assert (ROOT / "vendor/cli_args.py").is_file()
    assert (ROOT / "vendor/gh_identity.py").is_file()


def test_ci_dependency_resolution_uses_verified_identity_and_no_partial_outputs(monkeypatch, tmp_path):
    from runpy import run_path

    checks = run_path(str(ROOT / "scripts/ci_checks.py"))
    provider = load_vendored("queryu_gh_identity", "vendor/gh_identity.py")
    assert "_page_repository_id" not in checks and "_resolve_sha" not in checks
    out = tmp_path / "output"
    summary = tmp_path / "summary"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    calls = []
    def resolve(repo, ref, **kwargs):
        calls.append((repo, ref, kwargs))
        return {"repository": repo, "repository_id": kwargs["expected_id"], "sha": "a" * 40}
    monkeypatch.setattr(provider, "verified_repo_ref", resolve)
    monkeypatch.setitem(checks["cmd_resolve_deps"].__globals__, "run_path",
                        lambda path: vars(provider))
    assert checks["cmd_resolve_deps"](event_name="push", ref="refs/heads/main",
                                      aoi_ref="", blueprobe_ref="b" * 40) == 0
    assert calls == [
        ("myon-bioinformatics/Aoi", "refs/heads/main", {"expected_id": 1402862784, "expected_branch": "main"}),
        ("myon-bioinformatics/BlueProbe", "b" * 40, {"expected_id": 1418210841, "expected_branch": "main"}),
    ]
    assert out.read_text() == "aoi_sha=" + "a" * 40 + "\nblueprobe_sha=" + "a" * 40 + "\n"
    assert "repository id: 1418210841" in summary.read_text()
    out.unlink()
    def reject_second(repo, ref, **kwargs):
        if repo.endswith("/BlueProbe"):
            raise provider.Error("repository_identity_mismatch")
        return resolve(repo, ref, **kwargs)
    monkeypatch.setattr(provider, "verified_repo_ref", reject_second)
    with pytest.raises(SystemExit, match="repository_identity_mismatch"):
        checks["cmd_resolve_deps"](event_name="pull_request", ref="refs/pull/1/merge",
                                   aoi_ref="", blueprobe_ref="")
    assert not out.exists()


def test_ci_observed_pytest_status_uses_cli_args(monkeypatch, tmp_path):
    from runpy import run_path
    from types import SimpleNamespace

    checks = run_path(str(ROOT / "scripts/ci_checks.py"))
    command_calls = []
    def observe(command, **kwargs):
        command_calls.append((command.argv, kwargs))
        return SimpleNamespace(returncode=7)
    monkeypatch.setitem(checks["cmd_run_tests"].__globals__, "run_command", observe)
    assert checks["cmd_run_tests"](tmp_path, python_version="3.15", backend="pure", event_name="push",
                                   run_all="true", selected_suites="[]", junitxml="build/report.xml") == 7
    assert command_calls[0][0][:5] == ("uv", "run", "--locked", "--only-group", "cache-test")
    assert command_calls[0][1] == {"cwd": tmp_path, "capture": False}
