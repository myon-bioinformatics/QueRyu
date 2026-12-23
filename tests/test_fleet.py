"""🌐 Fleet contracts through the parent's shared checks (vendor/fleet_check.py):
🔒 vendor lock · 📌 parent pins · 🧾 frozen benchmark evidence and CI source receipts.

Aoi は子を subtree で持ち、全部の子のテストを1回の pytest で動かす。最上位の `vendor` パッケージは子どうしで
ぶつかるので、fleet_check はファイルの場所から固有の名前で読み込む。
"""
import sys
import hashlib, os, subprocess, unittest
from pathlib import Path

import pytest


from queryu import load_vendored


ROOT = Path(__file__).resolve().parents[1]
fleet = load_vendored("queryu_fleet_check", "vendor/fleet_check.py")

PARENT_WORKFLOW_PIN = "main"  # 🔁 own sources follow main, as the siblings' do (2026-12-01)
SOURCES = {  # destination -> (repository, source)
    "vendor/xprobe.py": ("myon-bioinformatics/xprobe", "xprobe.py"),
    "vendor/xprobe-LICENSE": ("myon-bioinformatics/xprobe", "LICENSE"),
    "vendor/fleet_check.py": (fleet.PARENT, "tools/fleet_check.py"),
    "AGENTS.md": (fleet.PARENT, "templates/agents/QueRyu.md"),
    "vendor/cli_args.py": ("myon-bioinformatics/cli_args", "cli_args.py"),
    "vendor/cli_args-LICENSE": ("myon-bioinformatics/cli_args", "LICENSE"),
    "vendor/gh_identity.py": ("myon-bioinformatics/gh_identity", "gh_identity.py"),
    "vendor/gh_identity-LICENSE": ("myon-bioinformatics/gh_identity", "LICENSE"),
    "vendor/cacherecycle.py": ("myon-bioinformatics/CaChereCyCle", "cccc.py"),
    "vendor/CaChereCyCle-LICENSE": ("myon-bioinformatics/CaChereCyCle", "LICENSE"),
    "vendor/json_structure.py": ("myon-bioinformatics/Ironmate", "ironlib/json_structure.py"),  # 📜 JSON or TOON
    "vendor/Ironmate-LICENSE": ("myon-bioinformatics/Ironmate", "LICENSE"),
    **{f"vendor/toon_format/{name}": ("toon-format/toon-python", f"src/toon_format/{name}")
       for name in ("__init__.py", "_api.py", "_decoder.py", "_encoder.py", "_errors.py", "_text.py")},
    "vendor/toon_format/LICENSE": ("toon-format/toon-python", "LICENSE"),
}


# ==== 🔒 vendor lock

def test_vendor_loading_delegates_to_locked_cli_args():
    from unittest.mock import patch

    provider = load_vendored("queryu_cli_args", "vendor/cli_args.py")
    with patch.object(provider, "load_vendored", wraps=provider.load_vendored) as delegate:
        assert load_vendored("queryu_fleet_check", "vendor/fleet_check.py") is fleet
        delegate.assert_called_with("queryu_fleet_check", ROOT / "vendor/fleet_check.py")  # after the cli_args bootstrap itself


def test_vendor_lock_matches_vendored_copy():
    rows = fleet.check_lock(ROOT)  # 🔁 own sources follow main; commit records the bytes placed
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
    """Keep the complete historical receipt immutable; functional tests exercise current code."""
    import hashlib

    assert not list(ROOT.rglob("benchmark_query_retention.py"))
    assert not (ROOT / "docs/query-retention.md").exists()
    assert not (ROOT / "docs/query-retention-measurement.json").exists()
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    _, heading, rest = readme.partition("#### Query retention measurement (TOON)\n")
    assert heading
    _, opening, rest = rest.partition("\n```toon\n")
    evidence, closing, _ = rest.partition("\n```\n")
    assert opening and closing
    assert hashlib.sha256(evidence.encode("utf-8")).hexdigest() == (
        "a45e9ff1d07e1dfa27ff297d8f8f068945977ee046a8ebefab651b5bf45af80f"
    )


