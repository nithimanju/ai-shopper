"""Clean untrusted text before it goes inside a prompt tag — docs/ARCHITECTURE §18, injection layer 2."""

from __future__ import annotations

import re

DELIMITER_TAGS = ("user_message", "user_reply", "plan", "page", "playbook", "memory", "history")
TRUNCATED = " [truncated]"

# Our tags in any case, with optional spaces/slash: <page>, </ Page >, <USER_MESSAGE >
_TAGS = re.compile(r"<\s*(/?)\s*(" + "|".join(DELIMITER_TAGS) + r")\s*>", flags=re.I)
# Control characters except tab and newline
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


def wrap_safe(text: str, *, max_chars: int) -> str:
    """Escape our delimiter tags so the text can't close its tag early; drop control chars; cap the length."""
    text = _CONTROL.sub("", text.replace("\r\n", "\n").replace("\r", "\n"))
    if len(text) > max_chars:
        text = text[: max_chars - len(TRUNCATED)].rstrip() + TRUNCATED
    return _TAGS.sub(lambda m: f"&lt;{m.group(1)}{m.group(2)}&gt;", text)
