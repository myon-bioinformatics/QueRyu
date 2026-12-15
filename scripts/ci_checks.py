"""Declarative CI entry points for QueRyu dependency resolution, source receipts, pytest dispatch, and ID-transfer reporting."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import queryu

if Path(queryu.__file__).resolve() != ROOT / "queryu.py":
    raise ImportError("QueRyu CI requires queryu.py from its own checkout")
_cli_args = queryu.load_vendored("queryu_cli_args", "vendor/cli_args.py")
Command = _cli_args.Command
run_command = _cli_args.run_command
run_command_bytes = _cli_args.run_command_bytes


def _is_strict(event_name: str, ref: str) -> bool:
    return event_name == "schedule" or (event_name == "push" and ref == "refs/heads/main")


def _append_summary(text: str) -> None:
    summary = os.environ.get("GITHUB_STEP_SUMMARY", "").strip()
    if summary:
        with open(summary, "a", encoding="utf-8") as handle:
            handle.write(text)


def _provenance_fail(msg: str, *, strict: bool) -> None:
    if strict:
        print(f"::error::{msg}")
        _append_summary(f"ERROR: {msg}\n")
        raise SystemExit(1)
    print(f"::warning::{msg}")
    _append_summary(f"WARNING: {msg}\n")


def check_source(repo_dir: Path, rel: str, *, strict: bool = True) -> None:
    """Verify working-tree file matches HEAD blob in repo_dir and record its SHA-256 receipt."""
    file_path = repo_dir / rel
    if not file_path.is_file():
        print(f"::error::missing {file_path} at the resolved commit")
        raise SystemExit(1)
    blob = run_command_bytes(
        Command(["git", "-C", str(repo_dir), "cat-file", "blob", f"HEAD:{rel}"]),
    ).stdout
    disk = file_path.read_bytes()
    if blob != disk:
        _provenance_fail(f"{file_path} bytes differ from the resolved commit", strict=strict)
    digest = hashlib.sha256(disk).hexdigest()
    _append_summary(f"- {file_path}: {digest}\n")


def _require_head(repo_dir: Path, expected: str) -> None:
    got = run_command(
        Command(["git", "-C", str(repo_dir), "rev-parse", "HEAD"]), check=True,
    ).stdout.strip()
    if got != expected:
        print(f"::error::{repo_dir} checkout {got} does not match resolved {expected}")
        raise SystemExit(1)


def cmd_verify_checkouts(root: Path, *, event_name: str, ref: str, aoi_sha: str, blueprobe_sha: str, nagoya_sha: str) -> int:
    """Verify NagoyAction, Aoi, and BlueProbe checkouts and record exact source SHA-256 receipts."""
    strict = _is_strict(event_name, ref)
    deps = root / ".test-deps"
    if not (deps / "aoi/cycles").is_dir():
        raise SystemExit("missing .test-deps/aoi/cycles")
    _require_head(deps / "nagoyaction", nagoya_sha)
    check_source(deps / "nagoyaction", "nagoyalib/inbox.py", strict=strict)
    _require_head(deps / "aoi", aoi_sha)
    _require_head(deps / "blueprobe", blueprobe_sha)
    _append_summary(f"## Source hashes\n- Aoi: {aoi_sha}\n- BlueProbe: {blueprobe_sha}\n- NagoyAction: {nagoya_sha}\n")
    check_source(deps / "blueprobe", "blueprobe.py", strict=strict)
    check_source(deps / "blueprobe", "probelib/npb_calendar.py", strict=strict)
    check_source(deps / "blueprobe", "probelib/npb_team_annual.py", strict=strict)
    return 0


# 🔁 follow-main reads the same siblings as the test job: their main, shallow (repository, env, PYTHONPATH?).
SIBLINGS = (("Aoi", "AOI_ROOT", False), ("BlueProbe", None, True), ("NagoyAction", "NAGOYA_ROOT", False))


def cmd_run_tests(root: Path, *, python_version: str, run_all: str, selected_suites: str, junitxml: str,
                  deps_dir: str = "", dependency_shas: list[str] | None = None) -> int:
    """Execute selected or full pytest targets under the requested locked uv group/python.

    ``deps_dir`` prepares sibling checkouts for follow-main. The daily gate
    receives the same resolved commits as both later Python lanes.
    """
    if dependency_shas is not None and (not deps_dir or len(dependency_shas) != len(SIBLINGS)
                                        or any(not re.fullmatch(r"[0-9a-f]{40}", sha) for sha in dependency_shas)):
        raise ValueError("dependency-shas requires deps-dir and three full commit SHAs")
    targets = _cli_args.suite_paths(root, run_all, selected_suites, "tests/test_queryu_{}.py")
    (root / junitxml).parent.mkdir(parents=True, exist_ok=True)
    env = None
    if deps_dir:
        deps, extra = (root / deps_dir).resolve(), {}
        for index, (name, variable, on_path) in enumerate(SIBLINGS):
            target = deps / name.lower()
            if target.exists():
                shutil.rmtree(target)
            url = f"https://github.com/myon-bioinformatics/{name}"
            if dependency_shas is None:
                run_command(Command(["git", "clone", "-q", "--depth", "1", url, str(target)]),
                            cwd=root, check=True, capture=False)
            else:
                sha = dependency_shas[index]
                target.mkdir(parents=True)
                for argv in (["git", "init", "-q"], ["git", "fetch", "-q", "--depth", "1", url, sha],
                             ["git", "checkout", "-q", "--detach", "FETCH_HEAD"]):
                    run_command(Command(argv), cwd=target, check=True, capture=False)
                _require_head(target, sha)
            if variable:
                extra[variable] = str(target)
            if on_path:
                extra["PYTHONPATH"] = str(target)
        env = _cli_args.build_env(extra)
    cmd = ["uv", "run", "--locked", "--python", python_version, "pytest", "-q", f"--junitxml={junitxml}", *targets]
    return run_command(Command(cmd), cwd=root, env=env, capture=False).returncode


def cmd_id_transfer_eval(root: Path) -> int:
    """Run the ID-transfer evaluation (Aoi / ONTO main), unit tests, and publish step summary metrics."""
    aoi_results = os.environ["AOI_ID_TRANSFER_RESULTS"]
    # suggest uses numpy (the locked suggest group).
    run_command(Command([
        "uv", "run", "--locked", "--group", "suggest", "python", str(root / "scripts/evaluate_id_transfer.py"),
        "--verify-inputs", "--assert-gate",
        "--results", aoi_results,
        "--output", "reports/id-transfer.json",
        "--transport-inputs", "reports/transport-inputs",
    ]), cwd=root, check=True, capture=False)
    run_command(Command([
        "uv", "run", "--locked", "--group", "suggest", "python", "-m", "unittest", "discover", "-s", "tests", "-p", "test_id_transfer.py", "-v",
    ]), cwd=root, check=True, capture=False)
    result = json.loads((root / "reports/id-transfer.json").read_text(encoding="utf-8"))
    print("REPORT_METRICS_START")
    for name, row in (("SVD float", result["legacy_svd"]["float"]),
                      ("SVD binary", result["legacy_svd"]["binary"]),
                      ("ONTO keep=48", result["onto"]["keep=48,sizes=2,3"]),
                      (result["gate"]["candidate"], result["onto"][result["gate"]["candidate"]])):
        print(json.dumps({"mode": name, **{
            k: row.get(k) for k in ("top1", "top5", "build_seconds", "query_median_ms",
                                    "index_utf8_json_bytes", "complete_payload_estimate",
                                    "unknown_nonempty", "unknown_total", "empty_probe",
                                    "unmatched_probe", "rare_ascii_probe")
        }}, ensure_ascii=False))
    print("gate", result["gate"])
    cross = result["cross_domain_negative"]
    ablation = result["missing_target_ablation"]
    print("negative_probes", json.dumps({
        "cross_domain_docs": cross["docs"],
        "cross_domain_questions": cross["questions"],
        "cross_domain_nonempty": cross["nonempty"],
        "cross_domain_highest_score_max": cross["highest_score_max"],
        "cross_domain_highest_score_median": cross["highest_score_median"],
        "cross_domain_build_seconds": cross["build_seconds"],
        "cross_domain_query_median_ms": cross["query_median_ms"],
        "cross_domain_index_utf8_json_bytes": cross["index_utf8_json_bytes"],
        "removed_target_nonempty": ablation["nonempty"],
        "removed_target_total": ablation["total"],
    }, ensure_ascii=False))
    c003 = result["c003_probe"]
    print("C003_FROZEN_QUESTIONS_START")
    for name, metrics in c003["modes"].items():
        print(json.dumps({
            "mode": name, "positives": metrics["positives"], "negatives": metrics["negatives"],
            "top1": metrics["top1"], "top5": metrics["top5"],
            "negative_nonempty": metrics["negative_nonempty"],
            "build_seconds": metrics["build_seconds"],
            "query_seconds_total": metrics["query_seconds_total"],
            "index_utf8_json_bytes": metrics.get("index_utf8_json_bytes"),
            "cutoff_diagnostics": metrics["cutoff_diagnostics_not_calibration"],
        }, ensure_ascii=False))
    print("C003_FROZEN_MISSES")
    for name, mode in c003["modes"].items():
        print(json.dumps({"mode": name, "missed_top5_ids": mode["missed_top5_ids"],
                          "full_ranks": mode["positive_target_full_ranks"]}, ensure_ascii=False))
    print("C003_LEXICAL_FEATURE_DIAGNOSES")
    for row in c003["modes"]["onto_lexical"]["feature_diagnostics_not_a_tuning_signal"]:
        if row["reason"] != "top5_hit":
            print(json.dumps({"id": row["expected"], "reason": row["reason"],
                              "full_rank": row["full_rank"],
                              "shared_gram_count": row["shared_gram_count"]}, ensure_ascii=False))
    print("C003_FROZEN_QUESTIONS_END")
    print("REPORT_METRICS_END")

    summary_lines = [
        "## ONTO retrieval evaluation (main)\n\n",
        "| Mode | Top-1/14 | Top-5/14 | Build (s) | Query median (ms) | Total bytes |\n",
        "| --- | ---: | ---: | ---: | ---: | ---: |\n",
    ]
    for label, row in (("SVD float", result["legacy_svd"]["float"]),
                       ("SVD binary", result["legacy_svd"]["binary"]),
                       ("ONTO keep=48", result["onto"]["keep=48,sizes=2,3"]),
                       (result["gate"]["candidate"], result["onto"][result["gate"]["candidate"]])):
        size = row.get("index_utf8_json_bytes", row.get("complete_payload_estimate", {}).get("raw_arrays_plus_metadata_bytes"))
        summary_lines.append(f'| {label} | {row["top1"]} | {row["top5"]} | {row["build_seconds"]} | {row["query_median_ms"]} | {size} |\n')
    summary_lines.extend([
        "\nSVD bytes: raw arrays + UTF-8 metadata estimate; ONTO bytes: compact UTF-8 JSON. Not identical formats.\n",
        f'\nGate: {result["gate"]["pass"]}; existing SVD retained.\n',
        f'\nCross-domain c003 O-only corpus: {cross["docs"]} docs; {cross["nonempty"]}/{cross["questions"]} raw lexical queries returned candidates.\n',
        f'\nMissing-target c001 ablation: {ablation["nonempty"]}/{ablation["total"]} queries returned candidates after target removal.\n',
        '\nNeither probe is an independent labeled question holdout; no lexical threshold is learned.\n',
        "\n#### Frozen c003 source-derived questions (18 positive / 9 out-of-scope)\n",
        "\n| Mode | Top-1 | Top-5 | Negatives with candidates |\n",
        "| --- | ---: | ---: | ---: |\n",
    ])
    for name, row in c003["modes"].items():
        summary_lines.append(f'| {name} | {row["top1"]}/18 | {row["top5"]}/18 | {row["negative_nonempty"]}/9 |\n')
    summary_lines.append("\nThese questions were authored from visible statements, not blind human judgments. No score threshold was adopted.\n")
    _append_summary("".join(summary_lines))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    vc = sub.add_parser("verify-checkouts", help="Verify dependency checkouts and emit SHA-256 receipts.")
    vc.add_argument("--event-name", default=os.environ.get("GITHUB_EVENT_NAME", ""), help="GitHub event name.")
    vc.add_argument("--ref", default=os.environ.get("GITHUB_REF", ""), help="GitHub ref.")
    vc.add_argument("--aoi-sha", default=os.environ.get("AOI_SHA", ""), help="Expected Aoi commit SHA.")
    vc.add_argument("--blueprobe-sha", default=os.environ.get("BLUEPROBE_SHA", ""), help="Expected BlueProbe commit SHA.")
    vc.add_argument("--nagoya-sha", default=os.environ.get("NAGOYA_SHA", ""), help="Expected NagoyAction commit SHA.")

    rt = sub.add_parser("run-tests", help="Run selected or full QueRyu pytest suite with JUnit output.")
    rt.add_argument("--python", required=True, help="Target Python version.")
    rt.add_argument("--run-all", default=os.environ.get("RUN_ALL", "true"), help="classify-changes run_all flag.")
    rt.add_argument("--selected-suites", default=os.environ.get("SELECTED_SUITES", "[]"), help="Selected suites JSON.")
    rt.add_argument("--junitxml", default="reports/junit.xml", help="JUnit XML output path.")
    rt.add_argument("--deps-dir", default="", help="Prepare Aoi, BlueProbe and NagoyAction here first (follow-main).")
    rt.add_argument("--dependency-shas", nargs=3, metavar=("AOI", "BLUEPROBE", "NAGOYA"),
                    help="Exact sibling commits from the shared daily resolver.")

    sub.add_parser("id-transfer-eval", help="Run the ID-transfer evaluation (Aoi / ONTO main) and publish summary.")
    args = parser.parse_args(argv)
    if args.command == "verify-checkouts":
        return cmd_verify_checkouts(ROOT, event_name=args.event_name, ref=args.ref, aoi_sha=args.aoi_sha, blueprobe_sha=args.blueprobe_sha, nagoya_sha=args.nagoya_sha)
    if args.command == "run-tests":
        return cmd_run_tests(ROOT, python_version=args.python,
                             run_all=args.run_all, selected_suites=args.selected_suites, junitxml=args.junitxml,
                             deps_dir=args.deps_dir, dependency_shas=args.dependency_shas)
    if args.command == "id-transfer-eval":
        return cmd_id_transfer_eval(ROOT)
    raise SystemExit(2)


if __name__ == "__main__":
    raise SystemExit(main())
