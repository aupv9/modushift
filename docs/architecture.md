# Architecture

ModuShift has a Go core and one analyzer per technology stack. The core never parses source code, and analyzers never judge risk.

```mermaid
flowchart TD
    CLI[cmd/modushift] --> WS[workspace: config and snapshot]
    WS --> HOST[plugin: analyzer host]
    HOST <-->|Protobuf over pipes| PY[plugins/python]
    HOST --> G[graph: validated facts]
    G --> R[rules: R01-R07]
    R --> REP[report: JSON and Markdown]
    REP --> P[plan: checklist]
    REP --> A[artifact: atomic publishing]
    P --> A
```

## Data flow

1. `workspace` validates the configuration and reads all sources into memory once. Later stages see only this snapshot.
2. `plugin` starts the analyzer, sends one request frame on stdin and reads one response frame from stdout.
3. The analyzer returns **facts**: endpoints, calls, table reads and writes, sessions passed in transactions, unknowns and parse errors. Each has a file and a line.
4. `graph` validates and sorts the facts. One invalid fact rejects the whole response.
5. `rules` turns facts into findings and module statuses.
6. `report` writes the result. `plan` later reads the JSON, recomputes it and builds a checklist.

## Repository layout

| Path | Purpose |
|---|---|
| `cmd/modushift` | Command line, exit codes and end-to-end tests |
| `internal/workspace` | Configuration, source snapshot and fingerprint |
| `internal/plugin` | Analyzer process, framing, timeout and response checks |
| `internal/graph` | Facts, validation and the module call graph |
| `internal/rules` | Risk rules and module statuses |
| `internal/report`, `internal/plan` | JSON and Markdown artifacts |
| `internal/artifact` | Output directory checks and atomic publishing |
| `internal/strictjson` | JSON parsing with the restrictions of the specification |
| `internal/contract` | Generated Go code for the protocol |
| `plugins/python` | FastAPI and SQLAlchemy analyzer |
| `contracts` | Protocol definition and a wire sample tested from both languages |
| `examples` | POS fixture and its expected output |

## Analyzer protocol

The messages are defined in [`contracts/analyzer.proto`](../contracts/analyzer.proto). Each frame is a 4-byte big-endian length followed by a Protobuf message. The analyzer must exit with status 0 after exactly one response. Requests are limited to 40 MiB and responses to 16 MiB.

The analyzer runs with an empty environment, in its own process group, and in Python's isolated mode. It is bundled in `python-fastapi` next to the binary and is never taken from `PATH` or the scanned project. This prevents accidents but does not sandbox a malicious analyzer, so the bundled analyzer is part of the trusted release.

## Constraints

Changes must preserve these properties:

- **Never execute the scanned project.** No imports, no introspection and no reading of its virtual environment.
- **Never guess.** Code that cannot be resolved becomes an unknown, not an edge.
- **Never leak.** Artifacts and error messages contain no literals, source snippets or absolute paths.
- **Stay deterministic.** The same input produces the same bytes, without timestamps or machine details.
- **Never overwrite.** Output goes to a new directory and appears only when it is complete.

The reasons behind the main decisions are recorded in the [TDD, section 2](specs/TDD.md) (in Vietnamese).