# ==== 🧾 CI receipts: select the pinned layout without relaxing byte identity


@pytest.mark.parametrize('layout', ['probelib/', '', 'npb/'])
@pytest.mark.parametrize('damage', ['none', 'missing', 'changed'])
def test_source_receipts(tmp_path, layout, damage, monkeypatch):
    from runpy import run_path
    from types import SimpleNamespace

    # The parent test suite can already have its own ci_checks in sys.modules.
    monkeypatch.setitem(sys.modules, "ci_checks", SimpleNamespace())
    check_source = run_path(str(ROOT / "scripts/ci_checks.py"))["check_source"]

    repo = tmp_path / 'repo'
    repo.mkdir()
    subprocess.run(['git', 'init', '-q', str(repo)], check=True)
    files = ['blueprobe.py', layout + 'npb_calendar.py', layout + 'npb_team_annual.py']
    for name in files:
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b'\x00\xff\r\n' + name.encode('utf-8'))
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
        check_source(repo, 'blueprobe.py', strict=True)
        check_source(repo, 'probelib/npb_calendar.py', strict=True)
        check_source(repo, 'probelib/npb_team_annual.py', strict=True)
        ok = True
    except SystemExit:
        ok = False
    assert ok == (damage == 'none' and layout == 'probelib/')
    if ok:
        for name in files:
            path = repo / name
            assert f'{path}: {hashlib.sha256(path.read_bytes()).hexdigest()}' in summary.read_text()


def test_source_receipt_uses_checked_binary_provider(monkeypatch, tmp_path):
    from runpy import run_path
    from types import SimpleNamespace

    checks = run_path(str(ROOT / "scripts/ci_checks.py"))
    payload = b"\x00\xff\r\n"
    (tmp_path / "source.bin").write_bytes(payload)
    summary = tmp_path / "summary"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    calls = []
    def read(command):
        calls.append(tuple(command.argv))
        return SimpleNamespace(stdout=payload)
    monkeypatch.setitem(checks["check_source"].__globals__, "run_command_bytes", read)
    checks["check_source"](tmp_path, "source.bin")
    assert calls == [("git", "-C", str(tmp_path), "cat-file", "blob", "HEAD:source.bin")]
    assert hashlib.sha256(payload).hexdigest() in summary.read_text()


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
    parity = fleet.workflow_job(ROOT, "python-result-parity")
    assert "github.event_name != 'schedule' || (github.event.schedule == '30 7 * * *' && needs.follow-main.result == 'success')" in parity
    assert parity.count('candidate-versions: "3.12"') == 2
    assert parity.count("compare-python-results@main") == 2
    assert "Compare emoji lookup against Python 3.15" in parity
    assert "Compare offline cache snapshots against Python 3.15" in parity


def test_shared_failure_handoff_declarations():
    # Repository-specific expectations using the existing shared job reader.
    job = fleet.workflow_job(ROOT, "failure-identity")
    assert "    needs: [changes, resolve-vendor, test, actionlint, python-result-parity, follow-main]" in job
    assert "    if: ${{ !cancelled() && ((needs.changes.outputs.product_changed == 'true' || github.event_name == 'schedule') && github.event.schedule != '30 0-6,8-23 * * *' || contains(needs.*.result, 'failure')) }}" in job
    assert "      producer-failed: ${{ contains(needs.*.result, 'failure') }}" in job
    assert "      contents: read" in job
    assert "      actions: read" in job
    assert '      artifact-pattern: "junit-py*"' in job
    assert "      commit-sha: ${{ github.event_name == 'schedule' && needs.follow-main.outputs.result-commit-sha || (github.event_name != 'schedule' && (github.event.pull_request.head.sha || github.sha)) || '' }}" in job
    assert "junit-follow-main-" not in job
    candidate = fleet.workflow_job(ROOT, "follow-main-failure-identity")
    for expected in (
        "needs: [resolve-vendor, follow-main]",
        "if: ${{ !cancelled() && contains(needs.*.result, 'failure') }}",
        "producer-failed: ${{ contains(needs.*.result, 'failure') }}",
        "commit-sha: ${{ needs.follow-main.outputs.tested-commit-sha }}",
        'junit-follow-main-{0}/follow-main-junit.xml',
        "artifact-pattern: ${{ format('junit-follow-main-{0}', github.run_attempt) }}",
        "output-artifact: ${{ format('follow-main-failure-identity-{0}', github.run_attempt) }}",
        "reusable-junit-identity.yml@main", "contents: read", "actions: read",
    ):
        assert expected in candidate
    assert "junit-py" not in candidate
    assert "github.sha" not in candidate
    lint = fleet.workflow_job(ROOT, "actionlint")
    assert "enforce-rfp: true" in lint
    test_job = fleet.workflow_job(ROOT, "test")
    # suggest uses the locked numpy; no system LAPACK lane or stdlib numpy stand-in.
    assert "sudo apt-get" not in test_job and "nano_apt" not in test_job and "NUMPY_MIN" not in test_job
    assert not (ROOT / "ci/apt-lapack.txt").exists() and not (ROOT / "vendor/numpy_min.py").exists()


