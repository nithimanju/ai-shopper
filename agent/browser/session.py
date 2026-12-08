"""BrowserSession: one headless Chromium context per run, with the safety blocks — docs/ARCHITECTURE §9.0, §11.

Sync Playwright: every call must run on the thread that created the session (the graph's main thread, see §9.1).
"""

from __future__ import annotations

import logging
from types import TracebackType
from typing import Any
from urllib.parse import urlparse

from playwright.sync_api import (
    Browser,
    BrowserContext,
    Page,
    Playwright,
    Route,
    sync_playwright,
)

from agent.browser.port import BrowserActionError
from agent.settings import Config, get_settings

log = logging.getLogger(__name__)

_BLOCKED_PAGE = "<!doctype html><title>Blocked</title><p>{reason}</p>"


class BrowserSession:
    """Context manager. Create one per run; everything in the run uses `session.page`."""

    def __init__(self, shop_url: str, config: Config | None = None, headless: bool | None = None):
        self.config = config or get_settings()
        self.shop_url = shop_url.rstrip("/")
        self._shop = urlparse(self.shop_url)
        self._allowed_hosts = {self._shop.netloc, *self.config.allowed_hosts}
        self.headless = self.config.headless if headless is None else headless
        self.payment_allowed = False
        self._playwright: Playwright | None = None
        self._browser: Browser | None = None
        self.context: BrowserContext | None = None
        self.page: Page = None  # type: ignore[assignment]  # set in __enter__

    # --- lifecycle ------------------------------------------------------------

    def __enter__(self) -> BrowserSession:
        try:
            self._playwright = sync_playwright().start()
            self._browser = self._playwright.chromium.launch(headless=self.headless,
                                                             slow_mo=self.config.slow_mo_ms or None)
            self.context = self._browser.new_context()  # fresh cookies and storage for every run
            self.context.set_default_timeout(self.config.browser_timeout_ms)
            self.context.route("**/*", self._guard)
            self.page = self.context.new_page()
            return self
        except Exception:
            self.close()
            raise

    def __exit__(self, exc_type: type[BaseException] | None, exc: BaseException | None,
                 tb: TracebackType | None) -> None:
        self.close()

    def close(self) -> None:
        for resource in (self.context, self._browser):
            with _quietly():
                if resource is not None:
                    resource.close()
        with _quietly():
            if self._playwright is not None:
                self._playwright.stop()
        self.context = self._browser = self._playwright = None

    # --- navigation and capture ------------------------------------------------

    def goto_path(self, path: str) -> None:
        """Open a path on the shop. Full URLs, other hosts and /mock paths are refused."""
        if not path.startswith("/") or path.startswith("//"):
            raise BrowserActionError("Only paths on this store are allowed.")
        if path.startswith("/mock"):
            raise BrowserActionError("That page is not available to the agent.")
        self.page.goto(self.shop_url + path, wait_until="domcontentloaded")

    def screenshot_element(self, selector_or_locator: Any) -> bytes:
        locator = self.page.locator(selector_or_locator) if isinstance(selector_or_locator, str) else selector_or_locator
        return locator.screenshot()

    def screenshot_page(self) -> bytes:
        return self.page.screenshot(full_page=True)

    def allow_payment(self, allowed: bool) -> None:
        """Only the payment node (#11) switches this on, after its pay guard passes."""
        self.payment_allowed = allowed

    # --- route guard ------------------------------------------------------------

    def _guard(self, route: Route) -> None:
        request = route.request
        url = urlparse(request.url)
        if url.path.startswith("/mock"):
            return route.fulfill(status=403, content_type="text/html",
                                 body=_BLOCKED_PAGE.format(reason="Not available to the agent."))
        if url.scheme not in ("http", "https", "data", "blob") or (url.netloc and url.netloc not in self._allowed_hosts):
            # abort, not fulfil: a fulfilled 403 can look like a successful fetch to the page's own script
            log.info("blocked request to %s", request.url)
            return route.abort("blockedbyclient")
        if request.method == "POST" and url.path == self.config.pay_path and not self.payment_allowed:
            return route.fulfill(status=403, content_type="text/html",
                                 body=_BLOCKED_PAGE.format(reason="Payment is not allowed in this step."))
        return route.continue_()


class _quietly:
    """Swallow errors while tearing down (a closed browser must not hide the real error)."""

    def __enter__(self) -> None:
        return None

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> bool:
        return exc_type is not None
