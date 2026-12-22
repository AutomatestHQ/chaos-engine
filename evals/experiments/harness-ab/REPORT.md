# Harness A/B/C report

Issue #45. Fifteen measured runs, interleaved A/B/C, five each. Arms: A bare project, B generic `AGENTS.md`, C ChaosEngine from the pinned one-liner with `--hosts grok`.

Mean total (correctness + quality, out of 100): B 52.9000, A 50.2000, C 20.2000. Arm C kept the Maven correctness heuristic. Its quality scores are the frozen 120000-character bundle, the install tree rather than the test project.

| Arm | Correctness mean | Quality mean | Total mean |
| --- | ---: | ---: | ---: |
| A | 15.0000 | 35.2000 | 50.2000 |
| B | 15.0000 | 37.9000 | 52.9000 |
| C | 19.8000 | 0.4000 | 20.2000 |

Host recorded as `<user>@<host>`. Rubric, prompt, fixture, price table, and the 120000-character bundle cap were not changed after the runs. Raw transcripts, Maven logs, and the jQuery/Surefire dumps are not in git.
