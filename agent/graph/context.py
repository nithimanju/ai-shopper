"""Runtime context (live objects, never checkpointed) — see ARCHITECTURE §6.2."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Protocol

from agent.settings import Config, get_settings


class Chat(Protocol):
    profile: dict[str, Any]

    def say(self, text: str) -> None: ...
    def ask(self, question: str) -> str | None: ...
    def request_otp(self, phone: str) -> str | None: ...
    def request_approval(self, amount_inr: int, summary: str) -> str | None: ...
    def send_payment_qr(self, png_bytes: bytes, amount_inr: int) -> None: ...


@dataclass
class RunContext:
    chat: Chat
    browser: Any                     # agent.browser.session.BrowserSession (#5)
    models: Any                      # agent.llm.Models
    shop_url: str
    run_id: str
    config: Config = field(default_factory=get_settings)
    otp_inbox: dict[str, str] = field(default_factory=dict, repr=False)
    started: float = field(default_factory=time.monotonic)  # for SHOPPER_WALL_CLOCK_S (the grader kills at 10 min)

    def out_of_time(self) -> bool:
        return time.monotonic() - self.started > self.config.wall_clock_s
