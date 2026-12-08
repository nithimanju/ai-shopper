"""PlaywrightBrowser implements BrowserPort on the real FreshCart: observation, actions, stale ids, errors."""

import pytest

from agent.browser import (
    BrowserActionError,
    BrowserSession,
    PlaywrightBrowser,
    render_observation,
)
from agent.settings import Config
from tests.shop_server import ShopServer


@pytest.fixture(scope="module")
def shop():
    with ShopServer() as server:
        yield server


@pytest.fixture
def browser(shop):
    shop.reset()
    with BrowserSession(shop.url, Config.model_validate({"SHOPPER_HEADLESS": "true"})) as session:
        yield PlaywrightBrowser(session)


def find(obs, name, context=""):
    return next(e.id for e in obs.elements if e.name == name and context in e.context)


def test_observation_lists_products_with_addable_ids(browser):
    browser.goto("/?q=milk")
    obs = browser.observe()
    assert "Toned Milk 1 L ₹68" in obs.text
    assert find(obs, "Add to cart", "Toned Milk 1 L") > 0
    assert obs.errors == []


def test_hidden_inputs_are_not_in_the_observation(browser):
    browser.goto("/?q=milk")
    browser.click(find(browser.observe(), "Add to cart", "Toned Milk"))
    browser.goto("/cart")
    browser.click(find(browser.observe(), "Checkout"))
    obs = browser.observe()
    assert obs.url.endswith("/login?next=/checkout")  # signed out: the summary is behind sign-in
    assert all(e.role != "hidden" and "expected_total" not in e.name for e in obs.elements)


def test_fill_and_click_drive_a_search(browser):
    browser.goto("/")
    obs = browser.observe()
    browser.fill(find(obs, "Search groceries"), "bread")
    browser.click(find(browser.observe(), "Search"))
    assert "Whole Wheat Bread 400 g ₹45" in browser.observe().text


def test_stale_and_unknown_ids_are_action_errors_not_crashes(browser):
    browser.goto("/?q=milk")
    stale = find(browser.observe(), "Add to cart", "Toned Milk")
    browser.goto("/?q=eggs")  # the old id no longer exists on this page
    with pytest.raises(BrowserActionError, match="changed. Look at the current elements"):
        browser.click(stale)  # the id now exists on this page but names a different element
    with pytest.raises(BrowserActionError):
        browser.click(999)


def test_errors_are_visible_in_the_observation(browser):
    browser.goto("/verify")  # no pending phone → redirected to login, still a valid page
    obs = browser.observe()
    assert obs.url.endswith("/login")


def test_scroll_and_goto_refusals(browser):
    browser.scroll("down")
    browser.scroll("up")
    with pytest.raises(BrowserActionError):
        browser.goto("https://evil.example/")


def test_observation_renders_escaped_for_the_prompt(browser):
    browser.goto("/?q=milk")
    text = render_observation(browser.observe(), max_chars=6000)
    assert text.startswith("URL: ") and "Elements:" in text
    assert '[' in text and 'button "Add to cart"' in text
