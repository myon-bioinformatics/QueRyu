# Optional cache test environment

`cache-test` installs the existing locked pytest and its dependencies, without
NumPy. It is an opt-in development profile for one test file,
`tests/test_queryu_cache.py`. It holds, unchanged and under the same test names,
the tests of the five files measured below (`test_cache_core`, `test_cache_snapshots`,
`test_queryu_cache_share`, `test_urllib_client`, `test_query_retention`) and the
query-retention benchmark check.

Together they cover the standalone cache, original-byte verification and immutable
history, bundle round trips and rejection of unsafe/tampered input, synchronous
and asynchronous snapshots, parallel fake-client fetching, and urllib behavior
against a temporary loopback HTTP server. They do not fetch live source pages.

The default `dev` group adds the `suggest` group (real NumPy, for the SVD
index). Do not run the full suite in this small environment: the suggest index
tests need NumPy and fail with a clear `ModuleNotFoundError` without it.

## Run the focused tests

Use Python 3.12+ and uv. Prepare the same real Aoi and BlueProbe source checkouts
as for the full tests in the main README. These are still required by the
existing conftest and import-origin guards, even for these focused files. The
profile reduces installed Python packages, not the source checkouts.

From the QueRyu root, in a POSIX shell:

```sh
cache_env="$PWD/build/cache-test/.venv"
UV_PROJECT_ENVIRONMENT="$cache_env" uv sync --locked --only-group cache-test

AOI_ROOT="$(cd ../Aoi && pwd)" \
PYTHONPATH="$(cd ../BlueProbe && pwd)" \
UV_PROJECT_ENVIRONMENT="$cache_env" \
  uv run --locked --no-sync python -m pytest -q tests/test_queryu_cache.py
```

The separate directory is inside ignored `build/`; it does not replace the
ordinary `.venv`. `--only-group cache-test` selects the small locked group;
`--no-sync` prevents the later test invocation from silently installing the
default `dev` group again. Do not disable conftest or plugin autoloading, or add
ignore/skip flags to make a wider suite pass.

Verify the absence of NumPy, if needed:

```sh
UV_PROJECT_ENVIRONMENT="$cache_env" uv run --locked --no-sync python -c \
  'import importlib.util; assert importlib.util.find_spec("numpy") is None'
```

For the full suite, use the existing README command with no
`UV_PROJECT_ENVIRONMENT` override. Its default environment retains NumPy and all
existing numerical comparisons. Dependency changes should update the normal
lock once, then rerun both profiles; do not maintain a second requirements lock.

## Local comparison on 2026-11-04

Fixed inputs:

- QueRyu main `ac6ceebab09be3b4225d39a4d741544fc9731eea`, plus this profile's
  metadata changes. Product/test/conftest files were identical in both modes.
- Aoi `157c67ce8b6f49008ad1063f1727f433d7ce4ab3`.
- BlueProbe `2ea993aaa1416ff9006eba4ebe2fed6d0b49668e`.
- Linux x86_64, CPython 3.15.1, uv 0.13.5; pytest 9.1.1 in both modes.
- Three pairs, each with a new venv and its own empty uv cache. Execution order:
  full/cache, cache/full, full/cache. No failed installation or test samples.

| Measurement | Default dev | cache-test |
| --- | ---: | ---: |
| Installed distributions | 6 | 5 |
| Venv regular-file bytes before tests | 63,005,411 | 6,616,901 |
| Cache regular-file bytes after install | 62,978,042 | 6,589,084 |
| Install seconds, trials 1/2/3 | 4.600 / 3.300 / 3.561 | 3.674 / 3.497 / 13.105 |
| Install median seconds | 3.561 | 3.674 |
| Test process seconds, trials 1/2/3 | 3.263 / 3.240 / 3.220 | 3.490 / 3.323 / 3.192 |
| Test process median seconds | 3.240 | 3.323 |

