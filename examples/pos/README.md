# POS fixture

A small point-of-sale project with three modules. `orders` creates an order and reserves stock in `inventory` within the same transaction, while `notify` is independent.

The code is only meant to be analyzed. It cannot run, because the `infra` module does not exist on purpose.

The files in [`../expected`](../expected) depend on the exact content and line numbers here. After changing the fixture, run `make golden` and review the diff.
