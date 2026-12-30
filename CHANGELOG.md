# Changelog

Notable changes are listed here, in the format of [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Added

- `modushift scan`: analyzes FastAPI and SQLAlchemy projects and writes JSON and Markdown reports
- `modushift plan`: builds an extraction checklist for one module from a report
- Detection of `db.add(order)` when `order` is assigned once from a model in the same function
- Analysis of `where`, `order_by`, `limit`, `values` and other clauses, including the tables they refer to
- Recognition of statements stored in a variable, and of `scalar`, `scalars`, `stream` and `stream_scalars`
- Support for sessions stored on an object, such as `self.db`, and for relative imports
- Re-exports are followed to the defining module, and statements that select columns are analyzed
- Analysis of `db.get`, of joins and of the relationships that models declare
- Risk rules R01 to R07 and the module statuses `BLOCKED`, `REVIEW` and `CANDIDATE`
- `--fail-on blocker` to enforce the rules in CI

[Unreleased]: https://github.com/aupv9/modushift/commits/main