The smaller environment saved 56,388,510 logical bytes (about 89.5%) in this
measurement. **Neither installation nor test execution became faster by the
median.** These are small local samples, not CI timing or a general performance
claim. Only the first install pair favored the smaller environment. The final small
environment took 13.105 seconds to install and was not retried. All samples are retained in [the historical measurement receipt](#historical-measurement-receipt).

Counts are installed distributions, not the number of lock records. The full
Python 3.15 environment has NumPy 2.5.4 in addition to pytest 9.1.1, iniconfig
2.3.1, packaging 26.3, pluggy 1.7.0 and Pygments 2.21.0. The smaller environment
has exactly those five pytest distributions. All eight existing third-party
lock records, including both NumPy versions, platform markers, sources and wheel
hashes, are unchanged. Only the QueRyu group metadata was added.

The size measure sums ordinary files without following symlinks. It excludes
the shared Python runtime, stdlib, source checkouts and generated test outputs.
Venv/cache can share hardlinks and must not be summed as physical disk savings.
OS/CDN cache and host load were not controlled; an independent 6.48-second full
suite validation overlapped the beginning of the first full installation. Python/source acquisition and
initial lock preparation are outside install timing. Test time includes the uv
and pytest process startup. `PYTHONDONTWRITEBYTECODE=1` was identical in both
measured modes. The profile does not claim container-level security isolation,
CPU/RAM quotas, system-LAPACK removal, or whole-host resource savings.

## Verification

- All 56 selected tests passed in all six environments: 336 executions, zero
  skips. Collection IDs, all setup/call/teardown outcomes, rootdir, configuration
  path and external-plugin lists matched. No external pytest plugins were loaded
  in either mode; autoloading was not disabled. The same read-only observer was
  added to both measurement commands.
- A fixed-time synthetic cache workload produced nine byte-identical files in
  every environment, including the tar bundle, original/imported manifests,
  compressed bodies and JSON snapshots/query/verification results. The workload
  patched only the clock for reproducibility, not production cache logic.
  The complete `output.json` SHA-256 is
  `169963de3062e3850aba6182ecbb8b3e647ea1af6e1ea26c30533182dbc11c92`.
- `uv pip check --offline` passed in all six environments. The installed
  name/version sets were inspected, including NumPy's absence in cache-test.
- The full default suite with `QUERYU_EXPECT_BACKEND=lapack` passed all 201 tests,
  including the real NumPy comparison tests. An earlier local run without that
  variable had 199 passed and the existing backend-lane assertion skipped; no
  test or skip condition was changed to obtain the later result. The final current-main result above includes #33's newly merged regression.
- A deliberate attempt to collect the NumPy comparison file in cache-test failed
  with exit 2 and `ModuleNotFoundError: No module named 'numpy'`, confirming the
  profile's boundary rather than silently skipping the comparison.
- Python 3.12.15 also passed all 56 focused tests in the cache-test venv.
- `uv lock --check --offline` and `git diff --check` passed.

No hosted CI execution, Python 3.11/3.13/3.14 run, other OS run, or forced-pure
full-suite run was performed for this change. Existing CI remains responsible
for the complete supported matrix. The profile does not certify the numerical
workloads or all of QueRyu with NumPy removed.

Initial lock preparation with `uv lock --offline` failed because the cache did
not contain the Python-3.11 NumPy metadata. A normal online `uv lock` succeeded
without changing any existing third-party lock entry. This preparation failure
is not counted as an environment-install sample.

An earlier pass on main `4c59cb00ca2ba898573e4af95bc4a63492aa5eb9` had 55
focused tests and 200 full-suite tests passing. PR #33 merged while that work
was in progress. This record supersedes it: the current-main command includes
`test_query_retention.py`, and all six environments were freshly re-created
and remeasured. No existing test was removed.

## Historical measurement receipt

All original measurement values, record order, nulls and types are retained
in the TOON below. This is the historical 2026-11-04 measurement, not a new run.
[Original JSON](https://github.com/myon-bioinformatics/QueRyu/blob/f255eb357a7a86243e293cdce74876efd6ff3130/docs/nano-cache-measurement.json)
is preserved at the fixed source revision. The existing fleet test freezes the
receipt SHA-256 to detect accidental loss or alteration.

~~~toon
schema: queryu-cache-profile-measurement/1
platform: Linux-6.18.57-x86_64-with-glibc2.41
source_commits:
  QueRyu: ac6ceebab09be3b4225d39a4d741544fc9731eea
  Aoi: 157c67ce8b6f49008ad1063f1727f433d7ce4ab3
  BlueProbe: 2ea993aaa1416ff9006eba4ebe2fed6d0b49668e
python: Python 3.15.1
uv: uv 0.13.5 (x86_64-unknown-linux-gnu)
selected_tests[5]: tests/test_cache_core.py,tests/test_cache_snapshots.py,tests/test_queryu_cache_share.py,tests/test_urllib_client.py,tests/test_query_retention.py
pyproject_sha256: cdc473ddd5a4a6b088c45d433158af1d3699f0007e011346626679719a201176
lock_sha256: bab479f9880c72954feecc4ae1393acc745d63f72ad53cc185d0847680564595
all_observations_identical: true
all_output_hashes_identical: true
medians[2:]{install_seconds,test_process_seconds,venv_regular_file_bytes_before_tests,cache_regular_file_bytes_after_install}:
  full: 3.5614968720037723,3.2402676260026055,63005411,62978042
  nano: 3.673732460003521,3.3230228060056106,6616901,6589084
collection_ids[56]: "tests/test_cache_core.py::test_cache_core_runs_alone_and_rejects_tampering","tests/test_cache_snapshots.py::test_each_acquisition_keeps_its_own_body_and_manifest","tests/test_cache_snapshots.py::test_identical_bodies_deduplicate_without_deduplicating_acquisitions","tests/test_cache_snapshots.py::test_malformed_recorded_metadata_is_rejected[sha256-None]","tests/test_cache_snapshots.py::test_malformed_recorded_metadata_is_rejected[sha256-]","tests/test_cache_snapshots.py::test_malformed_recorded_metadata_is_rejected[sha256-AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA]","tests/test_cache_snapshots.py::test_malformed_recorded_metadata_is_rejected[sha256-gggggggggggggggggggggggggggggggggggggggggggggggggggggggggggggggg]","tests/test_cache_snapshots.py::test_malformed_recorded_metadata_is_rejected[sha256-000000000000000000000000000000000000000000000000000000000000000]","tests/test_cache_snapshots.py::test_malformed_recorded_metadata_is_rejected[sha256-00000000000000000000000000000000000000000000000000000000000000000]","tests/test_cache_snapshots.py::test_malformed_recorded_metadata_is_rejected[sha256-123]","tests/test_cache_snapshots.py::test_malformed_recorded_metadata_is_rejected[bytes-None]","tests/test_cache_snapshots.py::test_malformed_recorded_metadata_is_rejected[bytes--1]","tests/test_cache_snapshots.py::test_malformed_recorded_metadata_is_rejected[bytes-True]","tests/test_cache_snapshots.py::test_malformed_recorded_metadata_is_rejected[bytes-False]","tests/test_cache_snapshots.py::test_malformed_recorded_metadata_is_rejected[bytes-3.0]","tests/test_cache_snapshots.py::test_malformed_recorded_metadata_is_rejected[bytes-3]","tests/test_cache_snapshots.py::test_missing_legacy_metadata_cannot_be_backfilled_from_body[sha256]","tests/test_cache_snapshots.py::test_missing_legacy_metadata_cannot_be_backfilled_from_body[bytes]","tests/test_cache_snapshots.py::test_raw_integrity_checked_before_utf8_decode[\\xff\\xff\\xff\\xff\\xff\\xff\\xff\\xff\\xff\\xff-sha256]","tests/test_cache_snapshots.py::test_raw_integrity_checked_before_utf8_decode[\\xff-bytes]","tests/test_cache_snapshots.py::test_corrupt_existing_blob_is_never_repaired_or_recorded","tests/test_cache_snapshots.py::test_atomic_publish_loser_verifies_winning_blob","tests/test_cache_snapshots.py::test_atomic_publish_rejects_corrupt_racing_blob","tests/test_cache_snapshots.py::test_failed_publish_cleans_temporary_without_acquisition","tests/test_cache_snapshots.py::test_valid_legacy_survives_new_put_without_migration","tests/test_cache_snapshots.py::test_overwritten_legacy_fails_offline_without_network","tests/test_cache_snapshots.py::test_unsafe_paths_are_rejected[../outside.gz]","tests/test_cache_snapshots.py::test_unsafe_paths_are_rejected[sub/../../outside.gz]","tests/test_cache_snapshots.py::test_unsafe_paths_are_rejected[/tmp/outside.gz]","tests/test_cache_snapshots.py::test_unsafe_paths_are_rejected[C:\\\\outside.gz]","tests/test_cache_snapshots.py::test_unsafe_paths_are_rejected[a\\\\..\\\\outside.gz]","tests/test_cache_snapshots.py::test_unsafe_paths_are_rejected[]","tests/test_cache_snapshots.py::test_unsafe_paths_are_rejected[.]","tests/test_cache_snapshots.py::test_unsafe_paths_are_rejected[None]","tests/test_cache_snapshots.py::test_unsafe_paths_are_rejected[4]","tests/test_cache_snapshots.py::test_unsafe_paths_are_rejected[a\\x00b]","tests/test_cache_snapshots.py::test_symlink_escape_rejected_on_read_and_publication","tests/test_cache_snapshots.py::test_snapshot_keeps_unicode_and_complete_detached_provenance","tests/test_cache_snapshots.py::test_snapshot_unknown_acquisition_metadata_stays_unknown","tests/test_cache_snapshots.py::test_verified_non_utf8_body_is_available_only_as_bytes","tests/test_cache_snapshots.py::test_existing_dangling_blob_is_not_repaired","tests/test_cache_snapshots.py::test_hash_and_length_collision_still_checks_actual_bytes","tests/test_queryu_cache_share.py::test_query_filters_latest_and_history","tests/test_queryu_cache_share.py::test_bundle_round_trip_and_idempotent_import","tests/test_queryu_cache_share.py::test_bundle_tampering_is_rejected","tests/test_queryu_cache_share.py::test_async_snapshots_keep_order","tests/test_queryu_cache_share.py::test_fetch_many_parallel_hosts_serial_within_host","tests/test_queryu_cache_share.py::test_bundle_rejects_unsafe_members","tests/test_queryu_cache_share.py::test_cli_query_export_import","tests/test_queryu_cache_share.py::test_verify_cache_clean_and_corrupted","tests/test_urllib_client.py::test_status_body_and_case_insensitive_headers","tests/test_urllib_client.py::test_304_404_and_5xx_are_responses_not_exceptions","tests/test_urllib_client.py::test_redirect_is_followed","tests/test_urllib_client.py::test_polite_fetcher_with_real_urllib_conditional_get_and_cache","tests/test_urllib_client.py::test_response_text_and_headers_mapping","tests/test_query_retention.py::QueryRetentionTests::test_latest_order_filters_and_history"
pytest_external_plugins: []
output_sha256:
  bundle.tar: fce96a6822135a6fc04ac3c45b7a3c0dce1c8b3da9ac8de84d9b266fd67958f3
  "cache/blobs/0e930c34fc8ed8f6adfab6ca883e2f133e79c1ba057017c6b996955a5105ef0a.html.gz": 73d8f12c8309b2b4bfd6e4d39c3155b8420a68d0f2c9658758400bddda45e68d
  "cache/blobs/7427f667658f019533eb7847125f49cf50ec7741a150b463cbecf3b138e5d890.html.gz": e885cc85f990cbdd3b2eded4cec57d5c9724554a1299dbf1c2580b11382d2c90
  "cache/blobs/e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855.html.gz": ac73670af3abed54ac6fb4695131f4099be9fbe39d6076c5d0264a6bbdae9d83
  "cache/manifest.jsonl": d3eb7da8c530bd12ad6420370f2cefac669068d59e1b2e537d9fc4442701b61e
  "imported/blobs/0e930c34fc8ed8f6adfab6ca883e2f133e79c1ba057017c6b996955a5105ef0a.html.gz": 73d8f12c8309b2b4bfd6e4d39c3155b8420a68d0f2c9658758400bddda45e68d
  "imported/blobs/e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855.html.gz": ac73670af3abed54ac6fb4695131f4099be9fbe39d6076c5d0264a6bbdae9d83
  "imported/manifest.jsonl": 98f0995351d1c62d117226403fd4bed333bb10711c557c74d534108a75cb31b5
  output.json: 169963de3062e3850aba6182ecbb8b3e647ea1af6e1ea26c30533182dbc11c92
samples[6]:
  - trial: 1
    mode: full
    sync_command[5]: uv,sync,"--locked","--python",python3.15
    install_seconds: 4.60037189200375
    install_exitcode: 0
    packages[6]:
      - [2]: Pygments,2.21.0
      - [2]: iniconfig,2.3.1
      - [2]: numpy,2.5.4
      - [2]: packaging,"26.3"
      - [2]: pluggy,1.7.0
      - [2]: pytest,9.1.1
    venv_regular_file_bytes_before_tests: 63005411
    cache_regular_file_bytes_after_install: 62978042
    test_process_seconds: 3.2627498529982404
    test_exitcode: 0
    output_exitcode: 0
    pip_check_exitcode: 0
    collected_tests: 56
    passed_phase_reports: 168
    skipped_tests: 0
  - trial: 1
    mode: nano
    sync_command[7]: uv,sync,"--locked","--python",python3.15,"--only-group",cache-test
    install_seconds: 3.673732460003521
    install_exitcode: 0
    packages[5]:
      - [2]: Pygments,2.21.0
      - [2]: iniconfig,2.3.1
      - [2]: packaging,"26.3"
      - [2]: pluggy,1.7.0
      - [2]: pytest,9.1.1
    venv_regular_file_bytes_before_tests: 6616901
    cache_regular_file_bytes_after_install: 6589084
    test_process_seconds: 3.4899082029951387
    test_exitcode: 0
    output_exitcode: 0
    pip_check_exitcode: 0
    collected_tests: 56
    passed_phase_reports: 168
    skipped_tests: 0
  - trial: 2
    mode: nano
    sync_command[7]: uv,sync,"--locked","--python",python3.15,"--only-group",cache-test
    install_seconds: 3.4973264139989624
    install_exitcode: 0
    packages[5]:
      - [2]: Pygments,2.21.0
      - [2]: iniconfig,2.3.1
      - [2]: packaging,"26.3"
      - [2]: pluggy,1.7.0
      - [2]: pytest,9.1.1
    venv_regular_file_bytes_before_tests: 6616901
    cache_regular_file_bytes_after_install: 6589084
    test_process_seconds: 3.3230228060056106
    test_exitcode: 0
    output_exitcode: 0
    pip_check_exitcode: 0
    collected_tests: 56
    passed_phase_reports: 168
    skipped_tests: 0
  - trial: 2
    mode: full
    sync_command[5]: uv,sync,"--locked","--python",python3.15
    install_seconds: 3.300161440994998
    install_exitcode: 0
    packages[6]:
      - [2]: Pygments,2.21.0
      - [2]: iniconfig,2.3.1
      - [2]: numpy,2.5.4
      - [2]: packaging,"26.3"
      - [2]: pluggy,1.7.0
      - [2]: pytest,9.1.1
    venv_regular_file_bytes_before_tests: 63005411
    cache_regular_file_bytes_after_install: 62978042
    test_process_seconds: 3.2402676260026055
    test_exitcode: 0
    output_exitcode: 0
    pip_check_exitcode: 0
    collected_tests: 56
    passed_phase_reports: 168
    skipped_tests: 0
  - trial: 3
    mode: full
    sync_command[5]: uv,sync,"--locked","--python",python3.15
    install_seconds: 3.5614968720037723
    install_exitcode: 0
    packages[6]:
      - [2]: Pygments,2.21.0
      - [2]: iniconfig,2.3.1
      - [2]: numpy,2.5.4
      - [2]: packaging,"26.3"
      - [2]: pluggy,1.7.0
      - [2]: pytest,9.1.1
    venv_regular_file_bytes_before_tests: 63005411
    cache_regular_file_bytes_after_install: 62978042
    test_process_seconds: 3.2197293839999475
    test_exitcode: 0
    output_exitcode: 0
    pip_check_exitcode: 0
    collected_tests: 56
    passed_phase_reports: 168
    skipped_tests: 0
  - trial: 3
    mode: nano
    sync_command[7]: uv,sync,"--locked","--python",python3.15,"--only-group",cache-test
    install_seconds: 13.104550031996041
    install_exitcode: 0
    packages[5]:
      - [2]: Pygments,2.21.0
      - [2]: iniconfig,2.3.1
      - [2]: packaging,"26.3"
      - [2]: pluggy,1.7.0
      - [2]: pytest,9.1.1
    venv_regular_file_bytes_before_tests: 6616901
    cache_regular_file_bytes_after_install: 6589084
    test_process_seconds: 3.192375231999904
    test_exitcode: 0
    output_exitcode: 0
    pip_check_exitcode: 0
    collected_tests: 56
    passed_phase_reports: 168
    skipped_tests: 0
measurement_notes[9]: fresh venv and separate empty uv cache per sample,Python and source acquisition excluded,shared Python/stdlib and symlink targets excluded from regular-file bytes,venv/cache hardlinks may share physical storage; do not sum sizes,OS/CDN cache and host load uncontrolled; an independent 6.48-second full-suite validation overlapped the beginning of the first full install,same final source and root pytest configuration in both modes,PYTHONDONTWRITEBYTECODE=1 in both modes,"all six install/test samples retained, including the 13.105-second final nano install; no retries",initial offline lock preparation failed for uncached Python-3.11 NumPy metadata; online lock preparation succeeded without third-party lock changes
superseded_pass:
  source_commits:
    QueRyu: 4c59cb00ca2ba898573e4af95bc4a63492aa5eb9
    Aoi: 157c67ce8b6f49008ad1063f1727f433d7ce4ab3
    BlueProbe: 2ea993aaa1416ff9006eba4ebe2fed6d0b49668e
  selected_test_count: 55
  fresh_environments: 6
  full_default_suite_passed: 200
  superseded_reason: PR #33 merged after the original baseline; reran on current main and included its new cache query retention regression. Timing comparisons above use only current-main samples.
~~~