def _assert_sentinel_gate(job):
    # 🐺 Err-o-RoadRunner watches each suite run; 🎭 the resolved NagoyAction checkout gates the declared propositions on it.
    deps, facts = ".test-deps/sentinel", "reports/sentinel/sentinel-facts.json"
    suite = 'python -S scripts/ci_checks.py run-tests --python "${{ matrix.python }}" --junitxml reports/junit.xml'
    observed = "        if: ${{ !cancelled() && hashFiles('reports/sentinel/sentinel-facts.json') != '' }}"
    steps = job.split("\n      - ")
    run = next(i for i, step in enumerate(steps) if "          " + suite in step.splitlines())
    folded = lambda step: " ".join(line.strip() for line in step.split("        run: >-\n", 1)[1].splitlines() if line.startswith("          "))
    env = steps[run].split("        env:\n", 1)[1]
    assert folded(steps[run].split("        env:\n", 1)[0]) == (  # default --exit-mode child: the step's exit code is the suite's
        f"python -S {deps}/erroroadrunner/erroroadrunner.py run --timeout 180 --summary"
        f" --junit reports/junit.xml --report-json reports/sentinel/sentinel.json --facts-json {facts}"
        ' --require "finishes=timed_out == false" --require "not_hung=hung == false"'
        f' --expect "keeps_talking=longest_silence_seconds < 60" -- {suite}')
    for expected in ("RUN_ALL: ${{ needs.changes.outputs.run_all }}", "SELECTED_SUITES: ${{ needs.changes.outputs.selected_suites }}",
                     "AOI_ROOT: ${{ github.workspace }}/.test-deps/aoi", "NAGOYA_ROOT: ${{ github.workspace }}/.test-deps/nagoyaction",
                     "PYTHONPATH: ${{ github.workspace }}/.test-deps/blueprobe"):
        assert "          " + expected in env.splitlines()
    gate, keep, junit = steps[run + 1], steps[run + 2], steps[run + 3]
    assert observed in gate.splitlines() and "continue-on-error" not in gate
    assert folded(gate) == (  # the gate is the NagoyAction commit the resolver named and verify-checkouts checked
        f"python -S .test-deps/nagoyaction/nagoyaction.py role-report {facts} --observation run={facts}"
        ' --scope "${{ github.run_id }}/attempt-${{ github.run_attempt }}/py${{ matrix.python }}"'
        f" --onto-source {deps}/onto/onto.py --pyth-source {deps}/pythdragoras/pythlib/conditions.py"
        f" --saka-source {deps}/sakanalytics/sakalib/metrics.py --report reports/sentinel/role-report.json")
    # Not junit-*: the collector's expected reports stay exact, and the JUnit is kept whatever the sentinel observed.
    for expected in ("uses: actions/upload-artifact@", observed.strip(), "          name: sentinel-py${{ matrix.python }}",
                     "          path: reports/sentinel/", "          if-no-files-found: error", "          retention-days: 14"):
        assert expected in keep
    for expected in ("name: Preserve JUnit report", "        if: always()", "          name: junit-py${{ matrix.python }}",
                     "          path: reports/junit.xml", "          if-no-files-found: error"):
        assert expected in junit
    providers = {}
    for step in steps[:run]:
        if f"          path: {deps}/" in step:
            providers[step.split("          repository: ", 1)[1].splitlines()[0]] = step
    assert sorted(providers) == [f"myon-bioinformatics/{name}" for name in ("Err-o-RoadRunner", "ONTO", "PythDRagoras", "SakAnalytics")]
    for step in providers.values():  # 🔁 own sources follow main; only the files the two commands load
        for expected in ("          ref: main", "          sparse-checkout: |", "          sparse-checkout-cone-mode: false",
                         "          persist-credentials: false"):
            assert expected in step.splitlines()


