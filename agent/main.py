"""Your agent starts here. Keep `run`'s signature: the eval runner calls it."""

import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from chat import SHOP_URL, TerminalChat  # noqa: E402


def run(message, chat, shop_url):
    """Handle one user message end to end: plan, browse, ask, pay. Return when the task is done.

    message:  what the user typed, e.g. "Order 1 L milk".
    chat:     talk to the user only through chat.say / ask / request_otp / request_approval / send_payment_qr.
              chat.profile holds what you already know about the user (name, phone).
    shop_url: the shop's base URL. Never call its /mock/* endpoints from the agent.
    """
    # TODO: the planner turns `message` into a task for the browser agent (your contract, question 1).
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=False)
        page = browser.new_page()
        page.goto(shop_url)
        # TODO: the browser agent works the shop: screenshot -> model -> action, until done or it needs the user.
        chat.say(f"(Not built yet. You asked: {message!r}.)")
        browser.close()


if __name__ == "__main__":
    terminal = TerminalChat()
    run(terminal.ask("Hi! What can I do for you?"), terminal, SHOP_URL)
