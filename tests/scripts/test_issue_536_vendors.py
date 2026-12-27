from tests.support import ROOT, _rt
NOTE = ROOT / "docs" / "decisions" / "brain-vendors.md"
def test_brain_vendors_are_not_required():
    text = _rt(NOTE)
    folded = text.casefold()
    assert "are not required" in folded
    for name in ("Hindsight", "Obsidian Sync", "Hermes", "Muse", "Tailscale"):
        assert name in text
    for lesson in ("one node", "one bank", "recall-first", "private listener only", "short facts plus deep docs"):
        assert lesson in text
    assert "535" in text
    assert "docs/guides/brain-node.md" in text