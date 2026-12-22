# Trace-to-Skill Capture, Placement, and Execution Hygiene

1. **Placement:** Watermarks -> *State File*; 1-line invariants -> *Rule/CI* (`+0 B` L1); 2-7 step flows -> *`SKILL.md`*; external tools -> *CLI before MCP*.
2. **Two-Strike / Two-Run:** Propose rules on 2nd repeat fix; prove skills across >=2 runs, scrub secrets/paths, and dogfood in a fresh session.
3. **Taint & Out-of-Band Auth Hygiene:** Keep shell/API workers free of untrusted web fetches and never paste raw credentials in chat transcripts; stage credentials out-of-band and verify `GET /user` health first.
4. **Pre-Publish Repo Hygiene:** Run `SIZE_CAP`, bundle/index generators, and round-trip fenced-diff `git apply --check` (`diff -qr == 0`) before publishing Wave Epics.
