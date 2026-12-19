"""One handoff object (#8054, #8032 R2, #8048 R5). Resume reads the receipt."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
from runtime.repo_layout import runtime_root  # noqa: E402
sys.path.insert(0, str(runtime_root(ROOT)))

import handoff_receipt  # noqa: E402
import task_ledger  # noqa: E402


def test_resume_from_receipt_alone(tmp_path: Path):
    receipt = handoff_receipt.build(
        task="gate",
        head_sha="abc123def456",
        branch="ChaosEngine/epic-8056-h-behavior",
        pr="12",
        changed_paths=["honesty.py", "handoff_receipt.py", "tests/scripts/test_handoff_8054.py"],
        verified=[{"command": "pytest", "exit": 0, "when": "2026-11-15T00:00:00Z", "howObtained": "measured"}],
        open_next="ship the gate",
        blockers=[],
        outcome="shipped the honesty gate for the harness",
        usage_ref="sess-1",
        coverage="complete",
        unknowns=[],
    )
    path = handoff_receipt.write(tmp_path, "gate", receipt)
    text = handoff_receipt.resume_from_receipt(handoff_receipt.read(tmp_path, "gate"))
    assert "abc123def456" in text
    assert "ship the gate" in text
    assert "verification: passed" in text
    outcome_lines = [line for line in text.splitlines() if line.startswith("outcome:")]
    assert outcome_lines == ["outcome: shipped the honesty gate for the harness"]
    stored = json.loads(path.read_text(encoding="utf-8"))
    assert stored["usageRef"] == "sess-1"
    assert "totals" not in stored
    assert "promptTokens" not in path.read_text(encoding="utf-8")


def test_partial_coverage_and_unknowns_stay_unknown(tmp_path: Path):
    receipt = handoff_receipt.build(
        task="gate",
        head_sha="abc123def456",
        open_next="rerun the open check",
        verified=[{"command": "pytest", "exit": 0, "howObtained": "measured"}],
        coverage="partial",
        unknowns=[{"label": "e2e", "settle": "re-run gate e2e"}],
        outcome="unknown",
    )
    handoff_receipt.write(tmp_path, "gate", receipt)
    text = handoff_receipt.resume_from_receipt(handoff_receipt.read(tmp_path, "gate"))
    assert "verification: unknown" in text
    assert handoff_receipt.read(tmp_path, "gate")["unknowns"][0]["label"] == "e2e"


def test_planted_secret_in_command_argument_is_not_stored(tmp_path: Path):
    receipt = handoff_receipt.build(
        task="gate",
        head_sha="abc123def456",
        open_next="next",
        verified=[{"command": "pytest --token sk-plantedsecret99", "exit": 0, "arguments": ["--token", "sk-plantedsecret99"], "howObtained": "measured", }],
        coverage="partial",
        unknowns=[{"label": "tok", "settle": "api_key=sk-plantedsecret99"}],
        outcome="unknown",
    )
    path = handoff_receipt.write(tmp_path, "gate", receipt)
    text = path.read_text(encoding="utf-8")
    assert "sk-plantedsecret99" not in text
    assert "arguments" not in text


def test_resume_cli_prints_receipt_without_ledger(tmp_path: Path, monkeypatch, capsys):
    monkeypatch.setenv("CHAOS_ENGINE_TASKS_DIR", str(tmp_path))
    handoff_receipt.write(tmp_path, "t1", handoff_receipt.from_step(task="t1", head="cafebabe1234", next_step="ship the gate"), )
    assert task_ledger.main(["t1"], "resume") == 0
    out = capsys.readouterr().out
    assert "cafebabe1234" in out
    assert "ship the gate" in out
    assert "verification: unknown" in out
    assert out.count("outcome:") == 1


def test_checkpoint_resume_prints_recorded_sha(tmp_path: Path, monkeypatch, capsys):
    monkeypatch.setenv("CHAOS_ENGINE_TASKS_DIR", str(tmp_path / "tasks"))
    monkeypatch.setenv("CHAOS_ENGINE_SPEC_DIR", str(tmp_path / "specs"))
    (tmp_path / "specs").mkdir()
    (tmp_path / "specs" / "spec-t1.md").write_text("spec\n", encoding="utf-8")
    monkeypatch.setattr(task_ledger, "REFUSED_VOLATILE_ROOTS", ("/nonexistent-volatile-root",))
    monkeypatch.setattr(task_ledger, "VOLATILE_FS_TYPES", frozenset())
    work = tmp_path / "work"
    work.mkdir()
    assert task_ledger.main(["t1", "plan", "--start", "--workdir", str(work), "--head", "deadbeef1234", "--next", "run the suite"]) == 0
    capsys.readouterr()
    assert task_ledger.main(["t1"], "resume") == 0
    out = capsys.readouterr().out
    assert out.startswith("Resume at: run the suite")
    assert "deadbeef1234" in out
    assert "verification: unknown" in out
    stored = json.loads((tmp_path / "tasks" / "t1.handoff.json").read_text(encoding="utf-8"))
    assert stored["usageRef"] == ""
    assert "localPromptTokens" not in stored


def test_atomic_io_nofollow_fifo_and_dir_fsync_976(tmp_path: Path, monkeypatch):
    import os
    import pytest
    import atomic_io

    # Symlink target refused by O_NOFOLLOW; FIFO refused by S_ISREG.
    real = tmp_path / "real.txt"
    real.write_text("secret", encoding="utf-8")
    if hasattr(os, "symlink") and os.name == "posix":
        link = tmp_path / "link.txt"
        link.symlink_to(real)
        with pytest.raises(OSError):
            atomic_io.read_regular_file(link)
    if hasattr(os, "mkfifo"):
        fifo = tmp_path / "pipe.fifo"
        os.mkfifo(fifo)
        with pytest.raises(ValueError, match="regular file"):
            atomic_io.read_regular_file(fifo)
    assert atomic_io.read_regular_file(real, limit=16) == b"secret"
    with pytest.raises(ValueError, match="limit"):
        atomic_io.read_regular_file(real, limit=3)

    fsynced: list[Path] = []
    if os.name == "posix":
        monkeypatch.setattr(atomic_io, "_fsync_dir", lambda d: fsynced.append(Path(d)))
    out = tmp_path / "sub" / "state.json"
    atomic_io.atomic_write_json(out, {"ok": True}, seal_ancestors=True)
    assert json.loads(out.read_text(encoding="utf-8")) == {"ok": True}
    if os.name == "posix":
        assert out.parent in fsynced and tmp_path in fsynced


def test_handoff_delivery_and_placeholder_evidence_976():
    import pytest

    did = "12345678-1234-5678-1234-567812345678"
    rec = handoff_receipt.build(task="t", head_sha="a" * 40, delivery_id=did, event_ids=[5, 2, 5, 1])
    assert rec["deliveryId"] == did
    assert rec["eventIds"] == [1, 2, 5]
    assert handoff_receipt.verify_delivery(rec, expected_delivery_id=did, seen_event_ids=[1, 2, 5])["ok"] is True
    assert handoff_receipt.verify_delivery(rec, expected_delivery_id="00000000-0000-0000-0000-000000000000")["uncertain_delivery"] is True
    assert handoff_receipt.verify_delivery(None, expected_delivery_id=did)["uncertain_delivery"] is True
    unc = handoff_receipt.build(task="t", head_sha="a" * 40, uncertain_delivery=True)
    assert handoff_receipt.verify_delivery(unc)["uncertain_delivery"] is True
    with pytest.raises(ValueError):
        handoff_receipt.build(task="t", head_sha="a" * 40, event_ids=[0])

    for bad in ("", "   ", "TBD", "[TBD]", "tbd...", "\ufeffpending", "Pending: rerun", "not verified yet", "unverified", "should work!", "looks right", "seems to work", "to be verified", "will verify", "n/a"):
        assert handoff_receipt.is_placeholder_evidence(bad) is True, bad
    for good in ("pending_orders.py exit 0", "docs/pending/spec.md checked", "pending.py fixed", "pytest 42 passed", "verified build output"):
        assert handoff_receipt.is_placeholder_evidence(good) is False, good
    assert handoff_receipt.is_placeholder_evidence("pending   details clipped", max_chars=7) is True
    assert handoff_receipt.is_placeholder_evidence("to be verified later", max_chars=8) is True
    assert handoff_receipt.is_placeholder_evidence(123) is True
    assert handoff_receipt.verify_delivery({"eventIds": [True]}, seen_event_ids=[1])["uncertain_delivery"] is True
    assert handoff_receipt.verify_delivery({})["uncertain_delivery"] is True
    assert handoff_receipt.verify_delivery({"deliveryId": did.upper()}, expected_delivery_id=did)["ok"] is True
    # verification_status rejects placeholder and non-string evidence when supplied.
    assert handoff_receipt.verification_status({"coverage": "complete", "unknowns": [], "verified": [{"howObtained": "measured", "exit": 0, "evidence": "TBD"}]}) == "unknown"
    assert handoff_receipt.verification_status({"coverage": "complete", "unknowns": [], "verified": [{"howObtained": "measured", "exit": 0, "evidence": 123}]}) == "unknown"
    assert handoff_receipt.verification_status({"coverage": "complete", "unknowns": [], "verified": [{"howObtained": "measured", "exit": 0, "evidence": "pytest 9 passed"}]}) == "passed"


def test_atomic_io_seal_dirs_errno_and_honesty_nofollow_984(tmp_path: Path, monkeypatch):
    import errno, os, threading, pytest, atomic_io, honesty

    if os.name == "posix":
        monkeypatch.setattr(atomic_io, "_fsync_dir", lambda _d: (_ for _ in ()).throw(OSError(errno.EINVAL, "unsupported")))
        atomic_io._seal_dirs(tmp_path, seal_ancestors=True)
        monkeypatch.setattr(atomic_io, "_fsync_dir", lambda _d: (_ for _ in ()).throw(OSError(errno.EIO, "io")))
        with pytest.raises(OSError) as exc:
            atomic_io._seal_dirs(tmp_path, seal_ancestors=False)
        assert exc.value.errno == errno.EIO
        real = tmp_path / "r.json"
        real.write_text('{"schemaVersion":2}\n', encoding="utf-8")
        link = tmp_path / "l.json"
        link.symlink_to(real)
        with pytest.raises(OSError):
            honesty.load(link)
        with monkeypatch.context() as mp:
            mp.setattr(atomic_io.os, "O_NOFOLLOW", 0, raising=False)
            with pytest.raises(OSError, match="symlink"):
                honesty.load(link)
        with pytest.raises(OSError):
            honesty.save(link, {"schemaVersion": 1, "coverage": "complete", "checks": []})
        assert link.is_symlink()
        dangling = tmp_path / "d.handoff.json"
        dangling.symlink_to(tmp_path / "missing.json")
        with pytest.raises(OSError):
            handoff_receipt.read(tmp_path, "d")
    big = tmp_path / "big.json"
    big.write_bytes(b'{"schemaVersion":2,"pad":"' + b"x" * (4 * 1024 * 1024) + b'"}\n')
    with pytest.raises(ValueError, match="limit"):
        honesty.save(big, {"schemaVersion": 1, "coverage": "complete", "checks": []})
    victim = tmp_path / f".out.txt.{os.getpid()}.{threading.get_ident()}.0.tmp"
    victim.write_text("keep", encoding="utf-8")
    monkeypatch.setattr(atomic_io, "_NONCE", iter([0]))
    with pytest.raises(FileExistsError):
        atomic_io.atomic_write_text(tmp_path / "out.txt", "x")
    assert victim.read_text(encoding="utf-8") == "keep"
