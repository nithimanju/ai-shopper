"""LangGraph state — see docs/ARCHITECTURE §6.1. Dicts only (pydantic objects are deprecated in checkpoints)."""

from __future__ import annotations

import operator
from typing import Annotated, Any, TypedDict


class RunState(TypedDict, total=False):
    message: str
    run: dict[str, Any]  # RunRequest.model_dump() — the single source of truth
    calls: list[dict[str, Any]]  # the runner's queued tool calls for this page: {"name", "args", "target"} (D-43)
    dropped: int  # calls beyond SHOPPER_MAX_ACTIONS_PER_STEP, not run
    actions: Annotated[list[dict[str, Any]], operator.add]  # ActionRecord per step (bounded by the step cap)
    memory: Annotated[list[dict[str, Any]], operator.add]  # MemoryItem per user answer
    pending: dict[str, Any] | None  # {"what": "otp" | "approval"} waiting for the human node
    runner_report: dict[str, Any] | None  # RunnerReport.model_dump() once the run ends
    final: str  # the closing message, built by finish
    decision_trail: Annotated[list[dict[str, Any]], operator.add]
