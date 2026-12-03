"""Rupee formatting, Indian style: 1000 -> Rs.1,000 and 100000 -> Rs.1,00,000.

Amounts are always whole rupees, stored as int. Never float.
"""

from __future__ import annotations

RUPEE = "₹"


def group_indian(amount: int) -> str:
    """12345678 -> '1,23,45,678' (last three digits, then pairs)."""
    sign = "-" if amount < 0 else ""
    digits = str(abs(int(amount)))
    if len(digits) <= 3:
        return sign + digits
    head, tail = digits[:-3], digits[-3:]
    parts = []
    while len(head) > 2:
        head, pair = head[:-2], head[-2:]
        parts.insert(0, pair)
    parts.insert(0, head)
    return sign + ",".join(parts) + "," + tail


def rupees(amount: int) -> str:
    """1000 -> '₹1,000'"""
    return f"{RUPEE}{group_indian(amount)}"