def test_suite_runs_under_the_sentinel_and_its_propositions_gate_the_job():
    job = fleet.workflow_job(ROOT, "test")
    _assert_sentinel_gate(job)
    assert ".test-deps/" in (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    gate_if = "      - name: Gate the suite observation on its declared propositions\n        if: ${{ !cancelled() && hashFiles('reports/sentinel/sentinel-facts.json') != '' }}"
    for old, new in (
            (' --require "not_hung=hung == false"', ""),
            ("run --timeout 180 --summary", "run --timeout 180 --summary --exit-mode signal"),
            (gate_if, gate_if + "\n        continue-on-error: true"),
            ("--observation run=reports/sentinel/sentinel-facts.json", "--observation run=reports/other.json"),
            ("python -S .test-deps/nagoyaction/nagoyaction.py role-report", "python -S .test-deps/sentinel/nagoyaction/nagoyaction.py role-report"),
            ("name: sentinel-py${{ matrix.python }}", "name: junit-sentinel-py${{ matrix.python }}"),
            ("--junitxml reports/junit.xml\n        env:", "--junitxml reports/junit.xml || true\n        env:"),
            ("          PYTHONPATH: ${{ github.workspace }}/.test-deps/blueprobe\n", ""),
            ("repository: myon-bioinformatics/PythDRagoras\n          ref: main", "repository: myon-bioinformatics/PythDRagoras\n          ref: v1")):
        mutated = job.replace(old, new)
        assert job != mutated, old
        with pytest.raises((AssertionError, StopIteration)):
            _assert_sentinel_gate(mutated)


def test_resolver_sparse_checkout_reads_only_gh_identity():
    job = fleet.workflow_job(ROOT, "resolve-vendor")
    assert "          sparse-checkout: |\n            /vendor/gh_identity.py\n" in job
    for repo, repo_id in (("Aoi", 1402862784), ("BlueProbe", 1418210841), ("NagoyAction", 1423491480)):
        assert (f"run: python3 -S vendor/gh_identity.py repo-identity myon-bioinformatics/{repo} --expected-id {repo_id} "
                f'--expected-branch main --head-only --github-output "$GITHUB_OUTPUT"\n') in job
    test = fleet.workflow_job(ROOT, "test")
    assert "needs.resolve-vendor.result == 'success'" in test
    for name in ("aoi", "blueprobe", "nagoyaction"):
        assert f"ref: ${{{{ needs.resolve-vendor.outputs.{name}_sha }}}}" in test
    assert "NAGOYA_SHA: ${{ needs.resolve-vendor.outputs.nagoyaction_sha }}" in test
    assert "repo-identity" not in test
    assert "resolve-deps" not in (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    assert (ROOT / "vendor/gh_identity.py").is_file()


def test_ci_and_tests_share_the_locked_provider_objects():
    from runpy import run_path

    provider = load_vendored("queryu_cli_args", "vendor/cli_args.py")
    checks = run_path(str(ROOT / "scripts/ci_checks.py"))
    assert checks["_cli_args"] is provider
    assert checks["Command"] is provider.Command
    assert checks["run_command"] is provider.run_command
    assert checks["run_command_bytes"] is provider.run_command_bytes
    assert "run_path" not in checks


def test_ci_observed_pytest_status_uses_cli_args(monkeypatch, tmp_path):
    from runpy import run_path
    from types import SimpleNamespace

    checks = run_path(str(ROOT / "scripts/ci_checks.py"))
    command_calls = []
    def observe(command, **kwargs):
        command_calls.append((command.argv, kwargs))
        return SimpleNamespace(returncode=7)
    monkeypatch.setitem(checks["cmd_run_tests"].__globals__, "run_command", observe)
    assert checks["cmd_run_tests"](tmp_path, python_version="3.15",
                                   run_all="true", selected_suites="[]", junitxml="build/report.xml") == 7
    assert command_calls[0][0][:5] == ("uv", "run", "--locked", "--python", "3.15")
    assert command_calls[0][1] == {"cwd": tmp_path, "env": None, "capture": False}
    # 🔁 follow-main: the sibling mains are cloned first and handed to the suite as the test job does
    command_calls.clear()
    assert checks["cmd_run_tests"](tmp_path, python_version="3.15", run_all="true", selected_suites="[]",
                                   junitxml="build/report.xml", deps_dir="deps") == 7
    clones, (argv, kwargs) = command_calls[:3], command_calls[3]
    assert [c[0][-1] for c in clones] == [str(tmp_path / "deps" / n) for n in ("aoi", "blueprobe", "nagoyaction")]
    assert all(c[0][:5] == ("git", "clone", "-q", "--depth", "1") and c[1]["check"] for c in clones)
    assert argv[:3] == ("uv", "run", "--locked")
    assert (kwargs["env"]["AOI_ROOT"], kwargs["env"]["NAGOYA_ROOT"], kwargs["env"]["PYTHONPATH"]) == tuple(
        str(tmp_path / "deps" / n) for n in ("aoi", "nagoyaction", "blueprobe"))


def test_scheduled_suite_checks_the_published_commit_and_tree():
    for name in ["test","python-result-parity"]:
        job = fleet.workflow_job(ROOT, name, "ci.yml")
        assert "follow-main]" in job and "needs.follow-main.result == 'success'" in job
        assert "ref: ${{ github.event_name != 'schedule' && github.sha || needs.follow-main.outputs.result-commit-sha }}" in job
        assert "steps.checkout.outputs.commit != needs.follow-main.outputs.result-commit-sha" in job
        assert "needs.follow-main.outputs.result-tree-sha == ''" in job
        assert 'git diff --exit-code "$EXPECTED_TREE"' in job
    resolver = fleet.workflow_job(ROOT, "resolve-vendor", "ci.yml")
    assert "needs: [follow-main]" not in resolver
    assert "ref: ${{ github.sha }}" in resolver
    follow = fleet.workflow_job(ROOT, "follow-main", "ci.yml")
    assert "needs: [resolve-vendor]" in follow
    assert "github.event.schedule == '30 0-6,8-23 * * *' || needs.resolve-vendor.result == 'success'" in follow
    assert "github.event.schedule == '30 7 * * *' && format('--dependency-shas" in follow
    for name in ("aoi", "blueprobe", "nagoyaction"):
        assert f"needs.resolve-vendor.outputs.{name}_sha" in follow
    assert "commit-sha: ${{ github.event_name == 'schedule' && needs.follow-main.outputs.result-commit-sha || (github.event_name != 'schedule' && (github.event.pull_request.head.sha || github.sha)) || '' }}" in fleet.workflow_job(ROOT, "failure-identity", "ci.yml")

    lint = fleet.workflow_job(ROOT, "actionlint", "ci.yml")
    assert "needs: [changes, follow-main]" in lint
    assert "needs.changes.result == 'success'" in lint
    assert "github.event_name != 'schedule' && needs.changes.outputs.workflow_changed == 'true'" in lint
    assert "github.event.schedule == '30 7 * * *' && needs.follow-main.result == 'success'" in lint
    assert "require-synchronized-checkout: ${{ github.event_name == 'schedule' }}" in lint
    for kind in ("commit", "tree"):
        assert f"checkout-{kind}-sha: ${{{{ github.event_name == 'schedule' && needs.follow-main.outputs.result-{kind}-sha || '' }}}}" in lint


@pytest.mark.parametrize("expected", ["", "wrong", "resolved"])
def test_nagoyaction_checkout_identity(monkeypatch, tmp_path, expected):
    from runpy import run_path
    from types import SimpleNamespace

    checks = run_path(str(ROOT / "scripts/ci_checks.py"))
    verify = checks["cmd_verify_checkouts"]
    (tmp_path / ".test-deps/aoi/cycles").mkdir(parents=True)
    monkeypatch.setitem(verify.__globals__, "run_command", lambda *a, **k: SimpleNamespace(stdout="resolved\n"))
    monkeypatch.setitem(verify.__globals__, "check_source", lambda *a, **k: None)
    args = dict(event_name="schedule", ref="refs/heads/main", aoi_sha="resolved", blueprobe_sha="resolved", nagoya_sha=expected)
    if expected == "resolved":
        assert verify(tmp_path, **args) == 0
    else:
        with pytest.raises(SystemExit):
            verify(tmp_path, **args)


def test_daily_candidate_fetches_resolved_commits_even_after_main_advances(monkeypatch, tmp_path):
    from runpy import run_path
    from types import SimpleNamespace

    checks = run_path(str(ROOT / "scripts/ci_checks.py"))
    run_tests = checks["cmd_run_tests"]
    source = tmp_path / "source"
    source.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=source, check=True)
    pins = []
    for i in range(4):
        (source / "value").write_text(str(i), encoding="utf-8")
        subprocess.run(["git", "add", "value"], cwd=source, check=True)
        subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                        "commit", "-qm", str(i)], cwd=source, check=True)
        pins.append(subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=source, text=True).strip())

    real_run = checks["run_command"]
    fetched = []
    def observe(command, **kwargs):
        argv = list(command.argv)
        if argv[:2] == ["git", "fetch"]:
            fetched.append(argv[-1])
            argv[-2] = source.as_uri()
            command = checks["Command"](argv)
        if argv[0] == "uv":
            return SimpleNamespace(returncode=7)
        return real_run(command, **kwargs)

    monkeypatch.setitem(run_tests.__globals__, "run_command", observe)
    assert run_tests(tmp_path, python_version="3.15", run_all="true", selected_suites="[]",
                     junitxml="report.xml", deps_dir="deps", dependency_shas=pins[:3]) == 7
    assert fetched == pins[:3]
    for i, name in enumerate(("aoi", "blueprobe", "nagoyaction")):
        target = tmp_path / "deps" / name
        assert subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=target, text=True).strip() == pins[i]
        assert (target / "value").read_text(encoding="utf-8") == str(i)


