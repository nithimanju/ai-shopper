"""Runner tool registry: names, descriptions and argument DTOs — docs/ARCHITECTURE §9.2.

Seven generic tools. Tools are executed by our own `tool_exec` node (not LangGraph's ToolNode, which runs them
off-thread). `kind` says who runs a tool: the browser, code in tool_exec, the `human` node (pauses the run for the
user), or a report (ends the run).
"""

from __future__ import annotations

import functools
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel

from agent.schemas.common import Intent
from agent.schemas.tools import (
    ClickArgs,
    FillArgs,
    GotoArgs,
    ReadPlaybookArgs,
    ReportArgs,
    ReportBuyArgs,
    RequestArgs,
    ScrollArgs,
)

Kind = Literal["browser", "code", "human", "report"]


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    args: type[BaseModel]
    kind: Kind = "browser"

    def definition(self) -> dict[str, Any]:
        """OpenAI-style function definition; LangChain converts it for Claude and Gemini."""
        return {"type": "function",
                "function": {"name": self.name, "description": self.description,
                             "parameters": inline_refs(self.args.model_json_schema())}}


def inline_refs(schema: dict[str, Any]) -> dict[str, Any]:
    """Replace `$ref`s with the referenced `$defs` entry: Gemini ignores `$defs`, so nested types (prices) were lost."""
    defs = schema.get("$defs", {})

    def resolve(node: Any) -> Any:
        if isinstance(node, dict):
            if "$ref" in node:
                return resolve(defs[node["$ref"].rsplit("/", 1)[-1]])
            return {k: resolve(v) for k, v in node.items() if k != "$defs"}
        if isinstance(node, list):
            return [resolve(v) for v in node]
        return node

    return resolve(schema)


ACTIONS = (
    ToolSpec("click", "Click a numbered element from the latest observation.", ClickArgs),
    ToolSpec("fill", "Type into a numbered text box. Use \"{phone}\" / \"{otp}\" for the user's number or code.",
             FillArgs),
    ToolSpec("scroll", "Scroll the page to reveal more content.", ScrollArgs),
    ToolSpec("goto", "Open a path on this store, e.g. /cart.", GotoArgs),
    ToolSpec("read_playbook", "Read one section of the store playbook by name.", ReadPlaybookArgs, "code"),
)
REQUEST = ToolSpec("request", "Ask the user: the one-time code the site just sent, or approval of the exact total "
                   "on the payment summary.", RequestArgs, "human")
REPORT = ToolSpec("report", "Finish: answered, unavailable or blocked.", ReportArgs, "report")
REPORT_BUY = ToolSpec("report", "Finish: done (order placed; code sends the payment QR), unavailable or blocked.",
                      ReportBuyArgs, "report")


@functools.cache
def specs_for(intent: Intent) -> tuple[ToolSpec, ...]:
    """Fixed order per intent (stable prompt-cache prefix). Only purchases can ask for an OTP or approval."""
    return (*ACTIONS, REQUEST, REPORT_BUY) if intent == "buy" else (*ACTIONS, REPORT)


def spec_named(intent: Intent, name: str) -> ToolSpec | None:
    return next((s for s in specs_for(intent) if s.name == name), None)


@functools.cache
def tools_for(intent: Intent) -> tuple[dict[str, Any], ...]:
    return tuple(spec.definition() for spec in specs_for(intent))
