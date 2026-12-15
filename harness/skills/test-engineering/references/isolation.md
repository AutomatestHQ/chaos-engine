# Isolation

The subject is one unit or one mounted component. Collaborators outside that boundary are fakes with recorded outputs. Do not mock the subject.

## Partitions

List valid classes and invalid classes from the contract. Put each invalid class in its own test. Combining two invalid inputs hides which one failed.

## Boundaries

2-value boundary analysis: the point on the boundary and one point just outside.

3-value boundary analysis: `min-1`, `min`, `min+1`, or `max-1`, `max`, `max+1`. Two identical points do not count as two values.

## State

Cover states before transitions. Then one valid 0-switch transition. Then all transitions, with a single invalid transition in its own test.

## White box

Branch coverage includes every decision outcome. Statement coverage does not. A test that only walks the true branch is not branch-complete.

## Component mount

Render or construct the component with the props or inputs the scenario names. Assert the accessible name, the visible state, or the value the component returns. A screenshot is not the oracle.

## In-process service

Call the function or handler in-process. Assert the return, the thrown error, or the state change. HTTP, the database, and the browser stay outside this skill.
