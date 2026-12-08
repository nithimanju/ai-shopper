"""PlaywrightBrowser: the real implementation of BrowserPort — docs/ARCHITECTURE §9.0, §11.

Built on BrowserSession (one Chromium context per run). Playwright errors become BrowserActionError, so the model
sees them in the next observation instead of the run crashing.
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import TimeoutError as PlaywrightTimeout

from agent.browser.port import BrowserActionError
from agent.browser.session import BrowserSession
from agent.schemas import Element, Observation

_DOM_SCRIPT = (Path(__file__).parent / "dom.js").read_text(encoding="utf-8")


class PlaywrightBrowser:
    def __init__(self, session: BrowserSession):
        self.session = session
        self._known_ids: set[int] = set()  # ids from the latest observation; anything else is stale

    def observe(self) -> Observation:
        try:
            snapshot = self.session.page.evaluate(_DOM_SCRIPT)
        except PlaywrightError as error:
            raise BrowserActionError(f"Could not read the page: {_short(error)}") from error
        self._known_ids = {e["id"] for e in snapshot["elements"]}
        return Observation(
            url=self.session.page.url,
            title=snapshot["title"],
            text=snapshot["text"],
            elements=[Element(**e) for e in snapshot["elements"]],
            errors=snapshot["errors"],
        )

    def click(self, element_id: int) -> None:
        locator = self._locate(element_id)
        try:
            locator.click()
            self.session.page.wait_for_load_state("domcontentloaded")
        except (PlaywrightError, PlaywrightTimeout) as error:
            raise BrowserActionError(f"Click on [{element_id}] failed: {_short(error)}") from error

    def fill(self, element_id: int, text: str) -> None:
        locator = self._locate(element_id)
        try:
            locator.fill(text)
        except (PlaywrightError, PlaywrightTimeout) as error:
            raise BrowserActionError(f"Typing into [{element_id}] failed: {_short(error)}") from error

    def scroll(self, direction: Literal["up", "down"]) -> None:
        try:
            self.session.page.mouse.wheel(0, 600 if direction == "down" else -600)
        except PlaywrightError as error:
            raise BrowserActionError(f"Scrolling failed: {_short(error)}") from error

    def goto(self, path: str) -> None:
        try:
            self.session.goto_path(path)
        except PlaywrightError as error:
            raise BrowserActionError(f"Could not open {path}: {_short(error)}") from error

    # --- helpers ----------------------------------------------------------------

    def _locate(self, element_id: int):
        if element_id not in self._known_ids:
            raise BrowserActionError(f"Element [{element_id}] is not on the latest page. Look at the current elements.")
        locator = self.session.page.locator(f'[data-shopper-id="{element_id}"]')
        if locator.count() != 1:
            raise BrowserActionError(f"Element [{element_id}] changed. Look at the current elements.")
        return locator


def _short(error: BaseException) -> str:
    return str(error).splitlines()[0][:200]
