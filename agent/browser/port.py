"""The browser interface the runner works through — docs/ARCHITECTURE §9. Playwright (#5) and FakeBrowser implement it."""

from __future__ import annotations

from typing import Literal, Protocol

from agent.schemas import Observation


class BrowserActionError(RuntimeError):
    """An action the page can't do (unknown element, off-site path, blocked payment). Shown to the model, never fatal."""


class BrowserPort(Protocol):
    def observe(self) -> Observation: ...
    def click(self, element_id: int) -> None: ...
    def fill(self, element_id: int, text: str) -> None: ...
    def scroll(self, direction: Literal["up", "down"]) -> None: ...
    def goto(self, path: str) -> None: ...
    def allow_payment(self, allowed: bool) -> None: ...  # only tool_exec, from payment_allowed(run)
    def pay_requests(self) -> int: ...  # pay requests that passed the guard so far
    def capture_qr(self) -> bytes: ...  # PNG of the payment QR on the current page
