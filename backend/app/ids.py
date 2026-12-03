"""Random, easy-to-read IDs.

The alphabet has no 0/O/1/I so people do not misread an ID over the phone.
`secrets` is used (not `random`) so IDs cannot be guessed.
"""

from __future__ import annotations

import secrets

ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def _block(length: int) -> str:
    return "".join(secrets.choice(ALPHABET) for _ in range(length))


def new_order_id() -> str:
    """e.g. ORD-7K2M9Q"""
    return f"ORD-{_block(6)}"


def new_ticket_id() -> str:
    """e.g. TKT-8F3K-29QX"""
    return f"TKT-{_block(4)}-{_block(4)}"
