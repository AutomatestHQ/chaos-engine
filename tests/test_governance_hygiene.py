"""Unit tests for #1115 governance hygiene checks and L2 reference updates."""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path

_REPO = Path(__file__).resolve().parents[1]
_CI_DIR = _REPO / "scripts" / "ci"
if str(_CI_DIR) not in sys.path:
    sys.path.insert(0, str(_CI_DIR))

from hygiene_checks import adr_index_failures, shared_rules_stamp_failures  # noqa: E402

_SOURCE_SHA = "a" * 40


def _stamped(body: str, *, source: str = _SOURCE_SHA, sha256: str | None = None, newline: str = "\n") -> str:
    norm_body = body.replace("\r\n", "\n")
    digest = sha256 if sha256 is not None else hashlib.sha256(norm_body.encode("utf-8")).hexdigest()
    header = f"<!-- ce-shared-rules:start source={source} sha256={digest} -->"
    end = "<!-- ce-shared-rules:end -->"
    content = f"{header}\n{norm_body}{end}\n"
    return content.replace("\n", newline)


def test_shared_rules_absent_passes(tmp_path: Path) -> None:
    (tmp_path / "AGENTS.md").write_text("# Plain repo instructions\n", encoding="utf-8")
    assert shared_rules_stamp_failures(tmp_path) == []


def test_shared_rules_valid_lf_and_crlf_pass(tmp_path: Path) -> None:
    body = "Rule one.\nRule two.\n"
    (tmp_path / "AGENTS.md").write_text(_stamped(body, newline="\n"), encoding="utf-8")
    assert shared_rules_stamp_failures(tmp_path) == []

    (tmp_path / "AGENTS.md").write_bytes(_stamped(body, newline="\r\n").encode("utf-8"))
    assert shared_rules_stamp_failures(tmp_path) == []


def test_shared_rules_tampered_body_fails(tmp_path: Path) -> None:
    body = "Rule one.\n"
    digest = hashlib.sha256(body.encode("utf-8")).hexdigest()
    content = _stamped("Rule one modified.\n", sha256=digest)
    (tmp_path / "AGENTS.md").write_text(content, encoding="utf-8")
    failures = shared_rules_stamp_failures(tmp_path)
    assert any("sha256_mismatch" in f for f in failures)


def test_shared_rules_invalid_header_fails(tmp_path: Path) -> None:
    bad = "<!-- ce-shared-rules:start source=short sha256=bad -->\nbody\n<!-- ce-shared-rules:end -->\n"
    (tmp_path / "AGENTS.md").write_text(bad, encoding="utf-8")
    failures = shared_rules_stamp_failures(tmp_path)
    assert any("invalid_shared_rules_header" in f for f in failures)


def test_shared_rules_unclosed_and_orphan_end_fail(tmp_path: Path) -> None:
    digest = "0" * 64
    (tmp_path / "AGENTS.md").write_text(
        f"<!-- ce-shared-rules:start source={_SOURCE_SHA} sha256={digest} -->\nbody\n",
        encoding="utf-8",
    )
    assert any("unclosed_shared_rules_block" in f for f in shared_rules_stamp_failures(tmp_path))

    (tmp_path / "AGENTS.md").write_text("<!-- ce-shared-rules:end -->\n", encoding="utf-8")
    assert any("orphan_shared_rules_end" in f for f in shared_rules_stamp_failures(tmp_path))


def test_shared_rules_nested_start_fails(tmp_path: Path) -> None:
    digest = "0" * 64
    nested = (
        f"<!-- ce-shared-rules:start source={_SOURCE_SHA} sha256={digest} -->\n"
        f"<!-- ce-shared-rules:start source={_SOURCE_SHA} sha256={digest} -->\n"
        "<!-- ce-shared-rules:end -->\n"
    )
    (tmp_path / "AGENTS.md").write_text(nested, encoding="utf-8")
    assert any("nested_shared_rules_start" in f for f in shared_rules_stamp_failures(tmp_path))


