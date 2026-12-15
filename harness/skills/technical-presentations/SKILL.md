---
name: technical-presentations
description: "Plan, build, or review technical talks and training decks."
license: MIT
permissions:
  - read
  - write
---

# Technical presentations

Load ONE card. Mechanics belong to the host slide tools. Pedagogy stays here.
The full hard-rule text is [review](references/review.md#hard-rules).

## Hard rules

1. Never modify the owner's source files. Every new version goes in a new file: copy, then edit the copy.
2. Never remove content from an existing deck. In a new copy, delete a replaced slide only when its text stays verbatim in the speaker notes; otherwise hide it (Skip slide).
3. Editable output. Real text boxes and native charts. No text baked into an image.
4. Use the project's brand palette file if present, or a neutral theme plus one accent. Never invent brand colours.
5. No learner or audience personal data on slides, notes, or recordings.

## First: retrieve

1. `python3 .chaos-engine/tool.py retrieve --store mempalace "<deck> slides decision feedback"`
2. `python3 .chaos-engine/tool.py retrieve --store graphify "<topic> code examples"`
3. Record `retrieve: used` or `skipped(<reason>)`.

## Card index

| # | Card | File |
| --- | --- | --- |
| 1 | Audience and outcome | [plan](references/plan.md#1-audience-and-outcome) |
| 2 | Story arc | [plan](references/plan.md#2-story-arc) |
| 3 | Storyboard | [plan](references/plan.md#3-storyboard) |
| 4 | One idea | [slide](references/slide.md#4-one-idea) |
| 5 | Assertion-evidence | [slide](references/slide.md#5-assertion-evidence) |
| 6 | Multimedia | [slide](references/slide.md#6-multimedia-principles) |
| 6a | Media treatment | [slide](references/slide.md#6a-media-treatment) |
| 7 | Code slides | [technical](references/technical.md#7-code-slides) |
| 8 | Data slides | [technical](references/technical.md#8-data-slides) |
| 9 | Type and contrast | [technical](references/technical.md#9-type-and-contrast) |
| 10 | Retrieval checks | [teach](references/teach.md#10-retrieval-checks) |
| 11 | Worked examples | [teach](references/teach.md#11-worked-examples) |
| 12 | Voice and demos | [teach](references/teach.md#12-voice-and-demos) |
| 13 | Refactor a deck | [review](references/review.md#13-refactor-a-deck) |
| 14 | Review | [review](references/review.md#14-review) |
| 15 | Gotchas | [review](references/review.md#15-gotchas) |

Evidence: [sources](references/sources.md).
