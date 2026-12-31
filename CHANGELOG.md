# Changelog

Notable changes are listed here, in the format of [Keep a Changelog](https://keepachangelog.com/en/1.1.0/). Versions follow [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.1.0-beta] - 2026-12-31

The first public version. Its accuracy has not been measured on real projects yet; see the [project status](docs/status.md).

### Added

- `modushift scan` analyzes FastAPI and SQLAlchemy projects offline and writes JSON and Markdown reports
- `modushift plan` builds an extraction checklist for one module from a report
- Risk rules R01 to R07 and the module statuses `BLOCKED`, `REVIEW` and `CANDIDATE`
- `--fail-on blocker` to enforce the rules in CI
- Calls between modules, through import aliases, relative imports and re-exports
- Tables read and written by `select`, `insert`, `update`, `delete`, `db.add` and `db.get`, including clauses, joins, declared relationships and statements stored in variables
- Sessions passed to another module inside a transaction, also when they are stored on an object such as `self.db`
- Unknowns for code in these areas that cannot be resolved. The [usage guide](docs/usage.md#limitations) lists what is recognized, unknown and not detected
- A benchmark for time, memory and reproducibility

[Unreleased]: https://github.com/aupv9/modushift/compare/v0.1.0-beta...main
[0.1.0-beta]: https://github.com/aupv9/modushift/releases/tag/v0.1.0-beta
