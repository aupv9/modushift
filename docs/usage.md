# Usage guide

## Configuration

The configuration is a JSON file with exactly four fields:

```json
{
  "schema": 1,
  "stack": "fastapi-sqlalchemy",
  "modules": { "orders": "app/orders", "inventory": "app/inventory" },
  "owners": { "orders": "orders", "stock": "inventory" }
}
```

| Field | Meaning |
|---|---|
| `schema` | Always `1` |
| `stack` | Always `fastapi-sqlalchemy` |
| `modules` | Maps a module ID to its directory, relative to `--root`. Directories must exist and must not overlap |
| `owners` | Maps a table name to the module that owns it. It may be empty; tables without an owner are reported by R05 |

Module IDs and table names use lowercase letters, digits and underscores, and start with a letter. They are at most 63 characters long.

Set `--root` to the directory your Python imports start from. If the code says `from app.inventory import ...`, the root is the directory that contains `app`.

Only `.py` files inside module directories are read. `.git`, `.venv`, `__pycache__` and `node_modules` are skipped. Symlinks, special files and files with several hard links inside a module directory are rejected.

| Limit | Value |
|---|---|
| Modules | 256 |
| Owned tables | 4096 |
| Source files | 10,000 |
| Size of one file | 1 MiB |
| Total source size | 32 MiB |

## Commands

```text
modushift version
modushift scan --root DIR --config FILE --out NEW_DIR [--fail-on blocker] [--timeout 120]
modushift plan --report FILE --module ID --out NEW_DIR
```

- `scan` writes `report.json` and `report.md`.
- `plan` writes `plan.json` and `plan.md` for one module. It needs only the report, not the source code.
- `--out` must not exist yet, but its parent directory must. For `scan` it must be outside `--root`. The path must not contain symlinks; on macOS that excludes `/tmp`.
- `--timeout` limits the analyzer, in seconds from 1 to 600.

`plan` recomputes every conclusion from the facts in the report and rejects a report that does not match. This checks consistency, not where the report came from.

## Module statuses

| Status | Meaning |
|---|---|
| `BLOCKED` | Something must change before the module can be extracted |
| `REVIEW` | A person has to check something first |
| `CANDIDATE` | No obstacle was found within the supported patterns |

Candidates are listed in the order to examine them: modules with fewer call neighbors come first.

## Rules

| Rule | Condition | Level | Affected modules |
|---|---|---|---|
| R01 | Modules call each other in a cycle | `BLOCKED` | The cycle |
| R02 | A module writes to a table it does not own | `BLOCKED` | The writers and the owner |
| R03 | Several modules write to one table | `BLOCKED` | All writers |
| R04 | A session is passed to another module inside `with db.begin()` | `REVIEW` | Both modules |
| R05 | A table has no owner, or is read by a module that does not own it | `REVIEW` | The modules that access it, and the owner |
| R06 | A call, model, import or SQL statement cannot be resolved | `REVIEW` | All modules |
| R07 | A file cannot be parsed, or a module has no Python files | `REVIEW` | All modules |

R06 and R07 affect every module because the missing information could hide a dependency on any of them.

## Exit codes

| Code | Name on stderr | Meaning |
|---|---|---|
| 0 | | Success, even if modules are blocked |
| 1 | `POLICY_BLOCKER` | A module is blocked and `--fail-on blocker` was given |
| 2 | `INVALID_INPUT` | Bad arguments, configuration, sources or report |
| 3 | `EXEC_ERROR` | The analyzer failed, timed out or was canceled, or output could not be written |
| 4 | `PARTIAL` | Some files could not be parsed or a module is empty |

Codes 1 and 4 still produce a report. Code 4 takes priority over code 1.

## Continuous integration

Run the scan on a clean checkout and keep the report as a build artifact:

```sh
modushift scan --root . --config modushift.json --out ../modushift-report --fail-on blocker
```

`--out` is outside the checkout here because it must not be inside `--root`. Reports contain module, table and function names, so treat them as internal information.

## Limitations

The analyzer recognizes these patterns:

- FastAPI routes declared on a module-level `APIRouter()` or `FastAPI()` with a literal path
- Calls to top-level functions of another module, through any import alias, absolute or relative. Re-exports are followed, and the call counts toward the module that defines the function
- Models with a literal `__tablename__`
- `db.execute(select(Model))`, the same with `insert`, `update` and `delete`, and `db.add(Model(...))`
- Selected columns and expressions, such as `select(Order.id, func.max(Order.total))` and `select(func.count()).select_from(Order)`
- `db.get(Order, id)` and `db.get_one(Order, id)`
- `join`, `outerjoin`, `join_from` and `outerjoin_from`, with a model or with a relationship such as `Order.items`. The model must declare it with `relationship(...)` and name its target
- Clauses chained to these statements: `where`, `filter`, `filter_by`, `having`, `order_by`, `group_by`, `distinct`, `limit`, `offset`, `values`, `returning` and `with_for_update`. Columns of other models in a clause count as reads of their tables
- The same statements passed to `scalar`, `scalars`, `stream` or `stream_scalars`
- Statements stored in a variable of the same function, including `stmt = stmt.where(...)`. Every assignment that may reach the call counts, so tables from all branches are reported
- `db.add(order)`, if the same function assigns `order` exactly once, directly from `Order(...)`
- `with db.begin()` and `async with db.begin()`
- Sessions stored on an object, such as `self.db` or `uow.session`, wherever `db` appears above

These are reported as unknown (R06):

- `db.add(order)` in any other case, for example when `order` is a parameter, comes from a query or is assigned twice
- Loader options, unions, subqueries, aliases and `text(...)`
- Joins to these, and along relationships with a `secondary` table or an unclear target
- Clauses with a condition that was built elsewhere, such as `where(condition)` or `where(*conditions)`
- Relationships in conditions or columns, such as `Order.items.any(...)` or `Order.items == None`
- Columns of an unknown origin, such as `select(column)` or `select(*columns)`
- Statements that come from a parameter, a function call, or a variable outside the function
- Other session methods, such as `db.query(Order)`, `db.add_all(...)`, `db.merge(order)` or `db.delete(order)`
- Raw SQL
- `add` on an object that might be a session, such as `self.repository.add(order)`. Sets are recognized if the function or class assigns or annotates them
- Star imports and relative imports above the scan root
- Names with several possible imports, such as in `try` and `except ImportError`, if one of them belongs to another module
- Names in an `__init__.py` that are also the name of a submodule, unless they come from it, as in `from .reserve import reserve`
- Calls to a class with methods that belongs to another module
- Aliases that are reassigned before they are used

These are not detected at all:

- A subquery that reaches a clause through a function parameter or an object attribute, as in `Order.id.in_(ids)`, because `ids` is taken for a plain value
- `db.get(model, id)`, `db.merge(order)` and `db.delete(order)` with a variable, if nothing else in the file shows that `db` is a session. Calls such as `db.commit()` or `db.execute(...)` on the same object do
- Functions passed as callbacks, including `Depends(...)`
- Accesses caused by loading ORM relationships, as in `order.items`, and dependency injection at run time
- Database access through other libraries

Because one unknown puts every module that is not blocked into `REVIEW`, projects that rely on these patterns will show few candidates.
