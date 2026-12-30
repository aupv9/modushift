# Contributing to ModuShift

Thank you for helping. This project follows a [Code of Conduct](CODE_OF_CONDUCT.md).

## Report a problem

[Open an issue](https://github.com/aupv9/modushift/issues/new/choose). For a false or missing finding, a few lines of Python that reproduce it help most. Remove anything confidential from code and reports first. Report security problems [privately](SECURITY.md).

Please open an issue before you start a large change, so that we can agree on the approach.

## Set up

You need Go 1.21 or later, [uv](https://docs.astral.sh/uv/getting-started/installation/) and `make`, on Linux or macOS.

```sh
make setup
make check
```

| Command | Purpose |
|---|---|
| `make setup` | Install the locked dependencies |
| `make build` | Build `bin/modushift` and its bundled analyzer |
| `make lint` | Check formatting and run `go vet` |
| `make test` | Run all Go and Python tests |
| `make check` | Run lint, build and tests |
| `make generate` | Regenerate code after changing `contracts/analyzer.proto` |
| `make golden` | Rewrite `examples/expected` |
| `make benchmark` | [Measure time and memory](benchmarks/README.md), which takes a few minutes |

## Make a change

1. Create a branch from `main`.
2. Write a test that fails, then make it pass. Do not weaken an existing test to get there.
3. Run `make check`.
4. Update the documentation if behavior changes, and add user-visible changes to [CHANGELOG.md](CHANGELOG.md).
5. Open a pull request that explains what changes and why.

Read the [architecture](docs/architecture.md) first, especially its [constraints](docs/architecture.md#constraints).

### Add or change a Python pattern

Patterns live in `plugins/python/src/modushift_python`: calls and sessions in `analyzer.py`, SQL statements in `statements.py`, models in `relationships.py`, and names in `scopes.py` and `project.py`. Add cases to `plugins/python/tests/test_analyzer.py` for code that should match **and** for similar code that should not. When in doubt, report an unknown.

### Change a rule

Rules live in `internal/rules`. They must depend only on facts, never on the analyzer or the language. Update the tables in `README.md` and `docs/usage.md` too.

### Change the protocol

Run `make generate` after editing `contracts/analyzer.proto` and commit the result. Never reuse the number of a removed field; add it to `reserved`. An incompatible change needs a new protocol version.

### Change the output

Run `make golden` and review every line of the diff in `examples/expected`.

## License

Contributions are licensed under the [Apache License 2.0](LICENSE), as described in its section 5.
