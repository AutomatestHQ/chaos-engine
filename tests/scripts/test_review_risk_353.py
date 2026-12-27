"""Risk tier for money, auth, and secrets paths (#353)."""
from __future__ import annotations
import sys as _s; from pathlib import Path as _P; _s.path.insert(0, str(_P(__file__).resolve().parents[2]))  # noqa: E402,E702
from tests.support import ROOT, references_root, runtime_root, _rt  # noqa: E402
import sys
sys.path.insert(0, str(runtime_root(ROOT)))
import review_packet  # noqa: E402
def test_money_path_and_keyword_require_two_reviews():
    path_hit = review_packet.required_reviews(paths=["services/billing/api.py"])
    word_hit = review_packet.required_reviews(diff="set charge_amount before capture")
    assert path_hit == 2
    assert word_hit == 2
    assert review_packet.budget(1, 10, paths=["services/billing/api.py"])["min"] == 2
    assert review_packet.budget(1, 10, diff="stripe webhook")["min"] == 2
def test_auth_path_and_keyword_require_two_reviews():
    path_hit = review_packet.required_reviews(paths=["src/login/form.py"])
    word_hit = review_packet.required_reviews(diff="client uses jsonwebtoken")
    assert path_hit == 2
    assert word_hit == 2
    assert review_packet.budget(1, 10, paths=["src/login/form.py"])["min"] == 2
    assert review_packet.budget(1, 10, diff="openid discovery")["min"] == 2
def test_secrets_path_and_keyword_require_two_reviews():
    path_hit = review_packet.required_reviews(paths=["runtime/secret_guard.py"])
    word_hit = review_packet.required_reviews(diff="store client_secret in the vault adapter")
    assert path_hit == 2
    assert word_hit == 2
    assert review_packet.budget(1, 8, paths=["deploy/public.key"])["min"] == 2
    assert review_packet.budget(1, 8, diff="private_key rotation")["min"] == 2
def test_negative_controls_stay_one_review():
    assert review_packet.required_reviews(paths=["docs/author.md"]) == 1
    assert review_packet.required_reviews(paths=["pkg/authority.py"]) == 1
    assert review_packet.required_reviews(paths=["docs/explanation/theme.css"]) == 1
    assert review_packet.required_reviews(diff="colour: #336699; background updated") == 1
    assert review_packet.budget(1, 12, paths=["pkg/authority.py"])["min"] == 1
def test_sensitive_hit_caps_at_two_even_when_the_diff_is_large():
    large = review_packet.budget(40, 5000, paths=["wallet/pay.py"], blast="high")
    assert large["min"] == 2
    assert large["max"] == 2
    both = review_packet.budget(1, 12, public_contract=True, paths=["src/session/store.py"], )
    assert both["min"] == 2
    assert both["max"] == 2
def test_old_floor_holds_when_nothing_sensitive_matches():
    assert review_packet.required_reviews() == 1
    assert review_packet.required_reviews(public_contract=True) == 2
    small = review_packet.budget(files=1, lines=12)
    assert small["min"] == 1 and small["max"] == 1
    text = _rt(references_root(ROOT) / "delivery-cycle.md")
    assert "money" in text and "auth" in text and "secrets" in text
