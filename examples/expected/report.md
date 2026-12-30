# ModuShift report

- Files: 5
- Files with errors: 0
- Modules: 3
- Endpoints: 2
- Empty modules: none
- Versions: core 0.1.0, rules 0.1.0, analyzer `python-fastapi` 0.1.0
- Fingerprint: `98b137938a728026fe2e48b01a01d3723820bb65d503fe92b97f01ff0e68f60e`

## Order of examination

1. `notify`

## Module statuses

| Module | Status |
|---|---|
| `inventory` | REVIEW |
| `notify` | CANDIDATE |
| `orders` | REVIEW |

## Findings

### R04 · REVIEW · `orders->inventory`

- Modules: `inventory`, `orders`
- Reason: A session is passed to another module inside a transaction block. Whether both sides commit together has not been verified.
- Action: Check whether the callee uses that session or commits on its own, then decide how to undo the work.
- Evidence:
  - `orders/router.py:14` TX_PASS `orders` → `inventory` (`reserve`)

## Facts

- `inventory/service.py:7` WRITE `inventory` → `stock` (`update`)
- `notify/router.py:6` ENDPOINT `notify` → `POST` (`send_notification`)
- `orders/router.py:10` ENDPOINT `orders` → `POST` (`create_order`)
- `orders/router.py:13` WRITE `orders` → `orders` (`add`)
- `orders/router.py:14` CALL `orders` → `inventory` (`reserve`)
- `orders/router.py:14` TX_PASS `orders` → `inventory` (`reserve`)

## Limitations

These results come from static analysis. The tool does not follow callbacks, re-exports, ORM relationships, raw SQL, `.where()` chains, sessions stored on objects, relative imports or run-time dependency injection. `CANDIDATE` only means that no obstacle was found within the supported patterns.
