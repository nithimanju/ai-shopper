"""Runner tool registry: names, descriptions and argument DTOs — docs/ARCHITECTURE §9.2.

Tools are executed by our own `tool_exec` node (not LangGraph's ToolNode, which runs them off-thread).
"""

from __future__ import annotations

import functools
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel

from agent.schemas.common import Intent
from agent.schemas.tools import (
    ClickArgs,
    FillArgs,
    GotoArgs,
    ReportAnswerArgs,
    ReportAtSummaryArgs,
    ReportBlockedArgs,
    ReportNeedsSigninArgs,
    ReportUnavailableArgs,
    ScrollArgs,
)


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    args: type[BaseModel]
    report_kind: str | None = None  # set for report tools; the RunnerReport kind they produce

    def definition(self) -> dict[str, Any]:
        """OpenAI-style function definition; LangChain converts it for Claude and Gemini."""
        return {"type": "function",
                "function": {"name": self.name, "description": self.description,
                             "parameters": self.args.model_json_schema()}}


ACTIONS = (
    ToolSpec("click", "Click a numbered element from the latest observation.", ClickArgs),
    ToolSpec("fill", "Type text into a numbered text box from the latest observation.", FillArgs),
    ToolSpec("scroll", "Scroll the page to reveal more content.", ScrollArgs),
    ToolSpec("goto", "Open a path on this store, e.g. /cart.", GotoArgs),
)
REPORTS = (
    ToolSpec("report_answer", "Finish: the lookup or question is answered.", ReportAnswerArgs, "answered"),
    ToolSpec("report_unavailable", "Finish: an item is not sold here (no substitutes).", ReportUnavailableArgs,
             "unavailable"),
    ToolSpec("report_needs_signin", "Finish: the site asks for a phone number, OTP or login.", ReportNeedsSigninArgs,
             "needs_signin"),
    ToolSpec("report_blocked", "Finish: an error, CAPTCHA or loop you cannot get past.", ReportBlockedArgs, "blocked"),
)
AT_SUMMARY = ToolSpec("report_at_summary", "Finish: the payment summary is shown; do not pay.", ReportAtSummaryArgs,
                      "at_summary")

SPECS: dict[str, ToolSpec] = {spec.name: spec for spec in (*ACTIONS, *REPORTS, AT_SUMMARY)}


@functools.cache
def specs_for(intent: Intent) -> tuple[ToolSpec, ...]:
    """Fixed order per intent (stable prompt-cache prefix). Only purchases may report reaching the payment summary."""
    return (*ACTIONS, *REPORTS, AT_SUMMARY) if intent == "buy" else (*ACTIONS, *REPORTS)


@functools.cache
def tools_for(intent: Intent) -> tuple[dict[str, Any], ...]:
    return tuple(spec.definition() for spec in specs_for(intent))
