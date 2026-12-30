# Plan for module `inventory`

**A manual review is required before extraction.** This plan does not create a patch or change source code.

- Status: REVIEW
- Called by: `orders`
- Calls: none
- Tables read: none
- Tables written: `stock`
- Fingerprint, copied from the report and not checked against the source: `98b137938a728026fe2e48b01a01d3723820bb65d503fe92b97f01ff0e68f60e`

## Steps

1. **CONFIRM_BOUNDARY:** Confirm the module boundary and the reason for extracting it.
2. **TRACE_TRANSACTION:** Check the callee, when it commits and how to compensate.
3. **RESCAN:** Scan again after resolving the items above.

## Tests

- **CHARACTERIZATION:** Record the current behavior on success, on failure and on retry.
- **ROLLBACK:** Fail after the second step, then compare the state of both tables.

## Related findings

### R04 · REVIEW · `orders->inventory`

- Modules: `inventory`, `orders`
- Reason: A session is passed to another module inside a transaction block. Whether both sides commit together has not been verified.
- Action: Check whether the callee uses that session or commits on its own, then decide how to undo the work.
- Evidence:
  - `orders/router.py:14` TX_PASS `orders` → `inventory` (`reserve`)

## Limitations

These results come from static analysis. The tool does not follow callbacks, re-exports, ORM relationships, raw SQL, joins, subqueries, sessions stored on objects, relative imports or run-time dependency injection. `CANDIDATE` only means that no obstacle was found within the supported patterns.
