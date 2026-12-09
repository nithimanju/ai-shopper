"""Browser access through BrowserPort — docs/ARCHITECTURE §9."""

from agent.browser.playwright_browser import PlaywrightBrowser
from agent.browser.port import BrowserActionError, BrowserPort
from agent.browser.render import render_observation
from agent.browser.session import BrowserSession

__all__ = ["BrowserActionError", "BrowserPort", "BrowserSession", "PlaywrightBrowser", "render_observation"]
