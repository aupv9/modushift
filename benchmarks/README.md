# Benchmark

This benchmark checks the performance and reproducibility criteria in section 6 of the [PRD](../docs/specs/PRD.md):

- P95 of the scan time is at most 60 seconds.
- Peak memory of all processes together is at most 1 GiB.
- `report.json` and `report.md` are identical, byte for byte, in every run and in two different directories.

The PRD leaves the procedure to `TEST-PLAN.md`, which is [missing](../docs/status.md#provisional-files). The procedure below stands in for it and may change once that file is available.

## Procedure

1. Build the binary as usual, with `make build`.
2. Generate a project of exactly 100,000 lines: 20 modules with 25 files each. It mixes endpoints, repositories, SQLAlchemy statements, calls between modules, transactions and plain Python code. The content is always the same.
3. Copy it to two locations with different absolute paths, and alternate between them.
4. Scan once without measuring, to fill the file cache.
5. Scan 20 times and measure the time from starting the binary to its exit. The P95 is the nearest-rank percentile, so it is the second-slowest run.
6. Scan 3 more times and sample the memory of the binary and all its child processes about every 20 ms. These runs are separate because sampling takes time itself. Memory that processes share counts for each of them.
7. Compare the reports of all 24 runs.

The script fails if a scan fails, a report differs or a limit is exceeded.

## Run it

```sh
make benchmark
```

The script needs only the Python standard library. It writes to a temporary directory that it removes afterwards. Use `--runs` and `--memory-runs` for a quicker check:

```sh
python3 -I benchmarks/run.py --runs 3 --memory-runs 1
```

The [Benchmark workflow](https://github.com/aupv9/modushift/actions/workflows/benchmark.yml) runs the full procedure on Linux and macOS whenever the tool or the benchmark changes.