def test_shared_rules_override_isolation(tmp_path: Path) -> None:
    body = "Shared rule.\n"
    ok_text = _stamped(body) + "\n## This repository\n\nLocal override note.\n"
    (tmp_path / "AGENTS.md").write_text(ok_text, encoding="utf-8")
    assert shared_rules_stamp_failures(tmp_path) == []

    bad_text = _stamped(body) + "\nStray override outside section.\n"
    (tmp_path / "AGENTS.md").write_text(bad_text, encoding="utf-8")
    assert any("unisolated_override" in f for f in shared_rules_stamp_failures(tmp_path))


def test_shared_rules_marker_in_code_fence_ignored(tmp_path: Path) -> None:
    doc = "# Example\n\n```markdown\n<!-- ce-shared-rules:start source=bad sha256=bad -->\n```\n"
    (tmp_path / "AGENTS.md").write_text(doc, encoding="utf-8")
    assert shared_rules_stamp_failures(tmp_path) == []

    tilde_doc = "# Example\n\n~~~markdown\n<!-- ce-shared-rules:start source=bad sha256=bad -->\n~~~\n"
    (tmp_path / "AGENTS.md").write_text(tilde_doc, encoding="utf-8")
    assert shared_rules_stamp_failures(tmp_path) == []

    indented_doc = "# Example\n\n    <!-- ce-shared-rules:start source=bad sha256=bad -->\n"
    (tmp_path / "AGENTS.md").write_text(indented_doc, encoding="utf-8")
    assert shared_rules_stamp_failures(tmp_path) == []


def test_shared_rules_bom_and_non_utf8(tmp_path: Path) -> None:
    body = "Rule one.\n"
    (tmp_path / "AGENTS.md").write_bytes(b"\xef\xbb\xbf" + _stamped(body).encode("utf-8"))
    assert shared_rules_stamp_failures(tmp_path) == []

    (tmp_path / "AGENTS.md").write_bytes(
        b"\xef\xbb\xbf<!-- ce-shared-rules:start source=short sha256=bad -->\ntampered\n"
    )
    failures = shared_rules_stamp_failures(tmp_path)
    assert "AGENTS.md:1:invalid_shared_rules_header:<!-- ce-shared-rules:start source=short sha256=bad -->" in failures
    assert "AGENTS.md:1:unclosed_shared_rules_block" in failures

    (tmp_path / "AGENTS.md").write_bytes(b"\xff\xfeinvalid")
    assert shared_rules_stamp_failures(tmp_path) == ["AGENTS.md:1:invalid_utf8:cannot decode file as UTF-8"]


def test_shared_rules_invalid_header_no_cascade_and_extra_space(tmp_path: Path) -> None:
    bad = "<!-- ce-shared-rules:start source=short sha256=bad -->\nline1\nline2\n<!-- ce-shared-rules:end -->\n"
    (tmp_path / "AGENTS.md").write_text(bad, encoding="utf-8")
    failures = shared_rules_stamp_failures(tmp_path)
    assert len(failures) == 1
    assert "invalid_shared_rules_header" in failures[0]

    extra = f"<!--  ce-shared-rules:start source={_SOURCE_SHA} sha256={'0' * 64} -->\nbody\n<!-- ce-shared-rules:end -->\n"
    (tmp_path / "AGENTS.md").write_text(extra, encoding="utf-8")
    failures = shared_rules_stamp_failures(tmp_path)
    assert len(failures) == 1
    assert "invalid_shared_rules_header" in failures[0]

    # Nested start and override reset inside invalid block
    nested_invalid = (
        "## This repository\nlocal\n"
        "<!-- ce-shared-rules:start source=short sha256=bad -->\n"
        f"<!-- ce-shared-rules:start source={_SOURCE_SHA} sha256={'0' * 64} -->\n"
        "<!-- ce-shared-rules:end -->\n"
        "stray after invalid block\n"
    )
    (tmp_path / "AGENTS.md").write_text(nested_invalid, encoding="utf-8")
    failures = shared_rules_stamp_failures(tmp_path)
    assert any("invalid_shared_rules_header" in f for f in failures)
    assert any("nested_shared_rules_start" in f for f in failures)
    assert any("unisolated_override" in f for f in failures)


