# Database oracles

Read the contract (schema, migration, or query), then pick the oracle that can fail.

## Schema and constraints

Assert the column, the key, the foreign key, the check, and the null rule. Insert one valid row and one row that breaks exactly one constraint.

## Expand and contract

1. Expand: add the new column or table. Old code still runs.
2. Backfill with a reversible step.
3. Switch readers and writers.
4. Contract: drop the old shape only after the rollback of steps 1-3 has been executed once.

A migration test that only runs the forward path is incomplete.

## ACID, concurrency, idempotency

Name the transaction boundary. Two overlapping transactions must show the isolation you claim (lost update, dirty read, or the absence of one). Replay the same command with the same idempotency key and assert one row, one charge, or one event.

## Plans and N+1

Compare the plan shape to the budget: expected index, row estimate order of magnitude, and query count for one parent with N children. One extra query per child is an N+1 failure.

## End-to-end oracle

After the journey, read the database yourself. The UI and the API response are not substitutes for the committed row. Roll the test data back or delete it by the synthetic key.
