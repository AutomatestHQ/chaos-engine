# Advisory Panel — Perspectives & Specialist Seats Reference

Extended contract for `tool.py perspectives` (`harness/runtime/perspectives.py`), backing [advisory-panel.md](advisory-panel.md).

## Core & Specialist Seats (`SPECIALIST_SEATS`)

The 5 default committed lenses (`Operator`, `Skeptic`, `Visionary`, `Customer Advocate`, `Finance Mind`) can be augmented per decision via `--seats`:

| Seat ID | Advisor Name | Lens | Focus |
| --- | --- | --- | --- |
| `architect` | Technical Architect | `architecture/boundaries` | System coupling, API contracts, failure domains, and reversibility |
| `security` | Security & Privacy Lead | `security/privacy` | Trust boundaries, least privilege, secret hygiene, and abuse paths |
| `qa` | Principal QA / SDET | `testability/regression` | Acceptance criteria coverage, failure modes, and flaky-gate isolation |
| `legal` | Legal & Licensing Counsel | `compliance/licensing` | License compatibility, provenance, and contractual exposure |
| `gtm` | Go-To-Market Lead | `positioning/adoption` | User narrative, onboarding friction, and rollout packaging |

## Synthesis & Unanimous Blind-Spot Protocol

- **Hard Commitment:** Every seat must commit to `yes`, `no`, or `yes-with-conditions` (`it depends`, `maybe`, `undecided` are rejected).
- **Domain Primary Seats & Fault Line:** `evaluate_perspectives` identifies `domain_primary_seats` matching the decision domain and synthesizes cross-advisor `fault_line` tensions between velocity/unlock seats and risk/cost gating seats.
- **Unanimous `5-0` Blind-Spot Check:** Whenever all participating seats return the same stance (`len(distinct_pos) == 1`), `blind_spot_check` triggers an explicit inverse-failure and customer-friction verification prompt before execution.
- **User Config Path:** Panel overrides resolve from `runtime.user_paths.config_dir() / "advisory-panel.json"` first, falling back to project/home `.chaos-engine-user/advisory-panel.json`.
- **Trivial Short-Circuit:** Use `--trivial` for small, low-stakes reversible edits.