@pytest.mark.parametrize("pins", [[], ["a" * 40] * 2, ["a" * 40, "", "b" * 40],
                                  ["a" * 40, "main", "b" * 40]])
def test_daily_candidate_rejects_missing_or_noncommit_dependencies(tmp_path, pins):
    from runpy import run_path

    run_tests = run_path(str(ROOT / "scripts/ci_checks.py"))["cmd_run_tests"]
    with pytest.raises(ValueError, match="dependency-shas"):
        run_tests(tmp_path, python_version="3.15", run_all="true", selected_suites="[]",
                  junitxml="report.xml", deps_dir="deps", dependency_shas=pins)
    assert not (tmp_path / "deps").exists()


def test_historical_cache_environment_receipt_is_frozen():
    """Protect the original historical measurement after consolidating its JSON."""
    import hashlib

    assert not (ROOT / "docs/nano-cache-measurement.json").exists()
    doc = (ROOT / "docs/nano-cache-tests.md").read_text(encoding="utf-8")
    marker = "## Historical measurement receipt\n"
    assert doc.count(marker) == 1
    _, _, rest = doc.partition(marker)
    _, opening, rest = rest.partition("\n~~~toon\n")
    evidence, closing, _ = rest.partition("\n~~~\n")
    assert opening and closing
    assert hashlib.sha256(evidence.encode("utf-8")).hexdigest() == (
        "d5f7ff892d34376afd01ea3db054ca4f3a6442872c70b7ff19d37f3a30f7b228"
    )

