"""Payment summary read by code from the observation, plus its fingerprint — docs/ARCHITECTURE §8.2.

Never a model: the amount we ask the user to approve and the amount the pay guard compares are parsed here.
Unparseable page → None (the caller blocks; it never guesses).
"""

from __future__ import annotations

import hashlib
import re

from agent.schemas import Checkout, Observation, SummaryLine

_NUM = r"₹\s?(\d[\d,]*)"
_LINE = re.compile(rf"^(?P<name>.+?)\s*[×x]\s*(?P<qty>\d+(?:\.\d+)?)\s*[:=]\s*{_NUM}\s*$", re.I)
_DELIVERY = re.compile(rf"^delivery\b[^₹]*{_NUM}\s*$", re.I)
_TOTAL = re.compile(rf"^(?:order\s+)?total\b[^₹]*{_NUM}\s*$", re.I)


def _rupees(text: str) -> int:
    return int(text.replace(",", ""))


def read_summary(obs: Observation) -> Checkout | None:
    """Item lines + delivery + total, only if they add up exactly."""
    lines: list[SummaryLine] = []
    delivery = total = None
    for raw in obs.text.splitlines():
        text = " ".join(raw.split())
        if m := _LINE.match(text):
            lines.append(SummaryLine(name=m["name"], qty=float(m["qty"]), line_total_inr=_rupees(m[3])))
        elif m := _DELIVERY.match(text):
            delivery = _rupees(m[1])
        elif m := _TOTAL.match(text):
            total = _rupees(m[1])
    if not lines or delivery is None or total is None:
        return None
    if sum(line.line_total_inr for line in lines) + delivery != total:
        return None
    return Checkout(lines=lines, delivery_inr=delivery, total_inr=total, fingerprint=fingerprint(lines, delivery, total))


def fingerprint(lines: list[SummaryLine], delivery: int, total: int) -> str:
    canon = "|".join(sorted(f"{' '.join(l.name.lower().split())}×{l.qty:g}={l.line_total_inr}" for l in lines))
    return hashlib.sha256(f"{canon}|d={delivery}|t={total}".encode()).hexdigest()[:16]


def summary_text(checkout: Checkout) -> str:
    """What the user approves: itemised lines, delivery, total (code-built)."""
    rows = [f"{l.name} ×{l.qty:g} ₹{l.line_total_inr}" for l in checkout.lines]
    return "\n".join([*rows, f"Delivery ₹{checkout.delivery_inr}", f"Total ₹{checkout.total_inr}"])


def breakdown(checkout: Checkout) -> str:
    """One line: "Toned Milk 1 L ×1 ₹68 + delivery ₹25 = ₹93"."""
    parts = [f"{l.name} ×{l.qty:g} ₹{l.line_total_inr}" for l in checkout.lines]
    return f"{' + '.join(parts)} + delivery ₹{checkout.delivery_inr} = ₹{checkout.total_inr}"
