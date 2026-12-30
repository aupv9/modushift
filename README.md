# ModuShift

[![CI](https://github.com/aupv9/modushift/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/aupv9/modushift/actions/workflows/ci.yml)
[![License](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)

ModuShift is an offline static analyzer that helps you split a monolith safely. It shows which module to look at first, which lines tie modules together, and what to verify before you extract anything.

The first milestone supports Python projects that use **FastAPI and SQLAlchemy**.

> **Status: pre-release.** `scan` and `plan` work, but accuracy has not been measured on real projects yet. See [project status](docs/status.md).

## Why

Suppose `orders` reserves stock by calling `inventory` inside its own database transaction. Turn that call into an HTTP request and a rolled-back order can leave stock reserved forever. ModuShift finds that call, points to the file and line, and tells you what to test before you change it.

- **Evidence for every finding.** Each one links to a file and line, or is marked as unknown. Nothing is guessed.
- **Private by design.** It never runs or imports your code, needs no network access and keeps literals out of reports.
- **Made for CI.** Output is deterministic, exit codes are stable, and no server or database is needed.

## Quick start

You need [Go](https://go.dev/dl/) 1.21 or later, [uv](https://docs.astral.sh/uv/getting-started/installation/) and `make`, on Linux or macOS. The pinned Go and Python versions are downloaded automatically.

```sh
git clone https://github.com/aupv9/modushift.git
cd modushift
make setup build
mkdir -p out
```

Scan the bundled point-of-sale example, then plan the extraction of one module:

```sh
./bin/modushift scan --root examples/pos --config examples/pos/modushift.json --out out/scan
./bin/modushift plan --report out/scan/report.json --module inventory --out out/plan
```

The scan gives each module a status:

| Module | Status | Why |
|---|---|---|
| `inventory` | `REVIEW` | Receives a database session from `orders` inside a transaction |
| `notify` | `CANDIDATE` | No obstacle found, so look at this one first |
| `orders` | `REVIEW` | Passes the session at `orders/router.py:14` |

Read the full output in [`examples/expected`](examples/expected). The Markdown reports are currently written in Vietnamese; the JSON uses language-neutral codes.

## Scan your own project

Describe your modules and who owns each table in a JSON file:

```json
{
  "schema": 1,
  "stack": "fastapi-sqlalchemy",
  "modules": { "orders": "app/orders", "inventory": "app/inventory" },
  "owners": { "orders": "orders", "stock": "inventory" }
}
```

The [usage guide](docs/usage.md) covers the configuration, the rules, exit codes and CI setup.

## What it detects

| Rule | Finding | Level |
|---|---|---|
| R01 | Modules that call each other in a cycle | `BLOCKED` |
| R02 | A write to a table owned by another module | `BLOCKED` |
| R03 | Several modules writing to the same table | `BLOCKED` |
| R04 | A session passed to another module inside a transaction | `REVIEW` |
| R05 | A table without an owner, or read by another module | `REVIEW` |
| R06 | Code that cannot be resolved statically | `REVIEW` |
| R07 | Files that cannot be parsed, or empty modules | `REVIEW` |

`CANDIDATE` means that no obstacle was found within the [supported patterns](docs/usage.md#limitations). It does not prove that a module is safe to extract.

## Roadmap

| Milestone | Scope |
|---|---|
| **M1 (current)** | Offline CLI for FastAPI and SQLAlchemy |
| M2 | Spring Boot with JPA, Go with `database/sql`, comparison of two scans |
| M3 | Rails, multiple repositories, dashboard, imported traces |
| M4 | Reviewable patches for same-language extraction |
| M5 | Data migration, canary and rollback |

Later milestones are plans, not commitments.

## Documentation

- [Usage guide](docs/usage.md)
- [Architecture](docs/architecture.md)
- [Project status and open decisions](docs/status.md)
- [Specifications](docs/README.md#specifications) (in Vietnamese)

## Contributing

Bug reports, false positives and missed patterns are especially useful at this stage. Start with [CONTRIBUTING.md](CONTRIBUTING.md). Report security problems [privately](SECURITY.md).

## License

[Apache License 2.0](LICENSE)
