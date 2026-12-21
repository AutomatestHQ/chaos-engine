## delegation continued

A self-review is not a review. Neither is a delegate's own report on its own
work.

When implementation is delegated to a local runtime (FreeToken / OpenCode),
OmniRoute, or any writer that is not the host session model, the orchestrator
**must** still trigger the required fresh-context adversarial reviews (one for
ordinary reversible work; two independent adversarial reviews in sequence for
public-contract, irreversible, or outbound work) as **new instances of the same host model**
(native reviewer subagents). Never assign that review to the local
or OmniRoute writer. Transport does not change the reviewer.
When FreeToken is READY and the owner selected orchestrator mode, the
orchestrator must not implement product or overlay chunks; dispatch a
file-disjoint local writer. OPENCODE `context_length_exceeded` is a writer
failure: shrink the prompt, do not retry the same text.

#### Recording a finding

Each finding is one block, in this form. A finding that cannot fill `Scenario`
and `Evidence` is not confirmed and is not written.

```
F<n>      <one-line claim>
Verdict:  confirmed | refuted | unproven     (refuted is dropped, not softened)
Blocking: yes | no                           (yes = wrong behavior ships; docstrings,
                                              commit messages and PR prose are never yes)
Where:    <path>:<line>                      repository-relative
Scenario: <the concrete sequence that produces the wrong result>
Evidence: <what was run or read, and what it returned>
Class:    <recurrence class, or "new: <name>">
Fix:      patch | ticket | decision_needed | dismiss
```

`Class` is the load-bearing field, and it is why the block exists: when a class
reaches three entries it earns a mechanical check, or an explicit "cannot be
mechanised, and here is why". Extend the list below; never invent a synonym for
a row that already exists.

| Class | Shape | What catches it now |
| --- | --- | --- |
| `vacuous-check` | a test, pin or self-test that cannot fail | mutation checks and the `setUp`-patch pin in `test_agent_router_contract.py` |
| `unspecified-predicate` | the rule re-guesses a decision the ticket never made | nothing -- it needs a ruling on the issue |
| `credit-not-in-diff` | prose credits work the diff does not contain | the credit scan in `validate_pr_closing_keywords.py` |
| `sibling-left` | the instance was fixed and its twin was not | the docstring duplicate scan in `validate_agent_guidance.py` |
| `fires-on-correct-work` | the gate refuses work that satisfied it | nothing yet, and it is past three: R19 refusing an out-of-repo write, R13 refusing an already-merged branch, and three more recorded refusals -- so it has earned that item's check, which runs every new rule against the branch adding it |
| `live-state-in-tests` | the test's answer depends on the machine | `StopTestsAreIndependentOfLiveStateTest` |
| `wrong-width-check` | the command measured is not the command that matters | nothing yet |

#### Review disposition

Run the adversarial reviews the delivery cycle names (one for ordinary
reversible work; two in sequence for public-contract, irreversible, or outbound
work). On a two-review chain, a blocking finding on the first review is fixed,
then the second review runs on that new head. A blocking finding on the second
review closes that class in the edit. The test proves the class. That edit does
not start another reviewer, and it does not repeat both reviews. A finding
outside the brief's fixtures and the recorded non-goals is filed. The head stays.
Do not add a third review of an unchanged head, or a third review that hunts the
next example of a closed class. A finding that changes architecture returns work
to planning. Extra local tests run only after this terminal review stage.

Post the findings as a pull-request review, not only in chat. Findings that live
only in a transcript die with the session, which is how the same class gets
re-found by a reviewer instead of accumulating into a check.

### Delegate covenant

[Roles](../roles.md) states how each host carries this. Either way, every dispatch
carries it:

> Load the canonical ChaosEngine entrypoint before all other work. Evidence over
> inference: read or run before claiming. Stay inside assigned scope; report
> adjacent findings. Cite repository-relative `file:line` evidence. Behavior
> complete the bounded implementation before consolidated validation. Never
> claim an unrun check. Escalate architecture or ambiguity instead of deciding it.
> Report failures plainly. Before waiting or after a material finding, send a
> substantive handoff: done evidence, current step, blockers, and whether a
> decision is needed.

A default-model delegate may add: mechanical, spec-exact, or bulk slices may go
to the mechanical model with this covenant; inspect their actual output before
using it. The mechanical model omits that clause because it may not delegate.

### Returned-work review

Read diff and tests in the two passes [roles](../roles.md) gives the reviewer.
Route every finding to `patch`, `ticket`, `decision_needed`, or `dismiss`.
Orchestrator owns final severity because it has full context. Use the
[verification-gap lens](../work-github-playbook.md#verification-gap-lens) for behavior that could break
without a failing check.

### Outcome class to brief fix

`outcome --class` records why a trial missed. The ledger is a record. It does not choose a writer. `other` needs a note.

| Class | Brief fix |
| --- | --- |
| `skipped-step` | Name the step that must run and the check that proves it ran. |
| `misread-step` | Quote the step and the reading the writer must follow. |
| `tool-misuse` | Name the tool and the allowed invocation. |
| `hard-part` | Give the hard part its own acceptance check. |
| `declared-done-unchecked` | Add a verify-before-done command. |
| `lost-thread` | Restate the task key and the next unfinished step. |
| `env-broken` | Name the environment fact that is not a product failure. |
| `other` | Add a one-line note that names the miss. |

