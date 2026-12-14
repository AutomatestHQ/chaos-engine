# Automated Doc, Count & Contract Drift Guards and Static Ratchets

Patterns for catching silent documentation, suite metadata, and code-quality drift inside fast offline repo verification gates (`<1s`) (#871).

## Contract & Parity Guards

1. **UI-to-Backend Allowlist Parity & API Doc Contract Tests**
   - Parse UI `<select id="...">` option values directly from HTML/templates and assert exact set equality against backend Java/Python allowlists (`Set.of(...)` / `frozenset(...)`).
   - Extract every `/api/*` route literal from server routers (`ApiServer.java`, Flask/FastAPI routers) and assert 1:1 parity against `API-REFERENCE.md` so undocumented or stale endpoints fail offline checks immediately.

2. **Source-Derived Metric Counts (`README.md`, `LLM-INSTRUCTIONS.md`, `EXECUTIVE-SUMMARY.md`)**
   - Parse declared annotations (e.g. TestNG `@Test(groups = {...})`) only after stripping comments and string literals (and filtering on `groups =` to avoid counting `{@code @Test}` Javadoc mentions).
   - Assert every summary table, per-feature count, Page Object total, and `*Test.java` count matches disk truth (`0` hand-maintained drift).

3. **Markdown Internal `#anchor` & `#L<n>` Line-Bound Verification**
   - Existence checks alone miss renamed headings (slug mismatch) and shifted `#L123` line references after doc edits.
   - Validate local relative markdown `#anchor` links against normalized GitHub heading slugs (`#` headings plus `<a id="...">` anchors) and `#L<start>[-L<end>]` references against target file line counts in `<1s` offline.

4. **TestNG XML & Cross-OS Shell / `.gitignore` Hygiene**
   - Run `xml.etree.ElementTree.parse()` across every `.xml` suite alongside suite generators so unescaped `&` or malformed attributes in English/Arabic metadata fail offline immediately.
   - Run `bash -n` across root `*.sh`, `ci/*.sh`, `tools/**/*.sh`, and `.claude/skills/**/*.sh`; prefer inline Python `pathlib` edits over non-portable GNU `sed -i`.
   - When maintaining managed blocks in `.gitignore` (`# CHAOSENGINE-RUNTIME:START ... END`), assert no duplicate non-comment rules appear outside or across the file.

5. **Regex Precision & Static Quality Ratchets**
   - Busy-wait scans must match `while\s*\([^\n]*System\.currentTimeMillis\(\)` rather than `while (System.currentTimeMillis()`, or condition-first loops like `while (isPresent(...) && System.currentTimeMillis() < end)` evade detection.
   - Ratchet baseline debt (`SWALLOWED_CATCH_BASELINE -> 0`, raw `By.xpath` baseline step-downs) cleanly instead of adding ad-hoc waivers; tighten compiler flags (`-Xlint:rawtypes,cast,fallthrough,overrides,static,empty` with `-Werror`) and add unit tests for tooling helpers themselves against synthetic fixtures.
