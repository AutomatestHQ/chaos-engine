"""Shared Stop-close payment grammar for #593 and #602.

assert-justified: fixture module; assertions live in the Stop-close tests.
"""

from __future__ import annotations

ENHANCEMENTS = "## Enhancements"
AWAITING = "awaiting approval:"
NOTHING_ACTIONABLE = "nothing actionable"
PAID_NOTE = f"{ENHANCEMENTS}\n- {AWAITING} session lesson draft\n"

def paid_disposition(text: str) -> bool:
    """Awaiting-approval draft. A bare nothing-actionable line is not payment."""
    return text.startswith(AWAITING) and NOTHING_ACTIONABLE not in text
