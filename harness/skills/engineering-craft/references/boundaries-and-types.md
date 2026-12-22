# Boundaries and Types

Make invalid states unrepresentable.

## Rules

- Domain inward, I/O outward; depend on stable abstractions.
- Parse, don't validate: convert at boundary.
- Prefer value objects over primitives for domain concepts.
- Nullability explicit; avoid sentinel values.

## Failure modes

- Anemic types (string everywhere).
- Leaky abstraction (DB types in domain).
- Implicit invariants (comments only).

## Checklist

- [ ] Boundary parsing present
- [ ] Invariants in types
- [ ] Nullability explicit
- [ ] No primitive obsession
