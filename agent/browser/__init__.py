"""Browser access through BrowserPort — docs/ARCHITECTURE §9."""

from agent.browser.fake import FakeBrowser, FakeProduct
from agent.browser.playwright_browser import PlaywrightBrowser
from agent.browser.port import BrowserActionError, BrowserPort
from agent.browser.render import render_observation
from agent.browser.session import BrowserSession

__all__ = ["BrowserActionError", "BrowserPort", "BrowserSession", "FakeBrowser", "FakeProduct", "PlaywrightBrowser",
           "render_observation"]
