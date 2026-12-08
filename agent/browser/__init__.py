"""Browser access through BrowserPort — docs/ARCHITECTURE §9."""

from agent.browser.fake import FakeBrowser, FakeProduct
from agent.browser.port import BrowserActionError, BrowserPort
from agent.browser.render import render_observation

__all__ = ["BrowserActionError", "BrowserPort", "FakeBrowser", "FakeProduct", "render_observation"]