def test_shared_rules_invalid_end_trailing_text(tmp_path: Path) -> None:
    body = "Rule.\n"
    digest = hashlib.sha256(body.encode("utf-8")).hexdigest()
    bad_end = f"<!-- ce-shared-rules:start source={_SOURCE_SHA} sha256={digest} -->\n{body}<!-- ce-shared-rules:end --> trailing\n"
    (tmp_path / "AGENTS.md").write_text(bad_end, encoding="utf-8")
    failures = shared_rules_stamp_failures(tmp_path)
    assert any("invalid_shared_rules_end" in f for f in failures)
    assert not any("unclosed_shared_rules_block" in f for f in failures)


def test_shared_rules_empty_blank_cr_and_multiple_blocks(tmp_path: Path) -> None:
    # Empty body
    (tmp_path / "AGENTS.md").write_text(_stamped(""), encoding="utf-8")
    assert shared_rules_stamp_failures(tmp_path) == []

    # Single blank line body
    (tmp_path / "AGENTS.md").write_text(_stamped("\n"), encoding="utf-8")
    assert shared_rules_stamp_failures(tmp_path) == []

    # Standalone CR line endings
    cr_content = _stamped("a\nb\n").replace("\n", "\r").encode("utf-8")
    (tmp_path / "AGENTS.md").write_bytes(cr_content)
    assert shared_rules_stamp_failures(tmp_path) == []

    # Heading inside stamped block must not allow stray text after block
    inner = "## This repository\nRule.\n"
    (tmp_path / "AGENTS.md").write_text(_stamped(inner) + "Stray after.\n", encoding="utf-8")
    assert any("unisolated_override" in f for f in shared_rules_stamp_failures(tmp_path))

    # Multiple blocks with ## This repository between them; stray text after second block fails
    two = _stamped("r1\n") + "## This repository\nlocal\n" + _stamped("r2\n") + "stray\n"
    (tmp_path / "AGENTS.md").write_text(two, encoding="utf-8")
    assert any("unisolated_override" in f for f in shared_rules_stamp_failures(tmp_path))

    # Stray text before first block fails
    (tmp_path / "AGENTS.md").write_text("Intro before block.\n" + _stamped("r1\n"), encoding="utf-8")
    assert any("unisolated_override" in f for f in shared_rules_stamp_failures(tmp_path))

    # Non-AGENTS.md markdown file is also checked
    (tmp_path / "AGENTS.md").unlink()
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "rules.md").write_text(_stamped("r1\n") + "stray\n", encoding="utf-8")
    assert any("docs/rules.md" in f and "unisolated_override" in f for f in shared_rules_stamp_failures(tmp_path))


def test_adr_index_absent_or_non_numbered_passes(tmp_path: Path) -> None:
    assert adr_index_failures(tmp_path) == []
    decisions = tmp_path / "docs" / "decisions"
    decisions.mkdir(parents=True)
    (decisions / "brain-vendors.md").write_text("# Notes\n", encoding="utf-8")
    assert adr_index_failures(tmp_path) == []


def test_adr_index_complete_passes(tmp_path: Path) -> None:
    adrs = tmp_path / "docs" / "adrs"
    adrs.mkdir(parents=True)
    (adrs / "0001-initial.md").write_text("# ADR 0001\n", encoding="utf-8")
    (adrs / "0002-storage.md").write_text("# ADR 0002\n", encoding="utf-8")
    (adrs / "README.md").write_text(
        "# ADRs\n- [0001](0001-initial.md)\n- [0002](0002-storage.md)\n",
        encoding="utf-8",
    )
    assert adr_index_failures(tmp_path) == []

    adr_singular = tmp_path / "docs" / "adr"
    adr_singular.mkdir(parents=True)
    (adr_singular / "0001-single.md").write_text("# ADR\n", encoding="utf-8")
    (adr_singular / "README.md").write_text("- [0001](0001-single.md)\n", encoding="utf-8")
    assert adr_index_failures(tmp_path) == []


