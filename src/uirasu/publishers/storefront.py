"""Engine-side Tracked Links for the Storefront (ADR 0090)."""

import secrets
import string

_CODE_ALPHABET = string.ascii_letters + string.digits


def _tracked_link_code() -> str:
    """Draw a candidate code accepted by the Worker's Tracked Link route."""
    return "".join(secrets.choice(_CODE_ALPHABET) for _ in range(8))
