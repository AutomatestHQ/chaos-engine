# Domain and Data Model

Find the nouns and the invariants.

## Steps

- Grep for domain terms in code and docs.
- Locate models/entities/schemas/migrations.
- Identify aggregate roots and ownership.
- Map persistence: DB, cache, queue, files.
- Note invariants enforced in code vs DB.

## Failure modes

- Confusing DTO with domain entity.
- Missing cross-context shared DB.
- Ignoring soft-delete/versioning.

## Checklist

- [ ] Core entities named
- [ ] Storage mapped
- [ ] Invariants listed
- [ ] Ownership clear
