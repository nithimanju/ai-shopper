"""What the runner is told each step besides the page — docs/ARCHITECTURE §9.5. Written by code, never a model."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

from agent.schemas.common import STRICT


class ActionRecord(BaseModel):
    """One runner step: what was done to which element, and what code saw change."""

    model_config = STRICT

    n: int
    tool: str
    target: str = ""  # element label / path / text; never a bare id (ids only mean something on the live page)
    at: str = ""  # URL path before the action
    result: str


class MemoryItem(BaseModel):
    """What the user told us (never the OTP itself)."""

    model_config = STRICT

    kind: Literal["otp", "approval", "restart"]
    text: str
