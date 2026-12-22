---
name: deep-research
description: Use when a question needs bounded parallel research with verification and a cited final report. Not for single-fact lookups.
---

# Deep research

Portable contract for sourced research. Host workflow scripts may implement
the same phases; this file owns the host-neutral rules.

## Use when

The owner asks to compare, investigate, or write a cited report that needs
independent evidence. Isolated explore still follows
[context-firewall](context-firewall.md).

## Phases

1. **Plan** — split the query into a small set of independent questions
   (default cap 4, hard cap 6). No paraphrases of the same question.
2. **Research** — collect structured claims, evidence, and sources in
   parallel. Each claim names its source.
3. **Verify** — independently cross-check every candidate claim. Missing,
   failed, or unusable verification is not a confirming vote.
4. **Report** — synthesize only verified claims into cited prose. Drop
   unverified claims or mark them as unresolved.

Do not pretend a host TUI workflow ran if the host has no workflow runner.
Bounded parallelism and citation validation remain mandatory on every host.
The verify phase stays mandatory. Hosts without subagents keep serial tracks.

## Track budget

Each research track has a tool-step budget, defaulting to 10. When that
budget is spent, the track returns its findings plus its gaps and stops.
That partial-findings stop is the end of the track.

A stalled track is cancelled as a gap. Each track gets at most one
follow-up pass.

## Breadth

A single-fact question is not a broad run. Single-fact questions use 0-2
tracks. The plan cap stays 4 and the hard cap stays 6. When the run is
slow, breadth drops to at most 3.

Scaffold a run directory (every host):

`python3 .chaos-engine/runtime/deep_research.py init --query "<query>" --out <run-dir>`

Then execute the four phases with isolated subagents. The Grok TUI workflow
is an adapter, not the owner.
