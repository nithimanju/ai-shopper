"""LangGraph state — see docs/ARCHITECTURE §6.1. Dicts only (pydantic objects are deprecated in checkpoints)."""

from __future__ import annotations

import operator
from typing import Annotated, Any, TypedDict

from langgraph.graph.message import add_messages


class RunState(TypedDict, total=False):
    message: str
    run: dict[str, Any]  # RunRequest.model_dump()
    messages: Annotated[list, add_messages]
    runner_report: dict[str, Any] | None  # RunnerReport.model_dump() once the runner finishes
    runner_actions: Annotated[list[str], operator.add]  # "tool:args@url" signatures, for the loop detector
    sign_in_step: str | None  # need_otp | retry | signed_in | blocked
    otp_attempts: int
    reply: str | None
    said: list[str]
    decision_trail: Annotated[list[dict[str, Any]], operator.add]