def test_adr_index_catches_unindexed_and_missing_readme(tmp_path: Path) -> None:
    adrs = tmp_path / "docs" / "adrs"
    adrs.mkdir(parents=True)
    (adrs / "0007-unlisted.md").write_text("# ADR 0007\n", encoding="utf-8")
    failures = adr_index_failures(tmp_path)
    assert any("missing_adr_index" in f for f in failures)

    (adrs / "README.md").write_text("# ADRs\n- [0001](0001-initial.md)\n", encoding="utf-8")
    failures = adr_index_failures(tmp_path)
    assert any("0007-unlisted.md" in f and "unindexed_adr" in f for f in failures)


def test_adr_index_rejects_comment_fence_substring_and_bad_utf8_readme(tmp_path: Path) -> None:
    adrs = tmp_path / "docs" / "adrs"
    adrs.mkdir(parents=True)
    (adrs / "0003-real.md").write_text("# ADR 0003\n", encoding="utf-8")
    (adrs / "0004-upper.MD").write_text("# ADR 0004\n", encoding="utf-8")
    archive = adrs / "archive"
    archive.mkdir()
    (archive / "0005-nested.md").write_text("# ADR 0005\n", encoding="utf-8")

    (adrs / "README.md").write_text(
        "<!-- removed 0003-real.md.bak -->\n```\n0004-upper.MD\n```\n",
        encoding="utf-8",
    )
    failures = adr_index_failures(tmp_path)
    assert any("0003-real.md" in f and "unindexed_adr" in f for f in failures)
    assert any("0004-upper.MD" in f and "unindexed_adr" in f for f in failures)
    assert any("0005-nested.md" in f and "unindexed_adr" in f for f in failures)

    (adrs / "README.md").write_bytes(b"\xff\xfe")
    assert adr_index_failures(tmp_path) == ["docs/adrs/README.md:unreadable_adr_index:cannot decode README.md as UTF-8"]

    # Unclosed <!-- inside a fenced code snippet must not hide a real ADR link outside it
    (adrs / "0006-visible.md").write_text("# ADR 0006\n", encoding="utf-8")
    (adrs / "README.md").write_text(
        "```html\n<!-- unclosed\n```\n"
        "- [0003](0003-real.md)\n"
        "- [0004](0004-upper.MD)\n"
        "- [0005](archive/0005-nested.md)\n"
        "- 0006-<!-- note -->visible.md\n",
        encoding="utf-8",
    )
    failures = adr_index_failures(tmp_path)
    assert not any("0003-real.md" in f for f in failures)
    assert not any("0004-upper.MD" in f for f in failures)
    assert not any("0005-nested.md" in f for f in failures)
    # Replacing comment with " " prevents "0006-" + "visible.md" from gluing into "0006-visible.md"
    assert any("0006-visible.md" in f and "unindexed_adr" in f for f in failures)


def test_live_repo_passes_governance_hygiene_and_card_caps() -> None:
    assert shared_rules_stamp_failures(_REPO) == []
    assert adr_index_failures(_REPO) == []

    adr_card = _REPO / "harness" / "skills" / "architect" / "references" / "10-adr-and-design-review.md"
    drift_card = _REPO / "harness" / "skills" / "docs-hygiene" / "references" / "drift-guards-and-ratchets.md"
    assert adr_card.stat().st_size <= 4608
    assert drift_card.stat().st_size <= 4608
    assert "What | Evidence" in adr_card.read_text(encoding="utf-8")
    assert "remove_when" in adr_card.read_text(encoding="utf-8")
    assert "ce-shared-rules" in drift_card.read_text(encoding="utf-8")
    assert "docs/upstream/" in drift_card.read_text(encoding="utf-8")
