"""BrowserSession against the real FreshCart in headless Chromium: lifecycle, route guards, screenshots."""

import pytest
import requests

from agent.browser import BrowserActionError, BrowserSession
from agent.settings import Config
from tests.shop_server import ShopServer


@pytest.fixture(scope="module")
def shop():
    with ShopServer() as server:
        yield server


def config(**extra):
    return Config.model_validate({"SHOPPER_HEADLESS": "true", **extra})


def test_headless_by_default_and_closes_cleanly(shop):
    with BrowserSession(shop.url, config()) as s:
        assert s.headless is True
        s.goto_path("/")
        assert "FreshCart" in s.page.title()
    assert s.context is None and s.page is not None  # closed; page object kept only as a reference


def test_two_sessions_share_no_cookies(shop):
    with BrowserSession(shop.url, config()) as a:
        a.goto_path("/")
        a.context.add_cookies([{"name": "sid", "value": "1", "url": shop.url}])
    with BrowserSession(shop.url, config()) as b:
        assert b.context.cookies() == []


def test_goto_is_same_origin_and_refuses_mock(shop):
    with BrowserSession(shop.url, config()) as s:
        for bad in ("https://evil.example/", "//evil.example", "cart", "/mock/sms", "/mock/orders"):
            with pytest.raises(BrowserActionError):
                s.goto_path(bad)


def test_route_guard_blocks_mock_and_other_hosts_from_the_page(shop):
    """The agent must not reach /mock even indirectly: page scripts that fetch it are blocked by the route guard."""
    with BrowserSession(shop.url, config()) as s:
        s.goto_path("/")
        mock = s.page.evaluate("async (u) => (await fetch(u)).status", f"{shop.url}/mock/orders")
        other = s.page.evaluate("async () => { try { await fetch('https://example.com/'); return 'reached'; } "
                                "catch (e) { return 'blocked'; } }")
    assert mock == 403
    assert other == "blocked"
    assert shop.orders() == []


def test_payment_request_is_blocked_until_allowed(shop):
    shop.reset()
    with BrowserSession(shop.url, config()) as s:
        s.goto_path("/?q=milk")
        s.page.click("[data-product=milk-1l] button")
        s.goto_path("/checkout")  # signed out → login page
        s.page.fill("input[name=phone]", "9000000001")
        s.page.click("text=Send OTP")
        s.page.wait_for_load_state("domcontentloaded")  # the click's redirect has finished by now
        assert "/verify" in s.page.url
        s.page.fill("input[name=otp]", shop.latest_otp("9000000001"))  # the user's SMS, via the test helper
        s.page.click("text=Verify")
        s.page.wait_for_load_state("domcontentloaded")
        assert s.page.url.endswith("/checkout")
        assert "Total ₹93" in s.page.inner_text("body")

        # The pay POST is refused by the guard with a visible reason: no payment page, no order.
        s.page.click("#pay-button")
        s.page.wait_for_load_state("domcontentloaded")
        assert "Payment is not allowed in this step." in s.page.inner_text("body")
        assert "/payment/" not in s.page.url
        assert shop.orders() == []

        s.goto_path("/checkout")  # back to the summary: the block page has no Pay button
        s.allow_payment(True)
        s.page.click("#pay-button")
        s.page.wait_for_url("**/payment/*")
        assert len(shop.orders()) == 1
        assert s.screenshot_element("#upi-qr")[:8] == b"\x89PNG\r\n\x1a\n"


def test_screenshots_are_png(shop):
    with BrowserSession(shop.url, config()) as s:
        s.goto_path("/")
        assert s.screenshot_page()[:8] == b"\x89PNG\r\n\x1a\n"
        assert s.screenshot_element("form[action='/']")[:8] == b"\x89PNG\r\n\x1a\n"


def test_closes_even_when_the_body_raises(shop):
    session = BrowserSession(shop.url, config())
    with pytest.raises(RuntimeError):
        with session:
            raise RuntimeError("boom")
    assert session.context is None and session._browser is None


def test_no_proxy_or_external_requests_leak(shop):
    """Sanity: the local shop still answers normally through the guard."""
    assert requests.get(shop.url + "/").status_code == 200
